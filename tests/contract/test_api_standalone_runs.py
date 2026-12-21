"""The standalone run history routes over real loopback HTTP (parity P12, G02).

`create_app` runs in Uvicorn on an ephemeral loopback port with a fake database seam and a
scratch reports root of synthetic folders; the real `reports/` folder, a database and the
shop are never reached.
"""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import psycopg2
import pytest
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from standalone_runs_fixture import (  # the harness folder is not a package
    SENTINEL_EMAIL,
    SENTINEL_NUMBER,
    TODAY,
    FakeDatabase,
    make_run,
    planted_run,
    run_dir,
    run_id,
)

from src.api import standalone_runs
from src.api.http import create_app
from src.api.http.app import API_VERSION
from src.api.http.standalone_run_routes import install, today
from src.controllers import ControllerContext

TOKEN = "synthetic-token-" + "x" * 32
LIST_FIELDS = {"window_days", "folders_examined", "truncated", "total", "rows"}
ROW_FIELDS = {
    "report_run_id",
    "started_at",
    "ended_at",
    "status",
    "finished",
    "operators",
    "completed",
    "skipped",
    "failed",
}
TOTALS_FIELDS = {
    "run_id",
    "status",
    "started_at",
    "ended_at",
    "finished",
    "completed",
    "skipped",
    "failed",
    "operators",
}


class Reply:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status, self.headers, self.body = status, headers, body

    def json(self) -> Any:
        return json.loads(self.body)


def get(base: str, path: str, *, token: str | None = TOKEN) -> Reply:
    request = urllib.request.Request(base + path)
    if token is not None:
        request.add_header("Authorization", f"Bearer {token}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=10) as response:
            return Reply(
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                response.read(),
            )
    except urllib.error.HTTPError as error:
        return Reply(
            error.code,
            {key.lower(): value for key, value in error.headers.items()},
            error.read(),
        )


@contextmanager
def serve(
    root: Path,
    *,
    enabled: bool = True,
    linked: set[str] | None = None,
    database: Any = None,
) -> Iterator[str]:
    context = ControllerContext(
        database=database or FakeDatabase(linked),  # type: ignore[arg-type]  # a stand-in with the same transaction() seam
        reports_root=root,
    )
    app = create_app(lambda: context, token=TOKEN)
    install(app, enabled=enabled)
    app.dependency_overrides[today] = lambda: TODAY
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=0,
            log_level="warning",
            timeout_graceful_shutdown=5,
        )
    )
    listener = server.config.bind_socket()
    thread = threading.Thread(
        target=server.run, kwargs={"sockets": [listener]}, daemon=True
    )
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError("Uvicorn did not start")
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{listener.getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()


@pytest.fixture
def populated(tmp_path: Path) -> tuple[Path, list[str]]:
    root = tmp_path / "reports"
    names = [
        run_id(TODAY, "aaaa", "080000"),
        run_id(TODAY, "bbbb", "090000"),
        run_id(date(2026, 12, 5), "cccc", "090000"),
    ]
    make_run(root, names[0], status="completed")
    make_run(root, names[1], status="failed")
    make_run(root, names[2], status="completed_with_errors")
    return root, names


# --- Switch -------------------------------------------------------------------------------


def test_switch_off_registers_nothing_and_leaves_openapi_unchanged(
    tmp_path: Path,
) -> None:
    plain = create_app(lambda: None, token=TOKEN).openapi()  # type: ignore[arg-type,return-value]  # never called: only the schema is read
    off = create_app(lambda: None, token=TOKEN)  # type: ignore[arg-type,return-value]  # never called: only the schema is read
    assert install(off, enabled=False) is False
    assert json.dumps(off.openapi(), sort_keys=True) == json.dumps(
        plain, sort_keys=True
    )
    with serve(tmp_path, enabled=False) as base:
        assert get(base, "/v1/standalone-runs").status == 404
        assert get(base, f"/v1/standalone-runs/{run_id(TODAY)}").status == 404
    assert API_VERSION == plain["info"]["version"]


def test_switch_on_adds_exactly_the_two_read_routes(tmp_path: Path) -> None:
    plain = create_app(lambda: None, token=TOKEN).openapi()  # type: ignore[arg-type,return-value]  # never called: only the schema is read
    on = create_app(lambda: None, token=TOKEN)  # type: ignore[arg-type,return-value]  # never called: only the schema is read
    assert install(on, enabled=True) is True
    paths = on.openapi()["paths"]
    added = {
        path: sorted(item) for path, item in paths.items() if path not in plain["paths"]
    }
    assert added == {
        "/v1/standalone-runs": ["get"],
        "/v1/standalone-runs/{report_run_id}": ["get"],
    }
    assert {path: paths[path] for path in plain["paths"]} == plain["paths"]


# --- Security -----------------------------------------------------------------------------


@pytest.mark.parametrize("token", [None, "wrong-token-" + "y" * 32])
def test_both_routes_need_the_bearer_token(
    populated: tuple[Path, list[str]], token: str | None
) -> None:
    root, names = populated
    with serve(root) as base:
        assert get(base, "/v1/standalone-runs", token=token).status == 401
        assert get(base, f"/v1/standalone-runs/{names[0]}", token=token).status == 401


def test_responses_are_not_cached(populated: tuple[Path, list[str]]) -> None:
    root, names = populated
    with serve(root) as base:
        for path in ("/v1/standalone-runs", f"/v1/standalone-runs/{names[0]}"):
            reply = get(base, path)
            assert reply.status == 200
            assert reply.headers["cache-control"] == "no-store"


def test_planted_values_paths_and_reasons_never_appear(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    name, _ = planted_run(root)
    with serve(root) as base:
        bodies = [
            get(base, "/v1/standalone-runs").body,
            get(base, f"/v1/standalone-runs/{name}").body,
            get(base, "/v1/standalone-runs?status=completed").body,
        ]
    for body in bodies:
        text = body.decode()
        for secret in (
            SENTINEL_NUMBER,
            SENTINEL_EMAIL,
            "status_reason",
            str(tmp_path),
            "nik_lists",
        ):
            assert secret not in text


def test_errors_carry_no_path_or_name_text(tmp_path: Path) -> None:
    root = tmp_path / "reports"
    name = run_id(TODAY)
    make_run(root, name)
    (run_dir(root, name) / "run_meta.json").write_text(
        json.dumps(
            {"run_id": name, "status_reason": SENTINEL_EMAIL, "pad": "x" * 300000}
        ),
        encoding="utf-8",
    )
    with serve(root) as base:
        reply = get(base, f"/v1/standalone-runs/{name}")
    assert reply.status == 409
    assert reply.json()["error"]["code"] == "report_unreadable"
    assert SENTINEL_EMAIL not in reply.body.decode()
    assert str(tmp_path) not in reply.body.decode()


def test_no_request_value_can_move_the_root(
    populated: tuple[Path, list[str]], tmp_path: Path
) -> None:
    root, names = populated
    elsewhere = tmp_path / "elsewhere"
    make_run(elsewhere, run_id(TODAY, "f00d"))
    with serve(root) as base:
        plain = get(base, "/v1/standalone-runs").json()
        for query in (
            f"reports_root={elsewhere}",
            "root=..%2Felsewhere",
            f"path={elsewhere}",
        ):
            assert get(base, f"/v1/standalone-runs?{query}").json() == plain
        assert get(base, f"/v1/standalone-runs/{run_id(TODAY, 'f00d')}").status == 404
    assert plain["total"] == 3
    assert {row["report_run_id"] for row in plain["rows"]} == set(names)


# --- List ---------------------------------------------------------------------------------


def test_list_shape_order_and_labels(populated: tuple[Path, list[str]]) -> None:
    root, names = populated
    with serve(root) as base:
        reply = get(base, "/v1/standalone-runs")
    assert reply.status == 200
    body = reply.json()
    assert set(body) == LIST_FIELDS
    assert (
        body["window_days"],
        body["folders_examined"],
        body["truncated"],
        body["total"],
    ) == (
        7,
        3,
        False,
        3,
    )
    assert [row["report_run_id"] for row in body["rows"]] == [
        names[1],
        names[0],
        names[2],
    ]
    for row in body["rows"]:
        assert set(row) == ROW_FIELDS
        assert row["operators"] == ["operator_01"]
        assert (row["completed"], row["skipped"], row["failed"]) == (3, 2, 2)


def test_list_excludes_linked_folders(populated: tuple[Path, list[str]]) -> None:
    root, names = populated
    with serve(root, linked={names[0]}) as base:
        body = get(base, "/v1/standalone-runs").json()
    assert body["folders_examined"] == 3
    assert body["total"] == 2
    assert names[0] not in {row["report_run_id"] for row in body["rows"]}


def test_list_filters_window_status_and_pages(
    populated: tuple[Path, list[str]],
) -> None:
    root, names = populated
    with serve(root) as base:
        today_only = get(base, "/v1/standalone-runs?days=1").json()
        failed = get(base, "/v1/standalone-runs?status=failed").json()
        page = get(base, "/v1/standalone-runs?limit=1&offset=2").json()
    assert today_only["total"] == 2 and today_only["window_days"] == 1
    assert [row["report_run_id"] for row in failed["rows"]] == [names[1]]
    assert (page["total"], [row["report_run_id"] for row in page["rows"]]) == (
        3,
        [names[2]],
    )


@pytest.mark.parametrize(
    "query",
    [
        "days=0",
        "days=93",
        "days=x",
        "limit=0",
        "limit=101",
        "offset=-1",
        "status=bogus",
    ],
)
def test_list_rejects_out_of_range_parameters(
    populated: tuple[Path, list[str]], query: str
) -> None:
    root, _ = populated
    with serve(root) as base:
        assert get(base, f"/v1/standalone-runs?{query}").status == 422


def test_list_reports_truncation_at_the_folder_cap(
    populated: tuple[Path, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, _ = populated
    monkeypatch.setattr(standalone_runs, "FOLDER_CAP", 2)
    monkeypatch.setattr(
        standalone_runs.scan_folders,
        "__kwdefaults__",
        {**(standalone_runs.scan_folders.__kwdefaults__ or {}), "cap": 2},
    )
    with serve(root) as base:
        body = get(base, "/v1/standalone-runs").json()
    assert (body["folders_examined"], body["truncated"], body["total"]) == (2, True, 2)


def test_database_outage_is_a_503_not_a_listing(
    populated: tuple[Path, list[str]],
) -> None:
    root, _ = populated

    class Down:
        @contextmanager
        def transaction(self, *, readonly: bool = False) -> Iterator[None]:
            raise psycopg2.OperationalError("down")
            yield

    with serve(root, database=Down()) as base:
        reply = get(base, "/v1/standalone-runs")
    assert reply.status == 503
    assert "rows" not in reply.json()


# --- Detail -------------------------------------------------------------------------------


def test_detail_has_the_run_totals_shape(populated: tuple[Path, list[str]]) -> None:
    root, names = populated
    with serve(root) as base:
        reply = get(base, f"/v1/standalone-runs/{names[0]}")
    body = reply.json()
    assert reply.status == 200
    assert set(body) == TOTALS_FIELDS
    assert body["run_id"] == names[0]
    assert body["operators"][0]["operator_id"] == "operator_01"


def test_detail_of_linked_old_missing_or_malformed_names_is_404(
    populated: tuple[Path, list[str]],
) -> None:
    root, names = populated
    old = run_id(date(2026, 8, 1))
    make_run(root, old)
    with serve(root, linked={names[0]}) as base:
        for name in (
            names[0],
            old,
            run_id(TODAY, "0000"),
            "..",
            "x",
            "20261206_090000_BEEF",
        ):
            reply = get(base, f"/v1/standalone-runs/{name}")
            assert reply.status == 404, name


def test_detail_inside_92_days_is_available_for_listing_window_limit(
    tmp_path: Path,
) -> None:
    root = tmp_path / "reports"
    name = run_id(date.fromordinal(TODAY.toordinal() - 60), "abcd")
    make_run(root, name)
    with serve(root) as base:
        assert get(base, f"/v1/standalone-runs/{name}").status == 200
        assert get(base, "/v1/standalone-runs?days=7").json()["total"] == 0
        assert get(base, "/v1/standalone-runs?days=92").json()["total"] == 1
