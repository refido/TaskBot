"""The owner's database maintenance through the API (parity P6, Parity Q11, DEC-099).

Two requests, both behind `TASKBOT_API_DB_MAINTENANCE` in the API and in the worker:

- `request_init`: create the missing operator tables in the database that is already in use;
- `request_sync`: synchronize a finished run's own report with its recorded table again.

Neither takes a path, a table or a database. The API checks and queues; only the worker
changes the database (`handlers`), through the shared queue in `maintenance_jobs`. Creating a
database, changing an old table layout, resetting quotas and reading any other report file
stay with `scripts/db_management.py`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic

import psycopg2
from psycopg2.errorcodes import DUPLICATE_TABLE, UNIQUE_VIOLATION

from src.controllers import maintenance_jobs
from src.controllers.context import PROJECT_ROOT, ControllerContext
from src.controllers.errors import ConflictError, NotFoundError
from src.controllers.maintenance_jobs import Finish, Handler, NewJob, Refused, Wait
from src.controllers.runs import items_path
from src.database import report_resync
from src.database.app_store import maintenance_lock, operator_registry, run_store
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.app_store.maintenance_store import Job, Kind
from src.database.app_store.run_store import FINAL_STATUSES
from src.database.customer_anomalies import MonthHistoryError
from src.database.operator_quota_store import _operator_sql
from src.database.operator_quota_store.operator_store import (
    OPERATOR_TABLE_NAMES,
    OperatorDatabaseManager,
)
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery.quota_journal import recovery_directory
from src.database.quota_delivery.settled_journal import (
    JournalNotSettled,
    contradicted_attempts,
    journal_traces,
    settled_journal,
)
from src.database.report_resync import Report, ReportRefused

SWITCH = "TASKBOT_API_DB_MAINTENANCE"
INIT: Kind = "database_init"
SYNC: Kind = "report_sync"
KINDS: tuple[Kind, ...] = (INIT, SYNC)
# A request waits for the runs before it, but not until another day.
LIFETIME = timedelta(hours=12)
# No run starts while the worker synchronizes a report. A report that needs longer than this
# is refused as a whole.
LONGEST_SECONDS = 30.0

_REPORT_MESSAGES = {
    "report_missing": "The run's report file is missing, so nothing can be synchronized.",
    "report_unreadable": "The run's report or its corrections cannot be read.",
    "report_unsafe": "The run's report is behind a link, so TaskBot does not read it.",
    "report_too_large": "The run's report is too large to synchronize here.",
    "report_mismatch": "The report file belongs to another run or operator.",
    "report_masked": "The run's report has masked customer numbers. TaskBot "
    "synchronizes only a report with complete numbers and never guesses one.",
}


# --- API side ----------------------------------------------------------------------------


def request_init(context: ControllerContext, key: str) -> tuple[Job, bool]:
    return maintenance_jobs.submit(context, INIT, key, {}, lambda _: NewJob(LIFETIME))


def request_sync(
    context: ControllerContext, run_id: uuid.UUID, key: str
) -> tuple[Job, bool]:
    return maintenance_jobs.submit(
        context,
        SYNC,
        key,
        {"run_id": str(run_id)},
        lambda cursor: _prepare_sync(cursor, context.reports_root, run_id),
    )


def read_job(context: ControllerContext, job_id: uuid.UUID) -> Job:
    return maintenance_jobs.read_job(context, job_id, KINDS)


def cancel_job(context: ControllerContext, job_id: uuid.UUID) -> Job:
    return maintenance_jobs.cancel_job(context, job_id, KINDS)


def _prepare_sync(cursor: Cursor, reports_root: Path, run_id: uuid.UUID) -> NewJob:
    run = run_store.get_run(cursor, run_id)
    if run is None:
        raise NotFoundError("No run has this ID.", code="run_not_found")
    if run.status not in FINAL_STATUSES:
        raise ConflictError("Wait until the run has finished.", code="run_not_finished")
    if run.report_run_id is None:
        raise ConflictError("The run has no report.", code="run_has_no_report")
    operator = operator_registry.get_operator(cursor, run.operator_id)
    if operator is None or operator.legacy_table not in OPERATOR_TABLE_NAMES:
        raise ConflictError(
            "Only the reports of the two operator tables can be synchronized.",
            code="unsupported_operator_table",
        )
    if run_store.has_open_run(cursor, operator.operator_id):
        raise ConflictError(
            "The operator has a queued or running run. Try again after it.",
            code="operator_busy",
        )
    try:
        report = _read_report(reports_root, run.report_run_id, operator.operator_id)
    except ReportRefused as exc:
        raise ConflictError(_REPORT_MESSAGES[exc.code], code=exc.code) from None
    return NewJob(
        LIFETIME,
        operator.operator_id,
        run_id,
        {
            "report_run_id": run.report_run_id,
            "table": operator.legacy_table,
            "sha256": report.sha256,
        },
    )


def _read_report(root: Path, report_run_id: str, operator_id: str) -> Report:
    return report_resync.read_report(
        root,
        items_path(root, report_run_id, operator_id),
        report_run_id=report_run_id,
        operator_id=operator_id,
    )


# --- Worker side -------------------------------------------------------------------------


def handlers(
    database: AppDatabase,
    config: DatabaseConfig,
    *,
    enabled: bool,
    reports_root: Path = PROJECT_ROOT / "reports",
    stopping: Callable[[], bool] = lambda: False,
) -> Mapping[Kind, Handler | None]:
    """The worker's handlers for `MaintenanceTurn`; with the switch off it refuses both."""
    if not enabled:
        return dict.fromkeys(KINDS)
    return {
        INIT: lambda _job, finish: _create_tables(database, finish),
        SYNC: lambda job, finish: _synchronize(
            database, config, reports_root, job, finish, _limit(stopping)
        ),
    }


def _limit(stopping: Callable[[], bool]) -> Callable[[], None]:
    """A check for the whole job: end it at a stop, or when it takes too long."""
    deadline = monotonic() + LONGEST_SECONDS

    def go_on() -> None:
        if stopping():
            raise Wait("worker_stopping")
        if monotonic() >= deadline:
            raise Refused("took_too_long")

    return go_on


@contextmanager
def _changes(database: AppDatabase) -> Iterator[Cursor]:
    """One bounded transaction that never waits long for a lock."""
    with database.transaction() as cursor:
        cursor.execute(
            "SELECT set_config('lock_timeout', '500ms', true), "
            "set_config('statement_timeout', '5s', true), "
            "set_config('synchronous_commit', 'on', true), "
            # The statements shared with the CLI name the operator tables without a schema.
            "set_config('search_path', 'public', true)"
        )
        if not maintenance_lock.try_join(cursor):
            raise Wait("maintenance_busy")  # Deduplication works on the same tables.
        yield cursor


def _create_tables(database: AppDatabase, finish: Finish) -> None:
    created = 0
    try:
        with _changes(database) as cursor:
            for table in OPERATOR_TABLE_NAMES:
                if report_resync.table_state(cursor, table) == "missing":
                    cursor.execute(_operator_sql.create_table_sql(table))
                    cursor.execute(
                        "SELECT xmin = pg_current_xact_id()::xid FROM pg_class "
                        "WHERE oid = to_regclass(%s)",
                        (f'public."{table}"',),
                    )
                    created += bool(cursor.fetchone()[0])
                if report_resync.table_state(cursor, table) != "ready":
                    raise Refused("table_layout_differs")
            existing = len(OPERATOR_TABLE_NAMES) - created
            finish(cursor, "tables_ready", {"created": created, "existing": existing})
    except psycopg2.Error as exc:
        if exc.pgcode not in {DUPLICATE_TABLE, UNIQUE_VIOLATION}:
            raise
        raise Wait("database_busy") from None  # Another program creates them just now.


@contextmanager
def _settled_journal(
    manager: OperatorDatabaseManager, operator_id: str
) -> Iterator[frozenset[datetime]]:
    """Hold the operator's settled journal. Gives the attempts that Rekap contradicted."""
    try:
        with settled_journal(manager, operator_id) as folder:
            yield contradicted_attempts(folder)
    except JournalNotSettled as exc:
        raise (Wait if exc.may_pass else Refused)(exc.code) from None


def _synchronize(
    database: AppDatabase,
    config: DatabaseConfig,
    reports_root: Path,
    job: Job,
    finish: Finish,
    go_on: Callable[[], None],
) -> None:
    operator_id, table = str(job.operator_id), str(job.request["table"])
    report_run_id = str(job.request["report_run_id"])
    if table not in OPERATOR_TABLE_NAMES:
        raise Refused("operator_changed")
    with database.transaction(readonly=True) as cursor:
        operator = operator_registry.get_operator(cursor, operator_id)
    if operator is None or operator.legacy_table != table:
        raise Refused("operator_changed")
    target = OperatorTarget(table, operator.display_name, operator_id=operator_id)
    manager = OperatorDatabaseManager(config, OperatorTargets((target,)))
    with _settled_journal(manager, operator_id) as doubted:
        # Before the report and the database: a sale that is gone from here is known there.
        traces = journal_traces(recovery_directory(), go_on)
        try:
            report = _read_report(reports_root, report_run_id, operator_id)
        except ReportRefused as exc:
            raise Refused(exc.code) from None
        if report.sha256 != job.request["sha256"]:
            raise Refused("report_changed")
        with _changes(database) as cursor:
            # After the lease: a claim takes it before its run becomes running.
            if operator_id in run_store.active_operator_ids(cursor):
                raise Wait("operator_busy")
            current = operator_registry.get_operator(cursor, operator_id)
            if current is None or current.legacy_table != table:
                raise Refused("operator_changed")
            state = report_resync.table_state(cursor, table)
            if state != "ready":
                raise Refused(
                    "table_missing" if state == "missing" else "table_layout_differs"
                )
            if not report_resync.history_installed(cursor):
                raise Refused("month_history_unavailable")
            report_resync.lock_table(cursor, table)
            try:
                counts = report_resync.store_report(
                    cursor,
                    manager,
                    table,
                    report,
                    doubted=doubted | traces.contradicted,
                    waiting=traces.waiting,
                    hold_sales=not traces.complete,
                    go_on=go_on,
                )
            except ReportRefused as exc:
                raise Refused(exc.code) from None
            except MonthHistoryError:
                raise Refused("month_history_unavailable") from None
            finish(cursor, "report_synced", counts)
