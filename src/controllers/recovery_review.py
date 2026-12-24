"""Read-only evidence for one interrupted quota attempt or an inventory."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import psycopg2

from src.controllers.context import ControllerContext
from src.controllers.errors import ConflictError, NotFoundError, UnavailableError
from src.controllers.runs import items_path
from src.database.app_store import operator_registry, run_store
from src.database.app_store.run_store import RunRecord
from src.database.customer_selection_preview import PreviewAccessError
from src.database.operator_customer_views import RecoveryCustomer
from src.database.quota_delivery.recovery_reader import (
    JournalEvent,
    JournalInventory,
    JournalSnapshot,
    JournalState,
    needs_owner_check,
    read_journals,
    read_own_journal,
    review_report_reference,
)
from src.database.quota_delivery.rekap_settlement_store import (
    REASON_CODES,
    read_record,
    waits_for_owner,
)
from src.shared.privacy import sanitize_text

_FULL_NUMBER = re.compile(r"(?<![0-9])[0-9]{16}(?![0-9])")
type EventState = Literal["needs_receipt_check", "pending_delivery", "confirmed"]
_STATES: tuple[EventState, ...] = (
    "needs_receipt_check",
    "pending_delivery",
    "confirmed",
)
# Rekap already decided this sale. TaskBot finishes it; an owner's answer is refused.
DECISION_RECORDED = "decision_recorded"
SHOP_CHECK = (
    "These records cannot prove what happened in the shop. "
    "Check the correct operator's Rekap Penjualan."
)
MISSING_START_GUIDANCE = (
    "This event has no valid start time. Leave it open and review it with the owner. "
    "Never clear it with Record no sale."
)


@dataclass(frozen=True, slots=True)
class Evidence[T]:
    available: bool
    value: T | None


def _evidence[T](value: T | None) -> Evidence[T]:
    return Evidence(value is not None, value)


@dataclass(frozen=True, slots=True)
class EventSummary:
    event_id: uuid.UUID
    state: EventState
    attempt_started_at: datetime | None
    attempt_finished_at: datetime | None
    run_reference: str | None
    last_four_digits: str | None
    name: Evidence[str]
    customer_type: Evidence[str]
    # Why this sale is still open, from its stored Rekap decision: a settlement reason
    # code, or `DECISION_RECORDED`. None without such a decision.
    hold_reason: str | None = None


@dataclass(frozen=True, slots=True)
class OperatorRecovery:
    operator_id: str
    journal_state: JournalState
    events: list[EventSummary]


@dataclass(frozen=True, slots=True)
class InterruptedRun:
    run_id: uuid.UUID
    operator_id: str
    reason: str | None
    link: str


@dataclass(frozen=True, slots=True)
class RecoveryInventory:
    directory_state: JournalState | Literal["present"]
    has_outstanding: bool | None
    complete: bool
    operators: list[OperatorRecovery]
    other_journal_count: int | None
    interrupted_runs: list[InterruptedRun]
    # TASKBOT_REKAP_MANUAL_CORRECTION: GET /v1/recovery/corrections is available.
    correction_enabled: bool = False


@dataclass(frozen=True, slots=True)
class AttemptWindow:
    started_at: datetime | None
    finished_at: datetime | None


@dataclass(frozen=True, slots=True)
class ReceiptWindow:
    earliest: datetime
    latest: datetime
    inclusive: bool = True
    precision: Literal["seconds"] = "seconds"


@dataclass(frozen=True, slots=True)
class RunEvidence:
    reference: str
    status: Evidence[str]
    link: str | None


@dataclass(frozen=True, slots=True)
class ReportEvidence:
    status: str
    started_at: datetime
    finished_at: datetime


@dataclass(frozen=True, slots=True)
class DeliveryReceipt:
    available: Literal[False] = False
    value: None = None
    policy: Literal["checked_when_worker_acts"] = "checked_when_worker_acts"


@dataclass(frozen=True, slots=True)
class RecoveryDetail:
    operator_id: str
    event: EventSummary
    attempt_window: Evidence[AttemptWindow]
    run: Evidence[RunEvidence]
    report_row: Evidence[ReportEvidence]
    customer_row: Evidence[RecoveryCustomer]
    operator_has_active_run: Evidence[bool]
    receipt_window: Evidence[ReceiptWindow]
    delivery_receipt: DeliveryReceipt
    shop_check: str = SHOP_CHECK
    actions_enabled: bool = False
    # TASKBOT_REKAP_MANUAL_CORRECTION: no-sale goes through the correction preview.
    correction_enabled: bool = False


@dataclass(frozen=True, slots=True)
class CustomerNumber:
    available: bool
    customer_number: str | None


def _public_text(value: str | None) -> str | None:
    return (
        sanitize_text(_FULL_NUMBER.sub("<redacted-customer-number>", value))
        if value
        else None
    )


def _instant(value: object) -> datetime | None:
    if isinstance(value, str):
        try:
            instant = datetime.fromisoformat(value)
        except ValueError:
            return None
        if instant.utcoffset() is not None:
            return instant
    return None


def _hold_reason(
    context: ControllerContext, operator: str, table: str, event: JournalEvent
) -> str | None:
    if event.ready or context.recovery_journals is None:
        return None
    folder = context.recovery_journals.folder(operator, table)
    try:
        record = read_record(folder, str(event.event_id))
    except sqlite3.Error, OSError, ValueError, TypeError, KeyError:
        return None
    if record is None:
        return None
    if not waits_for_owner(record):
        return DECISION_RECORDED
    reason = record.command.reason
    return reason if reason in REASON_CODES else None


def _summary(
    event: JournalEvent,
    operator: str,
    customer: RecoveryCustomer | None,
    hold_reason: str | None,
) -> EventSummary:
    return EventSummary(
        event.event_id,
        _STATES[event.ready],
        _instant(event.started_at),
        _instant(event.finished_at),
        review_report_reference(event.source, operator),
        event.customer_number[-4:] if event.customer_number else None,
        _evidence(customer.name if customer else None),
        _evidence(customer.customer_type if customer else None),
        hold_reason,
    )


def _scan(context: ControllerContext, operators: dict[str, str]) -> JournalInventory:
    if context.recovery_journals is None:
        return JournalInventory(
            "identity_mismatch",
            dict.fromkeys(operators, JournalSnapshot("identity_mismatch")),
            None,
            False,
            True,
        )
    return read_journals(context.recovery_journals, operators)


def _preview(
    context: ControllerContext, table: str, events: tuple[JournalEvent, ...]
) -> dict[int, RecoveryCustomer]:
    if context.preview_database is None:
        return {}
    numbers = sorted(
        {int(event.customer_number) for event in events if event.customer_number}
    )
    if not numbers:
        return {}
    try:
        result = context.preview_database.recovery_customers(table, numbers)
    except psycopg2.Error, PreviewAccessError, OSError, UnicodeError:
        return {}
    return {
        number: RecoveryCustomer(
            _public_text(row.name),
            _public_text(row.customer_type),
            row.updated_at,
            _public_text(row.status_description),
            row.status_code,
            row.last_transaction_at,
            row.quota,
        )
        for number, row in result.items()
    }


def _customer(
    event: JournalEvent, preview: dict[int, RecoveryCustomer]
) -> RecoveryCustomer | None:
    return preview.get(int(event.customer_number)) if event.customer_number else None


def list_events(context: ControllerContext) -> RecoveryInventory:
    with context.transaction(readonly=True) as cursor:
        operators = {
            row.operator_id: row.legacy_table
            for row in operator_registry.list_operators(cursor)
        }
        interrupted = run_store.recovery_interrupted_runs(cursor)
    inventory = _scan(context, operators)
    entries = []
    for operator, snapshot in inventory.operators.items():
        preview = _preview(context, operators[operator], snapshot.events)
        events = [
            _summary(
                event,
                operator,
                _customer(event, preview),
                _hold_reason(context, operator, operators[operator], event),
            )
            for event in snapshot.events
        ]
        entries.append(OperatorRecovery(operator, snapshot.state, events))
    complete = (
        inventory.directory_state == "present"
        and not inventory.other_unreadable
        and all(row.journal_state in ("empty", "outstanding") for row in entries)
    )
    outstanding = inventory.other_outstanding or any(row.events for row in entries)
    return RecoveryInventory(
        inventory.directory_state,
        True if outstanding else False if complete else None,
        complete,
        entries,
        inventory.other_journal_count,
        [
            InterruptedRun(
                run.run_id,
                run.operator_id,
                _public_text(run.status_reason),
                f"/v1/runs/{run.run_id}",
            )
            for run in interrupted
        ],
    )


@dataclass(frozen=True, slots=True)
class QueuedWait:
    """Why the worker does not start a queued run yet. It stays queued meanwhile."""

    # `waiting_for_settlement`: the owner answers `count` sales on the Recovery page.
    # `waiting_for_delivery`: TaskBot still writes `count` known outcomes by itself.
    # `waiting_for_journal_check`: TaskBot cannot verify the operator's journal, so it
    # does not write to it, and the number of sales is unknown.
    cause: Literal[
        "waiting_for_settlement", "waiting_for_delivery", "waiting_for_journal_check"
    ]
    count: int | None


def queued_wait(context: ControllerContext, run: RunRecord) -> QueuedWait | None:
    if run.status != "queued" or context.recovery_journals is None:
        return None
    with context.transaction(readonly=True) as cursor:
        operator = operator_registry.get_operator(cursor, run.operator_id)
    if operator is None:
        return None
    journal = (context.recovery_journals, run.operator_id, operator.legacy_table)
    if needs_owner_check(*journal):
        return QueuedWait("waiting_for_journal_check", None)
    snapshot = read_own_journal(*journal)
    if snapshot.state != "outstanding":
        return None
    known = [
        event.ready > 0
        or _hold_reason(context, run.operator_id, operator.legacy_table, event)
        == DECISION_RECORDED
        for event in snapshot.events
        if event.review or event.ready
    ]
    if not all(known):
        return QueuedWait("waiting_for_settlement", known.count(False))
    return QueuedWait("waiting_for_delivery", len(known)) if known else None


def _find(
    context: ControllerContext, event_id: uuid.UUID
) -> tuple[str, str, JournalEvent]:
    with context.transaction(readonly=True) as cursor:
        operators = {
            row.operator_id: row.legacy_table
            for row in operator_registry.list_operators(cursor)
        }
    inventory = _scan(context, operators)
    matches = [
        (operator, operators[operator], event)
        for operator, journal in inventory.operators.items()
        for event in journal.events
        if event.event_id == event_id
    ]
    if len(matches) > 1:
        raise ConflictError(
            "The event ID is ambiguous.", code="recovery_event_ambiguous"
        )
    if matches:
        return matches[0]
    if (
        inventory.directory_state != "present"
        or inventory.other_journal_count
        or any(
            journal.state not in ("empty", "outstanding")
            for journal in inventory.operators.values()
        )
    ):
        raise UnavailableError(
            "This event could not be verified.", code="recovery_event_unverified"
        )
    raise NotFoundError(
        "No outstanding event has this ID.", code="recovery_event_not_found"
    )


def _report_row(
    operator: str,
    event: JournalEvent,
    summary: EventSummary,
    report: Path | None,
) -> ReportEvidence | None:
    if (
        report is None
        or not summary.run_reference
        or not summary.attempt_started_at
        or not event.customer_number
    ):
        return None
    try:
        if not report.is_file():
            return None
        with report.open(encoding="utf-8") as handle:
            found = None
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or (
                    row.get("run_id"),
                    row.get("operator_id"),
                    row.get("nik"),
                ) != (summary.run_reference, operator, event.customer_number):
                    continue
                started, finished = (
                    _instant(row.get("started_at")),
                    _instant(row.get("finished_at")),
                )
                if (
                    started != summary.attempt_started_at
                    or not started
                    or not finished
                    or finished < started
                ):
                    continue
                if (
                    summary.attempt_finished_at is not None
                    and summary.attempt_finished_at != finished
                ):
                    continue
                if found is not None:
                    return None
                status = row.get("status")
                if not isinstance(status, str) or not status.strip():
                    return None
                found = ReportEvidence(_public_text(status) or "", started, finished)
            return found
    except OSError, UnicodeError, ValueError, RecursionError:
        return None


def _report_path(
    context: ControllerContext,
    operator: str,
    event: JournalEvent,
    reference: str | None,
) -> Path | None:
    if reference is None:
        return None
    try:
        report = items_path(context.reports_root.absolute(), reference, operator)
        root = context.reports_root.resolve()
        if (
            os.path.abspath(event.source) == str(report)
            and report.resolve().is_relative_to(root)
            and report.parents[2].resolve().is_relative_to(root)
        ):
            return report
    except OSError, RuntimeError, ValueError:
        pass
    return None


def _local_run_status(report: Path | None, reference: str, operator: str) -> str | None:
    if report is None:
        return None
    try:
        run_directory = report.parents[2].resolve()
        meta = run_directory / "run_meta.json"
        if not meta.is_file() or meta.resolve().parent != run_directory:
            return None
        record = json.loads(meta.read_text(encoding="utf-8"))
        if (
            isinstance(record, dict)
            and record.get("run_id") == reference
            and isinstance(record.get("operators"), list)
            and operator in record["operators"]
            and record.get("status")
            in ("running", "completed", "completed_with_errors", "failed")
        ):
            return str(record["status"])
    except OSError, UnicodeError, ValueError, RecursionError, RuntimeError:
        return None
    return None


def _run_and_activity(
    context: ControllerContext,
    operator: str,
    reference: str | None,
    report: Path | None,
) -> tuple[RunEvidence | None, bool | None]:
    try:
        with context.transaction(readonly=True) as cursor:
            active = operator in run_store.active_operator_ids(cursor)
            run = (
                run_store.find_report_run(cursor, operator, reference)
                if reference
                else None
            )
    except UnavailableError, psycopg2.Error, UnicodeError:
        active, run = None, None
    if reference is None:
        return None, active
    link = f"/v1/runs/{run.run_id}" if run is not None else None
    status = run.status if run else _local_run_status(report, reference, operator)
    return RunEvidence(reference, _evidence(status), link), active


def event_detail(context: ControllerContext, event_id: uuid.UUID) -> RecoveryDetail:
    operator, table, event = _find(context, event_id)
    customer = _customer(event, _preview(context, table, (event,)))
    summary = _summary(
        event, operator, customer, _hold_reason(context, operator, table, event)
    )
    report = _report_path(context, operator, event, summary.run_reference)
    run, active = _run_and_activity(context, operator, summary.run_reference, report)
    started, finished = summary.attempt_started_at, summary.attempt_finished_at
    now = datetime.now(UTC).replace(microsecond=0)
    return RecoveryDetail(
        operator,
        summary,
        _evidence(AttemptWindow(started, finished) if started or finished else None),
        _evidence(run),
        _evidence(_report_row(operator, event, summary, report)),
        _evidence(customer),
        _evidence(active),
        _evidence(ReceiptWindow(started, now) if started and started <= now else None),
        DeliveryReceipt(),
        SHOP_CHECK if started else f"{SHOP_CHECK} {MISSING_START_GUIDANCE}",
    )


def reveal_customer_number(
    context: ControllerContext, event_id: uuid.UUID
) -> CustomerNumber:
    _, _, event = _find(context, event_id)
    return CustomerNumber(event.customer_number is not None, event.customer_number)
