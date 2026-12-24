"""Synchronize a report file that the owner names: `db_management sync-report` (Database Q29).

The command follows the evidence of `report_resync`, so a sale adds to the quota only when
the database has no trace of it. The worker's **Re-sync report** starts from a managed run.
This starts from a file, so it also serves a run without the API, an older report and an
installation without the migrations of the API. What such a file or database cannot prove is
held: its statuses are stored, its sales are not.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import psycopg2
from psycopg2.errorcodes import (
    DEADLOCK_DETECTED,
    INSUFFICIENT_PRIVILEGE,
    LOCK_NOT_AVAILABLE,
)

from src.database import report_resync
from src.database.app_store import maintenance_lock, run_store
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import OperatorTarget
from src.database.quota_delivery.quota_journal import recovery_directory
from src.database.quota_delivery.settled_journal import (
    JournalNotSettled,
    JournalTraces,
    contradicted_attempts,
    journal_traces,
    settled_journal,
)
from src.database.report_resync import Report, ReportRefused

LOCK_WAIT = "10s"
_REFUSED = {
    DEADLOCK_DETECTED: "database_busy",
    INSUFFICIENT_PRIVILEGE: "writer_permissions",
    LOCK_NOT_AVAILABLE: "database_busy",
}


@dataclass(frozen=True, slots=True)
class ManualSync:
    """What happened to the rows, and why no sale could be proven new."""

    rows: int
    updated: int
    sales_added: int
    unchanged: int
    held: int
    # Without these three every sale that the database does not know is held.
    corrections_known: bool = True
    history_installed: bool = True
    journals_readable: bool = True
    # A customer with a sale in this report has an open sale in another operator's journal,
    # or in one of older settings.
    sale_waits: bool = False


def sync_saved_report(
    manager: OperatorDatabaseManager, path: Path, *, table_name: str | None = None
) -> ManualSync:
    """Store what the file proves and the database misses, or raise and store nothing.

    `ReportRefused` names why the report cannot be used now, `MonthHistoryError` what the
    monthly history needs. `table_name` replaces the table of the report's operator.
    """
    asked = report_resync.read_saved_report(path)
    if not asked.rows and not asked.operator_id:
        return ManualSync(asked.held, 0, 0, 0, asked.held)
    target, operators = _operators(manager, asked, table_name)
    with _settled_journals(manager, operators) as doubted:
        # Before the report and the database: a sale that is gone from here is known there.
        traces = journal_traces(recovery_directory())
        traces = replace(traces, contradicted=traces.contradicted | doubted)
        # A run or a correction may have written after the first reading.
        report = report_resync.read_saved_report(path)
        if report != asked:  # Also when only the summary came or went.
            raise ReportRefused("report_changed")
        manager.ensure_database_and_tables()
        try:
            with AppDatabase(manager.open_connection).transaction() as cursor:
                return _store(cursor, manager, target, operators, report, traces)
        except psycopg2.Error as exc:
            if exc.pgcode not in _REFUSED:
                raise
            raise ReportRefused(_REFUSED[exc.pgcode]) from None


def _operators(
    manager: OperatorDatabaseManager, report: Report, table_name: str | None
) -> tuple[OperatorTarget, tuple[str, ...]]:
    """The table to write, and the operators whose open sales could count there as well."""
    targets = () if manager.targets is None else manager.targets.targets
    own = next((one for one in targets if one.matches(report.operator_id)), None)
    if table_name is None:
        if own is None:
            raise ReportRefused("operator_unknown")
        return own, (own.operator_id,)
    chosen = next((one for one in targets if one.table_name == table_name), None)
    if chosen is None:
        raise ReportRefused("table_not_configured")
    # The run kept its sales in the journal of its own operator, not of the chosen table.
    both = {chosen.operator_id, *(() if own is None else (own.operator_id,))}
    return chosen, tuple(sorted(both))


@contextmanager
def _settled_journals(
    manager: OperatorDatabaseManager, operators: tuple[str, ...]
) -> Iterator[frozenset[datetime]]:
    """Hold every operator's settled journal. Gives the attempts that Rekap contradicted."""
    if not operators:
        yield frozenset()
        return
    try:
        # A run without the database never made a journal, so a new one is fine here.
        with settled_journal(manager, operators[0], may_be_new=True) as folder:
            doubted = contradicted_attempts(folder)
            with _settled_journals(manager, operators[1:]) as others:
                yield doubted | others
    except JournalNotSettled as exc:
        raise ReportRefused(exc.code) from None


def _store(
    cursor: Cursor,
    manager: OperatorDatabaseManager,
    target: OperatorTarget,
    operators: tuple[str, ...],
    report: Report,
    traces: JournalTraces,
) -> ManualSync:
    cursor.execute(
        "SELECT set_config('lock_timeout', %s, true), "
        "set_config('synchronous_commit', 'on', true), "
        "set_config('search_path', 'public', true)",
        (LOCK_WAIT,),
    )
    if not maintenance_lock.try_join(cursor):
        raise ReportRefused("maintenance_busy")
    cursor.execute("SELECT to_regclass('taskbot_app.run') IS NOT NULL")
    busy = {*operators, report.operator_id}
    if cursor.fetchone()[0] and run_store.active_operator_ids(cursor) & busy:
        raise ReportRefused("operator_busy")
    table = target.table_name
    if report_resync.table_state(cursor, table) != "ready":
        raise ReportRefused("table_layout_differs")
    report_resync.lock_table(cursor, table)
    history = report_resync.history_installed(cursor)
    counts = report_resync.store_report(
        cursor,
        manager,
        table,
        report,
        doubted=traces.contradicted,
        waiting=traces.waiting,
        hold_sales=not (history and report.corrections_known and traces.complete),
    )
    return ManualSync(
        **counts,
        corrections_known=report.corrections_known,
        history_installed=history,
        journals_readable=traces.complete,
        sale_waits=any(
            row.sale and row.number in traces.waiting for row in report.rows
        ),
    )
