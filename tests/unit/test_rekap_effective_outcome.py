"""P5: one effective outcome per journal event, derived from a replayable correction.

Pure contract tests for `src/shared/rekap_settlement_projection.py`. Every value is
synthetic; event IDs are random UUIDs and no customer number is used.
"""

from __future__ import annotations

import importlib
import json
import uuid
from pathlib import Path

import pytest

from src.shared import rekap_settlement_projection as projection
from src.shared.rekap_settlement_projection import (
    SettlementConflictError,
    SettlementEffect,
    batch_outcome,
    effective_outcome,
    read_effects,
    record_effect,
    settlement_block,
)
from src.shared.transaction_outcome import SALE_UNCONFIRMED

STARTED = "2026-12-08T09:15:00.000000+07:00"


def effect(
    outcome: str,
    *,
    reason: str = "exact_detail_match",
    event_id: str | None = None,
    started_at: str = STARTED,
) -> SettlementEffect:
    return SettlementEffect(
        event_id=event_id or str(uuid.uuid4()),
        item_started_at=started_at,
        outcome=outcome,  # type: ignore[arg-type]  # invalid values are tested too
        reason=reason,
        rule_version="v1",
    )


UNCONFIRMED = ("error", SALE_UNCONFIRMED)


@pytest.mark.parametrize(
    ("original", "outcome", "expected"),
    [
        # Sold projects `completed` with normal successful delivery.
        (UNCONFIRMED, "sold", ("completed", "", False, False)),
        # A confirmed local sale only gets an audit/claim.
        (("completed", ""), "sold", ("completed", "", False, False)),
        # Not sold for an attempted sale is report-only `no_sale`/`rekap_no_sale`.
        (UNCONFIRMED, "not_sold", ("no_sale", "rekap_no_sale", False, False)),
        # A definitive local no-sale keeps its business status (table row 10).
        (("skipped_quota", ""), "not_sold", ("skipped_quota", "", False, False)),
        # Unverified keeps the legacy row and projects an explicit hold.
        (UNCONFIRMED, "unverified_hold", ("error", SALE_UNCONFIRMED, True, False)),
        # P1 sends audit_hold for a terminal row; on an attempted sale it still holds.
        (UNCONFIRMED, "audit_hold", ("error", SALE_UNCONFIRMED, True, False)),
        # An audit hold on a terminal local outcome leaves the outcome intact.
        (("completed", ""), "audit_hold", ("completed", "", False, True)),
        (("completed", ""), "unverified_hold", ("completed", "", False, True)),
        (("skipped_quota", ""), "audit_hold", ("skipped_quota", "", False, True)),
    ],
)
def test_one_effective_outcome_per_event(original, outcome, expected):
    result = effective_outcome(*original, effect(outcome).outcome)
    assert (result.status, result.error_label, result.held, result.audit) == expected


def test_unsettled_unconfirmed_row_is_held_and_others_unchanged():
    held = effective_outcome("error", SALE_UNCONFIRMED, None)
    assert (held.status, held.error_label, held.held) == (
        "error",
        SALE_UNCONFIRMED,
        True,
    )
    plain = effective_outcome("error", "application_level_error", None)
    assert (plain.status, plain.held, plain.audit) == ("error", False, False)


@pytest.mark.parametrize(
    ("original", "outcome"),
    [
        (("completed", ""), "not_sold"),
        (("skipped_quota", ""), "sold"),
        (("error", "application_level_error"), "sold"),
        (("failed_puzzle_solve", ""), "not_sold"),
    ],
)
def test_contradictory_verdicts_are_refused(original, outcome):
    with pytest.raises(ValueError):
        effective_outcome(*original, outcome)


def test_hold_is_never_a_retryable_technical_outcome():
    assert batch_outcome("error", SALE_UNCONFIRMED, None) == "unverified"
    assert batch_outcome("error", SALE_UNCONFIRMED, "unverified_hold") == "unverified"
    assert batch_outcome("error", SALE_UNCONFIRMED, "sold") == "completed"
    assert batch_outcome("error", SALE_UNCONFIRMED, "not_sold") == "no_sale"
    # Unrelated technical errors keep their retry behavior.
    assert batch_outcome("error", "network_level_error", None) == "error"
    assert batch_outcome("failed_puzzle_solve", "", None) == "failed_puzzle_solve"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"event_id": "not-a-uuid"},
        {"outcome": "maybe"},
        {"reason": "0000000000000007"},
        {"rule_version": 1},
        {"rule_version": ""},
        {"rule_version": "v 1"},
        {"reason": "exact_detail_matched"},
        {"item_started_at": "2026-12-08T09:15:00"},
    ],
)
def test_effect_contract_rejects_invalid_values(kwargs):
    values = {
        "event_id": str(uuid.uuid4()),
        "item_started_at": STARTED,
        "outcome": "sold",
        "reason": "exact_detail_match",
        "rule_version": "v/stock/no-sale",
        **kwargs,
    }
    with pytest.raises(ValueError):
        SettlementEffect(**values)


def test_correction_is_replayable_and_immutable(tmp_path: Path):
    sold = effect("sold")
    assert record_effect(tmp_path, sold, "error", SALE_UNCONFIRMED) is True
    first = (tmp_path / projection.ARTIFACT).read_bytes()
    # A replay of the same decision is a no-op.
    assert record_effect(tmp_path, sold, "error", SALE_UNCONFIRMED) is False
    assert (tmp_path / projection.ARTIFACT).read_bytes() == first
    # A different decision for the same event is refused and nothing changes.
    with pytest.raises(SettlementConflictError):
        record_effect(
            tmp_path,
            SettlementEffect(
                sold.event_id, STARTED, "not_sold", "no_sale_rule_met", "v1"
            ),
            "error",
            SALE_UNCONFIRMED,
        )
    assert (tmp_path / projection.ARTIFACT).read_bytes() == first
    stored = read_effects(tmp_path)
    assert stored is not None
    assert stored.revision == 1
    assert list(stored.records) == [sold.event_id]
    record = stored.records[sold.event_id]
    assert (record.effect, record.original_status, record.effective_status) == (
        sold,
        "error",
        "completed",
    )


def test_two_events_on_one_row_are_refused(tmp_path: Path):
    record_effect(tmp_path, effect("sold"), "error", SALE_UNCONFIRMED)
    with pytest.raises(SettlementConflictError):
        record_effect(tmp_path, effect("unverified_hold"), "error", SALE_UNCONFIRMED)


def test_unreadable_or_foreign_artifact_is_not_trusted(tmp_path: Path):
    path = tmp_path / projection.ARTIFACT
    path.write_text("{", encoding="utf-8")
    assert read_effects(tmp_path) is None
    path.write_text(json.dumps({"version": 99, "events": {}}), encoding="utf-8")
    assert read_effects(tmp_path) is None
    path.write_text(
        json.dumps({"version": 1, "revision": 1, "events": {"x": {"outcome": "sold"}}}),
        encoding="utf-8",
    )
    assert read_effects(tmp_path) is None
    # A failed write never leaves a partial artifact behind.
    assert read_effects(tmp_path / "missing") is None


def test_block_derives_effective_counts_and_holds(tmp_path: Path):
    starts = [f"2026-12-08T09:1{index}:00.000000+07:00" for index in range(4)]
    record_effect(
        tmp_path, effect("sold", started_at=starts[0]), "error", SALE_UNCONFIRMED
    )
    record_effect(
        tmp_path,
        effect("not_sold", reason="no_sale_rule_met", started_at=starts[1]),
        "error",
        SALE_UNCONFIRMED,
    )
    record_effect(
        tmp_path,
        effect("unverified_hold", reason="search_ambiguous", started_at=starts[2]),
        "error",
        SALE_UNCONFIRMED,
    )
    record_effect(
        tmp_path,
        effect("audit_hold", reason="no_sale_search_hit", started_at=starts[3]),
        "completed",
        "",
    )
    stored = read_effects(tmp_path)
    assert stored is not None
    # Four unconfirmed rows: three settled above, one never decided.
    block = settlement_block(
        {"total": 7, "completed": 3, "error": 4}, unconfirmed_rows=4, stored=stored
    )
    assert block == {
        "revision": 4,
        "publication": "complete",
        "outcomes": {"sold": 1, "not_sold": 1, "unverified_hold": 1, "audit_hold": 1},
        "held": 2,
        "audit_holds": 1,
        "effective_counts": {"total": 7, "completed": 4, "error": 2, "no_sale": 1},
        "reason_counts": {
            "exact_detail_match": 1,
            "no_sale_rule_met": 1,
            "no_sale_search_hit": 1,
            "search_ambiguous": 1,
        },
    }


def test_block_marks_inconsistent_counts_pending(tmp_path: Path):
    record_effect(tmp_path, effect("sold"), "error", SALE_UNCONFIRMED)
    stored = read_effects(tmp_path)
    assert stored is not None
    # Summary counts not yet rebuilt: no error row to correct.
    block = settlement_block({"total": 1, "completed": 1}, 0, stored)
    assert block["publication"] == "pending"
    assert block["effective_counts"] == {"total": 1, "completed": 1}


def test_switch_reads_only_exact_one(monkeypatch):
    for value, expected in (("1", True), (" 1 ", True), ("0", False), ("true", False)):
        monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", value)
        assert projection.settlement_enabled() is expected
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT")
    assert projection.settlement_enabled() is False


def test_hold_is_replaced_by_a_later_decision(tmp_path: Path):
    event_id = str(uuid.uuid4())
    hold = effect("unverified_hold", reason="insufficient_evidence", event_id=event_id)
    assert record_effect(tmp_path, hold, "error", SALE_UNCONFIRMED) is True
    # P1 re-plans a stored hold: another hold, then a final decision, replace it.
    later_hold = effect(
        "unverified_hold", reason="visibility_horizon_pending", event_id=event_id
    )
    assert record_effect(tmp_path, later_hold, "error", SALE_UNCONFIRMED) is True
    sold = effect("sold", event_id=event_id)
    assert record_effect(tmp_path, sold, "error", SALE_UNCONFIRMED) is True
    stored = read_effects(tmp_path)
    assert stored is not None
    # Every change bumps the revision, so a rebuilt summary is detectable.
    assert stored.revision == 3
    assert [record.effect for record in stored.records.values()] == [sold]
    block = settlement_block({"total": 1, "error": 1}, 1, stored)
    assert (block["held"], block["effective_counts"]) == (
        0,
        {"total": 1, "error": 0, "completed": 1},
    )


@pytest.mark.parametrize("final", ["sold", "not_sold"])
def test_final_decision_is_immutable(tmp_path: Path, final: str):
    event_id = str(uuid.uuid4())
    reason = "exact_detail_match" if final == "sold" else "no_sale_rule_met"
    first = effect(final, reason=reason, event_id=event_id)
    record_effect(tmp_path, first, "error", SALE_UNCONFIRMED)
    before = (tmp_path / projection.ARTIFACT).read_bytes()
    for later in (
        effect("unverified_hold", reason="insufficient_evidence", event_id=event_id),
        effect(
            "not_sold" if final == "sold" else "sold",
            reason="no_sale_rule_met" if final == "sold" else "exact_detail_match",
            event_id=event_id,
        ),
    ):
        with pytest.raises(SettlementConflictError):
            record_effect(tmp_path, later, "error", SALE_UNCONFIRMED)
    assert (tmp_path / projection.ARTIFACT).read_bytes() == before
    assert record_effect(tmp_path, first, "error", SALE_UNCONFIRMED) is False


def test_vocabulary_is_a_copy_of_p1s_settlement_engine():
    """Source: P1's `src.business_workflow.operator_run.rekap_settlement`.

    The copy lets P5 land before P1. Once both are merged, the comparison below
    runs against P1's exported constants, and the integrator can replace the copy
    with an import.
    """
    assert projection.SOURCE_MODULE == (
        "src.business_workflow.operator_run.rekap_settlement"
    )
    assert projection.VERDICTS == ("sold", "not_sold", "unverified_hold", "audit_hold")
    assert projection.OUTCOMES == projection.VERDICTS
    assert projection.FINAL_VERDICTS == frozenset({"sold", "not_sold"})
    assert projection.HOLD_VERDICTS == frozenset({"unverified_hold", "audit_hold"})
    assert projection.RULE_VERSION_SEPARATOR == "/"
    assert len(projection.REASON_CODES) == 30
    assert {
        "exact_detail_match",
        "day_unsafe",
        "no_sale_rule_met",
        "shop_time_outside_attempt",
        "host_offset_not_wib",
    } <= projection.REASON_CODES
    try:
        p1 = importlib.import_module(projection.SOURCE_MODULE)
    except ModuleNotFoundError:
        return
    assert p1.VERDICTS == projection.VERDICTS
    assert p1.FINAL_VERDICTS == projection.FINAL_VERDICTS
    assert p1.HOLD_VERDICTS == projection.HOLD_VERDICTS
    assert p1.REASON_CODES == projection.REASON_CODES
    assert p1.RULE_VERSION_SEPARATOR == projection.RULE_VERSION_SEPARATOR
    assert {verdict.value for verdict in p1.Verdict} == set(projection.VERDICTS)


def test_rule_version_accepts_p1s_joined_versions():
    joined = projection.RULE_VERSION_SEPARATOR.join(
        ["policy-2", "stock.1", "no_sale-3"]
    )
    effect = SettlementEffect(
        event_id=str(uuid.uuid4()),
        item_started_at=STARTED,
        outcome="sold",
        reason="exact_detail_match",
        rule_version=joined,
    )
    assert effect.rule_version == joined
