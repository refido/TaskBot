"""Queued runs: `RunRecord`, the queue claim and the end-of-run update.

A run is one execution of one operator. The API inserts it as `queued`; the worker claims
the oldest queued run whose operator has no running run, and records the outcome. A run
left `running` by a stopped worker becomes `needs_review` and is never resumed on its own.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.database.app_store.connection import Cursor

FINAL_STATUSES = frozenset(
    {"completed", "completed_with_errors", "failed", "needs_review", "cancelled"}
)


class RunNotRunningError(RuntimeError):
    """A late result for a run that already ended. Its transaction must roll back."""


@dataclass(frozen=True, slots=True)
class RunRecord:
    run_id: uuid.UUID
    operator_id: str
    source: str
    batch_id: uuid.UUID | None
    max_items: int | None
    first_processing_day: bool
    status: str
    status_reason: str | None
    settings_version: int | None
    report_run_id: str | None
    execution_status: str | None
    persistence_status: str | None
    counts: dict[str, Any] | None
    submitted_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    area: str | None = None
    outside_sales: dict[str, int | bool] | None = None


_COLUMNS = (
    "run_id, operator_id, source, batch_id, max_items, first_processing_day, status, "
    "status_reason, settings_version, report_run_id, execution_status, persistence_status, "
    "counts, submitted_at, started_at, ended_at, area, outside_sales"
)


def _run(row: tuple[object, ...]) -> RunRecord:
    return RunRecord(*row)  # type: ignore[arg-type]  # columns follow the field order


def find_by_key(
    cursor: Cursor, operator_id: str, idempotency_key: str
) -> tuple[RunRecord, bytes] | None:
    cursor.execute(
        f"SELECT {_COLUMNS}, request_digest FROM taskbot_app.run "
        "WHERE operator_id = %s AND idempotency_key = %s",
        (operator_id, idempotency_key),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return _run(row[:-1]), bytes(row[-1])


def insert_run(
    cursor: Cursor,
    *,
    operator_id: str,
    source: str,
    batch_id: uuid.UUID | None,
    max_items: int | None,
    first_processing_day: bool,
    idempotency_key: str,
    request_digest: bytes,
    area: str | None = None,
    outside_sales: dict[str, int | bool] | None = None,
) -> uuid.UUID:
    run_id = uuid.uuid4()
    cursor.execute(
        "INSERT INTO taskbot_app.run (run_id, operator_id, source, batch_id, max_items, "
        "first_processing_day, idempotency_key, request_digest, status, area, outside_sales) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'queued', %s, %s::jsonb)",
        (
            str(run_id),
            operator_id,
            source,
            None if batch_id is None else str(batch_id),
            max_items,
            first_processing_day,
            idempotency_key,
            request_digest,
            area,
            None if outside_sales is None else json.dumps(outside_sales),
        ),
    )
    return run_id


def find_run_all_children(
    cursor: Cursor, key_prefix: str
) -> list[tuple[RunRecord, bytes]]:
    cursor.execute(
        f"SELECT {_COLUMNS}, request_digest FROM taskbot_app.run "
        "WHERE starts_with(idempotency_key, %s) "
        'ORDER BY idempotency_key COLLATE "C"',
        (key_prefix,),
    )
    return [(_run(row[:-1]), bytes(row[-1])) for row in cursor.fetchall()]


def cancel_disabled_database_runs(cursor: Cursor) -> None:
    cursor.execute(
        "UPDATE taskbot_app.run SET status = 'cancelled', "
        "status_reason = 'database_queue_disabled', ended_at = now() "
        "WHERE source = 'database_queue' AND status = 'queued'"
    )


def get_run(
    cursor: Cursor, run_id: uuid.UUID, *, for_update: bool = False
) -> RunRecord | None:
    query = f"SELECT {_COLUMNS} FROM taskbot_app.run WHERE run_id = %s"
    if for_update:
        query += " FOR UPDATE"
    cursor.execute(query, (str(run_id),))
    row = cursor.fetchone()
    return None if row is None else _run(row)


def list_runs(
    cursor: Cursor,
    *,
    operator_id: str | None,
    status: str | None,
    limit: int,
    offset: int,
) -> list[RunRecord]:
    cursor.execute(
        f"SELECT {_COLUMNS} FROM taskbot_app.run "
        "WHERE (%(operator)s::text IS NULL OR operator_id = %(operator)s) "
        "AND (%(status)s::text IS NULL OR status = %(status)s) "
        "ORDER BY submitted_at DESC, run_id LIMIT %(limit)s OFFSET %(offset)s",
        {"operator": operator_id, "status": status, "limit": limit, "offset": offset},
    )
    return [_run(row) for row in cursor.fetchall()]


def runs_submitted_between(
    cursor: Cursor, start: datetime, end: datetime, *, limit: int
) -> list[RunRecord]:
    """Runs submitted in `[start, end)`, oldest first, at most `limit`."""
    cursor.execute(
        f"SELECT {_COLUMNS} FROM taskbot_app.run "
        "WHERE submitted_at >= %s AND submitted_at < %s "
        "ORDER BY submitted_at, run_id LIMIT %s",
        (start, end, limit),
    )
    return [_run(row) for row in cursor.fetchall()]


def active_run_counts(cursor: Cursor) -> dict[str, int]:
    """How many runs are `running` and `queued` now."""
    cursor.execute(
        "SELECT status, count(*) FROM taskbot_app.run "
        "WHERE status IN ('running', 'queued') GROUP BY status"
    )
    counts = {"running": 0, "queued": 0}
    for status, count in cursor.fetchall():
        counts[str(status)] = int(count)
    return counts


def cancel_queued(cursor: Cursor, run_id: uuid.UUID) -> bool:
    cursor.execute(
        "UPDATE taskbot_app.run SET status = 'cancelled', ended_at = now() "
        "WHERE run_id = %s AND status = 'queued'",
        (str(run_id),),
    )
    return bool(cursor.rowcount)


def has_open_run(cursor: Cursor, operator_id: str) -> bool:
    cursor.execute(
        "SELECT EXISTS (SELECT 1 FROM taskbot_app.run WHERE operator_id = %s "
        "AND status IN ('queued', 'running'))",
        (operator_id,),
    )
    (exists,) = cursor.fetchone()
    return bool(exists)


def active_operator_ids(cursor: Cursor) -> set[str]:
    cursor.execute("SELECT operator_id FROM taskbot_app.run WHERE status = 'running'")
    return {operator for (operator,) in cursor.fetchall()}


def recovery_interrupted_runs(cursor: Cursor) -> list[RunRecord]:
    cursor.execute(
        f"SELECT {_COLUMNS} FROM taskbot_app.run "
        "WHERE status = 'needs_review' ORDER BY submitted_at DESC, run_id"
    )
    return [_run(row) for row in cursor.fetchall()]


def find_report_run(
    cursor: Cursor, operator_id: str, report_run_id: str
) -> RunRecord | None:
    cursor.execute(
        f"SELECT {_COLUMNS} FROM taskbot_app.run "
        "WHERE operator_id = %s AND report_run_id = %s LIMIT 2",
        (operator_id, report_run_id),
    )
    rows = cursor.fetchall()
    return _run(rows[0]) if len(rows) == 1 else None


# --- Worker side -------------------------------------------------------------------------


def claim_next(
    cursor: Cursor,
    *,
    settings_version: int,
    skip_operators: Collection[str] = (),
    source: str | None = None,
    first_processing_day: bool | None = None,
) -> RunRecord | None:
    """Mark the oldest claimable queued run `running` and return it.

    `source` and `first_processing_day` restrict the claim to runs that can share one
    worker process (one `AppSettings`, so one input mode).
    """
    cursor.execute(
        f"SELECT {_COLUMNS} FROM taskbot_app.run AS r WHERE status = 'queued' "
        "AND NOT (operator_id = ANY(%(skip)s)) "
        "AND (%(source)s::text IS NULL OR source = %(source)s) "
        "AND (%(first_day)s::boolean IS NULL OR first_processing_day = %(first_day)s) "
        "AND NOT EXISTS (SELECT 1 FROM taskbot_app.run AS a "
        "WHERE a.operator_id = r.operator_id AND a.status = 'running') "
        "ORDER BY submitted_at, run_id LIMIT 1 FOR UPDATE SKIP LOCKED",
        {
            "skip": list(skip_operators),
            "source": source,
            "first_day": first_processing_day,
        },
    )
    row = cursor.fetchone()
    if row is None:
        return None
    run = _run(row)
    cursor.execute(
        "UPDATE taskbot_app.run SET status = 'running', started_at = now(), "
        "settings_version = %s WHERE run_id = %s",
        (settings_version, str(run.run_id)),
    )
    return get_run(cursor, run.run_id)


def queued_operator_ids(cursor: Cursor) -> list[str]:
    cursor.execute(
        "SELECT DISTINCT operator_id FROM taskbot_app.run WHERE status = 'queued'"
    )
    return sorted(operator for (operator,) in cursor.fetchall())


def set_report_run_id(cursor: Cursor, run_id: uuid.UUID, report_run_id: str) -> None:
    cursor.execute(
        "UPDATE taskbot_app.run SET report_run_id = %s WHERE run_id = %s "
        "AND status = 'running' AND (report_run_id IS NULL OR report_run_id = %s)",
        (report_run_id, str(run_id), report_run_id),
    )
    _require_running(cursor, run_id)


def link_running_reports(
    cursor: Cursor, run_ids: Sequence[uuid.UUID], report_run_id: str
) -> None:
    cursor.execute(
        "UPDATE taskbot_app.run SET report_run_id = %s "
        "WHERE run_id = ANY(%s::uuid[]) AND status = 'running' AND report_run_id IS NULL",
        (report_run_id, [str(run_id) for run_id in run_ids]),
    )


def _require_running(cursor: Cursor, run_id: uuid.UUID) -> None:
    # A run never returns to `running`, so its status also proves whose result this is.
    if cursor.rowcount == 0:
        raise RunNotRunningError(f"Run {run_id} is no longer running.")


def finish_run(
    cursor: Cursor,
    run_id: uuid.UUID,
    *,
    status: str,
    status_reason: str | None = None,
    execution_status: str | None = None,
    persistence_status: str | None = None,
    counts: dict[str, Any] | None = None,
) -> None:
    if status not in FINAL_STATUSES:
        raise ValueError(f"Not a final run status: {status}")
    cursor.execute(
        "UPDATE taskbot_app.run SET status = %s, status_reason = %s, execution_status = %s, "
        "persistence_status = %s, counts = %s::jsonb, ended_at = now() "
        "WHERE run_id = %s AND status = 'running'",
        (
            status,
            status_reason,
            execution_status,
            persistence_status,
            None if counts is None else json.dumps(counts),
            str(run_id),
        ),
    )
    _require_running(cursor, run_id)


def interrupted_runs(cursor: Cursor) -> list[RunRecord]:
    cursor.execute(
        f"SELECT {_COLUMNS} FROM taskbot_app.run WHERE status = 'running' FOR UPDATE"
    )
    return [_run(row) for row in cursor.fetchall()]
