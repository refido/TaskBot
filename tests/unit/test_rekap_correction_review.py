"""The owner's review rules: fingerprint, refusal order, warnings and required checks.

Pure functions over `rekap_correction.Facts`; the SQL side is covered by
`tests/contract/test_api_rekap_correction.py`. Every value is synthetic.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from src.controllers import rekap_correction as rc
from src.database.app_store.run_store import RunRecord
from src.database.quota_delivery.manual_correction import ReportCorrection
from src.database.quota_delivery.recovery_reader import JournalEvent
from src.database.quota_delivery.rekap_settlement_store import (
    REASON_CODES,
    VERDICTS,
    SettlementCommand,
    SettlementRecord,
    SettlementState,
    waits_for_owner,
)
from src.shared.rekap_settlement_projection import (
    OWNER_NO_SALE,
    OWNER_RULE_VERSION,
    SettlementEffect,
)

NUMBER = "9999000000000042"  # synthetic
STARTED = datetime(2026, 12, 20, 3, 0, tzinfo=UTC)
NOW = STARTED + timedelta(hours=3)
EVENT = uuid.UUID("2b7e1516-28ae-4d2a-a6d2-abf7158809cf")
RUN = uuid.UUID("7d0b8c55-5b55-4f0e-9a6a-0c2f2d9b1e11")
BATCH = uuid.UUID("0f8e2a11-7c3d-4b5e-8f60-1a2b3c4d5e6f")


def _event(**changes: Any) -> JournalEvent:
    event = JournalEvent(
        EVENT,
        0,
        "C:/reports/operator_01/20261220_100000_ab12/report.jsonl",
        NUMBER,
        STARTED.isoformat(),
        (STARTED + timedelta(minutes=2)).isoformat(),
        str(RUN),
        review=True,
    )
    return replace(event, **changes)


def _run(**changes: Any) -> RunRecord:
    run = RunRecord(
        RUN,
        "operator_01",
        "batch",
        BATCH,
        10,
        False,
        "needs_review",
        "sale_unconfirmed",
        1,
        "20261220_100000_ab12",
        None,
        None,
        None,
        STARTED,
        STARTED,
        None,
    )
    return replace(run, **changes)


def _settlement(
    verdict: str = "unverified_hold",
    reason: str = "insufficient_evidence",
    # Where every published hold stays: nothing resolves or completes one (F805).
    state: SettlementState = SettlementState.PUBLISHED,
    evidence_time: str = "2026-12-20T11:00:00+07:00",
) -> SettlementRecord:
    command = SettlementCommand(
        event_id=str(EVENT),
        operator_id="operator_01",
        destination="database",
        run_id=str(RUN),
        item_ref=None,
        local="unconfirmed",
        verdict=verdict,
        row=3,
        reason=reason,
        rule_version="p1/1",
        evidence_time=evidence_time,
        shop_time=None,
        effects=("report", "batch"),
        item_started_at=STARTED.isoformat(),
        customer_number=NUMBER,
    )
    return SettlementRecord(command, state)


def _report(state: str = "found", earliest: datetime | None = None) -> ReportCorrection:
    return ReportCorrection(
        folder=None,
        effect=SettlementEffect(
            event_id=str(EVENT),
            item_started_at=STARTED.isoformat(),
            outcome="not_sold",
            reason=OWNER_NO_SALE,
            rule_version=OWNER_RULE_VERSION,
        ),
        report=state,  # type: ignore[arg-type]  # each test picks a valid state
        original=("error", "sale_unconfirmed") if state == "found" else None,
        row_finished_at=None,
        earliest=STARTED + timedelta(minutes=62) if earliest is None else earliest,
    )


def _facts(**changes: Any) -> rc.Facts:
    facts = rc.Facts(
        operator_id="operator_01",
        event=_event(),
        other_open=0,
        run=_run(),
        run_ambiguous=False,
        settlement=_settlement(),
        settlement_unreadable=False,
        shadow=None,
        report=_report(),
        report_refusal=None,
        batch=rc.CorrectionBatch(BATCH, 1, "held", 1, None),
        hold=rc.CorrectionHold("unverified_hold", False, STARTED),
        job=None,
        operator_active=False,
        prerequisites=True,
    )
    return replace(facts, **changes)


# --- Fingerprint ------------------------------------------------------------------------


def test_fingerprint_is_stable_hex_and_ignores_evidence_times() -> None:
    first = rc.fingerprint(_facts())
    assert len(first) == 64 and int(first, 16) >= 0
    assert rc.fingerprint(_facts()) == first
    # Times of evidence and counts outside the "before" state do not change it. The
    # shadow is evidence the owner reviews, not a time, so it is no longer listed here.
    assert (
        rc.fingerprint(
            _facts(
                settlement=_settlement(evidence_time="2026-12-20T12:30:00+07:00"),
                hold=rc.CorrectionHold("unverified_hold", False, NOW),
                other_open=3,
                operator_active=True,
            )
        )
        == first
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"event": _event(ready=1)},
        {"event": _event(review=False)},
        {"event": _event(started_at=(STARTED + timedelta(seconds=1)).isoformat())},
        {"settlement": None},
        {"settlement": _settlement(verdict="not_sold")},
        {"settlement": _settlement(reason="count_exceeded")},
        {"settlement": _settlement(state=SettlementState.DECIDED)},
        {"settlement_unreadable": True},
        {"report": _report("missing")},
        {"report_refusal": "report_row_ambiguous"},
        {"batch": None},
        {"batch": rc.CorrectionBatch(BATCH, 1, "pending", 1, None)},
        {"batch": rc.CorrectionBatch(BATCH, 1, "held", 2, None)},
        {"batch": rc.CorrectionBatch(BATCH, 1, "held", 1, "not_sold")},
        {"hold": None},
        {"hold": rc.CorrectionHold("not_sold", True, STARTED)},
        {"hold": rc.CorrectionHold("unverified_hold", True, STARTED)},
        {"run": None},
        {"run": _run(status="completed")},
        {"run": _run(run_id=uuid.UUID(int=7))},
        {"run_ambiguous": True},
        {"job": rc.CorrectionPendingJob(uuid.UUID(int=9), "queued")},
        {"operator_id": "operator_02"},
        {"shadow": ("match", None)},
        {"shadow": ("no_match_yet", None)},
        {"shadow": ("ambiguous", "attempt_window_exceeded")},
    ],
)
def test_fingerprint_changes_with_every_fact_of_the_before_state(
    changes: dict[str, Any],
) -> None:
    assert rc.fingerprint(_facts(**changes)) != rc.fingerprint(_facts())


_VARIANTS: list[dict[str, Any]] = [
    {},
    {"settlement": None},
    {"settlement": None, "shadow": ("match", None)},
    {"settlement": None, "shadow": ("no_match_yet", None)},
    {"settlement": None, "shadow": ("error", None)},
    {"shadow": ("match", None)},
    {"settlement": _settlement(reason="count_exceeded")},
    {"settlement": _settlement(reason="no_sale_search_hit")},
    {"report": _report("missing")},
    {"report": _report("missing"), "shadow": ("match", None)},
]


def test_the_probe_of_the_review_a_new_shadow_match_changes_the_fingerprint() -> None:
    before = _facts(settlement=None, shadow=None)
    after = _facts(settlement=None, shadow=("match", None))
    assert len(rc.required_checks(before)) == 3
    assert len(rc.required_checks(after)) == 4
    assert rc.fingerprint(before) != rc.fingerprint(after)


@pytest.mark.parametrize("left", range(len(_VARIANTS)))
@pytest.mark.parametrize("right", range(len(_VARIANTS)))
def test_fingerprint_binds_every_warning_and_required_check(
    left: int, right: int
) -> None:
    first, second = _facts(**_VARIANTS[left]), _facts(**_VARIANTS[right])
    if (rc.warnings(first), rc.required_checks(first)) != (
        rc.warnings(second),
        rc.required_checks(second),
    ):
        assert rc.fingerprint(first) != rc.fingerprint(second)


# --- Refusals ---------------------------------------------------------------------------


def test_a_reviewed_old_unverified_sale_is_allowed() -> None:
    assert rc.refusal(_facts(), NOW) is None


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"prerequisites": False, "event": _event(ready=1)}, "prerequisites_missing"),
        ({"event": _event(ready=1), "job": object()}, "pending_delivery"),
        ({"event": _event(started_at=None)}, "start_time_missing"),
        ({"event": _event(started_at="not a time")}, "start_time_missing"),
        ({"report_refusal": "start_time_missing"}, "start_time_missing"),
        (
            {"job": rc.CorrectionPendingJob(uuid.UUID(int=9), "queued")},
            "correction_in_progress",
        ),
        ({"settlement_unreadable": True}, "journal_unavailable"),
        ({"report_refusal": "report_unreadable"}, "journal_unavailable"),
        ({"settlement": _settlement(verdict="sold")}, "already_settled"),
        ({"settlement": _settlement(verdict="audit_hold")}, "already_settled"),
        (
            {"settlement": _settlement(verdict="sold", state=SettlementState.COMPLETE)},
            "already_settled",
        ),
        (
            {"settlement": _settlement(state=SettlementState.DECIDED)},
            "already_settled",
        ),
        ({"report_refusal": "already_settled"}, "already_settled"),
        ({"report": _report("not_unconfirmed")}, "already_settled"),
        ({"hold": rc.CorrectionHold("sold", True, STARTED)}, "already_settled"),
        ({"report_refusal": "report_row_ambiguous"}, "report_row_ambiguous"),
        ({"report": _report("ambiguous")}, "report_row_ambiguous"),
        ({"run_ambiguous": True}, "run_ambiguous"),
        ({"operator_active": True}, "operator_busy"),
        ({"operator_active": None}, "operator_busy"),
        ({"report": _report(earliest=NOW + timedelta(seconds=1))}, "too_recent"),
    ],
)
def test_refusals_follow_the_order_the_owner_can_act_on(
    changes: dict[str, Any], code: str
) -> None:
    assert rc.refusal(_facts(**changes), NOW) == code
    assert code in rc.REFUSALS


@pytest.mark.parametrize("state", list(SettlementState))
@pytest.mark.parametrize("verdict", sorted(VERDICTS))
def test_only_a_published_or_complete_hold_leaves_the_sale_to_the_owner(
    verdict: str, state: SettlementState
) -> None:
    """F805: every stored verdict in every state."""
    allowed = (verdict, state.value) in {
        ("unverified_hold", "published"),
        ("unverified_hold", "complete"),
    }
    record = _settlement(verdict=verdict, state=state)
    assert waits_for_owner(record) is allowed
    expected = None if allowed else "already_settled"
    assert rc.refusal(_facts(settlement=record), NOW) == expected


def test_the_earliest_time_itself_is_allowed() -> None:
    assert rc.refusal(_facts(report=_report(earliest=NOW)), NOW) is None


def test_a_missing_report_row_or_no_settlement_does_not_block() -> None:
    facts = _facts(report=_report("missing"), settlement=None, hold=None, batch=None)
    assert rc.refusal(facts, NOW) is None
    assert rc.warnings(facts) == ["report_row_missing", "no_rekap_check"]


# --- Warnings and checks ----------------------------------------------------------------


def test_no_warning_and_three_checks_for_a_plain_unverified_sale() -> None:
    assert rc.warnings(_facts()) == []
    assert rc.required_checks(_facts()) == list(rc.REQUIRED_CHECKS)


@pytest.mark.parametrize(
    "changes",
    [
        {"settlement": _settlement(reason="count_exceeded")},
        {"settlement": _settlement(reason="no_sale_search_hit")},
        {"settlement": None, "shadow": ("match", None)},
    ],
)
def test_a_rekap_row_that_looked_like_a_sale_needs_an_explanation(
    changes: dict[str, Any],
) -> None:
    facts = _facts(**changes)
    assert "rekap_found_match" in rc.warnings(facts)
    assert rc.required_checks(facts) == [*rc.REQUIRED_CHECKS, rc.MATCH_CHECK]


def test_the_match_reasons_are_settlement_reasons() -> None:
    assert rc._FOUND_MATCH_REASONS <= REASON_CODES
    _settlement().command.validate()


def test_checks_need_every_required_name_ticked_and_nothing_unknown() -> None:
    facts = _facts()
    ticked: dict[str, bool] = dict.fromkeys(rc.REQUIRED_CHECKS, True)
    assert rc._checked(facts, ticked) == sorted(rc.REQUIRED_CHECKS)
    for missing in rc.REQUIRED_CHECKS:
        with pytest.raises(rc.ChecksIncomplete):
            rc._checked(facts, {**ticked, missing: False})
        with pytest.raises(rc.ChecksIncomplete):
            rc._checked(facts, {k: v for k, v in ticked.items() if k != missing})
    with pytest.raises(rc.ChecksIncomplete):
        rc._checked(facts, {**ticked, "anything_else": True})
    matched = _facts(settlement=_settlement(reason="count_exceeded"))
    with pytest.raises(rc.ChecksIncomplete):
        rc._checked(matched, ticked)
    assert rc._checked(matched, {**ticked, rc.MATCH_CHECK: True}) == sorted(
        rc.ALL_CHECKS
    )


# --- Preview ----------------------------------------------------------------------------


def test_the_preview_lists_what_changes_and_what_does_not() -> None:
    preview = rc._preview(_facts(), NOW)
    assert [(c.target, c.before, c.after) for c in preview.changes] == [
        ("journal", "needs_receipt_check", "removed"),
        ("report", "error/sale_unconfirmed", f"no_sale/{OWNER_NO_SALE}"),
        ("batch_item", "held/1", "returns_to_batch"),
        ("rekap_hold", "unverified_hold", "not_sold_acknowledged"),
        ("operator_block", "blocked", "free"),
    ]
    assert preview.unchanged == ["quota", "customer_status", "other_events"]
    assert preview.fingerprint == rc.fingerprint(_facts())
    assert preview.candidate.actions.no_sale.allowed
    assert preview.candidate.state == "needs_receipt_check"
    assert preview.candidate.journal_kind == "deferred"


def test_the_preview_keeps_the_block_while_other_events_stay_open() -> None:
    preview = rc._preview(_facts(other_open=2, report=_report("missing")), NOW)
    assert preview.changes[1].after == "not_corrected"
    assert preview.changes[-1].after == "still_blocked"
    assert preview.changes[-1].detail == "2"
    assert "report_row_missing" in preview.warnings


def test_a_refused_preview_says_why_and_when() -> None:
    early = NOW + timedelta(minutes=5)
    candidate = rc._preview(_facts(report=_report(earliest=early)), NOW).candidate
    assert candidate.actions.no_sale == rc.CorrectionActionState(
        False, "too_recent", early
    )


def test_responses_show_only_the_last_four_digits() -> None:
    preview = rc._preview(_facts(), NOW)
    assert preview.candidate.last_four_digits == NUMBER[-4:]
    text = json.dumps(asdict(preview), default=str)
    assert NUMBER not in text
    assert NUMBER[:12] not in text


def test_overdue_starts_the_next_wib_day() -> None:
    held = datetime(2026, 12, 20, 16, 59, tzinfo=UTC)  # 23:59 WIB
    facts = _facts(hold=rc.CorrectionHold("unverified_hold", False, held))
    assert not rc._candidate(facts, held + timedelta(seconds=30)).overdue
    assert rc._candidate(facts, held + timedelta(minutes=1)).overdue


def test_pending_delivery_is_listed_without_an_action() -> None:
    candidate = rc._candidate(_facts(event=_event(ready=1)), NOW)
    assert candidate.state == "pending_delivery"
    assert candidate.actions.no_sale.refusal == "pending_delivery"


def test_an_audit_hold_is_listed_without_an_action() -> None:
    record = _settlement(verdict="audit_hold", reason="provenance_unknown")
    candidate = rc.audit_candidate("operator_01", record, NOW)
    assert candidate is not None
    assert candidate.state == "audit_hold"
    assert candidate.actions.no_sale == rc.CorrectionActionState(
        False, "already_settled", None
    )
    assert candidate.last_four_digits == NUMBER[-4:]
    assert NUMBER not in json.dumps(asdict(candidate), default=str)
    broken = replace(record, command=replace(record.command, event_id="not-an-id"))
    assert rc.audit_candidate("operator_01", broken, NOW) is None
