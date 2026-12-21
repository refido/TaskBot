"""Run a deduplication job between sales runs, with recovery leases held through commit."""

import uuid
from pathlib import Path
from time import perf_counter
from typing import Any

import psycopg2

from src.controllers.deduplication import registry_ids
from src.database.app_store import dedupe_store, maintenance_lock
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.deduplication_journals import JournalRefusal, hold_journal_leases
from src.database.deduplication_rows import (
    RULE_VERSION,
    TABLE_NAMES,
    DedupeRefusal,
    archive_and_delete,
    check_schema,
    lock_tables,
    read_allocation,
    read_pairs,
    verify_keepers,
)
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.database.quota_delivery.quota_journal import recovery_directory


class MissingDedupeWriteAccess(PermissionError):
    """The worker cannot write a terminal result for any dedupe job."""


class DedupeDiscoveryTimeout(Exception):
    """A bounded initial read timed out and may be retried later."""


class _MaintenanceBusy(Exception):
    """A shared holder currently prevents starting maintenance."""


_TRANSACTION_TIMEOUT = "30s"
_MAX_ADMISSION_WAIT_POLLS = 10


def _defer(
    database: AppDatabase, job_id: uuid.UUID, code: str = "maintenance_busy"
) -> None:
    with database.transaction() as cursor:
        cursor.execute("SELECT set_config('statement_timeout', '500ms', true)")
        job = dedupe_store.get_job(cursor, job_id, for_update=True, skip_locked=True)
        if job is None or job.status != "queued":
            return
        dedupe_store.count_admission_wait(cursor, job_id)
        if job.admission_wait_polls + 1 >= _MAX_ADMISSION_WAIT_POLLS:
            dedupe_store.finish_job(cursor, job_id, "refused", {"code": code})


def _refuse(database: AppDatabase, job_id: uuid.UUID, result: dict[str, Any]) -> None:
    # The UPDATE serializes with the worker's job row lock. If a concurrent
    # commit succeeded, its terminal status wins over this fallback.
    with database.transaction() as cursor:
        cursor.execute("SELECT set_config('lock_timeout', '250ms', true)")
        cursor.execute("SELECT set_config('statement_timeout', '2s', true)")
        job = dedupe_store.get_job(cursor, job_id, for_update=True, skip_locked=True)
        if job is not None and job.status == "queued":
            dedupe_store.finish_job(cursor, job_id, "refused", result)


def _refusal(exc: Exception) -> dict[str, Any]:
    if isinstance(exc, JournalRefusal):
        return {"code": exc.code, "outstanding_folders": exc.outstanding_folders}
    if isinstance(exc, DedupeRefusal):
        return (
            {"code": exc.code}
            if exc.pair_id is None
            else {"code": exc.code, "pair_id": exc.pair_id}
        )
    if isinstance(exc, psycopg2.Error):
        detail: BaseException | None = exc
        sqlstate = ""
        while detail is not None:
            if isinstance(detail, psycopg2.Error) and detail.pgcode is not None:
                sqlstate = str(detail.pgcode)
                break
            detail = detail.__cause__ or detail.__context__
        code = {
            "25P04": "transaction_deadline",
            "55P03": "database_lock_timeout",
            "57014": "database_statement_timeout",
            "42501": "writer_permissions",
        }.get(sqlstate, "database_error")
        if not sqlstate and isinstance(
            exc, (psycopg2.OperationalError, psycopg2.InterfaceError)
        ):
            # PostgreSQL may close the connection without delivering SQLSTATE
            # 25P04 to libpq. Do not infer a timeout from an indistinguishable loss.
            code = "database_connection_lost"
        return {"code": code}
    if isinstance(exc, KeyError) and exc.args == ("LOCALAPPDATA",):
        return {"code": "journal_unavailable"}
    return {"code": "dedupe_error"}


def purge_plans(database: AppDatabase) -> None:
    try:
        with database.transaction() as cursor:
            cursor.execute("SELECT set_config('statement_timeout', '250ms', true)")
            if dedupe_store.is_installed(cursor) and maintenance_lock.try_join(cursor):
                cursor.execute("SELECT taskbot_app.purge_deduplication_plans()")
    except psycopg2.Error as exc:
        # Optional maintenance must tolerate older schemas and a busy database.
        if exc.pgcode not in {"42501", "42883", "57014"}:
            raise


def process_next_job(
    database: AppDatabase,
    config: DatabaseConfig,
    journal_root: Path | None = None,
) -> bool:
    """Process one job, or propagate an unrecordable failure for supervisor isolation."""
    job = None
    try:
        with database.transaction() as cursor:
            cursor.execute("SELECT set_config('statement_timeout', '250ms', true)")
            if (
                not dedupe_store.is_installed(cursor)
                or (job := dedupe_store.next_job(cursor)) is None
            ):
                return False
            if not dedupe_store.can_finish_jobs(cursor):
                raise MissingDedupeWriteAccess
            cursor.execute("SHOW server_version_num")
            if int(cursor.fetchone()[0]) < 170000:
                raise DedupeRefusal("unsupported_postgresql_version")
            plan = dedupe_store.get_plan(cursor, job.plan_id)
            operators = registry_ids(cursor)
        destination = (config.host.casefold(), config.port, config.name)
        if (
            plan is None
            or plan.destination
            != {
                "host": destination[0],
                "port": destination[1],
                "database": destination[2],
                "operators": operators,
            }
            or set(operators) != set(TABLE_NAMES)
        ):
            raise DedupeRefusal("destination_changed")
        destinations = tuple(
            (*destination, table, operators[table]) for table in TABLE_NAMES
        )
        with (
            hold_journal_leases(
                recovery_directory() if journal_root is None else journal_root,
                destinations,
            ),
            database.transaction() as cursor,
        ):
            _execute(cursor, job.job_id, plan.plan_id, operators)
    except _MaintenanceBusy:
        assert job is not None
        _defer(database, job.job_id)
    except JournalRefusal as exc:
        assert job is not None
        if exc.code in {"journal_busy", "journal_changed"}:
            _defer(database, job.job_id, exc.code)
        else:
            _refuse(database, job.job_id, _refusal(exc))
    except MissingDedupeWriteAccess:
        raise
    except Exception as exc:
        if job is None:
            if isinstance(exc, psycopg2.Error) and exc.pgcode in {"42501", "42P01"}:
                return False
            if isinstance(exc, psycopg2.Error) and exc.pgcode == "57014":
                raise DedupeDiscoveryTimeout from None
            raise
        _refuse(database, job.job_id, _refusal(exc))
    return True


def _execute(
    cursor: Cursor,
    job_id: uuid.UUID,
    plan_id: uuid.UUID,
    operators: dict[str, str],
) -> None:
    cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
    cursor.execute(
        """
        SELECT set_config('lock_timeout', '500ms', true),
               set_config('statement_timeout', '20s', true),
               set_config('transaction_timeout', %s, true)
        """,
        (_TRANSACTION_TIMEOUT,),
    )
    if not maintenance_lock.try_exclusive(cursor):
        raise _MaintenanceBusy
    job = dedupe_store.get_job(cursor, job_id, for_update=True, skip_locked=True)
    if job is None or job.status != "queued":
        return
    cursor.execute("SAVEPOINT dedupe_changes")
    try:
        if dedupe_store.has_active_runs(cursor):
            raise DedupeRefusal("active_runs")
        cursor.execute("LOCK TABLE taskbot_app.operator IN SHARE MODE")
        if registry_ids(cursor) != operators:
            raise DedupeRefusal("operator_registry_changed")
        plan = dedupe_store.get_plan(cursor, plan_id)
        if (
            plan is None
            or plan.rule_version != RULE_VERSION
            or plan.selected is None
            or plan.baseline is None
        ):
            raise DedupeRefusal("plan_obsolete")
        if plan.expired:
            raise DedupeRefusal("plan_expired")
        numbers = [item["number"] for item in plan.selected]
        if dedupe_store.has_affected_batch_items(cursor, numbers):
            raise DedupeRefusal("pending_batch_items")
        lock_tables(cursor)
        lock_acquired = perf_counter()
        before = read_allocation(cursor)
        check_schema(cursor)
        pairs = read_pairs(cursor)
        by_number = {pair.number: pair for pair in pairs}
        fingerprint_key = bytes.fromhex(plan.baseline["key"])
        if len(numbers) != len(set(numbers)):
            raise DedupeRefusal("invalid_selection")
        expected_allocation = {area: counts.copy() for area, counts in before.items()}
        for item in plan.selected:
            pair = by_number.get(item["number"])
            if pair is None:
                raise DedupeRefusal("selected_pair_missing", item["pair_id"])
            if pair.keyed_signature(fingerprint_key) != item["fingerprint"]:
                raise DedupeRefusal("selected_pair_changed", item["pair_id"])
            if pair.keep_slot is None or pair.held_reason(set()) is not None:
                raise DedupeRefusal("selected_pair_is_held", item["pair_id"])
            if (
                item["approved"] is not True
                or item["remove_slot"] != 1 - pair.keep_slot
            ):
                raise DedupeRefusal("selected_pair_approval_changed")
            expected_allocation[pair.area][item["remove_slot"]] -= 1
        selected = set(numbers)
        if [
            pair.keyed_signature(fingerprint_key)
            for pair in pairs
            if pair.number not in selected
        ] != plan.baseline["unselected"]:
            raise DedupeRefusal("unselected_or_held_pair_changed")
        # Recheck the ten-minute expiry after waiting on external table locks.
        latest_plan = dedupe_store.get_plan(cursor, plan_id)
        if latest_plan is None or latest_plan.expired:
            raise DedupeRefusal("plan_expired")
        deleted = archive_and_delete(
            cursor, job_id=str(job_id), plan_id=str(plan_id), selected=plan.selected
        )
        verify_keepers(cursor, plan.selected)
        if [
            pair.keyed_signature(fingerprint_key) for pair in read_pairs(cursor)
        ] != plan.baseline["unselected"]:
            raise DedupeRefusal("unselected_or_held_pair_changed")
        after = read_allocation(cursor)
        if after != expected_allocation:
            raise DedupeRefusal("allocation_count_mismatch")
        result = {
            "deleted": dict(zip(TABLE_NAMES, deleted, strict=True)),
            "allocation_before": before,
            "allocation_after": after,
            "lock_held_ms_before_commit": round(
                (perf_counter() - lock_acquired) * 1000, 2
            ),
        }
    except Exception as exc:
        if isinstance(exc, psycopg2.Error) and (
            exc.pgcode is None or exc.pgcode == "25P04" or exc.pgcode.startswith("08")
        ):
            raise
        cursor.execute("ROLLBACK TO SAVEPOINT dedupe_changes")
        dedupe_store.finish_job(cursor, job_id, "refused", _refusal(exc))
    else:
        dedupe_store.finish_job(cursor, job_id, "succeeded", result)
