"""Void one delivered sale on a disposable database of the local test cluster.

Opt in with TASKBOT_QUOTA_TEST_DB (a `taskbot_quota_test_` database on
127.0.0.1:55432) and PGUSER/PGPASSWORD. Every customer number is synthetic.
"""

import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from uuid import uuid4

import psycopg2
import psycopg2.errors
import pytest

from src.database.operator_quota_store.operator_store import (
    DatabaseConfig,
    OperatorDatabaseManager,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import recover_quota, report_syncer, sale_void
from src.database.quota_delivery.sale_void import ROW_FIELDS

TABLES = {"operator_01": "OPERATOR_1", "operator_02": "OPERATOR_2"}


@pytest.fixture
def pg(monkeypatch, tmp_path):
    database = os.getenv("TASKBOT_QUOTA_TEST_DB")
    if not database:
        pytest.skip(
            "Set TASKBOT_QUOTA_TEST_DB to opt in to the isolated PostgreSQL tests"
        )
    if not database.startswith("taskbot_quota_test_"):
        pytest.fail("Expected a disposable taskbot_quota_test_ database")
    manager = OperatorDatabaseManager(
        DatabaseConfig(
            "127.0.0.1",
            55432,
            database,
            os.environ["PGUSER"],
            os.environ["PGPASSWORD"],
        ),
        OperatorTargets(
            tuple(
                OperatorTarget(table, f"Fixture {operator}", operator_id=operator)
                for operator, table in TABLES.items()
            )
        ),
    )
    with closing(manager.open_connection()) as conn:
        with conn, conn.cursor() as cursor:
            cursor.execute(
                "SELECT current_setting('cluster_name'), current_database(), "
                "host(inet_server_addr()), inet_server_port()"
            )
            assert cursor.fetchone() == ("taskbot_phase1", database, "127.0.0.1", 55432)
            for table in TABLES.values():
                cursor.execute(OperatorDatabaseManager._create_table_sql(table))
        manager.ensure_delivery_receipts(conn)
    monkeypatch.setattr(
        recover_quota.OperatorDatabaseManager, "from_env", lambda: manager
    )
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    monkeypatch.delenv("PGOPTIONS", raising=False)
    yield manager
    query(
        manager,
        'DROP TABLE IF EXISTS public."OPERATOR_1", public."OPERATOR_2", '
        "public.taskbot_quota_receipts, public.taskbot_quota_voids",
    )


@pytest.fixture
def no_voids_table(pg):
    """Start without the voids table and prove afterwards that nothing created it."""
    query(pg, "DROP TABLE IF EXISTS public.taskbot_quota_voids")
    yield
    assert voids_table(pg) is None


def voids_table(manager):
    return query(manager, "SELECT to_regclass('public.taskbot_quota_voids')")[0][0]


def query(manager, statement, params=()):
    with closing(manager.open_connection()) as conn, conn, conn.cursor() as cursor:
        cursor.execute(statement, params)
        return cursor.fetchall() if cursor.description else None


def deliver(manager, number, when, *, operator="operator_01", status="completed"):
    event = str(uuid4())
    with closing(manager.open_connection()) as conn:
        manager.sync_report_payloads(
            [
                {
                    "nik": str(number),
                    "operator_id": operator,
                    "status": status,
                    "finished_at": when.isoformat(),
                    "nama_pengguna": "Fixture Customer",
                    "jenis_pengguna": "Fixture Type",
                }
            ],
            source="fixture-run/items.jsonl",
            connection=conn,
            delivery_id=event,
        )
    return event


def report(manager, number, when, status):
    """Sync a non-sale report row the way the ordinary path does."""
    with closing(manager.open_connection()) as conn:
        manager.sync_report_payloads(
            [
                {
                    "nik": str(number),
                    "operator_id": "operator_01",
                    "status": status,
                    "finished_at": when.isoformat(),
                }
            ],
            source="fixture-run/items.jsonl",
            connection=conn,
        )


def row(manager, number, table="OPERATOR_1"):
    fields = ", ".join(f'"{field}"' for field in ROW_FIELDS)
    found = query(manager, f'SELECT {fields} FROM "{table}" WHERE "NIK"=%s', (number,))
    return dict(zip(ROW_FIELDS, found[0], strict=True)) if found else None


def voids(manager, number):
    if voids_table(manager) is None:
        return []
    return query(
        manager,
        "SELECT event_id::text, operator_table, before_row, after_row "
        "FROM public.taskbot_quota_voids WHERE nik=%s",
        (number,),
    )


def receipts(manager, number):
    return query(
        manager,
        "SELECT event_id::text, operator_table, event_time, status "
        "FROM public.taskbot_quota_receipts WHERE nik=%s ORDER BY event_time",
        (number,),
    )


def state(manager, number):
    return (
        row(manager, number),
        row(manager, number, "OPERATOR_2"),
        receipts(manager, number),
        voids(manager, number),
    )


def local(when):
    return when.astimezone().replace(tzinfo=None)


def sale_times(count):
    month_start = (
        datetime.now()
        .astimezone()
        .replace(day=1, hour=8, minute=0, second=0, microsecond=0)
    )
    return [month_start + timedelta(hours=hour, seconds=0.25) for hour in range(count)]


def customer():
    return uuid4().int % 10**13 + 10**15


@pytest.fixture
def answer(monkeypatch):
    prompts = []
    replies = []

    def reply(prompt):
        prompts.append(prompt)
        value = replies.pop(0)
        if isinstance(value, type):
            raise value()
        if callable(value):
            return value()
        return value

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", reply)
    return replies, prompts


def run(argv):
    try:
        recover_quota.main(argv)
    except SystemExit as exc:
        return exc.code
    return 0


def test_void_reverses_the_latest_sale_exactly(pg, answer, capsys):
    number = customer()
    first, second, third = sale_times(3)
    deliver(pg, number, first)
    deliver(pg, number, second)
    event = deliver(pg, number, third)
    before = row(pg, number)
    assert before == {
        "OPERATOR": "Fixture operator_01",
        "NAMA_KONSUMER": "Fixture Customer",
        "JENIS_PENGGUNA": "Fixture Type",
        "KUOTA": 3,
        "MAX_KUOTA": 3,
        "CONFLICT": False,
        "STATUS_CODE": 200,
        "STATUS_CODE_DESCRIPTION": "Transaction successful",
        "PROBLEM": "",
        "LAST_TRANSACTION_TIME": local(third),
        "PREVIOUS_TRANSACTION_TIME": local(second),
        "UPDATED_TIME": local(third),
        "CREATED_TIME": local(first),
    }
    receipts_before = receipts(pg, number)
    replies, prompts = answer
    replies.append("y")

    assert run(["operator_01", "void-sale", event]) == 0

    after = row(pg, number)
    assert after == {
        **before,
        "KUOTA": 2,
        "MAX_KUOTA": 2,
        "STATUS_CODE": 0,
        "STATUS_CODE_DESCRIPTION": "Sale voided",
        "LAST_TRANSACTION_TIME": local(second),
        "PREVIOUS_TRANSACTION_TIME": local(first),
    }
    assert receipts(pg, number) == receipts_before
    [(voided, table, before_row, after_row)] = voids(pg, number)
    assert (voided, table) == (event, "OPERATOR_1")
    assert before_row == {
        "KUOTA": 3,
        "MAX_KUOTA": 3,
        "LAST_TRANSACTION_TIME": local(third).isoformat(),
        "PREVIOUS_TRANSACTION_TIME": local(second).isoformat(),
        "STATUS_CODE": 200,
        "STATUS_CODE_DESCRIPTION": "Transaction successful",
        "UPDATED_TIME": local(third).isoformat(),
    }
    assert after_row == {
        "KUOTA": 2,
        "MAX_KUOTA": 2,
        "LAST_TRANSACTION_TIME": local(second).isoformat(),
        "PREVIOUS_TRANSACTION_TIME": local(first).isoformat(),
        "STATUS_CODE": 0,
        "STATUS_CODE_DESCRIPTION": "Sale voided",
        "UPDATED_TIME": local(third).isoformat(),
    }
    masked = "****" + str(number)[-4:]
    out = capsys.readouterr()
    assert out.err == ""
    assert out.out.splitlines() == [
        (
            f"Void sale {event} for customer number {masked} on operator_01 "
            f"(OPERATOR_1), sold at {third.astimezone().isoformat()}:"
        ),
        "  OPERATOR: Fixture operator_01 (unchanged)",
        "  NAMA_KONSUMER: Fixture Customer (unchanged)",
        "  JENIS_PENGGUNA: Fixture Type (unchanged)",
        "  KUOTA: 3 -> 2",
        "  MAX_KUOTA: 3 -> 2",
        "  CONFLICT: False (unchanged)",
        "  STATUS_CODE: 200 -> 0",
        "  STATUS_CODE_DESCRIPTION: Transaction successful -> Sale voided",
        "  PROBLEM: '' (unchanged)",
        (
            f"  LAST_TRANSACTION_TIME: {local(third).isoformat(' ')} -> "
            f"{local(second).isoformat(' ')}"
        ),
        (
            f"  PREVIOUS_TRANSACTION_TIME: {local(second).isoformat(' ')} -> "
            f"{local(first).isoformat(' ')}"
        ),
        f"  UPDATED_TIME: {local(third).isoformat(' ')} (unchanged)",
        f"  CREATED_TIME: {local(first).isoformat(' ')} (unchanged)",
        f"Sale {event} voided.",
    ]
    assert prompts == ["Void this sale and write these changes? [y/N] "]
    assert str(number) not in out.out


def test_second_void_and_replayed_delivery_change_nothing(pg, answer, capsys):
    number = customer()
    first, second = sale_times(2)
    deliver(pg, number, first)
    event = deliver(pg, number, second)
    replies, _ = answer
    replies.extend(["y", "y"])  # A second prompt must never be reached.
    assert run(["operator_01", "void-sale", event]) == 0
    voided = state(pg, number)
    capsys.readouterr()

    assert run(["operator_01", "void-sale", event]) == 8
    err = capsys.readouterr().err
    assert err.startswith(f"Sale {event} was already voided at ")
    assert err.endswith(". Nothing was changed.\n")
    with closing(pg.open_connection()) as conn:
        pg.sync_report_payloads(
            [
                {
                    "nik": str(number),
                    "operator_id": "operator_01",
                    "status": "completed",
                    "finished_at": second.isoformat(),
                    "nama_pengguna": "Fixture Customer",
                    "jenis_pengguna": "Fixture Type",
                }
            ],
            source="fixture-run/items.jsonl",
            connection=conn,
            delivery_id=event,
        )
    assert state(pg, number) == voided
    assert replies == ["y"]


def test_sales_lists_receipts_with_void_marker(pg, answer, capsys):
    number = customer()
    first, second = sale_times(2)
    early = deliver(pg, number, first)
    late = deliver(pg, number, second)
    deliver(pg, customer(), second)
    assert run(["operator_01", "sales", str(number)]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"{early} | Sale time: {first.isoformat()} | Status: completed | Voided: no",
        f"{late} | Sale time: {second.isoformat()} | Status: completed | Voided: no",
    ]
    replies, _ = answer
    replies.append("yes")
    assert run(["operator_01", "void-sale", late]) == 0
    capsys.readouterr()
    assert run(["operator_01", "sales", str(number)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].endswith("Voided: no")
    assert lines[1].startswith(f"{late} | Sale time: {second.isoformat()} ")
    assert "Voided: no" not in lines[1]
    assert run(["operator_02", "sales", str(number)]) == 0
    assert capsys.readouterr().out == (
        "No delivered sales for this customer on operator_02.\n"
    )


def test_voids_can_walk_back_from_the_latest_sale(pg, answer):
    number = customer()
    first, second = sale_times(2)
    early = deliver(pg, number, first)
    late = deliver(pg, number, second)
    replies, _ = answer
    replies.extend(["y", "y"])
    assert run(["operator_01", "void-sale", late]) == 0
    assert run(["operator_01", "void-sale", early]) == 0
    after = row(pg, number)
    assert (after["KUOTA"], after["MAX_KUOTA"]) == (0, 0)
    assert after["LAST_TRANSACTION_TIME"] is None
    assert after["PREVIOUS_TRANSACTION_TIME"] is None
    assert after["STATUS_CODE_DESCRIPTION"] == "Sale voided"


def test_first_sale_void_keeps_the_row_at_zero(pg, answer):
    number = customer()
    [when] = sale_times(1)
    event = deliver(pg, number, when)
    replies, _ = answer
    replies.append("y")
    assert run(["operator_01", "void-sale", event]) == 0
    after = row(pg, number)
    assert after["KUOTA"] == after["MAX_KUOTA"] == 0
    assert after["LAST_TRANSACTION_TIME"] is None
    assert after["PREVIOUS_TRANSACTION_TIME"] is None
    assert after["UPDATED_TIME"] == after["CREATED_TIME"] == local(when)


def test_higher_max_and_later_status_stay(pg, answer):
    number = customer()
    first, second = sale_times(2)
    event = deliver(pg, number, first)
    query(pg, 'UPDATE "OPERATOR_1" SET "MAX_KUOTA"=4 WHERE "NIK"=%s', (number,))
    report(pg, number, second, "skipped_out_of_stock")
    before = row(pg, number)
    assert before["STATUS_CODE_DESCRIPTION"] == "Sellable stock unavailable"
    replies, _ = answer
    replies.append("y")
    assert run(["operator_01", "void-sale", event]) == 0
    assert row(pg, number) == {
        **before,
        "KUOTA": 0,
        "LAST_TRANSACTION_TIME": None,
        "PREVIOUS_TRANSACTION_TIME": None,
    }


def _refusal_case(pg, case):
    number = customer()
    first, second = sale_times(2)
    if case == "unknown event":
        deliver(pg, number, first)
        return number, str(uuid4()), "has no delivery receipt."
    if case == "not a canonical ID":
        event = deliver(pg, number, first)
        return number, event.upper(), "has no delivery receipt."
    if case == "wrong operator":
        event = deliver(pg, number, first, operator="operator_02")
        return number, event, "belongs to another operator table (OPERATOR_2)."
    if case == "not confirmed":
        event = deliver(pg, number, first)
        query(
            pg,
            "UPDATE public.taskbot_quota_receipts SET status='skipped_out_of_stock' "
            "WHERE event_id=%s",
            (event,),
        )
        return number, event, "is not a confirmed sale."
    if case == "not the latest sale":
        event = deliver(pg, number, first)
        deliver(pg, number, second)
        return (
            number,
            event,
            "is not the customer's most recent sale (a later sale receipt exists).",
        )
    if case == "same-time sale":
        event = deliver(pg, number, first)
        deliver(pg, number, first)
        return (
            number,
            event,
            "is not the customer's most recent sale (a later sale receipt exists).",
        )
    if case == "last time differs":
        event = deliver(pg, number, first)
        query(
            pg,
            'UPDATE "OPERATOR_1" SET "LAST_TRANSACTION_TIME"=%s WHERE "NIK"=%s',
            (local(second), number),
        )
        return (
            number,
            event,
            (
                "is not the customer's most recent sale "
                "(LAST_TRANSACTION_TIME is not this sale)."
            ),
        )
    if case == "kuota 0":
        event = deliver(pg, number, first)
        query(pg, 'UPDATE "OPERATOR_1" SET "KUOTA"=0 WHERE "NIK"=%s', (number,))
        return number, event, "cannot be voided because KUOTA is 0."
    if case == "missing row":
        event = deliver(pg, number, first)
        query(pg, 'DELETE FROM "OPERATOR_1" WHERE "NIK"=%s', (number,))
        return number, event, "has no customer row in OPERATOR_1."
    if case == "updated before sale":
        event = deliver(pg, number, first)
        query(
            pg,
            'UPDATE "OPERATOR_1" SET "UPDATED_TIME"=%s WHERE "NIK"=%s',
            (local(first) - timedelta(hours=1), number),
        )
        return (
            number,
            event,
            "does not match the customer row (UPDATED_TIME is before the sale).",
        )
    if case == "previous not before sale":
        event = deliver(pg, number, first)
        query(
            pg,
            'UPDATE "OPERATOR_1" SET "PREVIOUS_TRANSACTION_TIME"=%s WHERE "NIK"=%s',
            (local(first), number),
        )
        return (
            number,
            event,
            (
                "does not match the customer row "
                "(PREVIOUS_TRANSACTION_TIME is not before the sale)."
            ),
        )
    raise AssertionError(case)


@pytest.mark.parametrize(
    "case",
    [
        "unknown event",
        "not a canonical ID",
        "wrong operator",
        "not confirmed",
        "not the latest sale",
        "same-time sale",
        "last time differs",
        "kuota 0",
        "missing row",
        "updated before sale",
        "previous not before sale",
    ],
)
def test_refusals_change_nothing(pg, no_voids_table, answer, capsys, case):
    number, event, message = _refusal_case(pg, case)
    before = state(pg, number)
    replies, prompts = answer
    replies.append("y")
    assert run(["operator_01", "void-sale", event]) == 8
    result = capsys.readouterr()
    assert result.err == f"Sale {event} {message} Nothing was changed.\n"
    assert result.out == ""
    assert prompts == []
    assert state(pg, number) == before


@pytest.mark.parametrize(
    ("interactive", "reply", "message"),
    [
        (True, "", "Confirmation declined. Nothing was changed."),
        (True, "n", "Confirmation declined. Nothing was changed."),
        (True, "yep", "Confirmation declined. Nothing was changed."),
        (True, EOFError, "Confirmation declined. Nothing was changed."),
        (True, KeyboardInterrupt, "Confirmation declined. Nothing was changed."),
        (
            False,
            "y",
            "Confirmation requires an interactive terminal. Nothing was changed.",
        ),
    ],
)
def test_declined_confirmation_changes_nothing(
    pg, no_voids_table, answer, capsys, monkeypatch, interactive, reply, message
):
    number = customer()
    [when] = sale_times(1)
    event = deliver(pg, number, when)
    before = state(pg, number)
    replies, prompts = answer
    replies.append(reply)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: interactive)
    assert run(["operator_01", "void-sale", event]) == 7
    assert capsys.readouterr().err == message + "\n"
    assert state(pg, number) == before
    assert len(prompts) == (1 if interactive else 0)


@pytest.mark.parametrize("stage", ["before_update", "after_update"])
def test_failure_inside_the_write_rolls_back_everything(pg, answer, monkeypatch, stage):
    number = customer()
    first, second = sale_times(2)
    deliver(pg, number, first)
    event = deliver(pg, number, second)
    before = state(pg, number)
    write = sale_void._write_row

    def fail(cursor, plan):
        if stage == "after_update":
            write(cursor, plan)
        raise RuntimeError("interrupted inside the void")

    monkeypatch.setattr(sale_void, "_write_row", fail)
    replies, _ = answer
    replies.append("y")
    with pytest.raises(RuntimeError, match="interrupted inside the void"):
        recover_quota.main(["operator_01", "void-sale", event])
    assert state(pg, number) == before


def test_change_after_preview_is_refused(pg, answer, capsys):
    number = customer()
    first, second = sale_times(2)
    event = deliver(pg, number, first)
    replies, _ = answer

    def concurrent_sale():
        deliver(pg, number, second)
        return "y"

    replies.append(concurrent_sale)
    assert run(["operator_01", "void-sale", event]) == 8
    assert capsys.readouterr().err.endswith(
        f"Sale {event} is not the customer's most recent sale "
        "(a later sale receipt exists). Nothing was changed.\n"
    )
    after = row(pg, number)
    assert (after["KUOTA"], after["LAST_TRANSACTION_TIME"]) == (2, local(second))
    assert voids(pg, number) == []


def test_preview_mismatch_under_lock_is_refused(pg, no_voids_table, answer, capsys):
    number = customer()
    [when] = sale_times(1)
    event = deliver(pg, number, when)
    replies, _ = answer

    def concurrent_edit():
        query(pg, 'UPDATE "OPERATOR_1" SET "MAX_KUOTA"=7 WHERE "NIK"=%s', (number,))
        return "y"

    replies.append(concurrent_edit)
    assert run(["operator_01", "void-sale", event]) == 8
    assert capsys.readouterr().err == (
        f"Sale {event} changed after the preview. Run void-sale again. "
        "Nothing was changed.\n"
    )
    assert row(pg, number)["KUOTA"] == 1
    assert voids(pg, number) == []


def _hold_row_lock(manager, number, holding, *, change, patience=8.0):
    """Hold FOR UPDATE on one customer row from a second connection.

    Once another backend waits for this lock, either change the row and
    commit, or (without `change`) keep the lock until nothing waits any more.
    Give up after `patience` seconds. Return whether a waiter was seen.
    """
    saw_waiter = False
    with (
        closing(manager.open_connection()) as holder,
        closing(manager.open_connection()) as watcher,
    ):
        watcher.autocommit = True
        with holder, holder.cursor() as cursor:
            cursor.execute(
                'SELECT 1 FROM "OPERATOR_1" WHERE "NIK"=%s FOR UPDATE', (number,)
            )
            pid = holder.get_backend_pid()
            holding.set()
            deadline = datetime.now() + timedelta(seconds=patience)
            with watcher.cursor() as watch:
                while datetime.now() < deadline:
                    watch.execute(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE %s = ANY(pg_blocking_pids(pid))",
                        (pid,),
                    )
                    waiting = watch.fetchone()[0] > 0
                    saw_waiter = saw_waiter or waiting
                    if saw_waiter and (change or not waiting):
                        break
                    threading.Event().wait(0.05)
            if saw_waiter and change:
                cursor.execute(
                    'UPDATE "OPERATOR_1" SET "MAX_KUOTA"=7 WHERE "NIK"=%s', (number,)
                )
    return saw_waiter


def _hold_row_after_preview(pool, pg, replies, number, *, change):
    """Start the lock holder when the prompt is answered, before the write."""
    holding = threading.Event()
    started = []

    def start_holder():
        started.append(pool.submit(_hold_row_lock, pg, number, holding, change=change))
        assert holding.wait(5)
        return "y"

    replies.append(start_holder)
    return started


def test_void_waits_for_the_row_lock_and_sees_the_committed_change(
    pg, no_voids_table, answer, capsys
):
    number = customer()
    [when] = sale_times(1)
    event = deliver(pg, number, when)
    replies, _ = answer
    with ThreadPoolExecutor(1) as pool:
        holder = _hold_row_after_preview(pool, pg, replies, number, change=True)
        assert run(["operator_01", "void-sale", event]) == 8
        assert holder[0].result(10) is True
    assert capsys.readouterr().err == (
        f"Sale {event} changed after the preview. Run void-sale again. "
        "Nothing was changed.\n"
    )
    after = row(pg, number)
    assert (after["KUOTA"], after["MAX_KUOTA"]) == (1, 7)
    assert after["LAST_TRANSACTION_TIME"] == local(when)


def test_void_blocked_by_a_row_lock_times_out_and_changes_nothing(
    pg, no_voids_table, answer
):
    number = customer()
    [when] = sale_times(1)
    event = deliver(pg, number, when)
    before = state(pg, number)
    replies, _ = answer
    with ThreadPoolExecutor(1) as pool:
        holder = _hold_row_after_preview(pool, pg, replies, number, change=False)
        with pytest.raises(psycopg2.errors.QueryCanceled):
            recover_quota.main(["operator_01", "void-sale", event])
        assert holder[0].result(10) is True
    assert state(pg, number) == before


def test_void_holds_the_operator_journal_lease(pg, answer, capsys):
    number = customer()
    [when] = sale_times(1)
    event = deliver(pg, number, when)
    before = state(pg, number)
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        syncer.open_journal("operator_01", pg)
        assert run(["operator_01", "void-sale", event]) == 5
    assert "is locked or unavailable" in capsys.readouterr().err
    assert state(pg, number) == before


def test_void_connects_only_to_the_configured_test_database(pg, answer, monkeypatch):
    number = customer()
    [when] = sale_times(1)
    event = deliver(pg, number, when)
    seen = []
    connect = psycopg2.connect

    def record(**kwargs):
        seen.append((kwargs["host"], kwargs["port"], kwargs["dbname"]))
        return connect(**kwargs)

    monkeypatch.setattr(recover_quota.psycopg2, "connect", record)
    replies, _ = answer
    replies.append("y")
    assert run(["operator_01", "void-sale", event]) == 0
    assert set(seen) == {("127.0.0.1", 55432, pg.config.name)}
