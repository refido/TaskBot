"""Whether a worker supervisor is running, read from its database lock (P0).

The supervisor holds one PostgreSQL session advisory lock per database for its whole
life (`worker_ownership.WorkerGate`); the lock ends with its session, however the process
ends. This module only looks for that lock in `pg_locks` and counts running and queued
runs. It never takes a lock, changes a row or starts anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from src.controllers.context import ControllerContext
from src.database.app_store import run_store

# Must match `worker_ownership._GATE_KEY`; a test keeps the two equal.
GATE_KEY = ("taskbot_app.worker_supervisor", 1)


@dataclass(frozen=True, slots=True)
class WorkerStatus:
    supervisor_lock: str  # "held" or "absent"; held proves no more than a live process
    running_runs: int
    queued_runs: int
    checked_at: datetime


def worker_status(context: ControllerContext) -> WorkerStatus:
    with context.transaction(readonly=True) as cursor:
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted "
            "AND database = (SELECT oid FROM pg_database "
            "WHERE datname = current_database()) "
            "AND classid = hashtext(%s)::oid AND objid = %s AND objsubid = 2)",
            GATE_KEY,
        )
        row = cursor.fetchone()
        held = bool(row and row[0])
        counts = run_store.active_run_counts(cursor)
    return WorkerStatus(
        supervisor_lock="held" if held else "absent",
        running_runs=counts.get("running", 0),
        queued_runs=counts.get("queued", 0),
        checked_at=datetime.now(UTC),
    )
