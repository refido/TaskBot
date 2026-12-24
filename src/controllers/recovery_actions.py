"""Recovery jobs. Only the supervisor's recovery lane opens a journal for writing."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from src.controllers import recovery_review, rekap_correction
from src.controllers.context import PROJECT_ROOT, ControllerContext
from src.controllers.errors import ConflictError, NotFoundError
from src.database.app_store import operator_registry, run_store
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import manual_correction, recover_quota
from src.database.quota_delivery.rekap_settlement_store import (
    STORE_FILE,
    waits_for_owner,
)
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer

SWITCH = "TASKBOT_API_RECOVERY_ACTIONS"


@dataclass(frozen=True)
class Job:
    job_id: UUID
    status: str


@dataclass(frozen=True)
class Decision:
    event_id: UUID
    operator_id: str
    action: str
    expected_state: str
    receipt_time: datetime | None

    def values(self) -> tuple[UUID, str, str, str, datetime | None]:
        return (
            self.event_id,
            self.operator_id,
            self.action,
            self.expected_state,
            self.receipt_time,
        )


def _lookup(cursor: Cursor, key: UUID, expected: Decision | None = None) -> Job | None:
    cursor.execute(
        "SELECT status,event_id,operator_id,action,expected_state,receipt_time FROM taskbot_app.recovery_job WHERE job_id=%s",
        (key,),
    )
    row = cursor.fetchone()
    if not row:
        return None
    if expected and Decision(*row[1:]) != expected:
        raise ConflictError("This key already identifies another recovery request.")
    return Job(key, row[0])


def read_job(context: ControllerContext, key: UUID) -> Job:
    with context.transaction(readonly=True) as cursor:
        job = _lookup(cursor, key)
    if job is None:
        raise NotFoundError("Recovery job not found.")
    return job


def enqueue(
    context: ControllerContext, key: UUID, request: Decision
) -> tuple[Job, bool]:
    with context.transaction(readonly=True) as cursor:
        prior = _lookup(cursor, key, request)
        if prior:
            return prior, False
    detail = recovery_review.event_detail(context, request.event_id)
    start = detail.event.attempt_started_at
    if (
        detail.operator_id != request.operator_id
        or detail.event.state != request.expected_state
        or (
            request.action == "no-sale"
            and detail.report_row.value is not None
            and detail.report_row.value.status == "completed"
        )
        or not detail.operator_has_active_run.available
        or detail.operator_has_active_run.value is not False
        or (request.action != "drain" and (not start or start > datetime.now(UTC)))
        or (
            request.receipt_time is not None
            and (not start or not start <= request.receipt_time <= datetime.now(UTC))
        )
    ):
        raise ConflictError(
            "Refresh recovery and check the operator, event and receipt window."
        )
    with context.transaction() as cursor:
        cursor.execute(
            "INSERT INTO taskbot_app.recovery_job (job_id,event_id,operator_id,action,expected_state,receipt_time) VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (key, *request.values()),
        )
        if cursor.rowcount:
            return Job(key, "queued"), True
        prior = _lookup(cursor, key, request)
        if prior:
            return prior, False
        raise ConflictError("Another recovery action is pending.")


@dataclass
class Outcome:
    """What one job did, for the correction audit (migration 009)."""

    code: str | None = None
    changes: list[str] = field(default_factory=list)
    fingerprint: str | None = None
    facts: rekap_correction.Facts | None = None


# The worker's check of a correction job under the writer lease: the journal folder in,
# a refusal code (or None) out. It records the fingerprint it computed on `Outcome`.
type Guard = Callable[[Path, Outcome], str | None]


def _report_change(step: manual_correction.ManualStep) -> str:
    result = step.result
    if result is not None and result.report in ("found", "already_corrected"):
        return "report_corrected" if step.changed else "report_already_corrected"
    return "report_not_corrected"


def apply_decision(
    manager: OperatorDatabaseManager,
    request: Decision,
    key: UUID,
    *,
    guard: Guard | None = None,
    outcome: Outcome | None = None,
    busy: Callable[[], bool] | None = None,
) -> str:
    """Apply one owner decision while the operator does not sell.

    `busy` is asked again once this holds the writer lease. A claim keeps that lease
    until its run is stored as running, so the answer cannot change afterwards.

    With `TASKBOT_REKAP_MANUAL_CORRECTION=1` a confirmed sale or no-sale also corrects
    the run's report, and a no-sale waits 60 minutes after the attempt (manual
    correction plan, RB6, RB7). A correction job (`guard`) is refused unless the
    switch is on and the evidence still matches the owner's preview. With the switch
    off a job without `guard` behaves exactly as before.
    """
    result = Outcome() if outcome is None else outcome
    enabled = manual_correction.enabled()
    if guard is not None and not enabled:
        result.code = "switch_off"
        return "refused"
    event = str(request.event_id)
    # The journal was verified when the owner decided. Its files may have changed since,
    # and opening them already writes. A refusal is final: the owner decides again.
    found = recover_quota.verified_journal(manager, request.operator_id)
    if found.needs_rollback:
        recover_quota.undo_cut_write(manager, request.operator_id)
    elif found.state not in ("empty", "outstanding"):
        result.code = "journal_unavailable"
        return "refused"
    layout = recover_quota.probe_journal(manager, request.operator_id)
    if layout == recover_quota.JournalFormat.MISSING:
        return "refused"
    with closing(DatabaseReportSyncer()) as syncer:
        journal = recover_quota.open_recovery_journal(
            syncer,
            request.operator_id,
            manager,
            allow_deferrals=recover_quota.opens_unchanged(manager, request.operator_id),
        )
        if busy is not None and busy():
            result.code = "operator_busy"
            return "refused"
        state = journal.event_state(event)
        if (
            state is None
            or ("needs_receipt_check", "pending_delivery", "confirmed")[state]
            != request.expected_state
        ):
            return "refused"
        if request.action == "drain":
            if state == 0:
                return "refused"
            syncer.finish_delivery()
            return "succeeded"
        if state != 0 or request.action not in ("confirmed", "no-sale"):
            return "refused"
        # A persisted automatic decision may not yet have reached the batch.
        # Its own replay must finish before a manual answer can be considered.
        if journal.allow_deferrals:
            previous = syncer.open_settlement_store(read_only=True).get(event)
            if previous is not None and not waits_for_owner(previous):
                return "refused"
        elif (
            layout != recover_quota.JournalFormat.LEGACY
            or (journal.folder / STORE_FILE).exists()
        ):
            # Never migrate a legacy journal or skip a possible settlement.
            return "refused"
        payload = journal.open_item(event)
        start = recover_quota.attempt_start(payload.get("started_at"))
        confirmed = request.action == "confirmed"
        if (
            start > datetime.now(UTC)
            or payload.get("operator_id") != request.operator_id
            or syncer.delivered(event)
            or syncer.review_settlement_conflict(event, confirmed=confirmed)
        ):
            return "refused"
        if guard is not None and (code := guard(journal.folder, result)):
            result.code = code
            return "refused"
        step = (
            recover_quota.manual_step(
                journal,
                "sale" if confirmed else "no_sale",
                None if confirmed else syncer.dismiss_review_batch,
            )
            if enabled
            else None
        )
        journal.recovery_job_id = str(key)
        if confirmed:
            if request.receipt_time is None:
                return "refused"
            recover_quota.confirm_recovery(
                journal,
                manager,
                event,
                request.receipt_time.isoformat(),
                lambda _: True,
                before_confirm=step,
            )
            if event in journal.review_event_ids():
                syncer.deliver_review_confirmation(event)
            else:
                syncer.finish_delivery()
        else:
            recover_quota.dismiss_no_sale(
                journal,
                manager,
                event,
                lambda _: True,
                before_dismiss=syncer.dismiss_review_batch if step is None else step,
            )
        if step is not None:
            result.changes.append(_report_change(step))
        if not confirmed:
            result.changes.append("journal_removed")
        return "succeeded"


_AUDIT = "taskbot_app.recovery_correction"


def _has_audit(cursor: Cursor) -> bool:
    cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (_AUDIT,))
    row = cursor.fetchone()
    return bool(row and row[0])


def _finish_audit(cursor: Cursor, keys: list[UUID], code: str) -> None:
    if keys and _has_audit(cursor):
        cursor.execute(
            f"UPDATE {_AUDIT} SET result_code=%s, finished_at=clock_timestamp() "
            "WHERE job_id = ANY(%s) AND finished_at IS NULL",
            (code, keys),
        )


def _correction_guard(
    database: AppDatabase,
    request: Decision,
    key: UUID,
    expected: tuple[str, list[str]],
    reports_root: Path,
) -> Guard:
    """Recompute the preview's fingerprint under the lease, before any write.

    `expected` is the confirmed fingerprint and the ticked checks from the audit row.
    The checks are compared again on their own, so a row changed outside the API
    cannot skip a check the evidence now requires.
    """
    confirmed, ticked = expected

    def check(folder: Path, outcome: Outcome) -> str | None:
        with database.transaction(readonly=True) as cursor:
            facts = rekap_correction.worker_facts(
                cursor,
                folder,
                request.operator_id,
                request.event_id,
                reports_root=reports_root,
                job_id=key,
            )
            if facts is None:
                return "journal_unavailable"
            outcome.fingerprint = rekap_correction.fingerprint(facts)
            outcome.facts = facts
            if outcome.fingerprint != confirmed:
                return "evidence_changed"
            if not set(rekap_correction.required_checks(facts)) <= set(ticked):
                return "checks_incomplete"
            return rekap_correction.refusal(facts, datetime.now(UTC))

    return check


def process_next_recovery(
    database: AppDatabase,
    config: DatabaseConfig,
    *,
    reports_root: Path = PROJECT_ROOT / "reports",
) -> bool:
    """Answer the oldest queued decision; False when none waits.

    Only a running run of the operator refuses it. A queued run waits for the journal
    that this decision settles, so it must not (automatic recovery plan, stage 1a).
    """
    # A previous supervisor may have died after a local commit. Never auto-repeat it.
    with database.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.recovery_job SET status='check_required', finished_at=clock_timestamp() WHERE status='running' RETURNING job_id"
        )
        _finish_audit(cursor, [row[0] for row in cursor.fetchall()], "check_required")
        cursor.execute(
            "SELECT job_id,event_id,operator_id,action,expected_state,receipt_time, queued_at < clock_timestamp() - interval '10 minutes' FROM taskbot_app.recovery_job WHERE status='queued' ORDER BY queued_at LIMIT 1 FOR UPDATE SKIP LOCKED"
        )
        row = cursor.fetchone()
        if not row:
            return False
        key, request = row[0], Decision(*row[1:6])
        operator = operator_registry.get_operator(cursor, request.operator_id)
        if (
            row[6]
            or not operator
            or operator.operator_id != request.operator_id
            or request.operator_id in run_store.active_operator_ids(cursor)
        ):
            cursor.execute(
                "UPDATE taskbot_app.recovery_job SET status='refused',finished_at=clock_timestamp() WHERE job_id=%s",
                (key,),
            )
            _finish_audit(cursor, [key], "queue_expired" if row[6] else "operator_busy")
            return True
        cursor.execute(
            "UPDATE taskbot_app.recovery_job SET status='running' WHERE job_id=%s",
            (key,),
        )
        expected: tuple[str, list[str]] | None = None
        if _has_audit(cursor):
            cursor.execute(
                f"UPDATE {_AUDIT} SET started_at=clock_timestamp() WHERE job_id=%s "
                "RETURNING preview_fingerprint, checks",
                (key,),
            )
            found = cursor.fetchone()
            expected = None if found is None else (str(found[0]), list(found[1]))
    target = OperatorTarget(
        operator.legacy_table, operator.display_name, operator_id=operator.operator_id
    )
    outcome = Outcome()

    def busy() -> bool:
        with database.transaction(readonly=True) as cursor:
            return request.operator_id in run_store.active_operator_ids(cursor)

    guard = (
        None
        if expected is None
        else _correction_guard(database, request, key, expected, reports_root)
    )
    try:
        status = apply_decision(
            OperatorDatabaseManager(config, OperatorTargets((target,))),
            request,
            key,
            guard=guard,
            outcome=outcome,
            busy=busy,
        )
    except manual_correction.CorrectionRefused as exc:
        # Raised before the journal changes; the report correction is idempotent.
        status, outcome.code = "refused", exc.code
    except recover_quota.JournalUnavailable, recover_quota.InvalidReceiptTime:
        status = "refused"
        outcome.code = outcome.code or "journal_unavailable"
    except Exception:  # noqa: BLE001 - a partial write requires inventory review, never replay.
        status = "check_required"
    with database.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.recovery_job SET status=%s, finished_at=clock_timestamp() WHERE job_id=%s AND status='running'",
            (status, key),
        )
        # The audit may be gone if 009 was undone while this job ran; its undo has
        # already marked the job (check_required), so only the audit is skipped.
        if expected is not None and _has_audit(cursor):
            code = outcome.code or ("applied" if status == "succeeded" else status)
            changes = outcome.changes if status == "succeeded" else []
            if status == "succeeded" and outcome.facts is not None:
                changes = [*changes, *rekap_correction.settled(cursor, outcome.facts)]
            cursor.execute(
                f"UPDATE {_AUDIT} SET finished_at=clock_timestamp(), result_code=%s, "
                "changes=%s, applied_fingerprint=%s WHERE job_id=%s",
                (code, sorted(set(changes)), outcome.fingerprint, key),
            )
    return True
