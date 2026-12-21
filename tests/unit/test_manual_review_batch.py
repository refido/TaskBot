import json
import subprocess
import sys
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import pytest

import api_worker
from src.controllers.run_execution import journal_lease_free
from src.database.app_store import batch_store
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.shared.transaction_outcome import SALE_UNCONFIRMED

OPERATOR = "operator_01"
TABLE = "OPERATOR_1"
CUSTOMER = "synthetic"
START = "2026-01-01T00:00:00+00:00"


def test_unconfirmed_batch_outcome_preserves_retry_budget():
    cursor = Mock()
    cursor.fetchall.side_effect = [[(1, CUSTOMER, 2)], []]
    batch_id, run_id = uuid4(), uuid4()

    batch_store.record_run_results(
        cursor, batch_id, run_id, {CUSTOMER: SALE_UNCONFIRMED}, max_attempts=3
    )

    update = cursor.execute.call_args_list[1].args
    assert update[1] == ("pending", 2, SALE_UNCONFIRMED, str(batch_id), 1)


@pytest.mark.parametrize("confirmed", [True, False])
def test_batch_settlement_targets_only_the_original_unfinished_item(
    monkeypatch, confirmed
):
    cursor = Mock(rowcount=1)
    finish, refresh = Mock(return_value=False), Mock()
    monkeypatch.setattr(batch_store, "finish_if_done", finish)
    monkeypatch.setattr(batch_store, "refresh_counts", refresh)
    batch_id, run_id = uuid4(), uuid4()

    batch_store.settle_review_item(
        cursor, batch_id, run_id, CUSTOMER, confirmed=confirmed
    )

    sql, params = cursor.execute.call_args.args
    assert "last_run_id = %s AND customer_number = %s" in sql
    assert "state IN ('pending', 'in_run')" in sql
    assert "THEN 'completed' WHEN outcome = %s THEN NULL ELSE outcome END" in sql
    expected = ("done", 1, True) if confirmed else ("pending", 0, False)
    assert params == (*expected, SALE_UNCONFIRMED, str(batch_id), str(run_id), CUSTOMER)
    assert finish.call_args_list == ([call(cursor, batch_id)] if confirmed else [])
    refresh.assert_called_once_with(cursor, batch_id)

    cursor.rowcount = 0
    batch_store.settle_review_item(
        cursor, batch_id, run_id, CUSTOMER, confirmed=confirmed
    )
    assert finish.call_args_list == ([call(cursor, batch_id)] if confirmed else [])
    refresh.assert_called_once_with(cursor, batch_id)


def test_no_sale_releases_the_original_review_batch(tmp_path, monkeypatch):
    destination = ("synthetic", 1, "synthetic", TABLE, OPERATOR)
    settle = Mock()
    with (
        closing(
            QuotaJournal(tmp_path, destination, OPERATOR, allow_deferrals=True)
        ) as journal,
        closing(report_syncer.DatabaseReportSyncer()) as syncer,
    ):
        monkeypatch.setattr(syncer, "_require_journal", lambda: journal)
        monkeypatch.setattr(syncer, "settle_review_batch", settle)
        api_run_id = str(uuid4())
        journal.begin(CUSTOMER, START, "synthetic-report", api_run_id=api_run_id)
        event_id = journal.active_id
        assert event_id is not None
        journal.defer(event_id)
        syncer.dismiss_review_batch(event_id)
        settle.assert_called_once_with(
            journal.open_item(event_id), source="synthetic-report", confirmed=False
        )
        assert settle.call_args.args[0]["api_run_id"] == api_run_id


@pytest.mark.parametrize("deferrals", [True, False])
def test_worker_preserves_review_outcome_only_in_mode_one(deferrals):
    rows = [
        SimpleNamespace(nik="held", status="error", error_label=SALE_UNCONFIRMED),
        SimpleNamespace(nik="technical", status="error", error_label="other"),
        SimpleNamespace(nik="ordinary", status="completed", error_label=""),
    ]
    assert api_worker._customer_outcomes(rows, deferrals=deferrals) == {
        "held": SALE_UNCONFIRMED if deferrals else "error",
        "technical": "error",
        "ordinary": "completed",
    }


def test_claim_fences_the_checkpoint_before_deferral(tmp_path, monkeypatch):
    config = DatabaseConfig("synthetic", 1, "synthetic", "fixture", "")
    destination = (config.host, config.port, config.name, TABLE, OPERATOR)
    monkeypatch.setattr(
        "src.controllers.run_execution.recovery_directory", lambda: tmp_path
    )
    with closing(
        QuotaJournal(tmp_path, destination, OPERATOR, allow_deferrals=True)
    ) as journal:
        journal.begin(CUSTOMER, START, "synthetic-report")

    assert not journal_lease_free(config, TABLE, OPERATOR)


@pytest.mark.parametrize("mode", ["0", "1"])
def test_missing_quota_configuration_keeps_the_operator_fenced(
    tmp_path, monkeypatch, mode
):
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", mode)
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    destination = ("synthetic", 1, "synthetic", TABLE, OPERATOR)
    with closing(
        QuotaJournal(tmp_path, destination, OPERATOR, allow_deferrals=True)
    ) as journal:
        journal.begin(CUSTOMER, START, "synthetic-report")
        journal.defer(journal.active_id)

    reporter = SimpleNamespace(
        jsonl_path=tmp_path / "unused.jsonl", operator_id=OPERATOR
    )
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        monkeypatch.setattr(syncer, "_get_manager", lambda _: None)
        with pytest.raises(RuntimeError, match="recover_quota operator_01 list"):
            syncer.prepare_delivery(reporter)

    reporter.operator_id = "operator_02"
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        monkeypatch.setattr(syncer, "_get_manager", lambda _: None)
        assert syncer.prepare_delivery(reporter) is False


def test_switching_off_deferrals_fences_pending_delivery(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "0")
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    config = DatabaseConfig("synthetic", 1, "synthetic", "fixture", "")
    destination = (config.host, config.port, config.name, TABLE, OPERATOR)
    manager = SimpleNamespace(
        config=config,
        targets=OperatorTargets(
            (OperatorTarget(TABLE, "Fixture", operator_id=OPERATOR),)
        ),
    )
    with closing(
        QuotaJournal(tmp_path, destination, OPERATOR, allow_deferrals=True)
    ) as journal:
        journal.begin(CUSTOMER, START, "synthetic-report")
        journal.reconcile(journal.active_id, confirmed_at=START)
    reporter = SimpleNamespace(
        jsonl_path=tmp_path / "unused.jsonl", operator_id=OPERATOR
    )
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer._manager = manager
        delivery = Mock()
        monkeypatch.setattr(syncer, "_deliver_event", delivery)
        with pytest.raises(RuntimeError, match="recover_quota operator_01 list"):
            syncer.prepare_delivery(reporter)
        delivery.assert_not_called()


@pytest.mark.parametrize(
    "journal_file", [False, True], ids=["empty-folder", "unreadable-file"]
)
def test_mode_zero_ignores_unreadable_foreign_journal_without_quota_delivery(
    tmp_path, monkeypatch, journal_file
):
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "0")
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    foreign = tmp_path / ("a" * 64)
    foreign.mkdir()
    if journal_file:
        (foreign / "pending.sqlite3").write_bytes(b"invalid journal")
    reporter = SimpleNamespace(
        jsonl_path=tmp_path / "unused.jsonl", operator_id="operator_02"
    )
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        monkeypatch.setattr(syncer, "_get_manager", lambda _: None)
        assert syncer.prepare_delivery(reporter) is False


def test_report_and_checkpoint_survive_process_exit_before_defer(tmp_path):
    script = """
import os
import sys
from pathlib import Path

from src.database.quota_delivery.quota_journal import QuotaJournal
from src.reporting.transaction_report_coordinator import TransactionReporter

root = Path(sys.argv[1])
report = TransactionReporter(out_dir=str(root / 'snapshot'), operator='operator_01')
journal = QuotaJournal(root / 'journal', ('synthetic', 1, 'synthetic', 'OPERATOR_1', 'operator_01'),
                       'operator_01', allow_deferrals=True)
report.configure_quota_journal(begin=journal.begin, confirm=journal.confirm,
                               stage=lambda *_: None, check=lambda: None)
started = report.start_item('synthetic')
try:
    raise RuntimeError('Transaction outcome unconfirmed: confirmation_timeout')
except RuntimeError as exc:
    report.error('synthetic', started, exc=exc, unconfirmed_sale=True)
os._exit(73)
"""
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path)], check=False)
    assert result.returncode == 73
    (report,) = (tmp_path / "snapshot").rglob("items.jsonl")
    row = json.loads(report.read_text(encoding="utf-8"))
    assert row["error_label"] == SALE_UNCONFIRMED
    destination = ("synthetic", 1, "synthetic", TABLE, OPERATOR)
    with closing(QuotaJournal(tmp_path / "journal", destination, OPERATOR)) as journal:
        assert len(journal.review_event_ids()) == 1
        assert not journal.deferred_event_ids()
        with pytest.raises(RuntimeError, match="no recorded outcome"):
            journal.require_resolved()
