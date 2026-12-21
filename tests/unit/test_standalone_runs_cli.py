"""Terminal client commands for the standalone run history (parity P12, Parity Q21).

Reuses the fake transport of `test_terminal_client.py`; no server, database or shop.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from test_terminal_client import ORIGIN, Harness, error, ok

RUN = "20261206_090000_beef"
LIST = {
    "window_days": 7,
    "folders_examined": 1,
    "truncated": False,
    "total": 1,
    "rows": [{"report_run_id": RUN, "status": "completed", "completed": 3}],
}


@pytest.fixture
def cli(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def test_list_sends_only_the_given_options(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/standalone-runs")] = ok(LIST)
    assert cli("--origin", ORIGIN, "standalone-runs", "list") == 0, cli.err
    assert cli.transport.sent[-1].path == "/v1/standalone-runs"
    assert RUN in cli.out


def test_list_passes_window_status_and_paging(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/standalone-runs")] = ok(LIST)
    argv = ["standalone-runs", "list", "--days", "30", "--status", "failed"]
    argv += ["--limit", "5", "--offset", "10"]
    assert cli("--origin", ORIGIN, *argv) == 0, cli.err
    sent = cli.transport.sent[-1]
    assert (sent.method, sent.path) == (
        "GET",
        "/v1/standalone-runs?days=30&status=failed&limit=5&offset=10",
    )
    assert sent.headers["Authorization"].startswith("Bearer ")
    assert sent.body is None


def test_get_reads_one_run(cli: Harness) -> None:
    cli.transport.routes[("GET", f"/v1/standalone-runs/{RUN}")] = ok({"run_id": RUN})
    assert cli("--origin", ORIGIN, "standalone-runs", "get", RUN) == 0, cli.err
    assert cli.transport.sent[-1].path == f"/v1/standalone-runs/{RUN}"


def test_get_quotes_the_name_so_it_cannot_add_path_levels(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/standalone-runs/..%2Fruns")] = error(404)
    assert cli("--origin", ORIGIN, "standalone-runs", "get", "../runs") == 3
    assert cli.transport.sent[-1].path == "/v1/standalone-runs/..%2Fruns"


def test_a_switched_off_backend_says_the_route_is_off(cli: Harness) -> None:
    assert cli("--origin", ORIGIN, "standalone-runs", "list") == 3
    assert "TASKBOT_API_STANDALONE_RUNS" in cli.err
    assert "off" in cli.err


def test_get_says_off_only_for_the_missing_route(cli: Harness) -> None:
    assert cli("--origin", ORIGIN, "standalone-runs", "get", RUN) == 3
    assert "TASKBOT_API_STANDALONE_RUNS" in cli.err
    path = f"/v1/standalone-runs/{RUN}"
    cli.transport.routes[("GET", path)] = error(404, "run_not_found")
    assert cli("--origin", ORIGIN, "standalone-runs", "get", RUN) == 3
    assert "TASKBOT_API_STANDALONE_RUNS" not in cli.err
    assert "run_not_found" in cli.err


@pytest.mark.parametrize(
    "argv",
    [
        ["list", "--days", "0"],
        ["list", "--status", "bogus"],
        ["list", "--limit", "0"],
        ["get"],
        ["delete", RUN],
    ],
)
def test_bad_usage_sends_nothing(cli: Harness, argv: list[str]) -> None:
    assert cli("--origin", ORIGIN, "standalone-runs", *argv) == 2
    assert cli.transport.sent == []


def test_the_command_is_read_only(cli: Harness) -> None:
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        cli.transport.routes[(method, "/v1/standalone-runs")] = ok({})
    cli.transport.routes[("GET", "/v1/standalone-runs")] = ok(LIST)
    cli("--origin", ORIGIN, "--yes", "standalone-runs", "list")
    assert {sent.method for sent in cli.transport.sent} == {"GET"}
