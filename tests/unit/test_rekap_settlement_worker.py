"""P5: the worker passes the Rekap settlement fence to the batch store only when enabled.

Store calls are recorded with mocks; the PostgreSQL behavior is covered by
`tests/contract/test_rekap_batch_fence_postgres.py`. All values are synthetic.
"""

from __future__ import annotations

import uuid
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import api_worker
from src.controllers import run_execution
from src.database.app_store.run_store import RunRecord

NOW = datetime(2026, 12, 8, tzinfo=UTC)
HELD = "9999000000000002"
RUN = RunRecord(
    run_id=uuid.UUID(int=7),
    operator_id="operator_01",
    source="batch",
    batch_id=uuid.UUID(int=8),
    max_items=None,
    first_processing_day=False,
    status="running",
    status_reason=None,
    settings_version=1,
    report_run_id=None,
    execution_status=None,
    persistence_status=None,
    counts=None,
    submitted_at=NOW,
    started_at=NOW,
    ended_at=None,
)


@pytest.fixture
def store(monkeypatch):
    batch = Mock()
    batch.take_items_for_run.return_value = [HELD]
    batch.release_run_items.return_value = []
    monkeypatch.setattr(run_execution, "batch_store", batch)
    runs = Mock()
    runs.get_run.return_value = RUN
    runs.interrupted_runs.return_value = [RUN]
    monkeypatch.setattr(run_execution, "run_store", runs)
    monkeypatch.setattr(
        run_execution,
        "settings_store",
        Mock(**{"read_settings.return_value": Mock(max_attempts=3)}),
    )
    registry = Mock()
    registry.get_operator.return_value = SimpleNamespace(
        slot=1, display_name="Operator", legacy_table="OPERATOR_1"
    )
    monkeypatch.setattr(run_execution, "operator_registry", registry)
    database = Mock()
    database.transaction.side_effect = lambda: nullcontext(Mock())
    return SimpleNamespace(batch=batch, database=database, runs=runs)


def _prepared():
    return run_execution.PreparedRun(RUN, 1, "Operator", "OPERATOR_1", "", "", (HELD,))


def test_switch_off_calls_the_store_as_before(store, monkeypatch):
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    run_execution.prepare_runs(store.database, Mock(), [RUN.run_id])
    run_execution.finish_run(
        store.database,
        _prepared(),
        outcome={"status": "needs_review"},
        customer_outcomes={HELD: "error"},
        report_run_id=None,
    )
    run_execution.recover_interrupted_runs(store.database)
    assert "settlement" not in store.batch.take_items_for_run.call_args.kwargs
    assert "settlement" not in store.batch.record_run_results.call_args.kwargs
    assert store.batch.release_run_items.call_args.kwargs == {}
    store.batch.publish_holds.assert_not_called()
    store.batch.require_settlement_schema.assert_not_called()


def test_enabled_worker_fences_selection_results_and_recovery(store, monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    run_execution.prepare_runs(store.database, Mock(), [RUN.run_id])
    assert store.batch.take_items_for_run.call_args.kwargs["settlement"] is True
    run_execution.finish_run(
        store.database,
        _prepared(),
        outcome={"status": "needs_review"},
        customer_outcomes={HELD: "unverified"},
        report_run_id=None,
        holds={HELD: "unverified_hold"},
    )
    assert store.batch.record_run_results.call_args.kwargs["settlement"] is True
    assert store.batch.publish_holds.call_args.kwargs == {
        "operator_id": RUN.operator_id,
        "run_id": RUN.run_id,
        "batch_id": RUN.batch_id,
        "holds": {HELD: "unverified_hold"},
    }
    run_execution.recover_interrupted_runs(store.database)
    assert store.batch.release_run_items.call_args.kwargs == {"settlement": True}
    assert store.batch.require_settlement_schema.call_count == 3


def test_enabled_worker_refuses_without_the_migration(store, monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    store.batch.require_settlement_schema.side_effect = RuntimeError("missing 007")
    with pytest.raises(RuntimeError):
        run_execution.prepare_runs(store.database, Mock(), [RUN.run_id])
    store.batch.take_items_for_run.assert_not_called()


def test_worker_customer_results_follow_the_switch(monkeypatch):
    rows = [SimpleNamespace(nik=HELD, status="error")]
    reporter = Mock(rows=rows)
    reporter.settlement_batch_results.return_value = (
        {HELD: "unverified"},
        {HELD: "unverified_hold"},
    )
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    assert api_worker._customer_results(reporter) == ({HELD: "error"}, None)
    reporter.settlement_batch_results.assert_not_called()
    assert api_worker._customer_results(None) == ({}, None)
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    assert api_worker._customer_results(reporter) == (
        {HELD: "unverified"},
        {HELD: "unverified_hold"},
    )


def test_enabled_worker_prepares_database_queue_runs(store, monkeypatch):
    """DEC-091 replaced the refusal: the run is fenced in the worker, not refused."""
    from dataclasses import replace

    queue_run = replace(RUN, source="database_queue", batch_id=None)
    store_runs = store.runs
    store_runs.get_run.return_value = queue_run
    cipher = Mock(**{"decrypt.return_value": "synthetic"})
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    _settings, prepared = run_execution.prepare_runs(
        store.database, cipher, [queue_run.run_id]
    )
    assert [(item.run.source, item.customer_numbers) for item in prepared] == [
        ("database_queue", ())
    ]
    store.batch.take_items_for_run.assert_not_called()
    store.batch.require_settlement_schema.assert_called_once()
    # Switch off: database-queue runs prepare exactly as before.
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    _settings, prepared = run_execution.prepare_runs(
        store.database, cipher, [queue_run.run_id]
    )
    assert [item.run.source for item in prepared] == ["database_queue"]
    store.batch.require_settlement_schema.assert_called_once()
    # Switch on without the migration: still refused before any login.
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    store.batch.require_settlement_schema.side_effect = RuntimeError("missing 007")
    with pytest.raises(RuntimeError, match="007"):
        run_execution.prepare_runs(store.database, cipher, [queue_run.run_id])


def test_enabled_worker_refuses_an_unknown_source(store, monkeypatch):
    """Fail closed: a source the Rekap fence does not cover never reaches a login."""
    from dataclasses import replace

    other = replace(RUN, source="future_source", batch_id=None)
    run_execution.run_store.get_run.return_value = other
    cipher = Mock(**{"decrypt.return_value": "synthetic"})
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    with pytest.raises(run_execution.SettlementSourceUnsupportedError):
        run_execution.prepare_runs(store.database, cipher, [other.run_id])
    store.batch.take_items_for_run.assert_not_called()
    cipher.decrypt.assert_not_called()
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    _settings, prepared = run_execution.prepare_runs(
        store.database, cipher, [other.run_id]
    )
    assert [item.run.source for item in prepared] == ["future_source"]


# --- P0: the preparation error's name ---------------------------------------------------


def test_a_preparation_failure_keeps_the_error_name_on_each_running_run(store) -> None:
    other = uuid.UUID(int=9)
    store_runs = store.runs
    store_runs.get_run.side_effect = lambda _cursor, run_id, **_: (
        RUN if run_id == RUN.run_id else None
    )
    recorded = run_execution.record_preparation_failure(
        store.database, [RUN.run_id, other], "SettlementSourceUnsupportedError"
    )
    assert recorded == [RUN.run_id]
    store_runs.finish_run.assert_called_once()
    call = store_runs.finish_run.call_args
    assert call.args[1] == RUN.run_id
    assert call.kwargs == {
        "status": "needs_review",
        "status_reason": "preparation_failed:SettlementSourceUnsupportedError",
    }
    # Nothing ran, so no batch item is released or changed.
    store.batch.release_run_items.assert_not_called()


def test_a_finished_run_is_not_changed_by_a_preparation_failure(store) -> None:
    store.runs.get_run.return_value = replace(RUN, status="needs_review")
    assert (
        run_execution.record_preparation_failure(
            store.database, [RUN.run_id], "RuntimeError"
        )
        == []
    )
    store.runs.finish_run.assert_not_called()


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("RuntimeError", "preparation_failed:RuntimeError"),
        ("not a name", "preparation_failed:Error"),
        ("X" * 101, "preparation_failed:Error"),
    ],
)
def test_only_a_class_name_becomes_part_of_the_reason(name, reason) -> None:
    assert run_execution.preparation_failure_reason(name) == reason
