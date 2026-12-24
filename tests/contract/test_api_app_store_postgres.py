"""The operator API's database side on a disposable PostgreSQL database (API Q8).

Runs only with `TASKBOT_QUOTA_TEST_DB` set to a `taskbot_quota_test_` database on the local
test cluster (port 55432). Every value is synthetic: operator labels such as `operator_01`,
`first.operator@example.com` and made-up 16-digit numbers starting with 9999. The schema
file `db_query/migrations/004-taskbot-app.sql` is applied and undone for every test.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import threading
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, closing, nullcontext
from dataclasses import replace
from datetime import UTC, date, datetime
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from urllib.parse import urlencode

import psycopg2
import pytest

import api_worker
from api_worker import _run_accounts
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.controllers import (
    ConflictError,
    ControllerContext,
    InvalidInputError,
    NotFoundError,
    PreconditionFailedError,
    batches,
    operators,
    run_execution,
    runs,
    settings,
    worker_ownership,
)
from src.database.app_store import (
    batch_store,
    operator_registry,
    run_store,
    settings_store,
)
from src.database.app_store.connection import AppDatabase
from src.database.customer_selection_preview import OutsideSales
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.database.quota_delivery import report_syncer
from src.shared.credential_cipher import CredentialCipher, generate_key
from src.shared.settings import AccountSettings, AppSettings
from src.shared.transaction_outcome import SALE_UNCONFIRMED

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "db_query" / "migrations" / "004-taskbot-app.sql"
UNDO = ROOT / "db_query" / "migrations" / "004-taskbot-app.undo.sql"


def number(index: int) -> str:
    return f"9999{index:012d}"


def _connect(database: str) -> Any:
    return psycopg2.connect(
        host="127.0.0.1", port=55432, dbname=database, connect_timeout=3
    )


def _run_script(database: str, path: Path) -> None:
    with closing(_connect(database)) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute(path.read_text(encoding="utf-8"))


@pytest.fixture
def context(tmp_path: Path) -> Iterator[ControllerContext]:
    database = os.getenv("TASKBOT_QUOTA_TEST_DB")
    if not database:
        pytest.skip(
            "Set TASKBOT_QUOTA_TEST_DB to opt in to the isolated PostgreSQL tests"
        )
    if not database.startswith("taskbot_quota_test_"):
        pytest.fail("Expected a disposable taskbot_quota_test_ database")
    with closing(_connect(database)) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_setting('cluster_name'), current_database()")
            assert cursor.fetchone() == ("taskbot_phase1", database)
            cursor.execute("DROP SCHEMA IF EXISTS taskbot_app CASCADE")
            for table in ("OPERATOR_1", "OPERATOR_2"):
                cursor.execute(f'DROP TABLE IF EXISTS public."{table}"')
                cursor.execute(OperatorDatabaseManager._create_table_sql(table))
    _run_script(database, SCHEMA)
    yield ControllerContext(
        database=AppDatabase(lambda: _connect(database)),
        cipher=CredentialCipher(generate_key()),
        reports_root=tmp_path / "reports",
    )
    _run_script(database, UNDO)
    with (
        closing(_connect(database)) as connection,
        connection,
        connection.cursor() as cursor,
    ):
        # The settlement and recovery files that use this fixture add receipts.
        cursor.execute(
            'DROP TABLE IF EXISTS public."OPERATOR_1", public."OPERATOR_2", '
            "public.taskbot_quota_receipts"
        )


def add_operator(context: ControllerContext, operator_id: str = "operator_01") -> None:
    operators.create_operator(
        context,
        operator_id=operator_id,
        display_name="First Operator",
        email="first.operator@example.com",
        pin="123456",
    )


def existing_customer(
    context: ControllerContext, value: str, table: str = "OPERATOR_2"
) -> None:
    with context.transaction() as cursor:
        cursor.execute(
            f'INSERT INTO public."{table}" ("NIK", "OPERATOR") VALUES (%s, %s)',
            (int(value), "Second Operator"),
        )


# --- Schema -------------------------------------------------------------------------------


def test_schema_undo_and_reapply(context: ControllerContext) -> None:
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    _run_script(database, UNDO)
    with context.transaction() as cursor:
        cursor.execute("SELECT to_regnamespace('taskbot_app') IS NULL")
        assert cursor.fetchone() == (True,)
        cursor.execute('SELECT count(*) FROM public."OPERATOR_1"')
        assert cursor.fetchone() == (0,)
    _run_script(database, SCHEMA)
    assert settings.get_settings(context).version == 1


# --- Settings -----------------------------------------------------------------------------


def test_settings_change_needs_the_current_version(context: ControllerContext) -> None:
    first = settings.get_settings(context)
    assert (first.url_application, first.mask_nik, first.max_batch_size) == (
        "https://your-app.example",
        True,
        50_000,
    )
    changed = settings.update_settings(
        context,
        {"url_application": "http://127.0.0.1:8001", "max_concurrent_accounts": 2},
        expected_version=1,
    )
    assert (changed.version, changed.max_concurrent_accounts) == (2, 2)
    with pytest.raises(PreconditionFailedError):
        settings.update_settings(context, {"headless": False}, expected_version=1)
    with pytest.raises(InvalidInputError) as invalid:
        settings.update_settings(
            context, {"url_application": "http://shop.example"}, expected_version=2
        )
    assert invalid.value.items == [
        {"field": "url_application", "reason": "https_required"}
    ]
    history = settings.settings_history(context, limit=5)
    assert history[0]["version"] == 2
    changes = history[0]["changes"]
    assert isinstance(changes, dict)
    assert changes["max_concurrent_accounts"] == {"old": None, "new": 2}


# --- Operators and credentials ------------------------------------------------------------


def test_operator_registry_and_encrypted_credentials(
    context: ControllerContext,
) -> None:
    add_operator(context)
    second = operators.create_operator(
        context, operator_id="operator_02", display_name="Second Operator"
    )
    assert second.legacy_table == "OPERATOR_2"
    assert not second.has_credentials
    record = operators.get_operator(context, "OPERATOR_01")
    assert (record.operator_id, record.legacy_table, record.has_credentials) == (
        "operator_01",
        "OPERATOR_1",
        True,
    )
    with context.transaction() as cursor:
        stored = operator_registry.read_credentials(cursor, "operator_01")
    assert stored is not None
    assert b"first.operator@example.com" not in stored.email_ciphertext
    assert context.require_cipher().decrypt(stored.email_ciphertext) == (
        "first.operator@example.com"
    )
    with pytest.raises(ConflictError):
        operators.update_operator(context, "operator_02", legacy_table="OPERATOR_1")
    assert operators.delete_operator(context, "operator_02") == "deleted"
    with pytest.raises(NotFoundError):
        operators.get_operator(context, "operator_02")


# --- Batch intake -------------------------------------------------------------------------


def test_intake_skips_every_entry_that_cannot_or_need_not_run(
    context: ControllerContext,
) -> None:
    add_operator(context)
    existing_customer(context, number(3))
    batches.create_batch(
        context, "operator_01", number(4), idempotency_key="other-batch-1"
    )
    raw = ",".join(
        [
            number(1),
            "",  # empty
            " " + number(2),  # not trimmed
            number(5)[:-1],  # 15 digits
            number(5) + "0",  # 17 digits
            "999900000000000١",  # an Arabic-Indic digit is not ASCII
            number(1),  # duplicate
            number(3),  # in OPERATOR_2
            number(4),  # queued in the other batch
            number(6),
        ]
    )
    result = batches.create_batch(
        context, "operator_01", raw, idempotency_key="intake-test-1"
    )
    assert result.created
    batch = result.batch
    assert (batch.total_count, batch.pending_count, batch.status) == (10, 2, "open")
    assert batch.counts["skip_reasons"] == {
        "already_in_database": 1,
        "already_queued": 1,
        "duplicate_in_batch": 1,
        "empty": 1,
        "invalid_format": 4,
    }
    items = batches.list_items(
        context, batch.batch_id, state=None, skip_reason=None, limit=100, offset=0
    )
    assert [item.customer_number for item in items if item.state == "pending"] == [
        "999900****000001",
        "999900****000006",
    ]
    with context.transaction() as cursor:
        cursor.execute(
            "SELECT count(*) FROM taskbot_app.batch_item WHERE batch_id = %s "
            "AND skip_reason IN ('invalid_format', 'empty') AND customer_number IS NOT NULL",
            (str(batch.batch_id),),
        )
        assert cursor.fetchone() == (0,)


def test_intake_is_idempotent_and_serialized(context: ControllerContext) -> None:
    add_operator(context)
    raw = ",".join(number(index) for index in range(1, 6))
    results: list[Any] = []

    def submit() -> None:
        try:
            results.append(
                batches.create_batch(
                    context, "operator_01", raw, idempotency_key="same-key-1"
                )
            )
        except Exception as exc:  # noqa: BLE001 - collected for the assertion below.
            results.append(exc)

    threads = [threading.Thread(target=submit) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert all(not isinstance(result, Exception) for result in results)
    assert len({result.batch.batch_id for result in results}) == 1
    assert sum(result.created for result in results) == 1
    with pytest.raises(ConflictError) as conflict:
        batches.create_batch(
            context, "operator_01", raw + "," + number(9), idempotency_key="same-key-1"
        )
    assert conflict.value.code == "idempotency_key_reused"


def test_failed_intake_stores_nothing(
    context: ControllerContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_operator(context)

    def broken_refresh(*_: object) -> None:
        raise RuntimeError("simulated failure after the batch row")

    monkeypatch.setattr(batch_store, "refresh_counts", broken_refresh)
    with pytest.raises(RuntimeError):
        batches.create_batch(
            context, "operator_01", number(1), idempotency_key="broken-key-1"
        )
    with context.transaction() as cursor:
        cursor.execute(
            "SELECT (SELECT count(*) FROM taskbot_app.customer_batch), "
            "(SELECT count(*) FROM taskbot_app.batch_item)"
        )
        assert cursor.fetchone() == (0, 0)


def test_intake_limit_is_the_setting(context: ControllerContext) -> None:
    add_operator(context)
    raw = ",".join(number(index) for index in range(1, 50_001))
    batch = batches.create_batch(
        context, "operator_01", raw, idempotency_key="large-list-1"
    ).batch
    assert (batch.total_count, batch.pending_count) == (50_000, 50_000)
    with pytest.raises(InvalidInputError) as too_many:
        batches.create_batch(
            context,
            "operator_01",
            raw + "," + number(50_001),
            idempotency_key="large-list-2",
        )
    assert too_many.value.code == "too_many_entries"


# --- Runs and the worker's batch steps ----------------------------------------------------


def test_run_queue_claims_oldest_first_and_one_per_operator(
    context: ControllerContext,
) -> None:
    add_operator(context, "operator_01")
    operators.create_operator(
        context,
        operator_id="operator_02",
        display_name="Second Operator",
        email="b@example.com",
        pin="654321",
    )
    first = batches.create_batch(
        context, "operator_01", number(1), idempotency_key="claim-batch-1"
    ).batch
    second = batches.create_batch(
        context, "operator_02", number(2), idempotency_key="claim-batch-2"
    ).batch
    run_one, created = runs.create_run(
        context,
        "operator_01",
        source="batch",
        batch_id=first.batch_id,
        max_items=None,
        first_processing_day=False,
        idempotency_key="claim-run-1",
    )
    assert created and run_one.status == "queued"
    replay, created_again = runs.create_run(
        context,
        "operator_01",
        source="batch",
        batch_id=first.batch_id,
        max_items=None,
        first_processing_day=False,
        idempotency_key="claim-run-1",
    )
    assert replay.run_id == run_one.run_id and not created_again
    with pytest.raises(ConflictError) as in_use:
        runs.create_run(
            context,
            "operator_01",
            source="batch",
            batch_id=first.batch_id,
            max_items=None,
            first_processing_day=False,
            idempotency_key="claim-run-x",
        )
    assert in_use.value.code == "batch_in_use"
    run_two, _ = runs.create_run(
        context,
        "operator_02",
        source="batch",
        batch_id=second.batch_id,
        max_items=None,
        first_processing_day=False,
        idempotency_key="claim-run-2",
    )
    with context.transaction() as cursor:
        claimed = run_store.claim_next(cursor, settings_version=1)
    assert claimed is not None and claimed.run_id == run_one.run_id
    with context.transaction() as cursor:
        claimed_next = run_store.claim_next(cursor, settings_version=1)
        assert claimed_next is not None and claimed_next.run_id == run_two.run_id
        assert run_store.claim_next(cursor, settings_version=1) is None
    with pytest.raises(ConflictError):
        runs.cancel_run(context, run_one.run_id)
    with pytest.raises(ConflictError) as disabled:
        runs.create_run(
            context,
            "operator_01",
            source="database_queue",
            batch_id=None,
            max_items=None,
            first_processing_day=False,
            idempotency_key="claim-run-3",
        )
    assert disabled.value.code == "database_queue_disabled"


def test_run_without_credentials_is_refused(context: ControllerContext) -> None:
    operators.create_operator(
        context, operator_id="operator_01", display_name="First Operator"
    )
    batch = batches.create_batch(
        context, "operator_01", number(1), idempotency_key="nocred-batch"
    ).batch
    with pytest.raises(ConflictError) as refused:
        runs.create_run(
            context,
            "operator_01",
            source="batch",
            batch_id=batch.batch_id,
            max_items=None,
            first_processing_day=False,
            idempotency_key="nocred-run-1",
        )
    assert refused.value.code == "operator_without_credentials"


def test_batch_outcomes_retries_and_finishing(context: ControllerContext) -> None:
    add_operator(context)
    raw = ",".join(number(index) for index in range(1, 6))
    batch = batches.create_batch(
        context, "operator_01", raw, idempotency_key="outcome-batch"
    ).batch
    existing_customer(
        context, number(2), table="OPERATOR_1"
    )  # gained a row after intake
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        taken = batch_store.take_items_for_run(
            cursor,
            batch.batch_id,
            run_id,
            max_items=3,
            already_in_database=lambda values: batch_store.existing_in_operator_tables(
                cursor, ["OPERATOR_1", "OPERATOR_2"], values
            ),
        )
    assert taken == [number(1), number(3), number(4)]
    with context.transaction() as cursor:
        batch_store.record_run_results(
            cursor,
            batch.batch_id,
            run_id,
            {number(1): "completed", number(3): "error"},  # number(4) never reached
            max_attempts=3,
        )
        state = batch_store.get_batch(cursor, batch.batch_id)
    assert state is not None
    assert state.counts["outcomes"] == {"completed": 1}
    assert state.counts["skip_reasons"] == {"already_in_database": 1}
    assert (
        state.pending_count == 3
    )  # number(3) retried, number(4) and number(5) waiting

    for attempt in range(2):  # number(3) fails twice more: the third attempt ends it
        retry_run = uuid.uuid4()
        with context.transaction() as cursor:
            taken = batch_store.take_items_for_run(
                cursor,
                batch.batch_id,
                retry_run,
                max_items=None,
                already_in_database=lambda values: set(),
            )
            batch_store.record_run_results(
                cursor,
                batch.batch_id,
                retry_run,
                {
                    value: ("error" if value == number(3) else "completed")
                    for value in taken
                },
                max_attempts=3,
            )
        assert number(3) in taken, attempt
    with context.transaction() as cursor:
        assert batch_store.finish_if_done(cursor, batch.batch_id)
        finished = batch_store.get_batch(cursor, batch.batch_id)
        cursor.execute("SELECT count(*) FROM taskbot_app.batch_item")
        assert cursor.fetchone() == (0,)
    assert finished is not None and finished.status == "finished"
    assert finished.counts["outcomes"] == {"completed": 3, "error": 1}

    with context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.customer_batch SET finished_at = now() - interval '91 days'"
        )
        assert batch_store.apply_retention(cursor, retention_days=90) == {
            "expired": 0,
            "deleted": 1,
        }


def test_interrupted_run_releases_its_items(context: ControllerContext) -> None:
    add_operator(context)
    batch = batches.create_batch(
        context, "operator_01", number(1), idempotency_key="release-batch"
    ).batch
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        batch_store.take_items_for_run(
            cursor,
            batch.batch_id,
            run_id,
            max_items=None,
            already_in_database=lambda values: set(),
        )
        assert batch_store.release_run_items(cursor, run_id) == [batch.batch_id]
        state = batch_store.get_batch(cursor, batch.batch_id)
    assert state is not None and state.counts["pending"] == 1


def test_retry_sold_before_a_crash_is_not_taken_again(
    context: ControllerContext,
) -> None:
    # F758: the retry's sale reached the operator table, then the worker died.
    add_operator(context)
    batch = batches.create_batch(
        context,
        "operator_01",
        ",".join(number(index) for index in (1, 2, 3)),
        idempotency_key="retry-crash",
    ).batch

    def take(run_id: uuid.UUID) -> list[str]:
        with context.transaction() as cursor:
            return batch_store.take_items_for_run(
                cursor,
                batch.batch_id,
                run_id,
                max_items=None,
                already_in_database=lambda values: (
                    batch_store.existing_in_operator_tables(
                        cursor, ["OPERATOR_1", "OPERATOR_2"], values
                    )
                ),
            )

    failed, retry = uuid.uuid4(), uuid.uuid4()
    assert len(take(failed)) == 3
    with context.transaction() as cursor:
        batch_store.record_run_results(
            cursor,
            batch.batch_id,
            failed,
            {number(index): "error" for index in (1, 2, 3)},
            max_attempts=3,
        )
    assert len(take(retry)) == 3
    with context.transaction() as cursor:
        # 1 was sold by the retry, 2 last bought before this batch, 3 only has an
        # error row. The table stores WIB without a time zone.
        for index, sold in ((1, "0 seconds"), (2, "-1 day"), (3, None)):
            cursor.execute(
                'INSERT INTO public."OPERATOR_1" ("NIK", "LAST_TRANSACTION_TIME") '
                "VALUES (%s, now() AT TIME ZONE 'Asia/Jakarta' + %s::interval)",
                (int(number(index)), sold),
            )
        batch_store.release_run_items(cursor, retry)
        # A table from before the column existed cannot hold a new sale.
        cursor.execute(
            'ALTER TABLE public."OPERATOR_2" DROP COLUMN "LAST_TRANSACTION_TIME"'
        )
    assert take(uuid.uuid4()) == [number(2), number(3)]


@pytest.mark.parametrize("original", ["finalized", "released", "still_in_run"])
def test_mode_1_batch_settlement_prevents_retry_after_confirmed_delivery(
    context: ControllerContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    original: str,
) -> None:
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "1")
    monkeypatch.setattr(
        report_syncer, "recovery_directory", lambda: tmp_path / "journal"
    )
    monkeypatch.setattr(
        run_execution, "recovery_directory", lambda: tmp_path / "journal"
    )
    database_name = os.environ["TASKBOT_QUOTA_TEST_DB"]
    config = DatabaseConfig("127.0.0.1", 55432, database_name, "fixture", "")
    manager = OperatorDatabaseManager(config)
    monkeypatch.setattr(manager, "open_connection", lambda: _connect(database_name))
    add_operator(context)
    confirmed, no_sale = (number(index) for index in (21, 22))
    monkeypatch.syspath_prepend(str(ROOT / "tests" / "harness"))
    import worker_shop
    from rekap_fixture import RekapLedger

    monkeypatch.setattr(worker_shop, "QUEUES", ((confirmed, no_sale), ()))
    monkeypatch.setattr(worker_shop, "LABELS", {confirmed: "sale", no_sale: "other"})
    ledger = RekapLedger(outcome="unconfirmed_present")

    def submit(shop, customers) -> None:
        for number_to_submit in customers:
            ledger.outcome = (
                "unconfirmed_present"
                if number_to_submit == confirmed
                else "unconfirmed_absent"
            )
            with closing(
                HTTPConnection("127.0.0.1", shop.server_port, timeout=5)
            ) as client:
                headers = {
                    "Cookie": "phase1op=operator_01",
                    "Content-Type": "application/x-www-form-urlencoded",
                }
                client.request(
                    "POST", "/lookup", urlencode({"key": number_to_submit}), headers
                )
                response = client.getresponse()
                assert response.status == 200
                response.read()
                client.request("POST", "/submit", "", headers)
                response = client.getresponse()
                assert response.status == 200
                response.read()

    batch = batches.create_batch(
        context, "operator_01", f"{confirmed},{no_sale}", idempotency_key="review-batch"
    ).batch

    def queue(key: str):
        queued, _ = runs.create_run(
            context,
            "operator_01",
            source="batch",
            batch_id=batch.batch_id,
            max_items=None,
            first_processing_day=False,
            idempotency_key=key,
        )
        return queued

    run = queue("review-initial")
    assert [
        entry.run_id for entry in run_execution.claim_runs(context.database, config)
    ] == [run.run_id]
    assert context.cipher is not None
    with context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.batch_item SET attempts=1 WHERE batch_id=%s",
            (str(batch.batch_id),),
        )
    _, (prepared,) = run_execution.prepare_runs(
        context.database, context.cipher, [run.run_id]
    )
    assert prepared.customer_numbers == (confirmed, no_sale)
    with worker_shop.WorkerShop(0, rekap=ledger) as shop:
        server = threading.Thread(target=shop.serve_forever, daemon=True)
        server.start()
        try:
            submit(shop, prepared.customer_numbers)
        finally:
            shop.shutdown()
            server.join()
    original_submits = [label for _, event, label in shop.events if event == "submit"]

    from src.database.operator_quota_store.operator_targets import (
        OperatorTarget,
        OperatorTargets,
    )
    from src.reporting.report_files.models import TransactionRow

    manager.targets = OperatorTargets(
        (OperatorTarget("OPERATOR_1", "Fixture", operator_id="operator_01"),)
    )
    started = datetime.now(UTC).isoformat()
    report = SimpleNamespace(
        operator_id="operator_01",
        jsonl_path=tmp_path / "temporary.jsonl",
        configure_quota_journal=Mock(),
    )
    with closing(report_syncer.DatabaseReportSyncer(api_run_id=run.run_id)) as syncer:
        syncer._manager = manager
        assert syncer.prepare_delivery(report) is False
        callbacks = report.configure_quota_journal.call_args.kwargs
        for customer in prepared.customer_numbers:
            callbacks["begin"](customer, started, str(report.jsonl_path))
            callbacks["stage"](
                TransactionRow(customer, "error", error_label=SALE_UNCONFIRMED),
                str(report.jsonl_path),
            )
            callbacks["defer"]()
        sold_event, dismissed_event = syncer.list_deferred()

    def finish_worker() -> None:
        run_execution.finish_run(
            context.database,
            prepared,
            outcome={"status": "needs_review"},
            customer_outcomes=dict.fromkeys(
                prepared.customer_numbers, SALE_UNCONFIRMED
            ),
            report_run_id=None,
        )

    if original == "finalized":
        finish_worker()
    elif original == "released":
        assert run_execution.recover_interrupted_runs(
            context.database, quota_config=config
        ) == [run.run_id]

    retry = queue("review-retry") if original != "still_in_run" else None
    assert run_execution.claim_runs(context.database, config) == []
    with closing(report_syncer.DatabaseReportSyncer()) as recovery:
        journal = recovery.open_journal("operator_01", manager, allow_deferrals=True)
        recovery._database_ready = (
            True  # The disposable fixture provisioned the tables.
        )
        journal.reconcile(sold_event, confirmed_at=started)

        def crash_after_commit(event_id, source, payload):
            recovery._deliver_event(event_id, source, payload)
            raise RuntimeError("synthetic crash after database commits")

        with pytest.raises(RuntimeError, match="after database commits"):
            journal.deliver_review_confirmation(sold_event, crash_after_commit)
        assert journal.event_state(sold_event) == 1

    assert run_execution.claim_runs(context.database, config) == []
    with closing(report_syncer.DatabaseReportSyncer()) as recovery:
        recovery.open_journal("operator_01", manager, allow_deferrals=True)
        recovery._database_ready = True
        recovery.deliver_review_confirmation(sold_event)
        assert recovery.list_deferred() == (dismissed_event,)
        assert run_execution.claim_runs(context.database, config) == []
        recovery.resolve_deferred(dismissed_event, confirmed_at=None)

    if original == "still_in_run":
        finish_worker()
        retry = queue("review-retry")
    assert retry is not None
    with context.transaction(readonly=True) as cursor:
        cursor.execute(
            "SELECT state, outcome, attempts FROM taskbot_app.batch_item WHERE batch_id=%s ORDER BY position",
            (str(batch.batch_id),),
        )
        assert cursor.fetchall() == [("done", "completed", 2), ("pending", None, 1)]
        cursor.execute(
            "SELECT count(*) FROM public.taskbot_quota_receipts WHERE event_id=%s",
            (sold_event,),
        )
        assert cursor.fetchone() == (1,)
    assert [
        entry.run_id for entry in run_execution.claim_runs(context.database, config)
    ] == [retry.run_id]
    _, (again,) = run_execution.prepare_runs(
        context.database, context.cipher, [retry.run_id]
    )
    assert again.customer_numbers == (no_sale,)
    with worker_shop.WorkerShop(0, rekap=ledger) as shop:
        server = threading.Thread(target=shop.serve_forever, daemon=True)
        server.start()
        try:
            submit(shop, again.customer_numbers)
        finally:
            shop.shutdown()
            server.join()
    retry_submits = [label for _, event, label in shop.events if event == "submit"]
    assert original_submits + retry_submits == ["sale", "other", "other"]


# --- Moving today's .env values --------------------------------------------------------


def test_env_import_moves_settings_operators_and_lists(
    context: ControllerContext,
) -> None:
    from src.controllers.env_import import import_environment

    existing_customer(context, number(2), table="OPERATOR_1")
    source = {
        "URL_APPLICATION": "https://your-app.example",
        "HEADLESS": "FALSE",
        "MASK": "1",
        "MAX_CONCURRENT_ACCOUNTS": "2",
        "CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS": "1.5",
        "OPERATOR_1_ID": "operator_01",
        "EMAIL_1": "first.operator@example.com",
        "PIN_1": "123456",
        "NIK_1": f"{number(1)}, {number(2)},{number(3)}",
        "NAME_OPERATORS_1": "First Operator",
        "OPERATOR_2_ID": "operator_02",
        "EMAIL_2": "second.operator@example.com",
        "PIN_2": "654321",
        "NAME_OPERATORS_2": "Second Operator",
    }
    summary = import_environment(context, source, include_customer_lists=True)
    assert (summary["operators_created"], summary["operators_updated"]) == (2, 0)
    # The CLI's parser trims spaces, so " number(2)" arrives as number(2), which has a row.
    assert summary["batches"] == [
        {
            "operator_id": "operator_01",
            "total": 3,
            "pending": 2,
            "skipped": {"already_in_database": 1},
        }
    ]
    current = settings.get_settings(context)
    assert (current.headless, current.max_concurrent_accounts) == (False, 2)
    assert current.customer_update_min_interval_seconds == 1.5
    assert [
        (o.operator_id, o.legacy_table, o.display_name, o.has_credentials)
        for o in operators.list_operators(context)
    ] == [
        ("operator_01", "OPERATOR_1", "First Operator", True),
        ("operator_02", "OPERATOR_2", "Second Operator", True),
    ]
    again = import_environment(context, source, include_customer_lists=True)
    assert (again["operators_created"], again["operators_updated"]) == (0, 2)
    assert again["batches"][0]["total"] == 3  # the same batch, replayed by its key


def test_area_upgrade_matches_fresh_schema(context: ControllerContext) -> None:
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    migration = SCHEMA.with_name("005-run-area.sql")
    undo = SCHEMA.with_name("005-run-area.undo.sql")

    def definition() -> tuple[list[Any], list[Any]]:
        with context.transaction() as cursor:
            cursor.execute(
                "SELECT attname, atttypid, attnotnull, pg_get_expr(adbin, adrelid) "
                "FROM pg_attribute LEFT JOIN pg_attrdef "
                "ON (attrelid, attnum) = (adrelid, adnum) "
                "WHERE attrelid = 'taskbot_app.run'::regclass AND attnum > 0 "
                "AND NOT attisdropped ORDER BY attnum"
            )
            columns = cursor.fetchall()
            cursor.execute(
                "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid = 'taskbot_app.run'::regclass ORDER BY conname"
            )
            return columns, cursor.fetchall()

    fresh = definition()
    _run_script(database, undo)
    add_operator(context)
    with context.transaction() as cursor:
        cursor.execute(
            "INSERT INTO taskbot_app.run "
            "(run_id, operator_id, source, idempotency_key, request_digest, status) "
            "VALUES (%s, 'operator_01', 'database_queue', 'legacy-key', %s, 'queued')",
            (str(uuid.uuid4()), b"legacy"),
        )
        cursor.execute("CREATE ROLE api_area_test_owner")
        cursor.execute("ALTER TABLE taskbot_app.run OWNER TO api_area_test_owner")
        cursor.execute("GRANT USAGE ON SCHEMA taskbot_app TO api_area_test_owner")
    try:
        for _ in range(2):
            with closing(_connect(database)) as connection:
                connection.autocommit = True
                with connection.cursor() as cursor:
                    cursor.execute("SET ROLE api_area_test_owner")
                    cursor.execute(migration.read_text(encoding="utf-8"))
        assert definition() == fresh
        with context.transaction() as cursor:
            cursor.execute("SELECT area, outside_sales FROM taskbot_app.run")
            assert cursor.fetchone() == (None, None)
        with (
            pytest.raises(psycopg2.IntegrityError) as invalid,
            context.transaction() as cursor,
        ):
            cursor.execute("UPDATE taskbot_app.run SET area = 'outside'")
        assert invalid.value.pgcode == "23514"  # check_violation
        with context.transaction() as cursor:
            cursor.execute(
                "UPDATE taskbot_app.run SET area = 'outside', outside_sales = %s::jsonb",
                (json.dumps({"inside": 10, "outside": 0, "closed": False}),),
            )
        for status in ("queued", "running"):
            with context.transaction() as cursor:
                cursor.execute("UPDATE taskbot_app.run SET status = %s", (status,))
            with pytest.raises(
                psycopg2.DatabaseError, match="Cancel queued outside runs first"
            ):
                _run_script(database, undo)
            assert definition() == fresh
        with context.transaction() as cursor:
            cursor.execute("UPDATE taskbot_app.run SET status = 'cancelled'")
        _run_script(database, undo)
        _run_script(database, undo)
        _run_script(database, migration)
        assert definition() == fresh
    finally:
        with context.transaction() as cursor:
            cursor.execute("ALTER TABLE taskbot_app.run OWNER TO CURRENT_USER")
            cursor.execute(
                "REVOKE USAGE ON SCHEMA taskbot_app FROM api_area_test_owner"
            )
            cursor.execute("DROP ROLE api_area_test_owner")


def _database_run(context: ControllerContext, key: str) -> run_store.RunRecord:
    return runs.create_run(
        context,
        "operator_01",
        source="database_queue",
        batch_id=None,
        max_items=None,
        first_processing_day=False,
        idempotency_key=key,
    )[0]


def test_switch_off_cancels_queued_database_runs_only(
    context: ControllerContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_operator(context)
    settings.update_settings(
        context, {"database_queue_enabled": True}, expected_version=1
    )
    running = _database_run(context, "db-running")
    with context.transaction() as cursor:
        claimed = run_store.claim_next(cursor, settings_version=2)
        assert claimed is not None and claimed.run_id == running.run_id
    queued = _database_run(context, "db-waiting")
    batch = batches.create_batch(
        context, "operator_01", number(1), idempotency_key="manual-batch"
    ).batch
    manual, _ = runs.create_run(
        context,
        "operator_01",
        source="batch",
        batch_id=batch.batch_id,
        max_items=None,
        first_processing_day=False,
        idempotency_key="manual-run",
    )
    database_name = os.environ["TASKBOT_QUOTA_TEST_DB"]

    def connect_with_lock_timeout() -> Any:
        connection = _connect(database_name)
        with connection.cursor() as worker_cursor:
            worker_cursor.execute("SET LOCAL lock_timeout = '250ms'")
        return connection

    worker_database = AppDatabase(connect_with_lock_timeout)
    config = DatabaseConfig("127.0.0.1", 55432, database_name, "unused", "")
    monkeypatch.setattr(run_execution, "journal_lease_free", lambda *_: True)
    with context.transaction() as cursor:
        assert (
            settings_store.update_settings(
                cursor, {"database_queue_enabled": False}, expected_version=2
            )
            is not None
        )
        cancelled = run_store.get_run(cursor, queued.run_id)
        assert cancelled is not None
        assert (cancelled.status, cancelled.status_reason) == (
            "cancelled",
            "database_queue_disabled",
        )
        with pytest.raises(psycopg2.OperationalError) as blocked:
            run_execution.claim_runs(worker_database, config)
        assert blocked.value.pgcode == "55P03"  # lock_not_available
    assert run_execution.claim_runs(worker_database, config) == []
    assert runs.get_run(context, running.run_id).status == "running"
    assert runs.get_run(context, manual.run_id).status == "queued"


def test_claim_cancels_legacy_database_run_while_disabled(
    context: ControllerContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_operator(context)
    add_operator(context, "operator_02")
    batch = batches.create_batch(
        context, "operator_02", number(1), idempotency_key="manual-batch"
    ).batch
    manual, _ = runs.create_run(
        context,
        "operator_02",
        source="batch",
        batch_id=batch.batch_id,
        max_items=None,
        first_processing_day=False,
        idempotency_key="manual-run",
    )
    with context.transaction() as cursor:
        stale = run_store.insert_run(
            cursor,
            operator_id="operator_01",
            source="database_queue",
            batch_id=None,
            max_items=None,
            first_processing_day=False,
            idempotency_key="stale-run",
            request_digest=b"legacy",
        )
    monkeypatch.setattr(run_execution, "journal_lease_free", lambda *_: True)
    config = DatabaseConfig(
        "127.0.0.1", 55432, os.environ["TASKBOT_QUOTA_TEST_DB"], "unused", ""
    )
    assert [
        run.run_id for run in run_execution.claim_runs(context.database, config)
    ] == [manual.run_id]
    cancelled = runs.get_run(context, stale)
    assert (cancelled.status, cancelled.status_reason) == (
        "cancelled",
        "database_queue_disabled",
    )
    assert cancelled.ended_at is not None


@pytest.mark.parametrize("source", ["batch", "database_queue"])
def test_legacy_request_digest_replays(context: ControllerContext, source: str) -> None:
    add_operator(context)
    batch_id = None
    if source == "batch":
        batch_id = batches.create_batch(
            context, "operator_01", number(1), idempotency_key="legacy-batch"
        ).batch.batch_id
    payload = {
        "source": source,
        "batch_id": None if batch_id is None else str(batch_id),
        "max_items": 2,
        "first_processing_day": False,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True).encode("utf-8")
    ).digest()
    with context.transaction() as cursor:
        old_id = run_store.insert_run(
            cursor,
            operator_id="operator_01",
            source=source,
            batch_id=batch_id,
            max_items=2,
            first_processing_day=False,
            idempotency_key="legacy-run",
            request_digest=digest,
        )
    replay, created = runs.create_run(
        context,
        "operator_01",
        source=source,
        batch_id=batch_id,
        max_items=2,
        first_processing_day=False,
        idempotency_key="legacy-run",
    )
    assert not created and replay.run_id == old_id and replay.area is None


def test_database_selection_options_are_per_account_and_limit_preserves_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sales = OutsideSales(10, 0, False)
    preview = Mock(
        return_value=(
            date(2026, 11, 30),
            [
                (1, number(3), None, None),
                (2, number(1), None, None),
                (3, number(2), None, None),
                (4, number(4), None, None),
                (5, number(5), None, None),
            ],
        )
    )
    monkeypatch.setenv("DB_PREVIEW_USER", "test_preview")
    monkeypatch.setattr(report_syncer, "capture_preview", preview)
    syncer = report_syncer.DatabaseReportSyncer()
    syncer._manager = Mock()
    syncer._manager.config = DatabaseConfig(
        "127.0.0.1", 55432, "taskbot_quota_test_stub", "writer", ""
    )
    syncer._manager.targets.resolve.side_effect = lambda operator_id: SimpleNamespace(
        table_name=f"OPERATOR_{int(operator_id[-2:])}"
    )
    syncer._journal = Mock()
    for method in (
        "prepare_delivery",
        "_ensure_database",
        "_ensure_receipts",
        "_get_connection",
        "close",
    ):
        monkeypatch.setattr(syncer, method, Mock())
    log = Mock()
    processor = Mock()
    for operator, area, confirmed, limit, warns in (
        ("operator_01", "inside", None, 1, False),
        ("operator_02", "outside", sales, 1, False),
        ("operator_02", "outside", sales, None, True),
    ):
        log.reset_mock()
        config = SimpleNamespace(
            operator_id=operator, use_database_customers=True, nik=[]
        )
        runner = AccountRunner(
            reporter_factory=lambda **_: Mock(rows=None),
            limiter_factory=Mock(),
            browser_session_factory=lambda _: nullcontext(Mock()),
            transaction_processor_factory=lambda *_: processor,
            logger=log,
            report_syncer=syncer,
            database_area=area,
            outside_sales=confirmed,
            max_items=limit,
        )
        assert runner.run(config) == (operator, True)
        assert config.nik == [number(index) for index in (3, 1, 2, 4, 5)][:limit]
        assert log.bind.return_value.warning.call_count == int(warns)
    assert preview.call_args_list[0].kwargs["operator"] == 1
    assert "outside_sales" not in preview.call_args_list[0].kwargs
    for outside_call in preview.call_args_list[1:]:
        assert outside_call.kwargs["operator"] == 2
        assert outside_call.kwargs["outside_sales"] == sales


def test_worker_maps_database_run_options_to_each_account(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> None:
    _check_worker_report_link(monkeypatch, tmp_path, request, "normal")


@pytest.mark.parametrize("link_case", ["raises", "hangs", "locked", "start-fails"])
def test_worker_finishes_when_display_link_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    request: pytest.FixtureRequest,
    link_case: str,
) -> None:
    _check_worker_report_link(monkeypatch, tmp_path, request, link_case)


def test_worker_uses_short_connection_timeout_for_live_report(monkeypatch, tmp_path):
    connector = Mock()
    monkeypatch.setattr(psycopg2, "connect", connector)
    monkeypatch.setattr(api_worker, "os", SimpleNamespace(environ={}))
    config = DatabaseConfig(
        "127.0.0.1", 55432, "taskbot_quota_test_12345678", "fixture", ""
    )
    monkeypatch.setattr(DatabaseConfig, "from_env", Mock(return_value=config))
    monkeypatch.setattr(CredentialCipher, "from_env", Mock())
    item = SimpleNamespace(
        customer_numbers=(), run=SimpleNamespace(source="database_queue")
    )
    monkeypatch.setattr(
        run_execution, "prepare_runs", Mock(return_value=(None, [item]))
    )
    monkeypatch.setattr(run_execution, "run_environment", Mock(return_value={}))

    def accounts(database, _prepared, *, report_database, journals):
        database.connect()
        report_database.connect()
        return 0

    monkeypatch.setattr(api_worker, "_run_accounts", accounts)
    receipts = worker_ownership.RunReceipts(tmp_path)
    monkeypatch.setattr(worker_ownership.RunReceipts, "local", lambda: receipts)
    run_id = uuid.uuid4()
    receipts.create([run_id])
    assert api_worker.execute([run_id]) == 0
    assert [call.kwargs["connect_timeout"] for call in connector.call_args_list] == [
        5,
        2,
    ]


def _check_worker_report_link(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    request: pytest.FixtureRequest,
    link_case: str,
) -> None:
    import main

    now = datetime.now(UTC)
    inside = run_store.RunRecord(
        run_id=uuid.uuid4(),
        operator_id="operator_01",
        source="database_queue",
        batch_id=None,
        max_items=2,
        first_processing_day=False,
        status="running",
        status_reason=None,
        settings_version=1,
        report_run_id=None,
        execution_status=None,
        persistence_status=None,
        counts=None,
        submitted_at=now,
        started_at=now,
        ended_at=None,
        area="inside",
    )
    outside = replace(
        inside,
        run_id=uuid.uuid4(),
        operator_id="operator_02",
        max_items=None,
        area="outside",
        outside_sales={"inside": 20, "outside": 3, "closed": False},
    )
    prepared = [
        run_execution.PreparedRun(
            run,
            slot,
            run.operator_id,
            f"OPERATOR_{slot}",
            "worker@example.com",
            "123456",
            (),
        )
        for slot, run in enumerate((inside, outside), start=1)
    ]
    app_settings = AppSettings(
        "http://127.0.0.1:8001",
        tuple(
            AccountSettings(run.email, run.pin, (), run.run.operator_id)
            for run in prepared
        ),
        use_database_customers=True,
    )
    monkeypatch.setattr(AppSettings, "from_env", Mock(return_value=app_settings))
    seen: dict[str, tuple[str | None, OutsideSales | None, int | None]] = {}
    cursor = Mock()
    database = Mock(spec=AppDatabase)
    database.transaction.return_value = nullcontext(cursor)
    finish = Mock()
    if link_case == "locked":
        context = request.getfixturevalue("context")
        database = context.database
        with database.transaction() as db_cursor:
            for item in prepared:
                run = item.run
                db_cursor.execute(
                    "INSERT INTO taskbot_app.operator (operator_id, display_name, legacy_table) VALUES (%s, %s, %s)",
                    (run.operator_id, run.operator_id, item.legacy_table),
                )
                db_cursor.execute(
                    "INSERT INTO taskbot_app.run (run_id, operator_id, source, first_processing_day, "
                    "idempotency_key, request_digest, status) VALUES (%s, %s, 'database_queue', false, %s, %s, 'running')",
                    (str(run.run_id), run.operator_id, "live-link-test", b"test"),
                )
        finish = Mock(wraps=run_execution.finish_run)

    def process_account(
        account: AccountSettings, *, account_runner: AccountRunner
    ) -> tuple[str, bool]:
        seen[account.operator_id] = (
            account_runner.database_area,
            account_runner.outside_sales,
            account_runner.max_items,
        )
        return account.operator_id, True

    run_context = SimpleNamespace(
        run_id="20261130_010000_0001",
        run_dir=tmp_path,
        started_at=now.isoformat(),
        settings=app_settings,
    )
    fixed_clock = Mock(wraps=datetime)
    fixed_clock.now.return_value = now
    monkeypatch.setattr(main, "datetime", fixed_clock)
    cli = Mock()
    cli.Config.side_effect = lambda *, settings: SimpleNamespace(
        run_context=run_context, account_configs=lambda: settings.accounts
    )
    cli.configure_logging.return_value = {"run_id": run_context.run_id}
    cli.process_account.side_effect = process_account
    cli._write_run_meta.side_effect = main._write_run_meta
    cli._aggregate_run_status.return_value = "completed"
    monkeypatch.setitem(sys.modules, "main", cli)
    monkeypatch.setattr(run_execution, "finish_run", finish)
    baseline = Mock(spec=AppDatabase)
    baseline.transaction.side_effect = lambda: nullcontext(Mock())

    def process(accounts, *, run_account, outcomes, **_):
        results = [run_account(account) for account in accounts]
        for operator_id, _ in results:
            outcomes[operator_id].update(
                status="completed",
                execution_status="completed",
                persistence_status="successful",
                counts={"completed": 1},
            )
        return results

    cli.process_accounts.side_effect = process
    assert _run_accounts(database, prepared, report_database=baseline) == 0
    meta = tmp_path / "run_meta.json"
    expected_bytes = meta.read_bytes()
    expected_finish = finish.call_args_list.copy()
    if link_case == "locked":
        expected_runs = [
            replace(runs.get_run(context, item.run.run_id), ended_at=None)
            for item in prepared
        ]
    finish.reset_mock()
    seen.clear()

    if link_case == "locked":
        with database.transaction() as db_cursor:
            db_cursor.execute(
                "UPDATE taskbot_app.run SET status = 'running', report_run_id = NULL, ended_at = NULL"
            )

    link_started = threading.Event()
    release_link = threading.Event()
    link_finished = threading.Event()
    cli.logger.bind.return_value.warning.side_effect = lambda _: link_finished.set()
    thread = Mock(wraps=threading.Thread)
    if link_case == "start-fails":
        thread = Mock(
            return_value=Mock(
                start=Mock(side_effect=RuntimeError("Private thread detail"))
            )
        )
    monkeypatch.setattr(api_worker, "Thread", thread)
    report_database: AppDatabase

    def connect() -> Any:
        link_started.set()
        if link_case == "locked":
            return database.connect()
        if link_case == "hangs":
            if not release_link.wait(10):
                raise AssertionError("Worker waited on the display connection")
            raise TimeoutError("Private database detail")
        if link_case == "raises":
            raise RuntimeError("Private database detail")
        return None

    if link_case in {"locked", "raises", "hangs"}:
        report_database = AppDatabase(connect)
    else:

        def capture_update(_query: str, values: object = None) -> None:
            if values is not None:
                link_finished.set()

        cursor.execute.side_effect = capture_update
        stub = Mock(spec=AppDatabase)
        stub.transaction.return_value = nullcontext(cursor)
        report_database = stub

    with ExitStack() as lock:
        if link_case == "locked":
            locker = lock.enter_context(database.transaction())
            locker.execute(
                "SELECT run_id FROM taskbot_app.run WHERE run_id = %s FOR UPDATE",
                (str(inside.run_id),),
            )

        def process_accounts(accounts, **kwargs):
            results = process(accounts, **kwargs)
            if link_case == "locked":
                assert link_finished.wait(3)
                lock.close()
            return results

        cli.process_accounts.side_effect = process_accounts
        try:
            assert (
                _run_accounts(database, prepared, report_database=report_database) == 0
            )
            if link_case == "hangs":
                assert link_started.wait(3)
                assert not link_finished.is_set()
        finally:
            release_link.set()
        assert link_finished.wait(3)
    assert seen == {
        "operator_01": ("inside", None, 2),
        "operator_02": ("outside", OutsideSales(20, 3, False), None),
    }
    assert meta.read_bytes() == expected_bytes
    assert finish.call_args_list == expected_finish
    thread.assert_called_once()
    assert thread.call_args.kwargs["daemon"] is True
    if link_case == "normal":
        assert cursor.execute.call_args.args[1] == (
            run_context.run_id,
            [str(run.run.run_id) for run in prepared],
        )
    else:
        binding = next(
            call.kwargs
            for call in cli.logger.bind.call_args_list
            if call.kwargs.get("event") == "run.report_link_failed"
        )
        assert binding == {
            "event": "run.report_link_failed",
            "error_type": {
                "locked": "LockNotAvailable",
                "raises": "RuntimeError",
                "hangs": "TimeoutError",
                "start-fails": "RuntimeError",
            }[link_case],
            "api_runs": [str(run.run.run_id) for run in prepared],
        }
    if link_case == "locked":
        current_runs = [runs.get_run(context, item.run.run_id) for item in prepared]
        assert all(
            saved.status == "completed" and saved.report_run_id == run_context.run_id
            for saved in current_runs
        )
        assert [
            replace(saved, ended_at=None) for saved in current_runs
        ] == expected_runs


def test_live_report_link_only_updates_selected_running_unlinked_rows(
    context: ControllerContext,
) -> None:
    for index in (1, 2, 3):
        add_operator(context, f"operator_{index:02}")
    old = "20261130_010000_0001"
    new = "20261130_010000_0002"
    with context.transaction() as cursor:

        def create(index: int, status: str, report_id: str | None) -> uuid.UUID:
            run_id = run_store.insert_run(
                cursor,
                operator_id=f"operator_{index:02}",
                source="database_queue",
                batch_id=None,
                max_items=None,
                first_processing_day=False,
                idempotency_key=f"live-link-{status}",
                request_digest=b"fixture",
            )
            cursor.execute(
                "UPDATE taskbot_app.run SET status = %s, report_run_id = %s WHERE run_id = %s",
                (status, report_id, str(run_id)),
            )
            return run_id

        unlinked = create(1, "running", None)
        linked = create(2, "running", old)
        queued = create(1, "queued", None)
        final = create(1, "completed", None)
        outside_claim = create(3, "running", None)
    run_execution.link_running_reports(
        context.database, [unlinked, linked, queued, final], new
    )
    assert [
        runs.get_run(context, identity).report_run_id
        for identity in (unlinked, linked, queued, final, outside_claim)
    ] == [new, old, None, None, None]
