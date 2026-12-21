"""The reconcile command binds to P1 and P4 by name; check those names exist.

Skipped until P1 (`rekap_settlement`, canonical at 63396e8) and P4
(`rekap_day`, canonical at 55ba907) are joined with this branch. Then it fails
if either package renames something the command calls, so the integrator never
needs an adapter.
"""

from __future__ import annotations

import inspect
from dataclasses import fields
from typing import Any

import pytest

from scripts import rekap_reconcile as command


def _parameters(function: Any) -> list[tuple[str, str]]:
    return [
        (name, parameter.kind.name)
        for name, parameter in inspect.signature(function).parameters.items()
    ]


def _field_names(cls: Any) -> set[str]:
    return {item.name for item in fields(cls)}


def test_settlement_engine_names() -> None:
    p1 = pytest.importorskip(command.SETTLEMENT_MODULE)
    for name in (
        "Verdict",
        "Search",
        "Detail",
        "Stock",
        "Receipt",
        "NegativeChecks",
        "Observation",
        "Settlement",
        "SettlementHeld",
        "VERDICTS",
        "FINAL_VERDICTS",
        "HOLD_VERDICTS",
        "REASON_CODES",
    ):
        assert hasattr(p1, name), name
    assert p1.Verdict.HOLD.value in p1.HOLD_VERDICTS
    assert p1.Verdict.NOT_SOLD.value in p1.FINAL_VERDICTS
    expected = [
        ("self", "POSITIONAL_OR_KEYWORD"),
        ("event_id", "POSITIONAL_OR_KEYWORD"),
        ("observation", "POSITIONAL_OR_KEYWORD"),
        ("policy", "POSITIONAL_OR_KEYWORD"),
        ("local", "KEYWORD_ONLY"),
        ("customer_number", "KEYWORD_ONLY"),
        ("item_started_at", "KEYWORD_ONLY"),
    ]
    assert _parameters(p1.Settlement.plan) == expected
    assert _parameters(p1.Settlement.settle) == expected
    assert _parameters(p1.Settlement.replay) == [
        ("self", "POSITIONAL_OR_KEYWORD"),
        ("event_id", "POSITIONAL_OR_KEYWORD"),
    ]
    assert {"get", "pending"} <= set(dir(p1.SettlementStore))
    assert {"command", "state"} <= _field_names(p1.SettlementRecord)
    assert {"event_id", "operator_id", "run_id", "verdict", "reason"} <= (
        _field_names(p1.SettlementCommand)
    )
    assert _field_names(p1.NegativeChecks) == {
        "seconds_since_attempt",
        "fresh_day_complete",
        "exact_rechecks",
    }
    # The evidence P3 builds is a valid P1 observation.
    observation = command.unavailable_observation(p1)
    assert observation.search is p1.Search.UNAVAILABLE
    assert observation.day_safe is False


def test_day_check_names() -> None:
    p4 = pytest.importorskip(command.DAY_MODULE)
    for name in ("DayPolicy", "LocalSale", "DayGate", "DayResult", "HistoryPage"):
        assert hasattr(p4, name), name
    assert _parameters(p4.check_days) == [
        ("reader", "POSITIONAL_OR_KEYWORD"),
        ("days", "POSITIONAL_OR_KEYWORD"),
        ("history", "POSITIONAL_OR_KEYWORD"),
        ("policy", "POSITIONAL_OR_KEYWORD"),
        ("clock", "KEYWORD_ONLY"),
    ]
    assert _parameters(p4.fresh_day_complete) == [
        ("gate", "POSITIONAL_OR_KEYWORD"),
        ("day", "POSITIONAL_OR_KEYWORD"),
        ("sale", "POSITIONAL_OR_KEYWORD"),
        ("not_before", "KEYWORD_ONLY"),
    ]
    assert [name for name, _ in _parameters(p4.collect_history)] == ["days", "pages"]
    assert callable(p4.DayPolicy.from_settings)
    assert {"results", "policy"} <= _field_names(p4.DayGate)
    assert {"hold_reason", "ready"} <= set(dir(p4.DayGate))
    assert "rows" in _field_names(p4.DayResult)
    assert {"event_id", "finished"} <= _field_names(p4.LocalSale)
    assert {"days", "owns"} <= set(dir(p4.LocalSale))
