"""P5: the acknowledge side of P1's settlement contract (`EffectsPort`).

`RekapSettlementEffects` turns P1's `SettlementCommand` into P5's report correction and
batch fence. The database calls are recorded with mocks; the PostgreSQL behavior is in
`tests/contract/test_rekap_batch_fence_postgres.py`. All values are synthetic.
"""

from __future__ import annotations

import importlib
import uuid
from dataclasses import dataclass, field
from unittest.mock import Mock

import pytest

from src.controllers import rekap_settlement_effects as module
from src.controllers.rekap_settlement_effects import RekapSettlementEffects
from src.shared.rekap_settlement_projection import (
    SOURCE_MODULE,
    SettlementConflictError,
    SettlementEffect,
)

RUN = uuid.UUID(int=7)
CUSTOMER = "9999000000000002"
STARTED = "2026-12-08T09:15:00+07:00"


@dataclass(frozen=True)
class Command:
    """The fields of P1's `SettlementCommand` that P5 reads, with P1's defaults."""

    event_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    run_id: str | None = str(RUN)
    verdict: str = "unverified_hold"
    reason: str = "insufficient_evidence"
    rule_version: str = "policy-1/stock-1"
    effects: tuple[str, ...] = ("report", "batch")
    item_started_at: str | None = STARTED
    customer_number: str | None = field(default=CUSTOMER, repr=False)


@pytest.fixture
def calls(monkeypatch):
    apply = Mock(return_value=True)
    acknowledge = Mock(return_value=True)
    monkeypatch.setattr(module.run_execution, "apply_settlement_effect", apply)
    monkeypatch.setattr(
        module.run_execution, "acknowledge_settlement_effect", acknowledge
    )
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    report = Mock()
    report.apply_settlement.return_value = True
    database = Mock()
    effects = RekapSettlementEffects(database, run_id=RUN, report=report)
    return effects, database, report, apply, acknowledge


def test_switch_off_refuses_both_calls(calls, monkeypatch):
    effects, _database, report, apply, acknowledge = calls
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT")
    with pytest.raises(RuntimeError):
        effects.publish(Command())
    with pytest.raises(RuntimeError):
        effects.acknowledge(str(uuid.uuid4()))
    report.apply_settlement.assert_not_called()
    apply.assert_not_called()
    acknowledge.assert_not_called()


@pytest.mark.parametrize(
    ("verdict", "reason", "effects"),
    [
        ("unverified_hold", "insufficient_evidence", ("report", "batch")),
        ("sold", "exact_detail_match", ("report", "batch", "quota")),
        ("not_sold", "no_sale_rule_met", ("report", "batch", "quota")),
    ],
)
def test_publish_fences_the_batch_then_corrects_the_report(
    calls, verdict, reason, effects
):
    adapter, database, report, apply, _ = calls
    order = Mock()
    order.attach_mock(apply, "batch")
    order.attach_mock(report.apply_settlement, "report")
    command = Command(verdict=verdict, reason=reason, effects=effects)
    adapter.publish(command)
    apply.assert_called_once_with(
        database,
        run_id=RUN,
        customer_number=CUSTOMER,
        event_id=command.event_id,
        outcome=verdict,
    )
    report.apply_settlement.assert_called_once_with(
        SettlementEffect(
            event_id=command.event_id,
            item_started_at=STARTED,
            outcome=verdict,
            reason=reason,
            rule_version="policy-1/stock-1",
        )
    )
    assert [name for name, *_ in order.mock_calls] == ["batch", "report"]


def test_replayed_publish_is_passed_through_as_a_no_op(calls):
    adapter, _database, report, apply, _ = calls
    apply.return_value = False
    report.apply_settlement.return_value = False
    command = Command(verdict="sold", reason="exact_detail_match")
    adapter.publish(command)
    adapter.publish(command)
    assert apply.call_count == report.apply_settlement.call_count == 2


def test_audit_only_effects_correct_the_report_and_leave_the_batch(calls):
    adapter, _database, report, apply, _ = calls
    command = Command(
        verdict="audit_hold",
        reason="receipt_conflict",
        effects=("audit",),
        run_id=None,
        customer_number=None,
    )
    adapter.publish(command)
    apply.assert_not_called()
    assert report.apply_settlement.call_args.args[0].outcome == "audit_hold"


@pytest.mark.parametrize(
    "change",
    [
        {"run_id": str(uuid.UUID(int=8))},  # another run
        {"run_id": "report-run-1"},  # a report run ID, not the application run UUID
        {"run_id": None},
        {"customer_number": None},
        {"item_started_at": None},
        {"verdict": "audit_hold", "effects": ("report", "batch")},
        {"effects": ("report", "batch", "mail")},
        {"effects": ()},
    ],
)
def test_publish_refuses_a_command_it_cannot_apply_exactly(calls, change):
    adapter, _database, report, apply, _ = calls
    with pytest.raises(ValueError) as refused:
        adapter.publish(Command(**change))
    assert CUSTOMER not in str(refused.value)
    apply.assert_not_called()
    report.apply_settlement.assert_not_called()


def test_publish_raises_when_an_effect_cannot_be_made_durable(calls):
    adapter, _database, report, apply, _ = calls
    report.apply_settlement.side_effect = SettlementConflictError("final decision")
    with pytest.raises(SettlementConflictError):
        adapter.publish(Command(verdict="not_sold", reason="no_sale_rule_met"))
    apply.side_effect = ValueError("A concurrent decision already settled this hold")
    with pytest.raises(ValueError):
        adapter.publish(Command(verdict="sold", reason="exact_detail_match"))


def test_publish_without_a_report_writer_refuses_report_effects(calls):
    _adapter, database, _report, apply, _ = calls
    adapter = RekapSettlementEffects(database, run_id=RUN, report=None)
    with pytest.raises(RuntimeError):
        adapter.publish(Command())
    apply.assert_not_called()


def test_acknowledge_marks_the_batch_effect_final(calls):
    adapter, database, _report, _apply, acknowledge = calls
    event_id = str(uuid.uuid4())
    adapter.acknowledge(event_id)
    adapter.acknowledge(event_id)
    assert acknowledge.call_args_list == [
        ((database,), {"event_id": event_id}),
        ((database,), {"event_id": event_id}),
    ]
    with pytest.raises(ValueError):
        adapter.acknowledge("not-a-uuid")
    assert acknowledge.call_count == 2


def test_acknowledging_a_hold_is_refused(calls):
    adapter, _database, _report, _apply, acknowledge = calls
    acknowledge.side_effect = ValueError("A hold is never acknowledged")
    with pytest.raises(ValueError):
        adapter.acknowledge(str(uuid.uuid4()))


def test_p1s_command_and_port_fit_the_adapter(calls):
    """Runs only where P1's module is importable (after integration)."""
    try:
        p1 = importlib.import_module(SOURCE_MODULE)
    except ModuleNotFoundError:
        pytest.skip("P1's settlement engine is not on this branch")
    adapter, _database, report, apply, _ = calls
    command = p1.SettlementCommand(
        event_id=str(uuid.uuid4()),
        operator_id="operator_01",
        destination="synthetic",
        run_id=str(RUN),
        item_ref=None,
        local="unconfirmed",
        verdict="unverified_hold",
        row=14,
        reason="insufficient_evidence",
        rule_version="policy-1",
        evidence_time="2026-12-08T10:00:00+07:00",
        shop_time=None,
        effects=("report", "batch"),
        item_started_at=STARTED,
        customer_number=CUSTOMER,
    )
    command.validate()
    port: p1.EffectsPort = adapter
    port.publish(command)
    assert apply.call_args.kwargs["customer_number"] == CUSTOMER
    assert report.apply_settlement.call_args.args[0].event_id == command.event_id
