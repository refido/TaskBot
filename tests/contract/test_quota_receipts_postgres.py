"""Opt-in PostgreSQL checks against a disposable database on the local test cluster."""

import os
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
from uuid import uuid4

import psycopg2
import pytest

from src.database.operator_quota_store.operator_store import (
    DatabaseConfig,
    OperatorDatabaseManager,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer


@pytest.fixture
def pg_delivery():
    database = os.getenv("TASKBOT_QUOTA_TEST_DB")
    if not database:
        pytest.skip(
            "Set TASKBOT_QUOTA_TEST_DB to opt in to the isolated PostgreSQL tests"
        )
    if not database.startswith("taskbot_quota_test_"):
        pytest.fail("Expected a disposable taskbot_quota_test_ database")
    with closing(
        psycopg2.connect(
            host="127.0.0.1", port=55432, dbname=database, connect_timeout=3
        )
    ) as conn:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT current_setting('cluster_name'), current_database()")
            assert cursor.fetchone() == ("taskbot_phase1", database)
            cursor.execute(OperatorDatabaseManager._create_table_sql("OPERATOR_1"))
        manager = OperatorDatabaseManager(
            DatabaseConfig("127.0.0.1", 55432, database, "fixture", ""),
            OperatorTargets(
                (OperatorTarget("OPERATOR_1", "Fixture", operator_id="operator_01"),)
            ),
        )
        manager.ensure_delivery_receipts(conn)
        yield conn, manager
        conn.rollback()  # A failed test can leave its transaction broken.
        with conn, conn.cursor() as cursor:
            cursor.execute(
                'DROP TABLE public."OPERATOR_1", public.taskbot_quota_receipts'
            )


def record(pg_delivery, event, nik, when):
    conn, manager = pg_delivery
    manager.sync_report_payloads(
        [
            {
                "nik": nik,
                "operator_id": "operator_01",
                "status": "completed",
                "finished_at": when.isoformat(),
            }
        ],
        source="dummy-report",
        connection=conn,
        delivery_id=event,
    )


def stored(pg_delivery, nik):
    conn, _ = pg_delivery
    with conn, conn.cursor() as cursor:
        cursor.execute(
            'SELECT "KUOTA", "MAX_KUOTA" FROM public."OPERATOR_1" WHERE "NIK"=%s',
            (nik,),
        )
        quota = cursor.fetchone()
        cursor.execute(
            "SELECT count(*) FROM public.taskbot_quota_receipts WHERE nik=%s", (nik,)
        )
        return quota, cursor.fetchone()[0]


def test_receipt_and_increment_roll_back_together(pg_delivery, monkeypatch):
    _, manager = pg_delivery
    nik = uuid4().int % 10**13
    event, when = str(uuid4()), datetime.now().astimezone()
    upsert = manager.upsert_record

    def interrupt(*args, **kwargs):
        upsert(*args, **kwargs)
        raise RuntimeError("interrupted before commit")

    with monkeypatch.context() as patch:
        patch.setattr(manager, "upsert_record", interrupt)
        with pytest.raises(RuntimeError, match="before commit"):
            record(pg_delivery, event, nik, when)
    assert stored(pg_delivery, nik) == (None, 0)
    record(pg_delivery, event, nik, when)
    record(pg_delivery, event, nik, when)
    assert stored(pg_delivery, nik) == ((1, 1), 1)


def test_distinct_receipts_at_equal_and_earlier_times_count_once(pg_delivery):
    nik = uuid4().int % 10**13
    when = datetime.now().astimezone().replace(day=2, hour=12)
    for stamp in (when, when, when - timedelta(days=1)):
        event = str(uuid4())
        record(pg_delivery, event, nik, stamp)
        record(pg_delivery, event, nik, stamp)
    assert stored(pg_delivery, nik) == ((3, 3), 3)
    with pytest.raises(ValueError, match="does not match"):
        record(pg_delivery, event, nik, when + timedelta(seconds=1))
    assert stored(pg_delivery, nik) == ((3, 3), 3)


def test_recovered_prior_month_sale_does_not_consume_this_months_quota(pg_delivery):
    nik = uuid4().int % 10**13
    when = datetime.now().astimezone()
    previous = when.replace(day=1) - timedelta(days=1)
    record(pg_delivery, str(uuid4()), nik, previous)
    assert stored(pg_delivery, nik) == ((0, 1), 1)
    record(pg_delivery, str(uuid4()), nik, when)
    record(pg_delivery, str(uuid4()), nik, previous)
    assert stored(pg_delivery, nik) == ((1, 1), 3)


def test_unlogged_table_cannot_acknowledge_quota(pg_delivery):
    conn, manager = pg_delivery
    with conn, conn.cursor() as cursor:
        cursor.execute(
            'CREATE UNLOGGED TABLE IF NOT EXISTS public."OPERATOR_99" (id bigint)'
        )
    targets = OperatorTargets(
        (OperatorTarget("OPERATOR_99", "Fixture", operator_id="operator_99"),)
    )
    try:
        with pytest.raises(RuntimeError, match="permanent logged table"):
            OperatorDatabaseManager(manager.config, targets).ensure_delivery_receipts(
                conn
            )
    finally:
        # Later files read every operator table, and this one has no customer column.
        with conn, conn.cursor() as cursor:
            cursor.execute('DROP TABLE public."OPERATOR_99"')


def test_legacy_report_reimport_keeps_the_already_delivered_quota(pg_delivery):
    conn, manager = pg_delivery
    nik = uuid4().int % 10**13
    when = datetime.now().astimezone()
    record(pg_delivery, str(uuid4()), nik, when)
    manager.sync_report_payloads(
        [
            {
                "nik": nik,
                "operator_id": "operator_01",
                "status": "completed",
                "finished_at": when.isoformat(),
            }
        ],
        source="dummy-items.jsonl",
        connection=conn,
    )
    assert stored(pg_delivery, nik) == ((1, 1), 1)


def test_deferred_resolution_replays_committed_receipt_and_preserves_other_hold(
    pg_delivery, monkeypatch, tmp_path
):
    _, manager = pg_delivery
    manager = OperatorDatabaseManager(
        replace(
            manager.config,
            user=os.environ["PGUSER"],
            password=os.environ["PGPASSWORD"],
        ),
        manager.targets,
    )
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    sold_number = uuid4().int % 10**13
    other_number = uuid4().int % 10**13
    receipt = datetime.now().astimezone()
    started = (receipt - timedelta(minutes=1)).isoformat()
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        journal = syncer.open_journal("operator_01", manager, allow_deferrals=True)
        for synthetic_number in (sold_number, other_number):
            journal.begin(str(synthetic_number), started, "fixture")
            journal.defer(journal.active_id)
        sold, other = syncer.list_deferred()
        deliver = syncer._deliver_event

        def interrupt_after_commit(*args):
            deliver(*args)
            raise RuntimeError("interrupted after commit")

        with monkeypatch.context() as patch:
            patch.setattr(syncer, "_deliver_event", interrupt_after_commit)
            with pytest.raises(RuntimeError, match="interrupted after commit"):
                syncer.resolve_deferred(sold, confirmed_at=receipt.isoformat())
        assert journal.event_state(sold) == 1
        assert journal.event_state(other) == 0
        assert stored(pg_delivery, sold_number) == ((1, 1), 1)
        assert stored(pg_delivery, other_number) == (None, 0)

    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        journal = syncer.open_journal("operator_01", manager, allow_deferrals=True)
        with pytest.raises(ValueError, match="recorded outcome"):
            syncer.resolve_deferred(sold, confirmed_at=None)
        syncer.resolve_deferred(sold, confirmed_at=receipt.isoformat())
        assert syncer.list_deferred() == (other,)
        assert stored(pg_delivery, sold_number) == ((1, 1), 1)
        syncer.resolve_deferred(other, confirmed_at=None)
        assert syncer.list_deferred() == ()
        assert stored(pg_delivery, other_number) == (None, 0)
        journal.require_resolved()


def record_result(pg_delivery, nik, status, when):
    conn, manager = pg_delivery
    manager.sync_report_payloads(
        [
            {
                "nik": nik,
                "operator_id": "operator_01",
                "status": status,
                "finished_at": when.isoformat(),
                "error_label": "browser_closed" if status == "error" else "",
            }
        ],
        source="dummy-report",
        connection=conn,
    )


def row_of(pg_delivery, nik):
    conn, _ = pg_delivery
    with conn, conn.cursor() as cursor:
        cursor.execute('SELECT * FROM public."OPERATOR_1" WHERE "NIK"=%s', (nik,))
        names = [column.name for column in cursor.description]
        return dict(zip(names, cursor.fetchone(), strict=True))


@pytest.mark.parametrize("known", ["completed", "skipped_max_kuota", "skipped_fraud"])
def test_technical_error_leaves_the_known_customer_result_alone(pg_delivery, known):
    nik = uuid4().int % 10**13
    when = datetime.now().astimezone() - timedelta(minutes=5)
    record_result(pg_delivery, nik, known, when)
    before = row_of(pg_delivery, nik)
    record_result(pg_delivery, nik, "error", when + timedelta(minutes=1))
    assert row_of(pg_delivery, nik) == before

    # The next answer of the shop still replaces the old one.
    record_result(pg_delivery, nik, "skipped_out_of_stock", when + timedelta(minutes=2))
    after = row_of(pg_delivery, nik)
    assert after["STATUS_CODE_DESCRIPTION"] == "Sellable stock unavailable"
    assert after["UPDATED_TIME"] > before["UPDATED_TIME"]
    assert after["KUOTA"] == before["KUOTA"]


def test_technical_error_in_a_new_month_does_not_carry_the_old_quota_over(pg_delivery):
    nik = uuid4().int % 10**13
    now = datetime.now().astimezone()
    last_month = now.replace(day=1) - timedelta(days=2)
    record_result(pg_delivery, nik, "completed", last_month)
    record_result(pg_delivery, nik, "error", now - timedelta(minutes=1))
    record_result(pg_delivery, nik, "completed", now)
    assert row_of(pg_delivery, nik)["KUOTA"] == 1


def test_technical_error_of_an_unknown_customer_is_recorded_until_the_shop_answers(
    pg_delivery,
):
    nik = uuid4().int % 10**13
    when = datetime.now().astimezone() - timedelta(minutes=5)
    record_result(pg_delivery, nik, "error", when)
    assert row_of(pg_delivery, nik)["STATUS_CODE_DESCRIPTION"] == "Transaction error"
    record_result(pg_delivery, nik, "completed", when + timedelta(minutes=1))
    stored_row = row_of(pg_delivery, nik)
    assert stored_row["STATUS_CODE_DESCRIPTION"] == "Transaction successful"
    assert (stored_row["KUOTA"], stored_row["PROBLEM"]) == (1, "")
