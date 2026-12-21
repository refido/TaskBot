"""The DB2 preview use cases against the disposable test cluster (coordinator's PostgreSQL slot).

Opt in with `PILOT_DB_PASSWORD`. Synthetic rows only. The API results must equal what the
CLI's `capture_preview` reads for the same tables, and no route may change either operator
table or `taskbot_app`.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, closing, contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from src.controllers import db2_preview
from src.controllers import operators as operator_cases
from src.controllers.batches import display_customer_number
from src.controllers.context import ControllerContext
from src.controllers.db2_preview import (
    Db2PreviewState,
    compare_day,
    compare_manual,
    eligible_fingerprints,
)
from src.controllers.errors import UnavailableError
from src.database.app_store.connection import AppDatabase
from src.database.customer_selection_preview import OutsideSales, capture_preview
from src.database.operator_customer_views import PreviewDatabase

NO_OUTSIDE: dict[str, Any] = {
    "inside_sales": None,
    "outside_sales": None,
    "outside_state": None,
}
INSIDE_ELIGIBLE = 230
type Provision = Callable[
    ..., AbstractContextManager[tuple[ControllerContext, Any, Any]]
]


def inside(index: int) -> int:
    return 357_305_000_000_000 + index


def outside(index: int) -> int:
    return 999_999_000_000_000 + index


@pytest.fixture
def provision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Provision]:
    password = os.getenv("PILOT_DB_PASSWORD")
    if not password:
        pytest.skip("Set PILOT_DB_PASSWORD to opt in to the isolated PostgreSQL tests")
    if any(os.getenv(key) for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE")):
        pytest.fail(
            "An inherited PostgreSQL setting could override the test destination"
        )
    root = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(root / "tests" / "harness"))
    from api_roles import grant_preview, install_schema, test_role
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
    def build(
        *, writable: bool = False
    ) -> Iterator[tuple[ControllerContext, Any, Any]]:
        with (
            test_role(cluster, password, "preview") as (reader, reader_password),
            test_role(cluster, password, "api") as (api_user, api_password),
            disposable_database(
                cluster, password, "direct", accounts=((),), clear_operator_tables=True
            ) as database,
        ):
            grant_preview(cluster, database, password, reader, writable=writable)
            install_schema(cluster, database, password, api_user)
            passfile = tmp_path / "pgpass"
            passfile.write_text(
                f"{HOST}:{PORT}:{database}:{reader}:{reader_password}\n"
                f"{HOST}:{PORT}:{database}:{api_user}:{api_password}\n",
                encoding="ascii",
            )
            monkeypatch.delenv("PGPASSWORD", raising=False)
            monkeypatch.setenv("PGPASSFILE", str(passfile))
            try:
                with closing(
                    PG_CONNECT(host=HOST, port=PORT, dbname=database, user=reader)
                ) as probe:
                    verify_role_cluster(probe, database)
                context = ControllerContext(
                    database=AppDatabase(
                        lambda: PG_CONNECT(
                            host=HOST, port=PORT, dbname=database, user=api_user
                        )
                    ),
                    preview_database=PreviewDatabase(HOST, PORT, database, reader),
                )
                with closing(connect(cluster, database, password)) as admin:
                    yield context, admin, context.preview_database
            finally:
                passfile.unlink()

    yield build


def _today(admin: Any) -> date:
    with admin, admin.cursor() as cursor:
        cursor.execute("SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Jakarta')::date")
        (today,) = cursor.fetchone()
    assert isinstance(today, date)
    return today


def _seed(admin: Any) -> None:
    today = _today(admin)
    old = today - timedelta(days=5)
    with admin, admin.cursor() as cursor:
        insert = """
            INSERT INTO public.{table} ("NIK", "OPERATOR", "NAMA_KONSUMER", "UPDATED_TIME",
                "STATUS_CODE_DESCRIPTION", "STATUS_CODE", "KUOTA")
            VALUES (%s, 'Example Operator', %s, %s, %s, 32, 2)
        """
        cursor.executemany(
            insert.format(table='"OPERATOR_1"'),
            [
                (
                    inside(index),
                    f"Example {index}",
                    f"{old} 10:{index % 60:02d}:00",
                    "",
                )
                for index in range(1, INSIDE_ELIGIBLE + 1)
            ]
            + [
                (inside(500 + index), f"Review {index}", f"{old} 09:00:00", status)
                for index, status in enumerate(
                    ("Consumer not registered", "Consumer is under 17"), 1
                )
            ]
            + [
                (outside(index), f"Outside {index}", f"{old} 08:00:00", "")
                for index in range(1, 6)
            ],
        )
        cursor.executemany(
            insert.format(table='"OPERATOR_2"'),
            [
                (
                    outside(100 + index),
                    f"Outside {index}",
                    f"{old} 08:{index:02d}:00",
                    "",
                )
                for index in range(1, 21)
            ]
            + [
                (
                    inside(900),
                    "Review inside",
                    f"{old} 07:00:00",
                    "Consumer is under 17",
                )
            ],
        )


def _checksums(admin: Any) -> dict[str, str]:
    result = {}
    with admin, admin.cursor() as cursor:
        for table in ('public."OPERATOR_1"', 'public."OPERATOR_2"'):
            cursor.execute(
                f"SELECT md5(COALESCE(string_agg(t::text, ',' ORDER BY t::text), '')) FROM {table} t"
            )
            result[table] = cursor.fetchone()[0]
        cursor.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'taskbot_app' AND table_type = 'BASE TABLE' ORDER BY 1"
        )
        for (name,) in cursor.fetchall():
            cursor.execute(
                f"SELECT md5(COALESCE(string_agg(t::text, ',' ORDER BY t::text), '')) FROM taskbot_app.\"{name}\" t"
            )
            result[f"taskbot_app.{name}"] = cursor.fetchone()[0]
    assert any(key.startswith("taskbot_app.") for key in result)
    return result


def _operator(context: ControllerContext, operator_id: str, table: str) -> None:
    operator_cases.create_operator(
        context, operator_id=operator_id, display_name=operator_id, legacy_table=table
    )


def _page(
    context: ControllerContext, state: Db2PreviewState, operator_id: str, **kw: Any
) -> db2_preview.Db2Preview:
    arguments: dict[str, Any] = {
        "area": "inside",
        "first_processing_day": False,
        "limit": 200,
        "offset": 0,
        **NO_OUTSIDE,
    }
    return db2_preview.preview_page(context, state, operator_id, **(arguments | kw))


def test_api_rows_equal_the_cli_for_both_areas_and_nothing_is_written(
    provision: Provision,
) -> None:
    with provision() as (context, admin, database):
        _seed(admin)
        _operator(context, "operator_01", "OPERATOR_1")
        _operator(context, "operator_02", "OPERATOR_2")
        before = _checksums(admin)
        state = Db2PreviewState()
        assert isinstance(database, PreviewDatabase)

        _, cli_inside = capture_preview(
            host=database.host,
            port=database.port,
            database=database.name,
            user=database.user,
            operator=1,
        )
        pages = [
            _page(context, state, "operator_01", offset=offset) for offset in (0, 200)
        ]
        assert _checksums(admin) == before
        assert [page.limit for page in pages] == [200, 200]
        assert len({page.order_token for page in pages}) == 1
        api_rows = [row for page in pages for row in page.rows]
        assert [(row.position, row.reason) for row in api_rows] == [
            (position, reason) for position, _, _, reason in cli_inside
        ]
        assert [row.nik for row in api_rows] == [
            display_customer_number(str(number), mask=True)
            for _, number, _, _ in cli_inside
        ]
        assert [row.name for row in api_rows] == [name for _, _, name, _ in cli_inside]
        assert pages[0].total_count == len(cli_inside) == INSIDE_ELIGIBLE + 2
        assert pages[0].eligible_count == INSIDE_ELIGIBLE
        assert all(row.status_code == 32 and row.quota == 2 for row in api_rows)

        sales = OutsideSales(10, 0, closed=False)
        _, cli_outside = capture_preview(
            host=database.host,
            port=database.port,
            database=database.name,
            user=database.user,
            operator=2,
            outside_sales=sales,
        )
        outside_page = _page(
            context,
            state,
            "operator_02",
            area="outside",
            inside_sales=10,
            outside_sales=0,
            outside_state="open",
        )
        assert [(r.position, r.reason) for r in outside_page.rows] == [
            (position, reason) for position, _, _, reason in cli_outside
        ]
        assert outside_page.eligible_count == 10
        assert outside_page.outside_gate is None
        assert sales.gate is None
        assert outside_page.outside_target_reached is sales.reaches_target(10)
        assert _checksums(admin) == before


def test_comparisons_equal_the_cli_functions_and_write_nothing(
    provision: Provision,
) -> None:
    with provision() as (context, admin, database):
        _seed(admin)
        _operator(context, "operator_01", "OPERATOR_1")
        before = _checksums(admin)
        state = Db2PreviewState()
        kwargs: dict[str, Any] = {
            "host": database.host,
            "port": database.port,
            "database": database.name,
            "user": database.user,
            "operator": 1,
        }
        day, opening = capture_preview(**kwargs)
        manual = [str(inside(i)) for i in (1, 2, 3, 40)] + [str(inside(501)), "42"]
        result = db2_preview.manual_comparison(
            context,
            "operator_01",
            area="inside",
            first_processing_day=False,
            customer_numbers=",".join(manual),
            **NO_OUTSIDE,
        )
        assert result == compare_manual(
            manual, opening, business_day=day, area="inside"
        )
        assert _checksums(admin) == before

        opened = db2_preview.open_day_comparison(
            context,
            state,
            "operator_01",
            area="inside",
            first_processing_day=False,
            **NO_OUTSIDE,
        )
        assert opened.eligible_count == INSIDE_ELIGIBLE
        with (
            admin,
            admin.cursor() as cursor,
        ):  # the "final sync" between the two captures
            cursor.execute(
                'UPDATE public."OPERATOR_1" SET "STATUS_CODE_DESCRIPTION" = '
                "'Consumer not registered' WHERE \"NIK\" = %s",
                (inside(7),),
            )
            cursor.execute(
                'UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = "UPDATED_TIME" '
                "- interval '1 hour' WHERE \"NIK\" = %s",
                (inside(8),),
            )
        sync_state = _checksums(admin)
        _, closing_rows = capture_preview(**kwargs)
        closed = db2_preview.close_day_comparison(
            context, state, opened.comparison_id, **NO_OUTSIDE
        )
        key = b"k" * 32
        expected = compare_day(
            key,
            eligible_fingerprints(key, opening),
            closing_rows,
            business_day=day,
            area="inside",
        )
        assert closed == expected
        assert closed.removed == 1
        assert [(r.reason, r.count) for r in closed.removal_reasons] == [
            ("Consumer not registered", 1)
        ]
        assert _checksums(admin) == sync_state


def test_a_login_that_can_write_is_refused(provision: Provision) -> None:
    with provision(writable=True) as (context, admin, _):
        _seed(admin)
        _operator(context, "operator_01", "OPERATOR_1")
        before = _checksums(admin)
        with pytest.raises(UnavailableError) as raised:
            _page(context, Db2PreviewState(), "operator_01")
        assert raised.value.code == "preview_unavailable"
        assert _checksums(admin) == before
