"""Opt-in P1 checks: Rekap settlement delivers quota once on the local test cluster.

Runs only with `TASKBOT_QUOTA_TEST_DB` naming a disposable
`taskbot_quota_test_` database on cluster `taskbot_phase1` at 127.0.0.1:55432,
like `test_quota_receipts_postgres.py`. Every customer number is synthetic.
"""

import os
from contextlib import closing
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import psycopg2
import pytest

from src.business_workflow.operator_run.rekap_matching import WIB, RekapRow, instant
from src.business_workflow.operator_run.rekap_settlement import (
    CustomerDay,
    Detail,
    Observation,
    PeerAttempt,
    Policy,
    Receipt,
    Search,
    Settlement,
    SettlementContext,
    Stock,
)
from src.database.operator_quota_store.operator_store import (
    DatabaseConfig,
    OperatorDatabaseManager,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer
from src.database.quota_delivery.rekap_settlement_store import SettlementState

OPERATOR = "operator_01"


class Crash(BaseException):
    """A simulated process kill after PostgreSQL committed."""


@pytest.fixture
def pg(monkeypatch, tmp_path):
    database = os.getenv("TASKBOT_QUOTA_TEST_DB")
    if not database:
        pytest.skip(
            "Set TASKBOT_QUOTA_TEST_DB to opt in to the isolated PostgreSQL tests"
        )
    if not database.startswith("taskbot_quota_test_"):
        pytest.fail("Expected a disposable taskbot_quota_test_ database")
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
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
            DatabaseConfig(
                "127.0.0.1",
                55432,
                database,
                os.environ["PGUSER"],
                os.environ["PGPASSWORD"],
            ),
            OperatorTargets(
                (OperatorTarget("OPERATOR_1", "Fixture", operator_id=OPERATOR),)
            ),
        )
        manager.ensure_delivery_receipts(conn)
        yield conn, manager
        conn.rollback()  # A failed test can leave its transaction broken.
        with conn, conn.cursor() as cursor:
            cursor.execute(
                'DROP TABLE public."OPERATOR_1", public.taskbot_quota_receipts'
            )


def stored(conn, nik):
    with conn, conn.cursor() as cursor:
        cursor.execute(
            'SELECT "KUOTA", "MAX_KUOTA", "STATUS_CODE", "UPDATED_TIME", '
            '"LAST_TRANSACTION_TIME" FROM public."OPERATOR_1" WHERE "NIK"=%s',
            (nik,),
        )
        row = cursor.fetchone()
        cursor.execute(
            "SELECT count(*) FROM public.taskbot_quota_receipts WHERE nik=%s", (nik,)
        )
        return row, cursor.fetchone()[0]


def observation(sold_at, event):
    return Observation(
        search=Search.UNIQUE,
        detail=Detail.MATCH,
        stock=Stock.UNKNOWN,
        receipt=Receipt.ABSENT,
        day_safe=True,
        shop_row=RekapRow(
            "r" * 88,
            "320**********001",
            "synthetic customer",
            "Rumah Tangga",
            sold_at.date(),
            instant(sold_at),
            1,
        ),
        customer_day=CustomerDay(
            rows_in_windows=1,
            distinct_rows=True,
            confirmed_sales=0,
            attempts=(
                PeerAttempt(event, (sold_at - timedelta(minutes=1)).isoformat()),
            ),
        ),
    )


def engine(syncer, store, effects, now):
    context = SettlementContext(
        operator_id=OPERATOR,
        destination="synthetic-destination",
    )
    return Settlement(store, syncer, effects, context=context, clock=lambda: now)


def test_late_settled_sale_counts_once_and_keeps_the_newer_status(pg, monkeypatch):
    conn, manager = pg
    nik = 3200000000000000 + uuid4().int % 10**12
    now = datetime.now(UTC)
    sold_at = (now - timedelta(minutes=2)).astimezone(WIB)
    if sold_at.month != now.astimezone(WIB).month:
        pytest.skip("Run outside the first minutes of a WIB month")
    # A newer, non-sale outcome reached the customer row after the attempt.
    manager.sync_report_payloads(
        [
            {
                "nik": nik,
                "operator_id": OPERATOR,
                "status": "skipped_max_kuota",
                "finished_at": (now - timedelta(seconds=30)).isoformat(),
            }
        ],
        source="synthetic-newer-run",
        connection=conn,
    )
    (_, _, status_before, updated_before, _), _ = stored(conn, nik)

    effects = Mock()
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        journal = syncer.open_journal(OPERATOR, manager, allow_deferrals=True)
        journal.begin(str(nik), (sold_at - timedelta(minutes=1)).isoformat(), "run")
        event = journal.active_id
        journal.defer(event)
        deliver = syncer._deliver_event

        def lose_acknowledgement(*args):
            deliver(*args)
            raise Crash

        monkeypatch.setattr(syncer, "_deliver_event", lose_acknowledgement)
        with closing(syncer.open_settlement_store()) as store, pytest.raises(Crash):
            engine(syncer, store, effects, now).settle(
                event, observation(sold_at, event), Policy(version="pg")
            )
        assert syncer.delivered(event)
        assert syncer.deferred_checkpoint(event).state == 1

    # Restart: a fresh syncer and journal replay the stored decision.
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.open_journal(OPERATOR, manager, allow_deferrals=True)
        with closing(syncer.open_settlement_store()) as store:
            states = engine(syncer, store, effects, now).replay_pending()
            assert states == {event: SettlementState.COMPLETE}
            assert engine(syncer, store, effects, now).replay_pending() == {}
        assert syncer.list_deferred() == ()

    (quota, max_quota, status, updated, last_sale), receipts = stored(conn, nik)
    assert (quota, max_quota, receipts) == (1, 1, 1)
    assert (status, updated) == (status_before, updated_before)
    assert last_sale is not None and last_sale < updated
    effects.publish.assert_called_once()
    effects.acknowledge.assert_called_once_with(event)


def test_held_event_writes_nothing_to_postgres(pg):
    conn, manager = pg
    nik = 3200000000000000 + uuid4().int % 10**12
    now = datetime.now(UTC)
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        journal = syncer.open_journal(OPERATOR, manager, allow_deferrals=True)
        journal.begin(str(nik), (now - timedelta(minutes=3)).isoformat(), "run")
        event = journal.active_id
        journal.defer(event)
        held = Observation(
            search=Search.EMPTY,
            detail=Detail.NONE,
            stock=Stock.UNKNOWN,
            receipt=Receipt.ABSENT,
            day_safe=True,
        )
        with closing(syncer.open_settlement_store()) as store:
            record = engine(syncer, store, Mock(), now).settle(
                event, held, Policy(version="pg")
            )
        assert record.command.verdict == "unverified_hold"
        assert syncer.list_deferred() == (event,)
        assert not syncer.delivered(event)
    assert stored(conn, nik) == (None, 0)
