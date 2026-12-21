"""The owner's review of unverified sales and the manual no-sale correction (W16).

Read side (the API, read-only): `list_candidates` lists every quota event that needs the
owner, with the evidence to check it in Rekap Penjualan, and `preview` shows exactly what
a no-sale would change. Write side: `enqueue` turns a confirmed preview into a
`taskbot_app.recovery_job` (migration 008) with its audit row (migration 009); the
recovery worker applies it between runs (`recovery_actions.apply_decision`).

The preview's fingerprint is a SHA-256 over the "before" state. The API computes it for
the preview and again before queueing, and the worker computes it a third time under
the journal's writer lease before it changes anything (`evidence_changed`). All three
use `gather` and `fingerprint` below, so they read the same facts the same way.

Responses carry codes, times, IDs and the last four digits only. Behind
`TASKBOT_REKAP_MANUAL_CORRECTION` (default 0). Manual correction plan, re-baseline
RB1–RB10.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from src.controllers.context import ControllerContext
from src.controllers.errors import (
    ConflictError,
    NotFoundError,
    PreconditionFailedError,
    UnavailableError,
)
from src.controllers.rekap_holds import is_overdue
from src.database.app_store import operator_registry, run_store
from src.database.app_store.connection import Cursor
from src.database.app_store.run_store import RunRecord
from src.database.quota_delivery.manual_correction import (
    CorrectionRefused,
    ReportCorrection,
    instant,
)
from src.database.quota_delivery.recovery_reader import (
    JournalEvent,
    JournalLocation,
    read_journals,
    read_operator_journal,
    review_report_reference,
)
from src.database.quota_delivery.rekap_settlement_store import (
    SettlementRecord,
    SettlementState,
    audit_records,
    read_record,
)
from src.shared.rekap_settlement_projection import (
    MANUAL_SWITCH,
    OWNER_NO_SALE,
    OWNER_RULE_VERSION,
)
from src.shared.rekap_shadow_summary import REASON_CODES as SHADOW_REASONS
from src.shared.rekap_shadow_summary import VERDICTS as SHADOW_VERDICTS
from src.shared.report_snapshot import SnapshotTooLargeError, read_report_snapshot

SWITCH = MANUAL_SWITCH
CheckName = Literal[
    "rekap_day_checked",
    "full_number_searched",
    "no_row_in_window",
    "matching_row_explained",
]
REQUIRED_CHECKS: tuple[CheckName, ...] = (
    "rekap_day_checked",
    "full_number_searched",
    "no_row_in_window",
)
MATCH_CHECK: CheckName = "matching_row_explained"
ALL_CHECKS: tuple[CheckName, ...] = (*REQUIRED_CHECKS, MATCH_CHECK)
WARNINGS = ("rekap_found_match", "report_row_missing", "no_rekap_check")
REFUSALS = (
    "start_time_missing",
    "operator_busy",
    "already_settled",
    "pending_delivery",
    "too_recent",
    "report_row_ambiguous",
    "run_ambiguous",
    "correction_in_progress",
    "journal_unavailable",
    "prerequisites_missing",
)
# P1 reasons that mean Rekap showed a sale-like row for this attempt. The owner must
# explain such a row before recording no sale (`matching_row_explained`).
_FOUND_MATCH_REASONS = frozenset(
    {
        "exact_detail_match",
        "count_exceeded",
        "count_rows_ambiguous",
        "search_ambiguous",
        "detail_conflict",
        "receipt_conflict",
        "no_sale_search_hit",
        "no_sale_detail_match",
        "no_sale_receipt_observed",
        "no_sale_stock_decrement",
    }
)
DEFAULT_LIMIT = 50
MAX_LIMIT = 100

type CandidateState = Literal[
    "needs_receipt_check", "pending_delivery", "confirmed", "audit_hold"
]
type ReportRowState = Literal[
    "found", "already_corrected", "missing", "ambiguous", "not_unconfirmed"
]
_STATES: tuple[CandidateState, ...] = (
    "needs_receipt_check",
    "pending_delivery",
    "confirmed",
)


@dataclass(frozen=True, slots=True)
class CorrectionRun:
    application_run_id: uuid.UUID | None
    report_run_reference: str | None
    status: str | None
    stop_reason: str | None


@dataclass(frozen=True, slots=True)
class CorrectionRekap:
    source: Literal["settlement", "shadow", "none"]
    verdict: str | None
    reason: str | None
    row: int | None
    rule_version: str | None
    checked_at: datetime | None


@dataclass(frozen=True, slots=True)
class CorrectionBatch:
    batch_id: uuid.UUID
    position: int
    state: str
    attempts: int
    outcome: str | None


@dataclass(frozen=True, slots=True)
class CorrectionHold:
    outcome: str
    acknowledged: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class CorrectionPendingJob:
    job_id: uuid.UUID
    state: str


@dataclass(frozen=True, slots=True)
class CorrectionActionState:
    allowed: bool
    refusal: str | None
    not_before: datetime | None


@dataclass(frozen=True, slots=True)
class CorrectionActions:
    no_sale: CorrectionActionState


@dataclass(frozen=True, slots=True)
class CorrectionCandidate:
    event_id: uuid.UUID
    operator_id: str
    state: CandidateState
    journal_kind: Literal["deferred", "checkpoint"] | None
    attempt_started_at: datetime | None
    attempt_finished_at: datetime | None
    overdue: bool
    last_four_digits: str | None
    run: CorrectionRun
    rekap: CorrectionRekap
    batch: CorrectionBatch | None
    hold: CorrectionHold | None
    report_row: ReportRowState
    pending_job: CorrectionPendingJob | None
    actions: CorrectionActions


@dataclass(frozen=True, slots=True)
class CorrectionList:
    enabled: bool
    checked_at: datetime
    total: int
    limit: int
    offset: int
    items: list[CorrectionCandidate]


@dataclass(frozen=True, slots=True)
class CorrectionChange:
    target: Literal["journal", "report", "batch_item", "rekap_hold", "operator_block"]
    before: str
    after: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class CorrectionPreview:
    candidate: CorrectionCandidate
    decision: Literal["no_sale"]
    changes: list[CorrectionChange]
    unchanged: list[str]
    warnings: list[str]
    required_checks: list[str]
    fingerprint: str


@dataclass(frozen=True, slots=True)
class CorrectionJob:
    job_id: uuid.UUID
    event_id: uuid.UUID
    operator_id: str
    status: str
    result_code: str | None
    changes: list[str]
    requested_at: datetime
    finished_at: datetime | None


# --- Facts ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Facts:
    """Everything known about one event, read without the writer lease."""

    operator_id: str
    event: JournalEvent
    other_open: int
    run: RunRecord | None
    run_ambiguous: bool
    settlement: SettlementRecord | None
    settlement_unreadable: bool
    shadow: tuple[str, str | None] | None
    report: ReportCorrection | None
    report_refusal: str | None
    batch: CorrectionBatch | None
    hold: CorrectionHold | None
    job: CorrectionPendingJob | None
    operator_active: bool | None
    prerequisites: bool


def _table_exists(cursor: Cursor, name: str) -> bool:
    cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (name,))
    row = cursor.fetchone()
    return bool(row and row[0])


def _within(source: str, reports_root: Path) -> bool:
    try:
        path = Path(source)
        return path.is_absolute() and path.resolve().is_relative_to(
            reports_root.resolve()
        )
    except OSError, RuntimeError, ValueError:
        return False


def _shadow(folder: Path | None, event_id: str) -> tuple[str, str | None] | None:
    """The shadow's verdict and allow-listed reason for this attempt, if any."""
    if folder is None:
        return None
    path = folder / "rekap-shadow.json"
    try:
        if not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
            return None
        artifact = read_report_snapshot(
            path, lambda data: isinstance(data.get("attempts"), list)
        )
    except OSError, RuntimeError, SnapshotTooLargeError:
        return None
    if artifact is None:
        return None
    for attempt in artifact["attempts"]:
        if isinstance(attempt, dict) and attempt.get("event_id") == event_id:
            verdict = attempt.get("verdict")
            reason = attempt.get("reason")
            return (
                verdict if verdict in SHADOW_VERDICTS else "error",
                reason
                if isinstance(reason, str) and reason in SHADOW_REASONS
                else None,
            )
    return None


def _run(
    cursor: Cursor, operator: str, event: JournalEvent
) -> tuple[RunRecord | None, bool]:
    by_id = None
    if event.api_run_id is not None:
        try:
            by_id = run_store.get_run(cursor, uuid.UUID(event.api_run_id))
        except ValueError:
            return None, True
    reference = review_report_reference(event.source, operator)
    by_report = (
        run_store.find_report_run(cursor, operator, reference) if reference else None
    )
    run = by_id or by_report
    ambiguous = (
        by_id is not None and by_report is not None and by_id.run_id != by_report.run_id
    ) or (run is not None and run.operator_id != operator)
    return run, ambiguous


def _item_and_hold(
    cursor: Cursor, run: RunRecord | None, number: str | None
) -> tuple[CorrectionBatch | None, CorrectionHold | None]:
    if run is None or number is None:
        return None, None
    batch = None
    if run.batch_id is not None:
        cursor.execute(
            "SELECT batch_id, position, state, attempts, outcome "
            "FROM taskbot_app.batch_item WHERE last_run_id = %s "
            "AND customer_number = %s ORDER BY position LIMIT 1",
            (str(run.run_id), number),
        )
        row = cursor.fetchone()
        if row is not None:
            batch = CorrectionBatch(
                uuid.UUID(str(row[0])), row[1], row[2], row[3], row[4]
            )
    hold = None
    if _table_exists(cursor, "taskbot_app.rekap_hold"):
        cursor.execute(
            "SELECT outcome, acknowledged_at IS NOT NULL, created_at "
            "FROM taskbot_app.rekap_hold WHERE run_id = %s AND customer_number = %s",
            (str(run.run_id), number),
        )
        row = cursor.fetchone()
        if row is not None:
            hold = CorrectionHold(row[0], bool(row[1]), row[2])
    return batch, hold


def _job(
    cursor: Cursor, event_id: uuid.UUID, exclude: uuid.UUID | None
) -> CorrectionPendingJob | None:
    if not _table_exists(cursor, "taskbot_app.recovery_job"):
        return None
    cursor.execute(
        "SELECT job_id, status FROM taskbot_app.recovery_job WHERE event_id = %s "
        "AND status IN ('queued', 'running') AND job_id IS DISTINCT FROM %s "
        "ORDER BY queued_at LIMIT 1",
        (str(event_id), None if exclude is None else str(exclude)),
    )
    row = cursor.fetchone()
    return None if row is None else CorrectionPendingJob(uuid.UUID(str(row[0])), row[1])


def gather(
    cursor: Cursor,
    folder: Path,
    operator: str,
    event: JournalEvent,
    *,
    other_open: int,
    reports_root: Path,
    exclude_job: uuid.UUID | None = None,
) -> Facts:
    """Read one event's facts from its journal `folder` and the database. Never writes.

    The worker calls it under the journal's writer lease.
    """
    event_id = str(event.event_id)
    source = event.source if _within(event.source, reports_root) else ""
    try:
        settlement = read_record(folder, event_id)
        unreadable = False
    except sqlite3.Error, OSError, ValueError, KeyError, TypeError:
        settlement, unreadable = None, True
    report: ReportCorrection | None = None
    refusal = None
    try:
        report = ReportCorrection.inspect(
            source,
            operator,
            event_id,
            {
                "nik": event.customer_number,
                "started_at": event.started_at,
                "finished_at": event.finished_at,
            },
            "no_sale",
        )
    except CorrectionRefused as exc:
        refusal = exc.code
    run, ambiguous = _run(cursor, operator, event)
    batch, hold = _item_and_hold(cursor, run, event.customer_number)
    return Facts(
        operator_id=operator,
        event=event,
        other_open=other_open,
        run=run,
        run_ambiguous=ambiguous,
        settlement=settlement,
        settlement_unreadable=unreadable,
        shadow=_shadow(report.folder if report is not None else None, event_id),
        report=report,
        report_refusal=refusal,
        batch=batch,
        hold=hold,
        job=_job(cursor, event.event_id, exclude_job),
        operator_active=operator in run_store.active_operator_ids(cursor),
        prerequisites=_table_exists(cursor, "taskbot_app.recovery_correction"),
    )


def _report_state(facts: Facts) -> ReportRowState:
    if facts.report_refusal == "report_row_ambiguous":
        return "ambiguous"
    return facts.report.report if facts.report is not None else "missing"


def fingerprint(facts: Facts) -> str:
    """SHA-256 of the canonical "before" state. Evidence times are left out.

    Every fact that decides a warning or a required check is part of it, including
    the shadow's verdict and reason, and so are the warnings and checks themselves:
    new Rekap evidence after the owner's review always stops the request or the job.
    """
    settlement = facts.settlement
    state = {
        "shadow": None if facts.shadow is None else list(facts.shadow),
        "warnings": warnings(facts),
        "required_checks": required_checks(facts),
        "event": str(facts.event.event_id),
        "operator": facts.operator_id,
        "journal": [facts.event.ready, facts.event.review, facts.event.started_at],
        "settlement": None
        if settlement is None
        else [
            settlement.command.verdict,
            settlement.command.reason,
            settlement.state.value,
        ],
        "settlement_unreadable": facts.settlement_unreadable,
        "report": [_report_state(facts), facts.report_refusal],
        "batch": None
        if facts.batch is None
        else [facts.batch.state, facts.batch.attempts, facts.batch.outcome],
        "hold": None
        if facts.hold is None
        else [facts.hold.outcome, facts.hold.acknowledged],
        "run": None
        if facts.run is None
        else [str(facts.run.run_id), facts.run.status, facts.run_ambiguous],
        "job": facts.job is not None,
    }
    canonical = json.dumps(state, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _rekap(facts: Facts) -> CorrectionRekap:
    if facts.settlement is not None:
        command = facts.settlement.command
        return CorrectionRekap(
            "settlement",
            command.verdict,
            command.reason,
            command.row,
            command.rule_version,
            instant(command.evidence_time),
        )
    if facts.shadow is not None:
        return CorrectionRekap(
            "shadow", facts.shadow[0], facts.shadow[1], None, None, None
        )
    return CorrectionRekap("none", None, None, None, None, None)


def found_match(facts: Facts) -> bool:
    return (
        facts.settlement is not None
        and facts.settlement.command.reason in _FOUND_MATCH_REASONS
    ) or (facts.shadow is not None and facts.shadow[0] == "match")


def warnings(facts: Facts) -> list[str]:
    found = []
    if found_match(facts):
        found.append("rekap_found_match")
    if _report_state(facts) != "found" and _report_state(facts) != "already_corrected":
        found.append("report_row_missing")
    if facts.settlement is None and facts.shadow is None:
        found.append("no_rekap_check")
    return found


def required_checks(facts: Facts) -> list[str]:
    return [*REQUIRED_CHECKS, *([MATCH_CHECK] if found_match(facts) else [])]


def refusal(facts: Facts, now: datetime) -> str | None:
    """Why a no-sale cannot be recorded now, in the order the owner can act on it."""
    event = facts.event
    if not facts.prerequisites:
        return "prerequisites_missing"
    if event.ready != 0:
        return "pending_delivery"
    if (
        instant(event.started_at) is None
        or facts.report_refusal == "start_time_missing"
    ):
        return "start_time_missing"
    if facts.job is not None:
        return "correction_in_progress"
    if facts.settlement_unreadable or facts.report_refusal == "report_unreadable":
        return "journal_unavailable"
    settlement = facts.settlement
    if (
        settlement is not None
        and (
            settlement.state != SettlementState.COMPLETE
            or settlement.command.verdict != "unverified_hold"
        )
    ) or facts.report_refusal == "already_settled":
        return "already_settled"
    if facts.report is not None and facts.report.report == "not_unconfirmed":
        # 63602c2 refuses a no-sale against a completed report row too.
        return "already_settled"
    if facts.hold is not None and facts.hold.outcome not in (
        "unverified_hold",
        "not_sold",
    ):
        return "already_settled"
    if _report_state(facts) == "ambiguous":
        return "report_row_ambiguous"
    if facts.run_ambiguous:
        return "run_ambiguous"
    if facts.operator_active is not False:
        return "operator_busy"
    if facts.report is not None and now < facts.report.earliest:
        return "too_recent"
    return None


def _candidate(facts: Facts, now: datetime) -> CorrectionCandidate:
    event = facts.event
    started = instant(event.started_at)
    held_at = facts.hold.created_at if facts.hold is not None else started
    reason = refusal(facts, now)
    run = facts.run
    return CorrectionCandidate(
        event_id=event.event_id,
        operator_id=facts.operator_id,
        state=_STATES[event.ready],
        journal_kind="deferred" if event.review else "checkpoint",
        attempt_started_at=started,
        attempt_finished_at=instant(event.finished_at),
        overdue=held_at is not None and is_overdue(held_at, now),
        last_four_digits=event.customer_number[-4:] if event.customer_number else None,
        run=CorrectionRun(
            run.run_id if run is not None else None,
            review_report_reference(event.source, facts.operator_id),
            run.status if run is not None else None,
            run.status_reason if run is not None else None,
        ),
        rekap=_rekap(facts),
        batch=facts.batch,
        hold=facts.hold,
        report_row=_report_state(facts),
        pending_job=facts.job,
        actions=CorrectionActions(
            CorrectionActionState(
                reason is None,
                reason,
                facts.report.earliest if facts.report is not None else None,
            )
        ),
    )


# --- Reading ----------------------------------------------------------------------------


def _operators(context: ControllerContext) -> dict[str, str]:
    with context.transaction(readonly=True) as cursor:
        return {
            row.operator_id: row.legacy_table
            for row in operator_registry.list_operators(cursor)
        }


def _location(context: ControllerContext) -> JournalLocation:
    if context.recovery_journals is None:
        raise UnavailableError(
            "Recovery journals are unavailable for this Windows account.",
            code="journal_unavailable",
        )
    return context.recovery_journals


def audit_candidate(
    operator: str, record: SettlementRecord, now: datetime
) -> CorrectionCandidate | None:
    """An audit hold, shown for information and never with an action (Q9)."""
    command = record.command
    try:
        event_id = uuid.UUID(command.event_id)
    except ValueError:
        return None
    started = instant(command.item_started_at)
    return CorrectionCandidate(
        event_id=event_id,
        operator_id=operator,
        state="audit_hold",
        journal_kind=None,
        attempt_started_at=started,
        attempt_finished_at=None,
        overdue=started is not None and is_overdue(started, now),
        last_four_digits=(command.customer_number or "")[-4:] or None,
        run=CorrectionRun(None, None, None, None),
        rekap=CorrectionRekap(
            "settlement",
            command.verdict,
            command.reason,
            command.row,
            command.rule_version,
            instant(command.evidence_time),
        ),
        batch=None,
        hold=None,
        report_row="missing",
        pending_job=None,
        actions=CorrectionActions(
            CorrectionActionState(False, "already_settled", None)
        ),
    )


def _audit_candidates(
    context: ControllerContext, operator: str, table: str, now: datetime
) -> list[CorrectionCandidate]:
    try:
        records = audit_records(_location(context).folder(operator, table))
    except sqlite3.Error, OSError, ValueError, KeyError, TypeError:
        return []
    return [
        candidate
        for record in records
        if (candidate := audit_candidate(operator, record, now)) is not None
    ]


def list_candidates(
    context: ControllerContext,
    *,
    operator_id: str | None = None,
    overdue_only: bool = False,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    now: datetime | None = None,
) -> CorrectionList:
    """Every event that needs the owner, overdue first, then by attempt time."""
    moment = datetime.now(UTC) if now is None else now
    operators = _operators(context)
    location = _location(context)
    inventory = read_journals(location, operators)
    items: list[CorrectionCandidate] = []
    with context.transaction(readonly=True) as cursor:
        for operator, snapshot in inventory.operators.items():
            if operator_id is not None and operator != operator_id:
                continue
            table = operators[operator]
            open_count = sum(event.ready == 0 for event in snapshot.events)
            for event in snapshot.events:
                facts = gather(
                    cursor,
                    location.folder(operator, table),
                    operator,
                    event,
                    other_open=open_count - (event.ready == 0),
                    reports_root=context.reports_root,
                )
                items.append(_candidate(facts, moment))
    listed = {item.event_id for item in items}
    for operator, table in operators.items():
        if operator_id is None or operator == operator_id:
            items.extend(
                item
                for item in _audit_candidates(context, operator, table, moment)
                if item.event_id not in listed
            )
    if overdue_only:
        items = [item for item in items if item.overdue]
    items.sort(
        key=lambda item: (
            not item.overdue,
            item.attempt_started_at is None,
            item.attempt_started_at or moment,
            str(item.event_id),
        )
    )
    return CorrectionList(
        True, moment, len(items), limit, offset, items[offset : offset + limit]
    )


def _find(
    context: ControllerContext, event_id: uuid.UUID
) -> tuple[str, str, JournalEvent, int]:
    operators = _operators(context)
    location = _location(context)
    inventory = read_journals(location, operators)
    matches = [
        (operator, operators[operator], event, snapshot)
        for operator, snapshot in inventory.operators.items()
        for event in snapshot.events
        if event.event_id == event_id
    ]
    if len(matches) > 1:
        raise ConflictError(
            "The event ID is ambiguous.", code="recovery_event_ambiguous"
        )
    if not matches:
        raise NotFoundError(
            "No outstanding event has this ID.", code="recovery_event_not_found"
        )
    operator, table, event, snapshot = matches[0]
    open_count = sum(item.ready == 0 for item in snapshot.events)
    return operator, table, event, open_count - (event.ready == 0)


def _preview(facts: Facts, now: datetime) -> CorrectionPreview:
    candidate = _candidate(facts, now)
    report_state = _report_state(facts)
    report = (
        CorrectionChange("report", "error/sale_unconfirmed", f"no_sale/{OWNER_NO_SALE}")
        if report_state == "found"
        else CorrectionChange("report", report_state, "not_corrected", report_state)
    )
    changes = [CorrectionChange("journal", "needs_receipt_check", "removed"), report]
    if facts.batch is not None:
        changes.append(
            CorrectionChange(
                "batch_item",
                f"{facts.batch.state}/{facts.batch.attempts}",
                "returns_to_batch",
                "unless the customer's status blocks it (DEC-083)",
            )
        )
    if facts.hold is not None and facts.hold.outcome == "unverified_hold":
        changes.append(
            CorrectionChange("rekap_hold", "unverified_hold", "not_sold_acknowledged")
        )
    changes.append(
        CorrectionChange("operator_block", "blocked", "free")
        if facts.other_open == 0
        else CorrectionChange(
            "operator_block", "blocked", "still_blocked", str(facts.other_open)
        )
    )
    return CorrectionPreview(
        candidate=candidate,
        decision="no_sale",
        changes=changes,
        unchanged=["quota", "customer_status", "other_events"],
        warnings=warnings(facts),
        required_checks=required_checks(facts),
        fingerprint=fingerprint(facts),
    )


def _facts(context: ControllerContext, event_id: uuid.UUID) -> Facts:
    operator, table, event, other_open = _find(context, event_id)
    with context.transaction(readonly=True) as cursor:
        return gather(
            cursor,
            _location(context).folder(operator, table),
            operator,
            event,
            other_open=other_open,
            reports_root=context.reports_root,
        )


def preview(
    context: ControllerContext, event_id: uuid.UUID, *, now: datetime | None = None
) -> CorrectionPreview:
    return _preview(
        _facts(context, event_id), datetime.now(UTC) if now is None else now
    )


# --- Requests ---------------------------------------------------------------------------


class StaleEvidence(PreconditionFailedError):
    """`If-Match` differs from the current fingerprint; carries the fresh preview."""

    def __init__(self, fresh: CorrectionPreview) -> None:
        super().__init__(
            "The evidence changed since your review.", code="evidence_changed"
        )
        self.fresh = fresh


class ChecksIncomplete(ValueError):
    """A required check is missing, false or unknown."""


@dataclass(frozen=True)
class CorrectionRequest:
    event_id: uuid.UUID
    checks: Mapping[str, bool]
    source: Literal["gui", "api"]
    if_match: str


def _job_row(cursor: Cursor, key: uuid.UUID) -> CorrectionJob | None:
    cursor.execute(
        "SELECT j.job_id, j.event_id, j.operator_id, j.status, c.result_code, "
        "c.changes, c.requested_at, COALESCE(c.finished_at, j.finished_at) "
        "FROM taskbot_app.recovery_correction c "
        "JOIN taskbot_app.recovery_job j USING (job_id) WHERE c.job_id = %s",
        (str(key),),
    )
    row = cursor.fetchone()
    return None if row is None else _job_out(row)


def _job_out(row: Sequence[Any]) -> CorrectionJob:
    return CorrectionJob(
        uuid.UUID(str(row[0])),
        uuid.UUID(str(row[1])),
        row[2],
        row[3],
        row[4],
        list(row[5] or []),
        row[6],
        row[7],
    )


def _require_audit(cursor: Cursor) -> None:
    if not _table_exists(cursor, "taskbot_app.recovery_correction"):
        raise ConflictError(
            "Apply db_query/migrations/009-recovery-correction.sql first.",
            code="prerequisites_missing",
        )


def _same_request(cursor: Cursor, key: uuid.UUID, request: CorrectionRequest) -> bool:
    cursor.execute(
        "SELECT c.event_id, c.checks, c.source, c.preview_fingerprint "
        "FROM taskbot_app.recovery_correction c WHERE c.job_id = %s",
        (str(key),),
    )
    row = cursor.fetchone()
    if row is None:
        return False
    return (
        uuid.UUID(str(row[0])),
        sorted(row[1]),
        row[2],
        row[3],
    ) == (
        request.event_id,
        sorted(name for name, ticked in request.checks.items() if ticked),
        request.source,
        request.if_match,
    )


def _replay(
    cursor: Cursor, key: uuid.UUID, request: CorrectionRequest
) -> CorrectionJob | None:
    cursor.execute(
        "SELECT 1 FROM taskbot_app.recovery_job WHERE job_id = %s", (str(key),)
    )
    if cursor.fetchone() is None:
        return None
    if not _same_request(cursor, key, request):
        raise ConflictError(
            "This key already identifies another request.",
            code="idempotency_key_reused",
        )
    return _job_row(cursor, key)


def _checked(facts: Facts, checks: Mapping[str, bool]) -> list[str]:
    unknown = set(checks) - set(ALL_CHECKS)
    missing = [name for name in required_checks(facts) if checks.get(name) is not True]
    if unknown or missing:
        raise ChecksIncomplete("Tick every check you did in Rekap Penjualan.")
    return sorted(name for name, ticked in checks.items() if ticked)


def enqueue(
    context: ControllerContext,
    key: uuid.UUID,
    request: CorrectionRequest,
    *,
    now: datetime | None = None,
) -> tuple[CorrectionJob, bool]:
    """Queue one confirmed no-sale. Returns the job and whether it was created now.

    Order: replay (same key and body returns the job), another active job (409), the
    fingerprint (412 with the fresh preview), the checks (422) and the action rules
    (409).
    """
    moment = datetime.now(UTC) if now is None else now
    with context.transaction(readonly=True) as cursor:
        _require_audit(cursor)
        prior = _replay(cursor, key, request)
        if prior is not None:
            return prior, False
    facts = _facts(context, request.event_id)
    if facts.job is not None:
        # A second window confirming the same event (plan, section 3.6).
        raise ConflictError(
            _REFUSAL_TEXT["correction_in_progress"], code="correction_in_progress"
        )
    current = _preview(facts, moment)
    if current.fingerprint != request.if_match:
        raise StaleEvidence(current)
    checks = _checked(facts, request.checks)
    if reason := refusal(facts, moment):
        raise ConflictError(_REFUSAL_TEXT.get(reason, reason), code=reason)
    run = facts.run
    with context.transaction() as cursor:
        cursor.execute(
            "INSERT INTO taskbot_app.recovery_job "
            "(job_id, event_id, operator_id, action, expected_state, receipt_time) "
            "VALUES (%s, %s, %s, 'no-sale', 'needs_receipt_check', NULL) "
            "ON CONFLICT DO NOTHING",
            (str(key), str(request.event_id), facts.operator_id),
        )
        if not cursor.rowcount:
            # A concurrent request won: the same key replays, anything else waits.
            prior = _replay(cursor, key, request)
            if prior is not None:
                return prior, False
            raise ConflictError(
                "Another correction for this event is in progress.",
                code="correction_in_progress",
            )
        cursor.execute(
            "INSERT INTO taskbot_app.recovery_correction (job_id, event_id, "
            "operator_id, decision, reason_code, rule_version, preview_fingerprint, "
            "checks, warnings, source, application_run_id, report_run_reference) "
            "VALUES (%s, %s, %s, 'no_sale', %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                str(key),
                str(request.event_id),
                facts.operator_id,
                OWNER_NO_SALE,
                OWNER_RULE_VERSION,
                request.if_match,
                checks,
                current.warnings,
                request.source,
                None if run is None else str(run.run_id),
                current.candidate.run.report_run_reference,
            ),
        )
        job = _job_row(cursor, key)
    assert job is not None
    return job, True


_REFUSAL_TEXT = {
    "start_time_missing": "This event has no valid start time. Leave it open.",
    "operator_busy": "The operator has a run. Try again after the run.",
    "already_settled": "This sale already has a decision.",
    "pending_delivery": "This event already has an outcome. Deliver recorded outcomes.",
    "too_recent": "Wait until 60 minutes after the attempt, then check Rekap again.",
    "report_row_ambiguous": "Several report rows match this attempt.",
    "run_ambiguous": "The run of this event cannot be verified.",
    "correction_in_progress": "Another correction for this event is in progress.",
    "journal_unavailable": "The journal or its evidence is unreadable now.",
    "prerequisites_missing": "Apply migration 009 first.",
}


def read_job(context: ControllerContext, key: uuid.UUID) -> CorrectionJob:
    with context.transaction(readonly=True) as cursor:
        _require_audit(cursor)
        job = _job_row(cursor, key)
    if job is None:
        raise NotFoundError("Correction job not found.")
    return job


def list_jobs(context: ControllerContext, event_id: uuid.UUID) -> list[CorrectionJob]:
    """Recent jobs for one event, newest first, from the audit."""
    with context.transaction(readonly=True) as cursor:
        _require_audit(cursor)
        cursor.execute(
            "SELECT j.job_id, j.event_id, j.operator_id, j.status, c.result_code, "
            "c.changes, c.requested_at, COALESCE(c.finished_at, j.finished_at) "
            "FROM taskbot_app.recovery_correction c "
            "JOIN taskbot_app.recovery_job j USING (job_id) WHERE c.event_id = %s "
            "ORDER BY c.requested_at DESC LIMIT 20",
            (str(event_id),),
        )
        return [_job_out(row) for row in cursor.fetchall()]


def cancel(context: ControllerContext, key: uuid.UUID) -> CorrectionJob:
    """Cancel a queued correction. A running or finished job cannot be cancelled."""
    with context.transaction() as cursor:
        _require_audit(cursor)
        if _job_row(cursor, key) is None:
            raise NotFoundError("Correction job not found.")
        cursor.execute("SELECT taskbot_app.cancel_recovery_correction(%s)", (str(key),))
        row = cursor.fetchone()
        if not (row and row[0]):
            raise ConflictError(
                "Only a queued correction can be cancelled.", code="not_cancellable"
            )
        job = _job_row(cursor, key)
    assert job is not None
    return job


# --- The worker's check under the lease --------------------------------------------------


def settled(cursor: Cursor, before: Facts) -> list[str]:
    """What the decision changed in the batch and the Rekap hold, read after it ran."""
    batch, hold = _item_and_hold(cursor, before.run, before.event.customer_number)
    found = []
    if before.batch is not None and batch != before.batch:
        found.append("batch_settled")
    if before.hold is not None and hold != before.hold:
        found.append("hold_settled")
    return found


def worker_facts(
    cursor: Cursor,
    folder: Path,
    operator: str,
    event_id: uuid.UUID,
    *,
    reports_root: Path,
    job_id: uuid.UUID,
) -> Facts | None:
    """The same facts as the preview, read by the worker while it holds the lease.

    None when the journal cannot be read or no longer has exactly this event.
    """
    snapshot = read_operator_journal(folder, operator)
    if snapshot.state not in ("empty", "outstanding"):
        return None
    matches = [event for event in snapshot.events if event.event_id == event_id]
    if len(matches) != 1:
        return None
    open_count = sum(event.ready == 0 for event in snapshot.events)
    return gather(
        cursor,
        folder,
        operator,
        matches[0],
        other_open=open_count - (matches[0].ready == 0),
        reports_root=reports_root,
        exclude_job=job_id,
    )
