"""The three-month anomaly rule on PostgreSQL: record, read and leave out of the queue.

Database Q16 and Q23, DEC-097: a customer whose status was "Max kuota reached" in each of
three consecutive complete WIB months, without a confirmed sale, waits for the owner.

Opt in with TASKBOT_QUOTA_TEST_DB, a disposable `taskbot_quota_test_` database on the local
test cluster. Synthetic rows only.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg2
import psycopg2.errors
import pytest

from scripts import db_management
from src.database import customer_anomalies
from src.database.customer_selection_preview import PreviewAccessError, read_preview
from src.database.operator_quota_store.operator_store import (
    DatabaseConfig,
    OperatorDatabaseManager,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import sale_void

HOST, PORT = "127.0.0.1", 55432
WIB = timezone(timedelta(hours=7))
MIGRATIONS = Path(__file__).resolve().parents[2] / "db_query" / "migrations"
CUSTOMER = 3573050101000001
OTHER = 3573050101000002
THIRD = 3573050101000003
LEFT_OUT = customer_anomalies.REVIEW_REASON


class Shop:
    """One simulated installation: deliver outcomes, move the start, read both views."""

    def __init__(self, conn: Any, database: str) -> None:
        self.conn = conn
        self.manager = OperatorDatabaseManager(
            DatabaseConfig(HOST, PORT, database, "fixture", ""),
            OperatorTargets(
                (
                    OperatorTarget("OPERATOR_1", "One", operator_id="operator_01"),
                    OperatorTarget("OPERATOR_2", "Two", operator_id="operator_02"),
                )
            ),
        )

    def execute(self, statement: str, values: Any = None) -> list[Any]:
        with self.conn, self.conn.cursor() as cursor:
            cursor.execute(statement, values)
            return cursor.fetchall() if cursor.description else []

    def started(self, moment: datetime, table: str | None = None) -> None:
        self.execute(
            "UPDATE public.taskbot_month_recording SET started_at = %s "
            "WHERE %s::text IS NULL OR operator_table = %s",
            (moment, table, table),
        )

    def outcome(
        self,
        status: str,
        moment: datetime,
        *,
        customer: int = CUSTOMER,
        operator: str = "operator_01",
        event: str | None = None,
    ) -> None:
        self.manager.sync_report_payloads(
            [
                {
                    "nik": str(customer),
                    "status": status,
                    "operator_id": operator,
                    "nama": "Example",
                    "finished_at": moment.isoformat(),
                }
            ],
            source="fixture",
            connection=self.conn,
            delivery_id=event,
        )

    def limit(self, moment: datetime, **fields: Any) -> None:
        self.outcome("skipped_max_kuota", moment, **fields)

    def sale(self, moment: datetime, **fields: Any) -> str:
        event = str(uuid4())
        self.outcome("completed", moment, event=event, **fields)
        return event

    def void(self, event: str, operator: str = "operator_01") -> None:
        assert self.manager.targets is not None
        sale_void.void_sale(
            lambda: psycopg2.connect(
                host=HOST, port=PORT, dbname=self.manager.config.name, connect_timeout=3
            ),
            self.manager.targets.resolve(operator),
            event,
            lambda _plan: True,
        )

    def history(self, day: date, operator: int = 1) -> customer_anomalies.History:
        with self.conn, self.conn.cursor() as cursor:
            return customer_anomalies.read_history(
                cursor, operator=operator, business_day=day
            )

    def flagged(self, day: date, operator: int = 1) -> dict[int, tuple[date, date]]:
        return {
            row.customer_number: (row.first_month, row.last_month)
            for row in self.history(day, operator).customers
        }

    def queue(self, day: date, operator: int = 1) -> dict[int, tuple[int | None, str]]:
        with self.conn, self.conn.cursor() as cursor:
            rows = read_preview(
                cursor,
                operator=operator,
                business_day=day,
                first_processing_day=False,
                outside_sales=None,
            )
        return {number: (position, reason) for position, number, _, reason in rows}


def wib(year: int, month: int, day: int, hour: int = 10, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=WIB)


def run_sql(conn: Any, name: str) -> None:
    conn.rollback()
    conn.autocommit = True
    with conn.cursor() as cursor:
        try:
            cursor.execute((MIGRATIONS / name).read_text(encoding="utf-8"))
        except psycopg2.Error:
            cursor.execute("ROLLBACK")  # The file opens its own transaction.
            raise
        finally:
            conn.autocommit = False


@pytest.fixture
def bare() -> Iterator[Shop]:
    """The operator tables and receipts of an installation without the migration."""
    database = os.getenv("TASKBOT_QUOTA_TEST_DB")
    if not database:
        pytest.skip(
            "Set TASKBOT_QUOTA_TEST_DB to opt in to the isolated PostgreSQL tests"
        )
    if not database.startswith("taskbot_quota_test_"):
        pytest.fail("Expected a disposable taskbot_quota_test_ database")
    with closing(
        psycopg2.connect(host=HOST, port=PORT, dbname=database, connect_timeout=3)
    ) as conn:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT current_setting('cluster_name'), current_database()")
            assert cursor.fetchone() == ("taskbot_phase1", database)
            for table in ("OPERATOR_1", "OPERATOR_2"):
                cursor.execute(OperatorDatabaseManager._create_table_sql(table))
        shop = Shop(conn, database)
        shop.manager.ensure_delivery_receipts(conn)
        try:
            yield shop
        finally:
            conn.rollback()  # A failed test can leave its transaction broken.
            with conn, conn.cursor() as cursor:
                cursor.execute(
                    "DROP FUNCTION IF EXISTS "
                    "public.taskbot_grant_month_history(name, name, name)"
                )
                cursor.execute(
                    "DROP TABLE IF EXISTS public.taskbot_customer_returns, "
                    "public.taskbot_customer_months, public.taskbot_month_recording, "
                    "public.taskbot_quota_voids, public.taskbot_quota_receipts, "
                    'public."OPERATOR_1", public."OPERATOR_2"'
                )


@pytest.fixture
def shop(bare: Shop) -> Shop:
    """The same installation with the migration, recording since 15 December 2026."""
    run_sql(bare.conn, "010-customer-month-history.sql")
    bare.started(wib(2026, 12, 15))
    return bare


def test_three_months_at_the_limit_without_a_sale_leave_the_queue(shop: Shop) -> None:
    for month in (1, 2, 3):
        shop.limit(wib(2027, month, 5))
        shop.limit(wib(2027, month, 5), customer=OTHER)
    shop.sale(wib(2027, 2, 4), customer=OTHER)

    assert shop.flagged(date(2027, 4, 1)) == {
        CUSTOMER: (date(2027, 1, 1), date(2027, 3, 1))
    }
    queue = shop.queue(date(2027, 4, 1))
    assert queue[CUSTOMER] == (None, LEFT_OUT)
    assert queue[OTHER] == (1, "Oldest update first")


def three_limits(shop: Shop, *months: int, **fields: Any) -> None:
    for month in months or (1, 2, 3):
        shop.limit(wib(2027, month, 5), **fields)


# --- Recording ---------------------------------------------------------------------------


def test_without_the_migration_nothing_changes(bare: Shop) -> None:
    for month in (1, 2, 3):
        bare.limit(wib(2027, month, 5))
    history = bare.history(date(2027, 4, 1))
    assert (history.state, history.customers) == ("not_installed", ())
    assert bare.queue(date(2027, 4, 1)) == {CUSTOMER: (1, "Oldest update first")}


def test_an_outcome_before_the_start_is_not_recorded(shop: Shop) -> None:
    shop.started(wib(2027, 1, 1, 0))
    shop.limit(wib(2026, 12, 31, 23, 59))
    assert shop.execute("SELECT * FROM public.taskbot_customer_months") == []


@pytest.mark.parametrize("moment", ["", "not a time"])
def test_an_outcome_without_a_valid_time_is_not_recorded(
    shop: Shop, moment: str
) -> None:
    payload = {
        "nik": str(CUSTOMER),
        "status": "skipped_max_kuota",
        "operator_id": "operator_01",
        "finished_at": moment,
    }
    shop.started(wib(2020, 1, 1))
    summary = shop.manager.sync_report_payloads(
        [payload], source="fixture", connection=shop.conn
    )
    assert summary.inserted_or_updated == 1  # The status itself is stored as before.
    assert shop.execute("SELECT * FROM public.taskbot_customer_months") == []


def test_a_new_operator_table_starts_at_its_first_outcome(shop: Shop) -> None:
    shop.execute(
        "DELETE FROM public.taskbot_month_recording WHERE operator_table = 'OPERATOR_2'"
    )
    shop.limit(datetime.now(WIB), operator="operator_02")
    ((started,),) = shop.execute(
        "SELECT started_at FROM public.taskbot_month_recording "
        "WHERE operator_table = 'OPERATOR_2'"
    )
    assert abs(started - datetime.now(WIB)) < timedelta(minutes=1)
    # The outcome came before the start, so its month stays unknown.
    assert shop.execute("SELECT * FROM public.taskbot_customer_months") == []


def test_a_repeated_outcome_changes_nothing(shop: Shop) -> None:
    three_limits(shop)
    stored = "SELECT * FROM public.taskbot_customer_months ORDER BY month_start"
    before = shop.execute(stored)
    three_limits(shop)
    assert shop.execute(stored) == before
    assert len(before) == 3


@pytest.mark.parametrize("day", [3, 7])
def test_a_sale_synced_by_hand_without_a_receipt_counts(shop: Shop, day: int) -> None:
    shop.sale(wib(2027, 1, 2, 9))
    three_limits(shop, 2)
    # Before or after the limit of the same month, and once more: it stays one sale.
    for _ in range(2):
        shop.outcome("completed", wib(2027, 2, day))
    three_limits(shop, 2, 3, 4)
    # The customer row keeps two sale times only, and later sales replace this one.
    for later in (2, 3):
        shop.sale(wib(2027, 5, later))
    assert shop.flagged(date(2027, 6, 1)) == {}


@pytest.mark.parametrize(
    ("status", "waits"), [(" Success ", False), ("skipped_out_of_stock", True)]
)
def test_only_a_receipt_of_a_sale_is_a_sale(
    shop: Shop, status: str, waits: bool
) -> None:
    shop.outcome(status, wib(2027, 2, 3), event=str(uuid4()))
    for later in (2, 3):  # Their times replace it on the customer's row.
        shop.sale(wib(2027, 5, later))
    three_limits(shop)
    assert (CUSTOMER in shop.flagged(date(2027, 6, 1))) is waits


@pytest.mark.parametrize("status", ["completed", " Success "])
def test_a_receipted_sale_synced_again_by_hand_is_not_a_second_sale(
    shop: Shop, status: str
) -> None:
    three_limits(shop, 1)
    event = str(uuid4())
    shop.outcome(status, wib(2027, 2, 3), event=event)
    shop.outcome("completed", wib(2027, 2, 3))
    shop.void(event)
    three_limits(shop, 2, 3)
    assert shop.flagged(date(2027, 4, 1)) == {
        CUSTOMER: (date(2027, 1, 1), date(2027, 3, 1))
    }


@pytest.mark.parametrize("other", ["customer", "status", "operator"])
def test_only_the_receipt_of_the_same_sale_explains_it(shop: Shop, other: str) -> None:
    """A sale synced by hand counts, whatever else has a receipt at the same moment."""
    moment = wib(2027, 2, 3)
    if other == "customer":
        shop.sale(moment, customer=OTHER)
    elif other == "status":
        shop.outcome("skipped_out_of_stock", moment, event=str(uuid4()))
    else:
        event = shop.sale(moment, operator="operator_02")
    shop.outcome("completed", moment)
    if other == "operator":
        shop.void(event, "operator_02")
    three_limits(shop)
    for later in (2, 3):  # Their times replace it on the customer's row.
        shop.sale(wib(2027, 5, later))
    assert shop.flagged(date(2027, 6, 1)) == {}


@pytest.fixture
def limited_login(bare: Shop) -> Iterator[str]:
    """A login that writes the operator tables but has no rights on the history."""
    name = f"taskbot_test_month_{uuid4().hex[:12]}"
    bare.execute(f"CREATE ROLE {name}")
    try:
        bare.execute(
            "GRANT SELECT, INSERT, UPDATE ON "
            f'public."OPERATOR_1", public."OPERATOR_2" TO {name}'
        )
        yield name
    finally:
        bare.conn.rollback()
        bare.execute(f"DROP OWNED BY {name}")
        bare.execute(f"DROP ROLE {name}")


FULL = (
    (
        "GRANT SELECT, INSERT, UPDATE (limit_reached, sale_without_receipt) "
        "ON public.taskbot_customer_months TO {}"
    ),
    "GRANT SELECT, INSERT ON public.taskbot_month_recording TO {}",
    "GRANT SELECT ON public.taskbot_quota_receipts TO {}",
)
# Each is the full set with one right missing.
PARTIAL = {
    "none": (),
    "one flag cannot be updated": (
        FULL[0].replace(", sale_without_receipt", ""),
        *FULL[1:],
    ),
    "receipts cannot be read": FULL[:2],
    "months cannot be read": (FULL[0].replace("SELECT, ", ""), *FULL[1:]),
}


@contextmanager
def writing_as(shop: Shop, login: str, grants: Iterable[str]) -> Iterator[None]:
    for grant in grants:
        shop.execute(grant.format(login))
    shop.execute(f"SET ROLE {login}")
    try:
        yield
    finally:
        shop.execute("RESET ROLE")


@pytest.mark.parametrize("missing", PARTIAL)
def test_a_writer_without_every_right_still_stores_the_status(
    shop: Shop, limited_login: str, missing: str
) -> None:
    with writing_as(shop, limited_login, PARTIAL[missing]):
        shop.limit(wib(2027, 1, 5))
        shop.limit(wib(2027, 1, 6))
    row = shop.execute('SELECT "NIK", "UPDATED_TIME" FROM public."OPERATOR_1"')
    assert row == [(CUSTOMER, datetime(2027, 1, 6, 10))]
    recorded = shop.execute("SELECT limit_reached FROM public.taskbot_customer_months")
    # Only a sale needs to know whether it already has a receipt.
    assert recorded == ([(True,)] if missing == "receipts cannot be read" else [])


def test_a_writer_with_every_right_records(shop: Shop, limited_login: str) -> None:
    with writing_as(shop, limited_login, FULL):
        three_limits(shop)
        shop.outcome("completed", wib(2027, 2, 7))
    assert shop.execute(
        "SELECT limit_reached, sale_without_receipt "
        "FROM public.taskbot_customer_months ORDER BY month_start"
    ) == [(True, False), (True, True), (True, False)]


def test_a_lost_month_at_the_limit_only_ends_the_streak_of_that_customer(
    shop: Shop, limited_login: str
) -> None:
    three_limits(shop, customer=OTHER)
    three_limits(shop, 1, 3)
    with writing_as(shop, limited_login, PARTIAL["one flag cannot be updated"]):
        shop.limit(wib(2027, 2, 5))
        shop.limit(wib(2027, 4, 5), customer=OTHER)
    assert shop.flagged(APR) == {OTHER: (JAN, MAR)}
    assert shop.flagged(date(2027, 5, 1)) == {OTHER: (JAN, MAR)}


def hand_report(folder: Path, *rows: tuple[int, str, str]) -> Path:
    """A report file as `db_management.py sync-report` reads it."""
    path = folder / "report.jsonl"
    path.write_text(
        "".join(
            json.dumps(
                {
                    "nik": str(customer),
                    "status": status,
                    "operator_id": "operator_01",
                    "finished_at": moment,
                }
            )
            + "\n"
            for customer, status, moment in rows
        ),
        encoding="utf-8",
    )
    return path


@pytest.mark.parametrize(
    "missing", ["none", "receipts cannot be read", "one flag cannot be updated"]
)
def test_a_hand_synced_sale_that_cannot_be_remembered_stores_nothing(
    shop: Shop, limited_login: str, tmp_path: Path, missing: str
) -> None:
    three_limits(shop)
    report = hand_report(
        tmp_path,
        (THIRD, "skipped_out_of_stock", "2027-05-06T10:00:00+07:00"),
        (OTHER, "completed", "2027-05-06T10:05:00+07:00"),
    )
    before = shop.execute('SELECT * FROM public."OPERATOR_1" ORDER BY 1')
    with (
        writing_as(shop, limited_login, PARTIAL[missing]),
        pytest.raises(customer_anomalies.MonthHistoryError, match="Nothing"),
    ):
        shop.manager.sync_report_file(report, connection=shop.conn)
    assert shop.execute('SELECT * FROM public."OPERATOR_1" ORDER BY 1') == before
    # Nobody who waits for the owner goes back to the queue because of it.
    assert shop.flagged(date(2027, 6, 1)) == {CUSTOMER: (JAN, MAR)}

    with writing_as(shop, limited_login, FULL):
        summary = shop.manager.sync_report_file(report, connection=shop.conn)
    assert (summary.inserted_or_updated, summary.skipped) == (2, 0)
    assert shop.execute(
        "SELECT customer_number, month_start FROM public.taskbot_customer_months "
        "WHERE sale_without_receipt"
    ) == [(OTHER, date(2027, 5, 1))]
    assert shop.flagged(date(2027, 6, 1)) == {CUSTOMER: (JAN, MAR)}


def test_a_hand_synced_sale_without_a_time_is_refused_with_its_report(
    shop: Shop,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    three_limits(shop)
    report = hand_report(tmp_path, (CUSTOMER, "completed", "yesterday"))
    with pytest.raises(customer_anomalies.MonthHistoryError, match="time"):
        shop.manager.sync_report_file(report, connection=shop.conn)
    assert shop.flagged(APR) == {CUSTOMER: (JAN, MAR)}

    # The command says what to do, not only where its log is.
    monkeypatch.setattr(shop.manager, "ensure_database_and_tables", lambda: None)
    monkeypatch.setattr(
        shop.manager,
        "_connect",
        lambda name: psycopg2.connect(host=HOST, port=PORT, dbname=name),
    )
    monkeypatch.setattr(
        db_management.OperatorDatabaseManager, "from_env", lambda **_: shop.manager
    )
    monkeypatch.setattr(
        db_management,
        "configure_logging",
        lambda **_: dict.fromkeys(("run_id", "json_log_path", "db_json_log_path"), "x"),
    )
    assert db_management.main(["sync-report", str(report)]) == 1
    message = capsys.readouterr().err
    assert "Correct the row's finished_at" in message
    assert str(CUSTOMER) not in message


def test_without_the_migration_such_a_sale_is_stored_as_before(
    bare: Shop, tmp_path: Path
) -> None:
    report = hand_report(tmp_path, (CUSTOMER, "completed", "yesterday"))
    summary = bare.manager.sync_report_file(report, connection=bare.conn)
    assert summary.inserted_or_updated == 1


@pytest.mark.parametrize("start", ["2027-05-10 00:00+07", "infinity"])
def test_a_hand_synced_sale_counts_before_the_start_of_its_table(
    shop: Shop, start: str
) -> None:
    three_limits(shop)
    shop.execute(
        "UPDATE public.taskbot_month_recording SET started_at = %s "
        "WHERE operator_table = 'OPERATOR_2'",
        (start,),
    )
    shop.outcome("completed", wib(2027, 2, 3), operator="operator_02")
    for day in (2, 3):
        shop.sale(wib(2027, 5, day), operator="operator_02")
    assert shop.flagged(date(2027, 6, 1)) == {}


def test_a_worker_sale_needs_no_right_on_the_history(
    shop: Shop, limited_login: str
) -> None:
    three_limits(shop)
    with writing_as(
        shop,
        limited_login,
        ["GRANT SELECT, INSERT ON public.taskbot_quota_receipts TO {}"],
    ):
        shop.sale(wib(2027, 2, 7))
    assert shop.flagged(APR) == {}


# --- Reading -----------------------------------------------------------------------------

JAN, FEB, MAR, APR = (date(2027, month, 1) for month in (1, 2, 3, 4))


@pytest.mark.parametrize("months", [(1, 2), (2, 3), (1, 3), (1, 2, 4), (1, 3, 4)])
def test_a_missing_month_is_unknown_and_breaks_the_streak(
    shop: Shop, months: tuple[int, ...]
) -> None:
    three_limits(shop, *months)
    assert shop.flagged(date(2027, 5, 1)) == {}


def test_the_current_month_does_not_count_yet(shop: Shop) -> None:
    three_limits(shop)
    assert shop.flagged(date(2027, 3, 31)) == {}
    assert shop.flagged(APR) == {CUSTOMER: (JAN, MAR)}


def test_months_follow_the_wib_calendar(shop: Shop) -> None:
    # 31 January 17:30 UTC is 1 February 00:30 in Jakarta.
    for moment in (
        datetime(2027, 1, 31, 17, 30, tzinfo=UTC),
        datetime(2027, 3, 31, 16, 59, 59, tzinfo=UTC),
        datetime(2027, 3, 31, 17, 0, tzinfo=UTC),
    ):
        shop.limit(moment)
    assert shop.flagged(date(2027, 5, 1)) == {CUSTOMER: (FEB, APR)}


@pytest.mark.parametrize(
    ("sold", "expected"),
    [
        (datetime(2027, 1, 31, 16, 59, 59, tzinfo=UTC), {}),
        (datetime(2026, 12, 31, 16, 59, 59, tzinfo=UTC), {CUSTOMER: (JAN, MAR)}),
        (datetime(2027, 3, 31, 17, 0, tzinfo=UTC), {CUSTOMER: (JAN, MAR)}),
    ],
    ids=["last second of January", "last second of December", "first second of April"],
)
def test_a_sale_counts_in_its_wib_month(
    shop: Shop, sold: datetime, expected: dict[int, tuple[date, date]]
) -> None:
    three_limits(shop)
    shop.sale(sold)
    # Only the receipt is left when later sales have replaced the times on the row.
    shop.execute(
        'UPDATE public."OPERATOR_1" SET "LAST_TRANSACTION_TIME" = NULL, '
        '"PREVIOUS_TRANSACTION_TIME" = NULL'
    )
    assert shop.flagged(date(2027, 4, 2)) == expected


def test_the_first_partial_month_does_not_count(shop: Shop) -> None:
    shop.limit(wib(2026, 12, 20))
    three_limits(shop, 1, 2)
    assert shop.flagged(MAR) == {}
    history = shop.history(MAR)
    assert history.state == "collecting"
    assert history.recording_since == wib(2026, 12, 15)
    assert history.first_review_day == APR
    assert shop.history(APR).state == "active"


def test_recording_from_the_first_instant_of_a_month_covers_it(shop: Shop) -> None:
    shop.started(wib(2027, 1, 1, 0))
    assert shop.history(APR).first_review_day == APR
    three_limits(shop)
    assert shop.flagged(APR) == {CUSTOMER: (JAN, MAR)}


def test_starting_again_makes_earlier_months_unknown(shop: Shop) -> None:
    three_limits(shop)
    shop.started(wib(2027, 2, 10))
    history = shop.history(APR)
    assert (history.state, history.customers) == ("collecting", ())
    assert history.first_review_day == date(2027, 6, 1)


def test_the_rule_can_be_stopped_without_losing_the_history(shop: Shop) -> None:
    three_limits(shop)
    shop.execute("UPDATE public.taskbot_month_recording SET started_at = 'infinity'")
    shop.limit(wib(2027, 4, 5))
    history = shop.history(date(2027, 5, 1))
    assert (history.state, history.customers) == ("stopped", ())
    assert (history.recording_since, history.first_review_day) == (None, None)
    assert len(shop.execute("SELECT * FROM public.taskbot_customer_months")) == 3
    # The old start brings the waiting customers back. The month in between stays unknown.
    three_limits(shop, 5, 6)
    shop.started(wib(2026, 12, 15))
    assert shop.flagged(date(2027, 7, 1)) == {CUSTOMER: (JAN, MAR)}


def test_a_sale_of_the_other_operator_counts(shop: Shop) -> None:
    three_limits(shop)
    shop.sale(wib(2027, 2, 3), operator="operator_02")
    shop.execute('DELETE FROM public."OPERATOR_2"')  # Later moved or cleaned up.
    assert shop.flagged(APR) == {}


@pytest.mark.parametrize(
    "column", ["LAST_TRANSACTION_TIME", "PREVIOUS_TRANSACTION_TIME"]
)
@pytest.mark.parametrize("operator", [1, 2])
def test_a_sale_time_on_a_customer_row_counts(
    shop: Shop, column: str, operator: int
) -> None:
    three_limits(shop)
    three_limits(shop, operator="operator_02")
    shop.execute(
        f'UPDATE public."OPERATOR_{operator}" SET "{column}" = %s',
        (datetime(2027, 2, 28, 23, 59, 59),),
    )
    assert shop.flagged(APR) == {}


def test_the_streak_follows_a_customer_who_moves_to_the_other_operator(
    shop: Shop,
) -> None:
    three_limits(shop, 1, 2)
    three_limits(shop, 3, operator="operator_02")
    shop.execute('DELETE FROM public."OPERATOR_1"')
    assert shop.flagged(APR, 1) == {}
    assert shop.flagged(APR, 2) == {CUSTOMER: (JAN, MAR)}
    (waiting,) = shop.history(APR, 2).customers
    assert len(waiting.entry_ids) == 3, "the review names the months of both tables"


def test_months_of_a_table_recorded_later_do_not_count(shop: Shop) -> None:
    three_limits(shop, 1, 2)
    three_limits(shop, 3, operator="operator_02")
    shop.started(wib(2027, 3, 2), "OPERATOR_2")
    assert shop.flagged(APR, 1) == {}
    assert shop.flagged(APR, 2) == {}


def test_a_moved_customer_waits_while_the_new_table_is_stopped_or_collecting(
    shop: Shop,
) -> None:
    three_limits(shop)
    shop.limit(wib(2027, 4, 2), operator="operator_02")
    for started, state in (
        (wib(2027, 3, 2), "collecting"),
        ("infinity", "stopped"),
    ):
        shop.execute(
            "UPDATE public.taskbot_month_recording SET started_at = %s "
            "WHERE operator_table = 'OPERATOR_2'",
            (started,),
        )
        history = shop.history(APR, 2)
        assert history.state == state
        assert [row.customer_number for row in history.customers] == [CUSTOMER]


def test_a_voided_sale_does_not_count(shop: Shop) -> None:
    three_limits(shop, 1)
    event = shop.sale(wib(2027, 2, 3))
    shop.void(event)
    three_limits(shop, 2, 3)
    assert shop.flagged(APR) == {CUSTOMER: (JAN, MAR)}


@pytest.mark.parametrize(
    ("sold_in", "expected"),
    [
        (1, {CUSTOMER: (FEB, APR)}),
        (2, {}),
        (3, {}),
        (4, {CUSTOMER: (JAN, MAR)}),
    ],
)
def test_a_late_sale_inside_four_months_is_judged_again(
    shop: Shop, sold_in: int, expected: dict[int, tuple[date, date]]
) -> None:
    three_limits(shop, 1, 2, 3, 4)
    assert shop.flagged(date(2027, 5, 1)) == {CUSTOMER: (JAN, APR)}
    shop.sale(wib(2027, sold_in, 2))  # A recovered delivery, weeks later.
    assert shop.flagged(date(2027, 5, 1)) == expected


def test_the_review_shows_the_latest_streak(shop: Shop) -> None:
    three_limits(shop, 1, 2, 3, 5, 6, 7)
    assert shop.flagged(date(2027, 8, 1)) == {
        CUSTOMER: (date(2027, 5, 1), date(2027, 7, 1))
    }


def test_the_customer_waits_until_the_owner_decides(shop: Shop) -> None:
    three_limits(shop)
    shop.sale(wib(2027, 6, 1))  # For example from a manual list.
    assert shop.flagged(date(2028, 1, 1)) == {CUSTOMER: (JAN, MAR)}


def test_a_preview_login_that_lost_a_right_gives_no_queue_once_someone_can_wait(
    shop: Shop, limited_login: str
) -> None:
    three_limits(shop)
    day = date(2027, 6, 1)

    def queue_as_reader() -> dict[int, tuple[int | None, str]]:
        shop.execute(f"SET ROLE {limited_login}")
        try:
            return shop.queue(day)
        finally:
            shop.execute("RESET ROLE")

    # A new preview login: it reads the operator tables, and nobody ran the grants.
    with pytest.raises(PreviewAccessError, match="taskbot_grant_month_history"):
        queue_as_reader()
    # The same login while no operator can have three complete months, or none records.
    for start in ("2027-03-01 00:00:01+07", "infinity"):
        shop.execute(
            "UPDATE public.taskbot_month_recording SET started_at = %s", (start,)
        )
        assert queue_as_reader() == {CUSTOMER: (1, "Oldest update first")}
    # One operator is enough: its months can hold a customer of the other one.
    shop.started(wib(2027, 3, 1, 0), "OPERATOR_2")
    with pytest.raises(PreviewAccessError):
        queue_as_reader()


@pytest.mark.parametrize(
    "lost",
    [
        "taskbot_customer_months",
        "taskbot_customer_returns",
        "taskbot_month_recording",
        "taskbot_quota_voids",
    ],
)
def test_a_damaged_history_gives_no_queue(shop: Shop, lost: str) -> None:
    three_limits(shop)
    shop.execute(f"DROP TABLE public.{lost} CASCADE")
    with pytest.raises(PreviewAccessError):
        shop.queue(date(2027, 6, 1))
    if lost in {"taskbot_customer_months", "taskbot_month_recording"}:
        shop.limit(wib(2027, 6, 1))  # The status is stored in any case.
        with pytest.raises(customer_anomalies.MonthHistoryError):
            shop.outcome("completed", wib(2027, 6, 1, 11))


# --- The owner's return ------------------------------------------------------------------


def give_back(shop: Shop, day: datetime, operator: int = 1) -> None:
    """Return every waiting customer as if the owner decided at `day`."""
    for anomaly in shop.history(day.date(), operator).customers:
        with shop.conn, shop.conn.cursor() as cursor:
            customer_anomalies.add_return(
                cursor, operator=operator, anomaly=anomaly, source="cli"
            )
            cursor.execute(
                "UPDATE public.taskbot_customer_returns SET returned_at = %s "
                "WHERE review_id = %s",
                (day, anomaly.review_id),
            )


def test_a_return_counts_again_from_the_next_full_month(shop: Shop) -> None:
    three_limits(shop, 1, 2, 3, 4, 5, 6)
    # 30 April 17:30 UTC is already May in Jakarta, so May does not count either.
    give_back(shop, datetime(2027, 4, 30, 17, 30, tzinfo=UTC).astimezone(WIB))
    for day in (date(2027, 5, 2), date(2027, 7, 1), date(2027, 8, 1)):
        assert shop.flagged(day) == {}
    three_limits(shop, 7, 8)
    assert shop.flagged(date(2027, 8, 31)) == {}
    assert shop.flagged(date(2027, 9, 1)) == {
        CUSTOMER: (date(2027, 6, 1), date(2027, 8, 1))
    }


def test_a_return_covers_the_customer_under_both_operators(shop: Shop) -> None:
    three_limits(shop)
    give_back(shop, wib(2027, 4, 2))
    shop.limit(wib(2027, 4, 5), operator="operator_02")
    assert shop.flagged(date(2027, 5, 1), 1) == {}
    assert shop.flagged(date(2027, 5, 1), 2) == {}


def test_a_late_sale_after_the_return_does_not_bring_the_review_back(
    shop: Shop,
) -> None:
    three_limits(shop, 1, 2, 3, 4)
    give_back(shop, wib(2027, 5, 2))
    shop.sale(wib(2027, 4, 3))
    assert shop.flagged(date(2027, 6, 1)) == {}


# --- Migration 010 -----------------------------------------------------------------------


def columns(shop: Shop, table: str) -> list[Any]:
    return shop.execute(
        "SELECT attname, format_type(atttypid, atttypmod), attnotnull, "
        "pg_get_expr(adbin, adrelid) FROM pg_attribute "
        "LEFT JOIN pg_attrdef ON adrelid = attrelid AND adnum = attnum "
        "WHERE attrelid = to_regclass(%s) AND attnum > 0 ORDER BY attnum",
        (f"public.{table}",),
    )


def constraints(shop: Shop, table: str) -> list[Any]:
    return shop.execute(
        "SELECT contype, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = to_regclass(%s) ORDER BY 1, 2",
        (f"public.{table}",),
    )


def test_the_migration_creates_the_sale_tables_as_taskbot_does(
    bare: Shop, limited_login: str
) -> None:
    names = ("taskbot_quota_receipts", "taskbot_quota_voids")

    def shapes() -> list[Any]:
        return [(columns(bare, name), constraints(bare, name)) for name in names]

    bare.execute(sale_void._CREATE_VOIDS)
    expected = shapes()
    assert all(found for shape in expected for found in shape)
    bare.execute("DROP TABLE public.taskbot_quota_voids, public.taskbot_quota_receipts")
    # The migration may run as another role than the owner of the application's tables.
    bare.execute(f'ALTER TABLE public."OPERATOR_1" OWNER TO {limited_login}')
    run_sql(bare.conn, "010-customer-month-history.sql")
    assert shapes() == expected
    owners = bare.execute(
        "SELECT DISTINCT relowner FROM pg_class WHERE oid IN "
        "('public.taskbot_quota_receipts'::regclass, "
        "'public.taskbot_quota_voids'::regclass, 'public.\"OPERATOR_1\"'::regclass)"
    )
    assert len(owners) == 1


def test_the_migration_keeps_existing_sales_and_starts_empty(bare: Shop) -> None:
    three_limits(bare)
    event = bare.sale(wib(2027, 3, 6))
    before = bare.queue(APR)
    run_sql(bare.conn, "010-customer-month-history.sql")
    assert bare.queue(APR) == before
    assert bare.execute("SELECT * FROM public.taskbot_customer_months") == []
    ((stored,),) = bare.execute("SELECT event_id FROM public.taskbot_quota_receipts")
    assert str(stored) == event


def test_undo_refuses_while_history_exists_and_then_restores(shop: Shop) -> None:
    three_limits(shop)
    with pytest.raises(psycopg2.errors.lookup("P0001"), match="history exists"):
        run_sql(shop.conn, "010-customer-month-history.undo.sql")
    assert shop.flagged(APR) == {CUSTOMER: (JAN, MAR)}
    shop.execute("DELETE FROM public.taskbot_customer_months")
    run_sql(shop.conn, "010-customer-month-history.undo.sql")
    assert shop.history(APR).state == "not_installed"
    shop.sale(wib(2027, 4, 5))  # The receipts still work.
    run_sql(shop.conn, "010-customer-month-history.sql")  # And 010 can come back.
    assert shop.history(APR).state != "not_installed"
