"""Rows of `taskbot_app.maintenance_job` (migration 011): one queue for maintenance requests.

`src/controllers/maintenance_jobs.py` owns the rules. The API login may only add a job and
call the two functions of the migration; the worker login changes its state.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from src.database.app_store.connection import Cursor

type Kind = Literal["database_init", "report_sync", "session_export", "rekap_capture"]
type State = Literal[
    "queued",
    "running",
    "succeeded",
    "failed",
    "refused",
    "expired",
    "interrupted",
    "cancelled",
]


# Who asks: a label that the client chooses for the audit, not a proven identity.
type Client = Literal["gui", "api", "cli"]
# The kinds that sign in to the shop. One of them at a time, and only after the owner's
# passphrase (`src/controllers/owner_action.py`).
SHOP_LOGIN_KINDS: tuple[Kind, ...] = ("session_export", "rekap_capture")


@dataclass(frozen=True, slots=True)
class Confirmed:
    """The owner confirmed the request with the passphrase, through this client."""

    client: Client
    windows_account: str


@dataclass(frozen=True, slots=True)
class Job:
    job_id: uuid.UUID
    kind: Kind
    state: State
    operator_id: str | None
    run_id: uuid.UUID | None
    request: dict[str, Any]
    result_code: str | None
    result: dict[str, Any]
    waits: int
    queued_at: datetime
    expires_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


# A job that is past its time shows as expired at once, also while no worker runs.
_LATE = "state = 'queued' AND expires_at <= clock_timestamp()"
_COLUMNS = (
    f"job_id, kind, CASE WHEN {_LATE} THEN 'expired' ELSE state END, operator_id, run_id, "
    f"request, CASE WHEN {_LATE} THEN 'expired' ELSE result_code END, result, waits, "
    "queued_at, expires_at, started_at, finished_at"
)


def is_installed(cursor: Cursor) -> bool:
    cursor.execute("SELECT to_regclass('taskbot_app.maintenance_job') IS NOT NULL")
    return bool(cursor.fetchone()[0])


def find_by_key(cursor: Cursor, kind: Kind, key: bytes) -> tuple[Job, bytes] | None:
    cursor.execute(
        f"SELECT {_COLUMNS}, request_digest FROM taskbot_app.maintenance_job "
        "WHERE kind = %s AND request_key = %s",
        (kind, key),
    )
    row = cursor.fetchone()
    return None if row is None else (Job(*row[:-1]), bytes(row[-1]))


def get_job(cursor: Cursor, job_id: uuid.UUID) -> Job | None:
    cursor.execute(
        f"SELECT {_COLUMNS} FROM taskbot_app.maintenance_job WHERE job_id = %s",
        (str(job_id),),
    )
    row = cursor.fetchone()
    return None if row is None else Job(*row)


def shop_login_busy(cursor: Cursor) -> bool:
    cursor.execute(
        "SELECT EXISTS (SELECT FROM taskbot_app.maintenance_job WHERE kind = ANY(%s) "
        f"AND state IN ('queued', 'running') AND NOT ({_LATE}))",
        (list(SHOP_LOGIN_KINDS),),
    )
    return bool(cursor.fetchone()[0])


def insert_job(
    cursor: Cursor,
    *,
    kind: Kind,
    key: bytes,
    digest: bytes,
    lifetime: timedelta,
    operator_id: str | None,
    run_id: uuid.UUID | None,
    request: Mapping[str, object],
    confirmed: Confirmed | None = None,
) -> Job | None:
    """Add a queued job; None when an open job already does this work."""
    job_id = uuid.uuid4()
    cursor.execute(
        "INSERT INTO taskbot_app.maintenance_job (job_id, kind, operator_id, run_id, "
        "request_key, request_digest, request, client_label, confirmation, "
        "windows_account, expires_at) VALUES "
        "(%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, clock_timestamp() + %s) "
        "ON CONFLICT DO NOTHING",
        (
            str(job_id),
            kind,
            operator_id,
            None if run_id is None else str(run_id),
            key,
            digest,
            json.dumps(request),
            confirmed and confirmed.client,
            confirmed and "owner_passphrase",
            confirmed and confirmed.windows_account,
            lifetime,
        ),
    )
    return get_job(cursor, job_id) if cursor.rowcount else None


def expire(cursor: Cursor) -> None:
    cursor.execute("SELECT taskbot_app.expire_maintenance_jobs()")


def cancel(cursor: Cursor, job_id: uuid.UUID) -> bool:
    cursor.execute("SELECT taskbot_app.cancel_maintenance_job(%s)", (str(job_id),))
    return bool(cursor.fetchone()[0])


# --- Worker side -------------------------------------------------------------------------


def running_jobs(cursor: Cursor, kinds: Collection[Kind]) -> list[Job]:
    cursor.execute(
        f"SELECT {_COLUMNS} FROM taskbot_app.maintenance_job "
        "WHERE state = 'running' AND kind = ANY(%s) ORDER BY queued_at, job_id FOR UPDATE",
        (list(kinds),),
    )
    return [Job(*row) for row in cursor.fetchall()]


def end_all(
    cursor: Cursor, kinds: Collection[Kind], *, before: State, after: State, code: str
) -> None:
    """End every job of these kinds that is in the state `before`."""
    cursor.execute(
        "UPDATE taskbot_app.maintenance_job SET state = %s, result_code = %s, "
        "finished_at = clock_timestamp() WHERE state = %s AND kind = ANY(%s)",
        (after, code, before, list(kinds)),
    )


def claim(cursor: Cursor, kinds: Collection[Kind]) -> Job | None:
    """Mark the next queued job running. One that had to wait lets the others go first."""
    cursor.execute(
        "UPDATE taskbot_app.maintenance_job SET state = 'running', "
        "started_at = clock_timestamp() WHERE job_id = ("
        "SELECT job_id FROM taskbot_app.maintenance_job "
        "WHERE state = 'queued' AND kind = ANY(%s) AND expires_at > clock_timestamp() "
        "ORDER BY waits, queued_at, job_id LIMIT 1 FOR UPDATE SKIP LOCKED) "
        f"RETURNING {_COLUMNS}",
        (list(kinds),),
    )
    row = cursor.fetchone()
    return None if row is None else Job(*row)


def put_back(cursor: Cursor, job_id: uuid.UUID) -> None:
    cursor.execute(
        "UPDATE taskbot_app.maintenance_job SET state = 'queued', started_at = NULL, "
        "waits = waits + 1 WHERE job_id = %s AND state = 'running'",
        (str(job_id),),
    )


def finish(
    cursor: Cursor,
    job_id: uuid.UUID,
    state: State,
    code: str,
    result: Mapping[str, object],
) -> bool:
    """End a running job; False when it already ended, so its result must not count."""
    cursor.execute(
        "UPDATE taskbot_app.maintenance_job SET state = %s, result_code = %s, "
        "result = %s::jsonb, finished_at = clock_timestamp() "
        "WHERE job_id = %s AND state = 'running'",
        (state, code, json.dumps(result), str(job_id)),
    )
    return bool(cursor.rowcount)
