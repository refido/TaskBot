"""P0 on the isolated PostgreSQL cluster: the day window, the run counts, the supervisor's
lock as the API sees it, and a refused preparation that keeps the error's name.

Opt in with TASKBOT_QUOTA_TEST_DB, a disposable `taskbot_quota_test_` database on cluster
`taskbot_phase1` (identity checked by the shared `context` fixture). Synthetic rows only.
"""

from __future__ import annotations

import os
import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from test_api_app_store_postgres import _connect, add_operator, context, number

from src.api.run_diagnosis import diagnose
from src.api.run_evidence import day_bounds, run_evidence
from src.controllers import ControllerContext, batches, run_execution, runs
from src.controllers import worker_status as worker_cases
from src.controllers.rekap_holds import WIB
from src.controllers.worker_ownership import WorkerGate
from src.database.app_store import run_store, settings_store

__all__ = ["context"]


_COUNT = iter(range(1, 1000))


def _queue(
    context: ControllerContext, key: str, operator_id: str = "operator_01"
) -> uuid.UUID:
    batch = batches.create_batch(
        context,
        operator_id,
        number(next(_COUNT)),
        idempotency_key=f"p0-batch-{key}-{uuid.uuid4().hex[:8]}",
    ).batch
    return runs.create_run(
        context,
        operator_id,
        source="batch",
        batch_id=batch.batch_id,
        max_items=None,
        first_processing_day=False,
        idempotency_key=f"p0-run-{key}-{uuid.uuid4().hex[:8]}",
    )[0].run_id


def _set_submitted(context: ControllerContext, run_id: uuid.UUID, at: Any) -> None:
    with context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.run SET submitted_at = %s WHERE run_id = %s",
            (at, str(run_id)),
        )


def _claim(context: ControllerContext) -> run_store.RunRecord:
    with context.transaction() as cursor:
        version = settings_store.read_settings(cursor).version
        claimed = run_store.claim_next(cursor, settings_version=version)
    assert claimed is not None
    return claimed


def test_the_day_window_is_wib_midnight_to_midnight(context: ControllerContext) -> None:
    add_operator(context)
    start, end = day_bounds(date(2026, 12, 16))
    inside = _queue(context, "inside")
    last = _queue(context, "last")
    before = _queue(context, "before")
    after = _queue(context, "after")
    _set_submitted(context, inside, start)
    _set_submitted(context, last, end - timedelta(microseconds=1))
    _set_submitted(context, before, start - timedelta(microseconds=1))
    _set_submitted(context, after, end)
    with context.transaction(readonly=True) as cursor:
        found = run_store.runs_submitted_between(cursor, start, end, limit=10)
        capped = run_store.runs_submitted_between(cursor, start, end, limit=1)
    assert [run.run_id for run in found] == [inside, last]
    assert [run.run_id for run in capped] == [inside]


def test_counts_and_the_supervisor_lock_as_the_api_reads_them(
    context: ControllerContext,
) -> None:
    add_operator(context)
    add_operator(context, "operator_02")
    _queue(context, "counts")
    status = worker_cases.worker_status(context)
    assert (status.supervisor_lock, status.running_runs, status.queued_runs) == (
        "absent",
        0,
        1,
    )
    _claim(context)
    name = os.environ["TASKBOT_QUOTA_TEST_DB"]
    gate = WorkerGate(lambda: _connect(name))
    gate.ensure()
    try:
        status = worker_cases.worker_status(context)
        assert (status.supervisor_lock, status.running_runs, status.queued_runs) == (
            "held",
            1,
            0,
        )
    finally:
        gate.close()
    # The lock ends with the supervisor's session, however it ends.
    assert worker_cases.worker_status(context).supervisor_lock == "absent"


def test_a_refused_preparation_keeps_the_error_name_and_nothing_ran(
    context: ControllerContext,
) -> None:
    add_operator(context)
    run_id = _queue(context, "refused")
    _claim(context)
    with context.transaction() as cursor:
        # No credentials: prepare_runs raises before any item is taken.
        cursor.execute("DELETE FROM taskbot_app.operator_credential")
    with pytest.raises(RuntimeError) as refused:
        run_execution.prepare_runs(context.database, context.require_cipher(), [run_id])
    name = type(refused.value).__name__
    assert run_execution.record_preparation_failure(
        context.database, [run_id], name
    ) == [run_id]
    # A second record, or the supervisor's recovery, changes nothing more.
    assert (
        run_execution.record_preparation_failure(context.database, [run_id], name) == []
    )
    assert run_execution.recover_interrupted_runs(context.database, [run_id]) == []
    run = runs.get_run(context, run_id)
    assert (run.status, run.status_reason) == (
        "needs_review",
        "preparation_failed:RuntimeError",
    )
    assert run.batch_id is not None
    items = batches.list_items(
        context, run.batch_id, state=None, skip_reason=None, limit=10, offset=0
    )
    assert [item.state for item in items] == ["pending"]
    diagnosis = diagnose(context.reports_root, run)
    assert (diagnosis["cause"], diagnosis["error_type"]) == (
        "preparation_failed",
        "RuntimeError",
    )
    assert diagnosis["outcomes"]["completed"] is None
    evidence = run_evidence(context, run.submitted_at.astimezone(WIB).date())
    assert evidence["causes"] == {"preparation_failed": 1}
