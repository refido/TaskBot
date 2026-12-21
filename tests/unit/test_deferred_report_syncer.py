"""Exercise the run's configured journal callbacks and the lease probe."""

from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.controllers import run_execution
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer
from src.reporting.report_files.models import TransactionRow
from src.shared.transaction_outcome import SALE_UNCONFIRMED

OPERATOR = "fixture"
STARTED = "2026-01-01T00:00:00+00:00"


@pytest.fixture
def delivery(monkeypatch, tmp_path):
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "1")
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    monkeypatch.setattr(run_execution, "recovery_directory", lambda: tmp_path)
    config = DatabaseConfig("synthetic", 1, "synthetic", "fixture", "")
    targets = OperatorTargets(
        (OperatorTarget("OPERATOR_1", "Fixture", operator_id=OPERATOR),)
    )
    manager = SimpleNamespace(config=config, targets=targets)
    monkeypatch.setattr(
        report_syncer.OperatorDatabaseManager,
        "from_env",
        Mock(return_value=manager),
    )
    reporter = SimpleNamespace(
        jsonl_path=tmp_path / "items.jsonl",
        operator_id=OPERATOR,
        configure_quota_journal=Mock(),
    )
    return reporter, config


def stage_hold(syncer, callbacks, customer):
    callbacks["begin"](customer, STARTED, "fixture")
    event = syncer.shadow_active_event_id()
    callbacks["stage"](
        TransactionRow(customer, "error", error_label=SALE_UNCONFIRMED), "fixture"
    )
    return event


def test_two_reported_deferrals_finalize_and_fence_other_runs(delivery, monkeypatch):
    reporter, config = delivery
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.prepare_delivery(reporter)
        callbacks = reporter.configure_quota_journal.call_args.kwargs
        first = stage_hold(syncer, callbacks, "synthetic-first")
        syncer.defer(first)
        with pytest.raises(RuntimeError, match="already has a deferred quota event"):
            callbacks["begin"]("synthetic-first", STARTED, "fixture")
        second = stage_hold(syncer, callbacks, "synthetic-second")
        syncer.defer(second)
        assert syncer.list_deferred() == (first, second)
        assert syncer.shadow_active_event_id() is None
        callbacks["check"]()

    for enabled in ("0", "1"):
        monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", enabled)
        assert not run_execution.journal_lease_free(config, "OPERATOR_1", OPERATOR)
        with (
            closing(report_syncer.DatabaseReportSyncer()) as next_run,
            pytest.raises(RuntimeError, match="no recorded outcome"),
        ):
            next_run.prepare_delivery(reporter)


def test_unexpected_extra_hold_cannot_pass_finalization_or_start_next(delivery):
    reporter, _ = delivery
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.prepare_delivery(reporter)
        callbacks = reporter.configure_quota_journal.call_args.kwargs
        first = stage_hold(syncer, callbacks, "synthetic-first")
        syncer.defer(first)
        callbacks["begin"]("synthetic-second", STARTED, "fixture")
        extra = syncer.shadow_active_event_id()
        with pytest.raises(ValueError, match="documented receipt hold"):
            syncer.defer(extra)
        # Simulate a hold written without the run's report callback.
        syncer._journal.defer(extra)
        with pytest.raises(RuntimeError, match="no recorded outcome"):
            callbacks["check"]()
        with pytest.raises(RuntimeError, match="no recorded outcome"):
            callbacks["begin"]("synthetic-next", STARTED, "fixture")


def test_missing_expected_hold_cannot_pass_finalization(delivery):
    reporter, _ = delivery
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.prepare_delivery(reporter)
        callbacks = reporter.configure_quota_journal.call_args.kwargs
        event = stage_hold(syncer, callbacks, "synthetic")
        syncer.defer(event)
        syncer._journal.reconcile(event, confirmed_at=None)
        with pytest.raises(RuntimeError, match="expected quota holds"):
            callbacks["check"]()


SOLD = "2026-01-01T00:05:00+00:00"
OTHER_TIME = "2026-01-01T00:06:00+00:00"


def failing_delivery(*_):
    raise ConnectionError("synthetic delivery failure")


def test_stray_undeferred_checkpoint_cannot_pass_finalization(delivery):
    reporter, _ = delivery
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.prepare_delivery(reporter)
        callbacks = reporter.configure_quota_journal.call_args.kwargs
        first = stage_hold(syncer, callbacks, "synthetic-first")
        syncer.defer(first)
        callbacks["begin"]("synthetic-second", STARTED, "fixture")
        stray = syncer.shadow_active_event_id()
        with pytest.raises(RuntimeError, match="no recorded outcome") as raised:
            callbacks["check"]()
        assert stray in str(raised.value)
        assert first not in str(raised.value)


def test_hold_deferred_without_the_report_callback_cannot_pass_finalization(
    delivery,
):
    reporter, _ = delivery
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.prepare_delivery(reporter)
        callbacks = reporter.configure_quota_journal.call_args.kwargs
        awaiting = stage_hold(syncer, callbacks, "synthetic")
        # The journal accepts it, but the syncer never documented the deferral.
        syncer._journal.defer(awaiting)
        with pytest.raises(RuntimeError, match="no recorded outcome") as raised:
            callbacks["check"]()
        assert awaiting in str(raised.value)


def test_failed_deferred_delivery_names_the_pending_event(delivery, monkeypatch):
    reporter, _ = delivery
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.prepare_delivery(reporter)
        callbacks = reporter.configure_quota_journal.call_args.kwargs
        first = stage_hold(syncer, callbacks, "synthetic-first")
        syncer.defer(first)
        second = stage_hold(syncer, callbacks, "synthetic-second")
        syncer.defer(second)
        delivered = []
        monkeypatch.setattr(syncer, "_deliver_event", failing_delivery)
        with pytest.raises(ConnectionError):
            syncer.resolve_deferred(first, confirmed_at=SOLD)
        assert syncer.list_deferred() == (first, second)
        for step in (
            callbacks["check"],
            lambda: callbacks["begin"]("synthetic-next", STARTED, "fixture"),
        ):
            with pytest.raises(RuntimeError, match="pending delivery") as raised:
                step()
            assert first in str(raised.value)
            assert second not in str(raised.value)

        monkeypatch.setattr(
            syncer, "_deliver_event", lambda *event: delivered.append(event)
        )
        syncer.resolve_deferred(first, confirmed_at=SOLD)
        assert [event[0] for event in delivered] == [first]
        assert syncer.list_deferred() == (second,)
        callbacks["check"]()


def test_resolve_retry_with_a_different_time_conflicts(delivery, monkeypatch):
    reporter, _ = delivery
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.prepare_delivery(reporter)
        callbacks = reporter.configure_quota_journal.call_args.kwargs
        event = stage_hold(syncer, callbacks, "synthetic")
        syncer.defer(event)
        monkeypatch.setattr(syncer, "_deliver_event", failing_delivery)
        with pytest.raises(ConnectionError):
            syncer.resolve_deferred(event, confirmed_at=SOLD)
        delivered = []
        monkeypatch.setattr(
            syncer, "_deliver_event", lambda *event: delivered.append(event)
        )
        for outcome in (OTHER_TIME, None):
            with pytest.raises(ValueError, match="conflicts with the recorded outcome"):
                syncer.resolve_deferred(event, confirmed_at=outcome)
        assert delivered == []
        syncer.resolve_deferred(event, confirmed_at=SOLD)
        assert delivered[0][0] == event
        assert delivered[0][2]["finished_at"] == SOLD
