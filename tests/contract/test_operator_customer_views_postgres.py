"""Exercise customer views on the verified local test cluster with disposable roles."""

import os
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.database import operator_customer_views
from src.database.customer_selection_preview import (
    PreviewAccessError,
    capture_preview,
    preview_snapshot,
    read_preview,
)
from src.database.operator_customer_views import (
    CustomerSearch,
    PreviewDatabase,
    SearchArea,
    StatusGroup,
    read_daily,
    read_queue,
)

DAY = date(2026, 12, 1)


def nik(index: int) -> str:
    return f"357305{index:010d}"


@pytest.fixture
def test_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    password = os.getenv("PILOT_DB_PASSWORD")
    if not password:
        pytest.skip("Set PILOT_DB_PASSWORD to opt in to the isolated PostgreSQL tests")
    if any(os.getenv(key) for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE")):
        pytest.fail(
            "An inherited PostgreSQL setting could override the test destination"
        )

    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "tests" / "harness"))
    from api_roles import grant_preview, test_role
    from isolation import (
        HOST,
        PG_CONNECT,
        PORT,
        check_dotenv,
        connect,
        disposable_database,
        verify_role_cluster,
    )

    check_dotenv(root)
    cluster = Path(
        os.environ.get("PHASE1_CLUSTER")
        or Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "phase1-pg18"
    ).resolve()

    @contextmanager
    def provision(*, writable: bool = False) -> Iterator[tuple[PreviewDatabase, Any]]:
        with (
            test_role(cluster, password, "preview") as (user, role_password),
            disposable_database(
                cluster, password, "direct", accounts=((),), clear_operator_tables=True
            ) as database,
        ):
            grant_preview(cluster, database, password, user, writable=writable)
            passfile = tmp_path / "pgpass"
            passfile.write_text(
                f"{HOST}:{PORT}:{database}:{user}:{role_password}\n", encoding="ascii"
            )
            monkeypatch.delenv("PGPASSWORD", raising=False)
            monkeypatch.setenv("PGPASSFILE", str(passfile))
            try:
                with closing(
                    PG_CONNECT(host=HOST, port=PORT, dbname=database, user=user)
                ) as reader:
                    verify_role_cluster(reader, database)
                with closing(connect(cluster, database, password)) as admin:
                    yield PreviewDatabase(HOST, PORT, database, user), admin
            finally:
                passfile.unlink()

    yield provision


def _snapshot(database: PreviewDatabase) -> Any:
    return preview_snapshot(
        host=database.host,
        port=database.port,
        database=database.name,
        user=database.user,
    )


@pytest.fixture
def search_database(test_database: Any) -> Iterator[PreviewDatabase]:
    with test_database() as (database, admin):
        excluded = [
            "Registered consumer NIK is invalid",
            "Consumer not registered",
            "Consumer is under 17",
            "Consumer cannot transact at this base",
            "Consumer data needs update",
        ]
        with admin, admin.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO public."OPERATOR_1" ("NIK", "OPERATOR", "UPDATED_TIME",
                    "KUOTA", "MAX_KUOTA", "CONFLICT", "STATUS_CODE", "STATUS_CODE_DESCRIPTION")
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        nik(1),
                        "Example One",
                        "2026-11-30 23:59:59.999999",
                        1,
                        4,
                        False,
                        409,
                        "Previous",
                    ),
                    (nik(2), "Example One", DAY, 1, 5, False, 200, "Processed"),
                    (
                        nik(3),
                        "Example One",
                        "2026-12-01 12:00:00",
                        4,
                        5,
                        True,
                        409,
                        "Max kuota reached",
                    ),
                    (
                        nik(10).replace("357305", "999999", 1),
                        "Example One",
                        "2026-12-01 13:00:00",
                        5,
                        6,
                        False,
                        200,
                        "Processed",
                    ),
                    (
                        nik(11).replace("357305", "999999", 1),
                        "Example Other",
                        "2026-12-01 13:00:00",
                        6,
                        7,
                        False,
                        200,
                        "Processed",
                    ),
                ]
                + [
                    (
                        f"999999{index:010d}",
                        "Example One",
                        "2026-12-01 13:00:00",
                        5,
                        8,
                        True,
                        422,
                        status,
                    )
                    for index, status in enumerate(excluded, 20)
                ],
            )
            cursor.executemany(
                """
                INSERT INTO public."OPERATOR_2" ("NIK", "OPERATOR", "UPDATED_TIME",
                    "KUOTA", "MAX_KUOTA", "CONFLICT", "STATUS_CODE", "STATUS_CODE_DESCRIPTION")
                VALUES (%s, 'Example Two', %s, %s, %s, %s, %s, %s)
                """,
                [
                    (nik(2), DAY, 1, 5, True, 200, "Processed"),
                    (
                        nik(4),
                        "2026-12-01 23:59:59.999999",
                        5,
                        1,
                        True,
                        409,
                        "Sellable stock unavailable",
                    ),
                    (nik(5), "2026-12-02 00:00:00", 0, 0, False, 200, "Processed"),
                ],
            )
        yield database


def test_search_boundaries_wib_and_stable_paging(
    search_database: PreviewDatabase,
) -> None:
    total, rows = search_database.search(
        (1, 2), CustomerSearch(updated_from=DAY, updated_to=DAY, area="inside")
    )
    expected = [
        ("OPERATOR_2", nik(4)),
        ("OPERATOR_1", nik(3)),
        ("OPERATOR_1", nik(2)),
        ("OPERATOR_2", nik(2)),
    ]
    assert total == 4
    assert [(row.source_table, row.nik) for row in rows] == expected
    assert rows[0].updated_at == datetime(2026, 12, 1, 16, 59, 59, 999999, tzinfo=UTC)
    assert rows[-1].updated_at == datetime(2026, 11, 30, 17, tzinfo=UTC)
    for offset in range(5):
        total, page = search_database.search(
            (2, 1),
            CustomerSearch(
                updated_from=DAY, updated_to=DAY, area="inside", limit=1, offset=offset
            ),
        )
        assert total == 4
        assert [(row.source_table, row.nik) for row in page] == expected[
            offset : offset + 1
        ]
    _, rows = search_database.search((2,), CustomerSearch(updated_from=DAY))
    assert [row.nik for row in rows] == [nik(5), nik(4), nik(2)]
    _, rows = search_database.search(
        (2,), CustomerSearch(updated_to=DAY, sort="updated_oldest")
    )
    assert [row.nik for row in rows] == [nik(2), nik(4)]


def test_search_area_description_code_quota_and_lookup_filters(
    search_database: PreviewDatabase,
) -> None:
    def numbers(
        filters: CustomerSearch, operators: tuple[int, ...] = (1, 2)
    ) -> list[str]:
        total, rows = search_database.search(operators, filters)
        assert total == len(rows)
        return [row.nik for row in rows]

    assert numbers(CustomerSearch(area="outside")) == ["9999990000000010"]
    assert len(numbers(CustomerSearch(area="all"))) == 13
    assert numbers(CustomerSearch(status_codes=[409])) == [nik(4), nik(3), nik(1)]
    assert numbers(CustomerSearch(statuses=["Max kuota reached"])) == [nik(3)]
    assert numbers(CustomerSearch(statuses=["Processed"], status_codes=[409])) == []
    assert numbers(CustomerSearch(quota_min=4, quota_max=5, area="inside")) == [
        nik(4),
        nik(3),
    ]
    assert numbers(CustomerSearch(max_quota_min=4, max_quota_max=5, area="inside")) == [
        nik(3),
        nik(2),
        nik(2),
        nik(1),
    ]
    assert numbers(CustomerSearch(sort="max_quota_asc"), (2,)) == [
        nik(5),
        nik(4),
        nik(2),
    ]
    assert numbers(CustomerSearch(customer_numbers=[int(nik(2)), int(nik(5))])) == [
        nik(5),
        nik(2),
        nik(2),
    ]
    assert numbers(CustomerSearch(customer_numbers=[int(nik(2))]), (2,)) == [nik(2)]
    assert (
        numbers(CustomerSearch(statuses=["Example status with an apostrophe's test"]))
        == []
    )


def test_status_counts_group_by_table_stored_operator_conflict_code_and_description(
    search_database: PreviewDatabase,
) -> None:
    result = search_database.status_counts()
    assert result.totals == {"OPERATOR_1": 10, "OPERATOR_2": 3}
    assert {
        table: sum(
            group.count for group in result.groups if group.source_table == table
        )
        for table in result.totals
    } == result.totals
    assert (
        StatusGroup("OPERATOR_1", "Example One", False, 200, "Processed", 2)
        in result.groups
    )
    assert (
        StatusGroup("OPERATOR_1", "Example Other", False, 200, "Processed", 1)
        in result.groups
    )
    assert (
        StatusGroup("OPERATOR_1", "Example One", False, 409, "Previous", 1)
        in result.groups
    )
    assert (
        StatusGroup("OPERATOR_1", "Example One", True, 409, "Max kuota reached", 1)
        in result.groups
    )
    assert (
        StatusGroup("OPERATOR_2", "Example Two", True, 200, "Processed", 1)
        in result.groups
    )
    assert (
        StatusGroup("OPERATOR_2", "Example Two", False, 200, "Processed", 1)
        in result.groups
    )


def test_search_exclusions_and_snapshot_timeout(
    test_database: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    read_search = operator_customer_views.read_search

    def check_timeout(cursor: Any, *args: Any) -> Any:
        cursor.execute("SHOW statement_timeout")
        assert cursor.fetchone() == ("5s",)
        return read_search(cursor, *args)

    monkeypatch.setattr(operator_customer_views, "read_search", check_timeout)
    with test_database() as (database, admin):
        with admin, admin.cursor() as cursor:
            for slot in (1, 2):
                cursor.executemany(
                    f"""INSERT INTO public."OPERATOR_{slot}"
                        ("NIK", "OPERATOR", "KUOTA", "STATUS_CODE_DESCRIPTION")
                        VALUES (%s, 'Synthetic Operator', 3, %s)""",
                    [
                        (f"999999{slot:09d}{i}", status)
                        for i, status in enumerate(
                            ("Processed", "Review", "Consumer not registered")
                        )
                    ],
                )
        operators = (1, 2)
        areas: tuple[tuple[SearchArea, int], ...] = (("all", 4), ("outside", 2))
        for area, expected in areas:
            total, rows = database.search(
                operators, CustomerSearch(area=area, exclude_statuses=["Processed"])
            )
            assert total == expected
            assert {row.source_table for row in rows} == {"OPERATOR_1", "OPERATOR_2"}
            assert "Processed" not in {row.status_description for row in rows}
        assert database.search(
            operators,
            CustomerSearch(
                area="outside", statuses=["Processed"], exclude_statuses=["Processed"]
            ),
        ) == (0, [])


def test_new_reads_require_preview_privileges_and_handle_empty_tables(
    test_database: Any,
) -> None:
    with test_database() as (database, _):
        assert database.search((1, 2), CustomerSearch()) == (0, [])
        result = database.status_counts()
        assert result.totals == {"OPERATOR_1": 0, "OPERATOR_2": 0}
        assert result.groups == []
    with test_database(writable=True) as (database, _):
        with pytest.raises(PreviewAccessError):
            database.search((1, 2), CustomerSearch())
        with pytest.raises(PreviewAccessError):
            database.status_counts()


def test_queue_matches_db2_with_review_rows_after_eligible(test_database: Any) -> None:
    with test_database() as (database, admin):
        with admin, admin.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO public."OPERATOR_2" ("NIK", "OPERATOR", "NAMA_KONSUMER", "UPDATED_TIME",
                    "LAST_TRANSACTION_TIME", "STATUS_CODE_DESCRIPTION", "STATUS_CODE", "KUOTA")
                VALUES (%s, 'Example Operator', 'Example Customer', %s, %s, %s, 32, 2)
                """,
                [
                    (nik(1), "2026-12-01 00:00:00", None, "Sellable stock unavailable"),
                    (
                        nik(2),
                        "2026-11-28 20:00:00",
                        "2026-11-28 20:00:00",
                        "Max kuota reached",
                    ),
                    (nik(3), "2026-11-27 12:00:00", "2026-11-27 12:00:00", "Processed"),
                    (nik(4), "2026-11-30 12:00:00", None, ""),
                    (nik(5), "2026-12-01 12:00:00", None, "Max kuota reached"),
                ],
            )
        with _snapshot(database) as (cursor, _):
            for first, order in ((True, [4, 2, 3, 1, 5]), (False, [4, 3, 2, 1, 5])):
                run = read_preview(
                    cursor,
                    operator=2,
                    business_day=DAY,
                    first_processing_day=first,
                    outside_sales=None,
                )
                eligible_count, total_count, rows = read_queue(
                    cursor,
                    operator=2,
                    business_day=DAY,
                    first_processing_day=first,
                    limit=100,
                )
                assert (eligible_count, total_count) == (3, 5)
                assert [(row.position, row.nik, row.reason) for row in rows] == [
                    (position, str(number), reason)
                    for position, number, _, reason in run
                ]
                assert [row.nik for row in rows] == [nik(i) for i in order]
                assert [row.position for row in rows] == [1, 2, 3, None, None]
                assert [(row.status_code, row.quota, row.name) for row in rows] == [
                    (32, 2, "Example Customer")
                ] * 5
                assert rows[-2].reason == "Stock retry waits until the next day"
                assert rows[-1].reason == "Maximum quota retry waits until next month"
                assert rows[-1].status_description == "Max kuota reached"
                assert rows[-2].updated_at == datetime(2026, 11, 30, 17, tzinfo=UTC)


def test_queue_hard_limit_with_more_than_100_eligible(test_database: Any) -> None:
    with test_database() as (database, admin):
        with admin, admin.cursor() as cursor:
            timestamp = datetime(2026, 11, 29, 12)
            cursor.executemany(
                """INSERT INTO public."OPERATOR_1"
                   ("NIK", "OPERATOR", "UPDATED_TIME", "STATUS_CODE_DESCRIPTION")
                   VALUES (%s, 'Example Operator', %s, %s)""",
                [
                    (nik(i), timestamp + timedelta(minutes=220 - i), "")
                    for i in range(100, 220)
                ]
                + [
                    (nik(1), DAY, "Sellable stock unavailable"),
                    (nik(2), timestamp, ""),
                    ("3573040000000001", timestamp, ""),
                    ("3573060000000001", timestamp, ""),
                ],
            )
            cursor.execute(
                """INSERT INTO public."OPERATOR_2" ("NIK", "OPERATOR", "UPDATED_TIME")
                   VALUES (%s, 'Example Operator', %s)""",
                (nik(2), timestamp),
            )
        with _snapshot(database) as (cursor, _):
            run = read_preview(
                cursor,
                operator=1,
                business_day=DAY,
                first_processing_day=False,
                outside_sales=None,
            )
            expected = [
                (position, str(number), reason) for position, number, _, reason in run
            ]
            assert [number for _, number, _ in expected[:120]] == [
                nik(i) for i in range(219, 99, -1)
            ]
            assert expected[120:] == [
                (None, nik(1), "Stock retry waits until the next day"),
                (None, nik(2), "Customer appears under both operators"),
            ]
            for limit in (1, 50, 100, 101):
                eligible_count, total_count, rows = read_queue(
                    cursor,
                    operator=1,
                    business_day=DAY,
                    first_processing_day=False,
                    limit=limit,
                )
                assert (eligible_count, total_count) == (120, 122)
                assert [
                    (row.position, row.nik, row.reason) for row in rows
                ] == expected[: min(limit, 100)], f"DB2 prefix differs at limit {limit}"


def test_capture_preview_matches_snapshot_read(test_database: Any) -> None:
    with test_database() as (database, admin):
        with admin, admin.cursor() as cursor:
            cursor.execute(
                """INSERT INTO public."OPERATOR_1"
                   ("NIK", "OPERATOR", "NAMA_KONSUMER", "UPDATED_TIME")
                   VALUES (%s, 'Example Operator', 'Example Customer', %s)""",
                (nik(1), "2026-11-29 12:00:00"),
            )
        day, captured = capture_preview(
            host=database.host,
            port=database.port,
            database=database.name,
            user=database.user,
            operator=1,
            first_processing_day=True,
        )
        with _snapshot(database) as (cursor, _):
            cursor.execute("SHOW application_name")
            assert cursor.fetchone() == ("taskbot-preview",)
            expected = read_preview(
                cursor,
                operator=1,
                business_day=day,
                first_processing_day=True,
                outside_sales=None,
            )
        assert captured == expected
        assert [(str(number), name) for _, number, name, _ in captured] == [
            (nik(1), "Example Customer")
        ]


def test_daily_wib_midnight_and_offset_order(test_database: Any) -> None:
    with test_database() as (database, admin):
        with admin, admin.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO public."OPERATOR_1" ("NIK", "OPERATOR", "UPDATED_TIME")
                   VALUES (%s, 'Example Operator', %s)""",
                [
                    (nik(1), "2026-11-30 23:59:59.999999"),
                    (nik(7), "2026-12-01 00:00:00"),
                    (nik(2), "2026-12-01 00:00:00"),
                    (nik(3), "2026-12-01 23:59:59.999999"),
                    (nik(4), "2026-12-02 00:00:00"),
                ],
            )
        with _snapshot(database) as (cursor, today):
            cursor.execute("SET LOCAL TIME ZONE 'UTC'")
            first_total, first = read_daily(
                cursor, operator=1, day=DAY, limit=2, offset=0
            )
            last_total, last = read_daily(
                cursor, operator=1, day=DAY, limit=2, offset=2
            )
            empty_total, empty = read_daily(
                cursor, operator=1, day=DAY, limit=2, offset=10
            )
        assert first_total == last_total == empty_total == 3
        assert [row.nik for row in first + last] == [nik(2), nik(7), nik(3)]
        assert first[0].updated_at == datetime(2026, 11, 30, 17, tzinfo=UTC)
        assert last[0].updated_at == datetime(
            2026, 12, 1, 16, 59, 59, 999999, tzinfo=UTC
        )
        assert empty == []
        assert database.daily(1, day=None, limit=100, offset=0)[0] == today
        assert database.daily(2, day=DAY, limit=100, offset=0) == (DAY, 0, [])
        assert database.queue(2, first_processing_day=False, limit=100)[1:] == (
            0,
            0,
            [],
        )


def test_customer_views_refuse_a_preview_login_with_write_access(
    test_database: Any,
) -> None:
    with test_database(writable=True) as (database, _):
        with pytest.raises(PreviewAccessError):
            database.queue(1, first_processing_day=False, limit=100)
        with pytest.raises(PreviewAccessError):
            database.daily(1, day=DAY, limit=100, offset=0)
