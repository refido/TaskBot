"""Persist immutable deduplication plans and single-use jobs."""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from src.database.app_store.connection import Cursor


@dataclass(frozen=True, slots=True)
class Plan:
    plan_id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    destination: dict[str, Any] | None
    rule_version: int
    baseline: dict[str, Any] | None
    selected: list[dict[str, Any]] | None
    summary: dict[str, Any]
    expired: bool


@dataclass(frozen=True, slots=True)
class Job:
    job_id: uuid.UUID
    plan_id: uuid.UUID
    status: str
    result: dict[str, Any] | None
    queued_at: datetime
    finished_at: datetime | None
    admission_wait_polls: int = 0


_PLAN = (
    "plan_id, created_at, expires_at, destination, rule_version, baseline, selected, summary, "
    "expires_at <= clock_timestamp()"
)
_JOB = "job_id, plan_id, status, result, queued_at, finished_at, admission_wait_polls"


def is_installed(cursor: Cursor) -> bool:
    cursor.execute("SELECT to_regclass('taskbot_app.dedupe_job') IS NOT NULL")
    return bool(cursor.fetchone()[0])


def plan_replay(cursor: Cursor, key: bytes) -> tuple[Plan, bytes] | None:
    cursor.execute(
        f"SELECT {_PLAN}, request_digest FROM taskbot_app.dedupe_plan WHERE request_key = %s",
        (key,),
    )
    row = cursor.fetchone()
    return None if row is None else (Plan(*row[:-1]), bytes(row[-1]))


def insert_plan(
    cursor: Cursor,
    *,
    key: bytes,
    digest: bytes,
    destination: dict[str, Any],
    rule_version: int,
    baseline: dict[str, Any],
    selected: list[dict[str, Any]],
    summary: dict[str, Any],
) -> Plan:
    cursor.execute(
        f"""
        INSERT INTO taskbot_app.dedupe_plan
            (plan_id, request_key, request_digest, destination, rule_version, baseline, selected, summary)
        VALUES (%s, %s, %s, %s::jsonb, %s, %s::jsonb, %s::jsonb, %s::jsonb)
        RETURNING {_PLAN}
        """,
        (
            uuid.uuid4(),
            key,
            digest,
            json.dumps(destination),
            rule_version,
            json.dumps(baseline),
            json.dumps(selected),
            json.dumps(summary),
        ),
    )
    return Plan(*cursor.fetchone())


def get_plan(cursor: Cursor, plan_id: uuid.UUID) -> Plan | None:
    cursor.execute(
        f"SELECT {_PLAN} FROM taskbot_app.dedupe_plan WHERE plan_id = %s", (plan_id,)
    )
    row = cursor.fetchone()
    return None if row is None else Plan(*row)


def job_replay(cursor: Cursor, key: bytes) -> tuple[Job, bytes] | None:
    cursor.execute(
        f"SELECT {_JOB}, request_digest FROM taskbot_app.dedupe_job WHERE request_key = %s",
        (key,),
    )
    row = cursor.fetchone()
    return None if row is None else (Job(*row[:-1]), bytes(row[-1]))


def job_for_plan(cursor: Cursor, plan_id: uuid.UUID) -> Job | None:
    cursor.execute(
        f"SELECT {_JOB} FROM taskbot_app.dedupe_job WHERE plan_id = %s", (plan_id,)
    )
    row = cursor.fetchone()
    return None if row is None else Job(*row)


def get_job(
    cursor: Cursor,
    job_id: uuid.UUID,
    *,
    for_update: bool = False,
    skip_locked: bool = False,
) -> Job | None:
    lock = " FOR UPDATE" if for_update else ""
    if for_update and skip_locked:
        lock += " SKIP LOCKED"
    cursor.execute(
        f"SELECT {_JOB} FROM taskbot_app.dedupe_job WHERE job_id = %s{lock}", (job_id,)
    )
    row = cursor.fetchone()
    return None if row is None else Job(*row)


def can_finish_jobs(cursor: Cursor) -> bool:
    cursor.execute(
        """
        SELECT bool_and(has_column_privilege('taskbot_app.dedupe_job', col, 'UPDATE'))
        FROM unnest(ARRAY['status', 'result', 'finished_at', 'admission_wait_polls']) AS item(col)
        """
    )
    return bool(cursor.fetchone()[0])


def cancel_job(cursor: Cursor, job_id: uuid.UUID) -> bool:
    cursor.execute("SELECT taskbot_app.cancel_dedupe_job(%s)", (job_id,))
    return bool(cursor.fetchone()[0])


def queue_job(cursor: Cursor, plan_id: uuid.UUID, key: bytes, digest: bytes) -> Job:
    cursor.execute(
        f"""
        INSERT INTO taskbot_app.dedupe_job (job_id, plan_id, request_key, request_digest)
        VALUES (%s, %s, %s, %s) RETURNING {_JOB}
        """,
        (uuid.uuid4(), plan_id, key, digest),
    )
    return Job(*cursor.fetchone())


def next_job(cursor: Cursor) -> Job | None:
    cursor.execute(
        f"SELECT {_JOB} FROM taskbot_app.dedupe_job WHERE status = 'queued' "
        "ORDER BY queued_at, job_id LIMIT 1"
    )
    row = cursor.fetchone()
    return None if row is None else Job(*row)


def finish_job(
    cursor: Cursor, job_id: uuid.UUID, status: str, result: dict[str, Any]
) -> None:
    cursor.execute(
        """
        UPDATE taskbot_app.dedupe_job SET status = %s, result = %s::jsonb, finished_at = clock_timestamp()
        WHERE job_id = %s AND status = 'queued'
        """,
        (status, json.dumps(result), job_id),
    )


def count_admission_wait(cursor: Cursor, job_id: uuid.UUID) -> None:
    cursor.execute(
        "UPDATE taskbot_app.dedupe_job SET admission_wait_polls = admission_wait_polls + 1 "
        "WHERE job_id = %s AND status = 'queued'",
        (job_id,),
    )


def has_active_runs(cursor: Cursor) -> bool:
    cursor.execute(
        "SELECT EXISTS(SELECT FROM taskbot_app.run WHERE status IN ('queued', 'running'))"
    )
    return bool(cursor.fetchone()[0])


def has_affected_batch_items(cursor: Cursor, numbers: list[int]) -> bool:
    """True while an affected customer is queued, or fenced by an open Rekap hold.

    A `held` item or an Unverified `rekap_hold` row (migration 007) marks a sale whose
    settlement may still change that customer's operator-table row.
    """
    values = [f"{number:016d}" for number in numbers]
    cursor.execute(
        """
        SELECT EXISTS(
            SELECT FROM taskbot_app.batch_item
            WHERE state IN ('pending', 'in_run', 'held')
                AND customer_number = ANY(%s::text[])
        )
        """,
        (values,),
    )
    if cursor.fetchone()[0]:
        return True
    cursor.execute("SELECT to_regclass('taskbot_app.rekap_hold') IS NOT NULL")
    if not cursor.fetchone()[0]:
        return False
    cursor.execute(
        """
        SELECT EXISTS(
            SELECT FROM taskbot_app.rekap_hold
            WHERE outcome = 'unverified_hold' AND customer_number = ANY(%s::text[])
        )
        """,
        (values,),
    )
    return bool(cursor.fetchone()[0])
