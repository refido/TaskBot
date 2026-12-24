"""Status rules on PostgreSQL: the queue, code 500 and 520 rows, and the owner's release.

Opt in with TASKBOT_QUOTA_TEST_DB, a disposable `taskbot_quota_test_` database on the local
test cluster. Synthetic rows only. Status plan of 2026-12-16, DEC-089 and DEC-090.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg2
import pytest

from src.database.customer_selection_preview import read_preview
from src.database.operator_quota_store import nik_parsing_release as release
from src.database.operator_quota_store.operator_store import (
    DatabaseConfig,
    OperatorDatabaseManager,
    OperatorTarget,
    OperatorTargets,
)
from src.reporting.run_summaries import classification
from src.shared import nik_parser, status_rules

HOST, PORT = "127.0.0.1", 55432
DAY = date(2026, 12, 16)
OLD = datetime(2026, 12, 10, 9, 0)
# Synthetic fixture numbers that other tests also use: province 35, regency 35.73,
# district 35.73.05. Each one parses from index 1 on; index 0 has birth-day code 00.
NUMBERS = (
    3573050012869999,
    3573050101000001,
    3573050101000002,
    3573050101000003,
    3573050101000005,
    3573050101000006,
    3573050101000007,
    3573050101000100,
    3573050101000105,
    3573050101000106,
    3573050101000107,
    3573050101000108,
    3573050101000112,
    3573050101000201,
    3573050101000202,
    3573050101000203,
    3573050101000204,
    3573050101000205,
    3573050101720003,
    3573051412869999,
)


def number(index: int) -> int:
    return NUMBERS[index]


@pytest.fixture
def pg() -> Iterator[tuple[Any, OperatorDatabaseManager]]:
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
                cursor.execute(f'TRUNCATE public."{table}"')
        manager = OperatorDatabaseManager(
            DatabaseConfig(HOST, PORT, database, "fixture", ""),
            OperatorTargets(
                (OperatorTarget("OPERATOR_1", "Fixture", operator_id="operator_01"),)
            ),
        )
        manager.ensure_delivery_receipts(conn)
        yield conn, manager
        conn.rollback()  # A failed test can leave its transaction broken.
        with conn, conn.cursor() as cursor:
            cursor.execute(
                'DROP TABLE public."OPERATOR_1", public."OPERATOR_2", '
                "public.taskbot_quota_receipts"
            )


def insert(conn: Any, table: str, nik: int, description: str, **fields: Any) -> None:
    values = {
        "NIK": nik,
        "OPERATOR": "Fixture",
        "KUOTA": 2,
        "MAX_KUOTA": 5,
        "CONFLICT": True,
        "PROBLEM": "kept problem text",
        "UPDATED_TIME": OLD,
        "CREATED_TIME": OLD - timedelta(days=30),
        "NAMA_KONSUMER": "Example",
        "STATUS_CODE": 422,
        "STATUS_CODE_DESCRIPTION": description,
        "LAST_TRANSACTION_TIME": OLD - timedelta(days=20),
        **fields,
    }
    columns = ", ".join(f'"{name}"' for name in values)
    marks = ", ".join(["%s"] * len(values))
    with conn, conn.cursor() as cursor:
        cursor.execute(
            f'INSERT INTO public."{table}" ({columns}) VALUES ({marks})',
            list(values.values()),
        )


def row(conn: Any, table: str, nik: int) -> dict[str, Any]:
    with conn, conn.cursor() as cursor:
        cursor.execute(f'SELECT * FROM public."{table}" WHERE "NIK" = %s', (nik,))
        names = [column.name for column in cursor.description]
        return dict(zip(names, cursor.fetchone(), strict=True))


def queue(conn: Any, day: date, operator: int = 1) -> dict[int, tuple[int | None, str]]:
    with conn, conn.cursor() as cursor:
        rows = read_preview(
            cursor,
            operator=operator,
            business_day=day,
            first_processing_day=False,
            outside_sales=None,
        )
    return {nik: (position, reason) for position, nik, _, reason in rows}


def sync(manager: OperatorDatabaseManager, conn: Any, nik: int, status: str) -> None:
    manager.sync_report_payloads(
        [
            {
                "nik": nik,
                "operator_id": "operator_01",
                "status": status,
                "finished_at": datetime.now().astimezone().isoformat(),
            }
        ],
        source="dummy-report",
        connection=conn,
    )


# --- Queue rules on stored rows -------------------------------------------------------


def test_each_stored_description_gets_its_queue_rule_on_later_days(pg) -> None:
    conn, _ = pg
    rules = sorted(status_rules.QUEUE_RULES.items())
    for index, (description, _) in enumerate(rules):
        insert(conn, "OPERATOR_1", number(index), description)
    for day in (DAY, DAY + timedelta(days=1), DAY + timedelta(days=40)):
        offered = queue(conn, day)
        for index, (description, rule) in enumerate(rules):
            position, reason = offered[number(index)]
            if rule == "never":
                assert (position, reason) == (None, description), (day, description)
            elif rule == "owner_review":
                expected = (
                    "NIK parsing failed needs owner check"
                    if description == "NIK parsing failed"
                    else description
                )
                assert (position, reason) == (None, expected), (day, description)
            elif rule == "next_month" and day.month == OLD.month:
                assert (position, reason) == (
                    None,
                    "Maximum quota retry waits until next month",
                ), day
            else:
                assert position is not None, (day, description, reason)


def test_unusual_transaction_and_mismatch_stay_out_after_a_month(pg) -> None:
    conn, _ = pg
    for index, description in enumerate(
        (
            "Unusual transaction at another base",
            "Consumer NIK mismatch",
            "Transaction skipped",
            "Unknown skip, needs owner check",
        )
    ):
        insert(conn, "OPERATOR_1", number(index), description)
    offered = queue(conn, DAY + timedelta(days=60))
    assert all(position is None for position, _ in offered.values())


# --- Code 500 and 520 rows, and the queue afterwards -----------------------------------


@pytest.mark.parametrize("status", ["error", "browser timeout error"])
def test_code_500_keeps_an_existing_row(pg, status) -> None:
    conn, manager = pg
    week_ago = datetime.now() - timedelta(days=6)
    insert(
        conn,
        "OPERATOR_1",
        number(1),
        "Sellable stock unavailable",
        STATUS_CODE=409,
        UPDATED_TIME=week_ago,
    )
    insert(
        conn,
        "OPERATOR_1",
        number(2),
        "Consumer not registered",
        STATUS_CODE=404,
        UPDATED_TIME=week_ago,
    )
    insert(
        conn,
        "OPERATOR_1",
        number(3),
        "Max kuota reached",
        STATUS_CODE=409,
        UPDATED_TIME=datetime.now().replace(day=1, hour=0, minute=1),
    )
    before = {index: row(conn, "OPERATOR_1", number(index)) for index in (1, 2, 3)}
    for index in (1, 2, 3):
        sync(manager, conn, number(index), status)
    assert {index: row(conn, "OPERATOR_1", number(index)) for index in (1, 2, 3)} == (
        before
    )
    today = datetime.now().date()
    offered = queue(conn, today)
    # The kept eligible row is offered the same day (API Q28, DEC-087).
    assert offered[number(1)][0] is not None
    assert offered[number(2)] == (None, "Consumer not registered")
    assert offered[number(3)] == (None, "Maximum quota retry waits until next month")


@pytest.mark.parametrize("status", ["error", "browser timeout error"])
def test_code_500_writes_a_new_customer_who_waits_until_the_next_day(
    pg, status
) -> None:
    conn, manager = pg
    sync(manager, conn, number(1), status)
    stored = row(conn, "OPERATOR_1", number(1))
    assert (stored["STATUS_CODE"], stored["STATUS_CODE_DESCRIPTION"]) == (
        500,
        "Transaction error",
    )
    day = stored["UPDATED_TIME"].date()
    assert queue(conn, day)[number(1)] == (None, "Outcome already recorded today")
    assert queue(conn, day + timedelta(days=1))[number(1)][0] is not None


def test_code_520_replaces_an_existing_row(pg) -> None:
    conn, manager = pg
    insert(conn, "OPERATOR_1", number(1), "Consumer not registered", STATUS_CODE=404)
    sync(manager, conn, number(1), "stopped")
    stored = row(conn, "OPERATOR_1", number(1))
    assert (stored["STATUS_CODE"], stored["STATUS_CODE_DESCRIPTION"]) == (
        520,
        "Unknown transaction status",
    )


@pytest.mark.parametrize(
    ("status", "description"),
    [
        ("skipped_nik_mismatch", "Consumer NIK mismatch"),
        ("skipped_new_dialog", "Unknown skip, needs owner check"),
        ("skipped_x_error", "Unknown skip, needs owner check"),
        (
            classification._UNUSUAL_TRANSACTION_OTHER_BASE_STATUS,
            "Unusual transaction at another base",
        ),
    ],
)
def test_new_skip_rows_are_stored_and_kept_out(pg, status, description) -> None:
    conn, manager = pg
    insert(conn, "OPERATOR_1", number(1), "Sellable stock unavailable", STATUS_CODE=409)
    sync(manager, conn, number(1), status)
    stored = row(conn, "OPERATOR_1", number(1))
    assert stored["STATUS_CODE_DESCRIPTION"] == description
    assert stored["PROBLEM"].startswith(status.lower())
    later = stored["UPDATED_TIME"].date() + timedelta(days=40)
    assert queue(conn, later)[number(1)][0] is None


# --- The owner's release (Status Q1) ---------------------------------------------------


def mapping_file(path: Path, *, with_district: bool) -> Path:
    path.write_text(
        json.dumps(
            {
                "provinces": [{"code": "35", "name": "Example Province"}],
                "regencies": [{"code": "35.73", "name": "Example City"}],
                "districts": (
                    [{"code": "35.73.05", "name": "Example District"}]
                    if with_district
                    else []
                ),
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def held(pg, tmp_path) -> tuple[Any, Path, dict[str, int]]:
    conn, _ = pg
    path = mapping_file(tmp_path / "mapping.json", with_district=False)
    niks = {
        "fixed_by_mapping": number(1),
        # Birth-day code 99 never parses.
        "bad_birth_day": int("3573059901900002"),
        "other_status": number(3),
        "second_table": number(4),
    }
    insert(conn, "OPERATOR_1", niks["fixed_by_mapping"], "NIK parsing failed")
    insert(conn, "OPERATOR_1", niks["bad_birth_day"], "NIK parsing failed")
    insert(conn, "OPERATOR_1", niks["other_status"], "Consumer not registered")
    insert(conn, "OPERATOR_2", niks["second_table"], "NIK parsing failed")
    return conn, path, niks


def snapshot(conn: Any) -> dict[tuple[str, int], dict[str, Any]]:
    result = {}
    for table in ("OPERATOR_1", "OPERATOR_2"):
        with conn, conn.cursor() as cursor:
            cursor.execute(f'SELECT "NIK" FROM public."{table}"')
            niks = [nik for (nik,) in cursor.fetchall()]
        for nik in niks:
            result[table, nik] = row(conn, table, nik)
    return result


def test_correcting_the_mapping_alone_releases_nobody(held) -> None:
    conn, path, niks = held
    # A running process loaded the old mapping and keeps it.
    nik_parser.load_region_mapping.cache_clear()
    old = nik_parser.load_region_mapping(path)
    mapping_file(path, with_district=True)
    with pytest.raises(nik_parser.NIKValidationError):
        nik_parser.parse_nik(
            str(niks["fixed_by_mapping"]), nik_parser.load_region_mapping(path)
        )
    assert nik_parser.load_region_mapping(path) is old
    # The queue still holds the customer: the stored status did not change.
    assert queue(conn, DAY)[niks["fixed_by_mapping"]] == (
        None,
        "NIK parsing failed needs owner check",
    )
    # The release step reads the corrected file, not the cached mapping.
    with conn, conn.cursor() as cursor:
        plan = release.read_plan(
            cursor, nik_parser.read_region_mapping(path), lock=False
        )
    assert {customer.number for customer in plan.releasable} == {
        niks["fixed_by_mapping"],
        niks["second_table"],
    }
    assert plan.failures == {"tanggal lahir (hari)": 1}
    nik_parser.load_region_mapping.cache_clear()


def test_the_release_changes_only_the_description_of_numbers_that_parse(held) -> None:
    conn, path, niks = held
    before = snapshot(conn)
    mapping = nik_parser.read_region_mapping(mapping_file(path, with_district=True))
    with conn, conn.cursor() as cursor:
        token = release.read_plan(cursor, mapping, lock=False).token
    with conn, conn.cursor() as cursor:
        plan = release.apply_release(cursor, mapping, token)
    assert len(plan.releasable) == 2
    after = snapshot(conn)
    released = {
        ("OPERATOR_1", niks["fixed_by_mapping"]),
        ("OPERATOR_2", niks["second_table"]),
    }
    for key, old_row in before.items():
        if key in released:
            assert after[key] == {
                **old_row,
                "STATUS_CODE_DESCRIPTION": "NIK parsing failed, released after owner check",
            }
        else:
            assert after[key] == old_row
    offered = queue(conn, DAY)
    assert offered[niks["fixed_by_mapping"]][0] is not None
    assert offered[niks["bad_birth_day"]] == (
        None,
        "NIK parsing failed needs owner check",
    )
    assert queue(conn, DAY, operator=2)[niks["second_table"]][0] is not None


def test_a_padded_held_description_is_held_and_released_like_the_queue_reads_it(
    pg, tmp_path
) -> None:
    conn, _ = pg
    insert(conn, "OPERATOR_1", number(1), "  NIK parsing failed ")
    assert queue(conn, DAY)[number(1)] == (None, "NIK parsing failed needs owner check")
    mapping = nik_parser.read_region_mapping(
        mapping_file(tmp_path / "mapping.json", with_district=True)
    )
    with conn, conn.cursor() as cursor:
        plan = release.read_plan(cursor, mapping, lock=False)
    assert [customer.number for customer in plan.releasable] == [number(1)]
    with conn, conn.cursor() as cursor:
        release.apply_release(cursor, mapping, plan.token)
    assert row(conn, "OPERATOR_1", number(1))["STATUS_CODE_DESCRIPTION"] == (
        "NIK parsing failed, released after owner check"
    )
    assert queue(conn, DAY)[number(1)][0] is not None


def test_a_wrong_token_releases_nothing(held) -> None:
    conn, path, _ = held
    before = snapshot(conn)
    mapping = nik_parser.read_region_mapping(mapping_file(path, with_district=True))
    with pytest.raises(release.StaleReview), conn, conn.cursor() as cursor:
        release.apply_release(cursor, mapping, "000000000000")
    assert snapshot(conn) == before


@pytest.mark.parametrize("change", ["new_outcome", "new_held_row", "mapping_again"])
def test_a_change_after_the_review_releases_nothing(held, change) -> None:
    conn, path, niks = held
    mapping = nik_parser.read_region_mapping(mapping_file(path, with_district=True))
    with conn, conn.cursor() as cursor:
        token = release.read_plan(cursor, mapping, lock=False).token
    if change == "new_outcome":
        # A run parsed the number again and failed: same description, newer time.
        with conn, conn.cursor() as cursor:
            cursor.execute(
                'UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = %s WHERE "NIK" = %s',
                (OLD + timedelta(days=1), niks["fixed_by_mapping"]),
            )
    elif change == "new_held_row":
        insert(conn, "OPERATOR_2", number(9), "NIK parsing failed")
    else:
        mapping = nik_parser.read_region_mapping(
            mapping_file(path, with_district=False)
        )
    before = snapshot(conn)
    with pytest.raises(release.StaleReview), conn, conn.cursor() as cursor:
        release.apply_release(cursor, mapping, token)
    assert snapshot(conn) == before


def test_held_rows_stay_locked_until_the_release_commits(held) -> None:
    conn, path, niks = held
    mapping = nik_parser.read_region_mapping(mapping_file(path, with_district=True))
    with conn, conn.cursor() as cursor:
        token = release.read_plan(cursor, mapping, lock=False).token
    with closing(
        psycopg2.connect(
            host=HOST, port=PORT, dbname=conn.info.dbname, connect_timeout=3
        )
    ) as other:
        with conn.cursor() as cursor:
            release.apply_release(cursor, mapping, token)
            # A sync of a newer outcome waits for the release to commit.
            with (
                pytest.raises(psycopg2.Error) as blocked,
                other,
                other.cursor() as racing,
            ):
                racing.execute("SET LOCAL lock_timeout = '300ms'")
                racing.execute(
                    'UPDATE public."OPERATOR_1" SET "STATUS_CODE_DESCRIPTION" = %s '
                    'WHERE "NIK" = %s',
                    ("Transaction successful", niks["fixed_by_mapping"]),
                )
        assert blocked.value.pgcode == "55P03"  # lock_not_available
        conn.commit()
        with other, other.cursor() as racing:
            racing.execute(
                'UPDATE public."OPERATOR_1" SET "STATUS_CODE_DESCRIPTION" = %s '
                'WHERE "NIK" = %s',
                ("Transaction successful", niks["fixed_by_mapping"]),
            )
    # The newer outcome replaced the released row as usual.
    assert (
        row(conn, "OPERATOR_1", niks["fixed_by_mapping"])["STATUS_CODE_DESCRIPTION"]
        == "Transaction successful"
    )


def test_the_check_locks_every_held_row_until_it_ends(held) -> None:
    conn, path, niks = held
    mapping = nik_parser.read_region_mapping(mapping_file(path, with_district=True))
    with closing(
        psycopg2.connect(
            host=HOST, port=PORT, dbname=conn.info.dbname, connect_timeout=3
        )
    ) as other:
        with conn.cursor() as cursor:
            release.read_plan(cursor, mapping, lock=True)
            # Also a row that stays held cannot change while the check runs.
            with (
                pytest.raises(psycopg2.Error) as blocked,
                other,
                other.cursor() as racing,
            ):
                racing.execute("SET LOCAL lock_timeout = '300ms'")
                racing.execute(
                    'UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = now() '
                    'WHERE "NIK" = %s',
                    (niks["bad_birth_day"],),
                )
        assert blocked.value.pgcode == "55P03"  # lock_not_available
        conn.rollback()


def test_the_command_dry_run_then_apply(held, capsys) -> None:
    conn, path, niks = held
    mapping_file(path, with_district=True)
    # The real settings binding: the command reads DB_ settings and MASK itself.
    environ = {
        "DB_HOST": HOST,
        "DB_PORT": str(PORT),
        "DB_NAME": conn.info.dbname,
        "DB_USER": os.environ.get("PGUSER", ""),
        "DB_PASSWORD": os.environ.get("PGPASSWORD", ""),
    }
    before = snapshot(conn)
    assert release.main([], mapping_path=path, environ=environ) == release.EXIT_OK
    out = capsys.readouterr().out
    assert snapshot(conn) == before
    assert "Held for NIK parsing failed: 3" in out
    assert "Parse now: 2 | Still failing: 1" in out
    assert str(niks["fixed_by_mapping"]) not in out
    token = out.split("Review token: ")[1].split()[0]

    assert (
        release.main(["--apply", "0" * 12], mapping_path=path, environ=environ)
        == release.EXIT_REFUSED
    )
    assert "Nothing was released" in capsys.readouterr().err
    assert snapshot(conn) == before

    assert (
        release.main(["--apply", token, "--show"], mapping_path=path, environ=environ)
        == release.EXIT_OK
    )
    out = capsys.readouterr().out
    assert "Released: 2." in out
    assert "still fails on tanggal lahir (hari)" in out
    assert (
        row(conn, "OPERATOR_1", niks["fixed_by_mapping"])["STATUS_CODE_DESCRIPTION"]
        == "NIK parsing failed, released after owner check"
    )


def test_the_command_refuses_an_unreadable_mapping(tmp_path, capsys) -> None:
    missing = tmp_path / "missing.json"
    assert release.main([], mapping_path=missing) == release.EXIT_REFUSED
    assert "Cannot read the region mapping" in capsys.readouterr().err
