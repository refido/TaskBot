"""The terminal API client against the real app over loopback HTTP (parity P1, G01).

`create_app` runs in Uvicorn on an ephemeral loopback port (the `_Server` helper of
`test_api_http.py`) with mocked controllers, so no database, worker or shop is reached.
Every value is synthetic.
"""

from __future__ import annotations

import io
import json
import logging
import os
import subprocess
import sys
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar
from unittest.mock import Mock

import pytest
from test_api_http import TOKEN, _Server

from src.api.http import routes
from src.api.terminal_client import OriginError, UrllibTransport
from src.api.terminal_commands import Console, run
from src.controllers import (
    ControllerContext,
    NotFoundError,
    PreconditionFailedError,
    UnavailableError,
    customer_views,
    recovery_review,
)
from src.controllers import batches as batch_cases
from src.controllers import runs as run_cases
from src.controllers import settings as setting_cases
from src.database.app_store import settings_store
from src.database.operator_customer_views import CustomerRow, PreviewDatabase

ROOT = Path(__file__).resolve().parents[2]
FULL = "9999000000000042"
MASKED = "999900****000042"
RUN_ID = uuid.UUID("3fa85f64-5717-4562-b3fc-2c963f66afa6")
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def settings(version: int, **changes: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "url_application": "http://127.0.0.1:1/",
        "headless": True,
        "mask_nik": True,
        "max_concurrent_accounts": 2,
        "customer_update_min_interval_seconds": 1.0,
        "customer_update_jitter_seconds": 0.0,
        "max_batch_size": 100,
        "batch_retention_days": 30,
        "max_attempts": 3,
        "database_queue_enabled": False,
        "wait_puzzle_result_seconds": 3.5,
        "wait_puzzle_image_seconds": 5.0,
        "wait_sale_result_seconds": 10.0,
        "wait_login_stock_seconds": 5.0,
        "version": version,
        "updated_at": NOW,
    }
    return SimpleNamespace(**(values | changes))


class Cli:
    def __init__(self, origin: str, state: Path, token: str = TOKEN) -> None:
        self.origin = origin
        self.state = state
        self.environ = {"TASKBOT_API_TOKEN": token}
        self.out = ""
        self.err = ""

    def __call__(self, *argv: str) -> int:
        stdout, stderr = io.StringIO(), io.StringIO()

        def no_prompt(label: str) -> str:
            raise AssertionError(f"unexpected prompt {label!r}")

        console = Console(stdout, stderr, io.StringIO(), no_prompt, lambda _: False)
        code = run(
            ["--origin", self.origin, *argv],
            environ=self.environ,
            console=console,
            transport_factory=UrllibTransport,
            state_directory=self.state,
        )
        self.out, self.err = stdout.getvalue(), stderr.getvalue()
        return code


@contextmanager
def served(
    tmp_path: Path, context: ControllerContext | None = None, **kwargs: Any
) -> Iterator[Cli]:
    with _Server(context, **kwargs) as url:
        yield Cli(url, tmp_path / "state")


def context() -> ControllerContext:
    return ControllerContext(database=Mock())


def test_bearer_token_is_sent_and_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setting_cases, "get_settings", lambda _: settings(7))
    monkeypatch.setattr(ControllerContext, "transaction", lambda _: nullcontext(Mock()))
    with served(tmp_path, context()) as cli:
        assert cli("settings", "get") == 0
        assert json.loads(cli.out)["version"] == 7
        wrong = Cli(cli.origin, tmp_path / "state", token="wrong-token-" + "y" * 30)
        assert wrong("settings", "get") == 3
        assert "401" in wrong.err
        anonymous = Cli(cli.origin, tmp_path / "state")
        anonymous.environ = {}
        assert anonymous("health") == 0  # no token, no prompt


def test_token_stays_out_of_output_and_server_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(setting_cases, "get_settings", lambda _: settings(7))
    server = _Server(context(), log_level="info")
    for name in ("uvicorn.access", "uvicorn.error"):
        monkeypatch.setattr(logging.getLogger(name), "handlers", [caplog.handler])
        caplog.set_level(logging.INFO, logger=name)
    with server as url:
        cli = Cli(url, tmp_path / "state")
        assert cli("--verbose", "settings", "get") == 0
    assert "GET /v1/settings -> 200" in cli.err
    assert any("/v1/settings" in record.getMessage() for record in caplog.records)
    assert TOKEN not in cli.out + cli.err + caplog.text


def test_entry_point_takes_the_token_from_the_environment_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setting_cases, "get_settings", lambda _: settings(7))
    with _Server(context()) as url:
        argv = [sys.executable, "-m", "scripts.taskbot_api", "--origin", url]
        environment = {
            **os.environ,
            "PYTHON_DOTENV_DISABLED": "1",
            "TASKBOT_API_TOKEN": TOKEN,
        }
        result = subprocess.run(
            [*argv, "settings", "get"],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            stdin=subprocess.DEVNULL,
        )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["version"] == 7
    assert TOKEN not in " ".join(argv) + result.stdout + result.stderr


class _Redirector(BaseHTTPRequestHandler):
    target: ClassVar[str] = ""
    hits: ClassVar[list[str]] = []

    def do_GET(self) -> None:  # http.server's handler name
        self.hits.append(self.path)
        if self.target:
            self.send_response(307)
            self.send_header("Location", self.target + self.path)
            self.end_headers()
        else:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

    def log_message(self, format: str, *args: object) -> None:  # base signature
        return


@contextmanager
def http_server(target: str = "") -> Iterator[tuple[str, list[str]]]:
    class Handler(_Redirector):
        pass

    Handler.target = target
    Handler.hits = []
    hits = Handler.hits
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", hits
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def test_redirect_is_refused_and_not_followed(tmp_path: Path) -> None:
    with http_server() as (target, target_hits), http_server(target) as (url, hits):
        cli = Cli(url, tmp_path / "state")
        assert cli("settings", "get") == 3
    assert hits == ["/v1/settings"]
    assert target_hits == []
    assert "redirect" in cli.err


def test_transport_refuses_a_non_loopback_origin() -> None:
    for origin in (
        "http://example.com:80",
        "http://localhost:8000",
        "http://10.0.0.1:1",
    ):
        with pytest.raises(OriginError):
            UrllibTransport(origin)


def test_settings_412_prints_server_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = iter([settings(7), settings(9, headless=False)])
    expected: list[int] = []

    def update(_: object, changes: object, *, expected_version: int) -> None:
        expected.append(expected_version)
        raise PreconditionFailedError("The settings changed meanwhile.")

    monkeypatch.setattr(setting_cases, "get_settings", lambda _: next(reads))
    monkeypatch.setattr(setting_cases, "update_settings", update)
    with served(tmp_path, context()) as cli:
        assert cli("--yes", "settings", "set", "mask_nik=false") == 3
    assert expected == [7]
    assert json.loads(cli.out)["version"] == 9
    assert "version_mismatch" in cli.err


def test_settings_set_sends_only_the_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    received: list[tuple[object, int]] = []

    def update(_: object, changes: object, *, expected_version: int) -> SimpleNamespace:
        received.append((changes, expected_version))
        return settings(8, max_concurrent_accounts=None)

    monkeypatch.setattr(setting_cases, "get_settings", lambda _: settings(7))
    monkeypatch.setattr(setting_cases, "update_settings", update)
    with served(tmp_path, context()) as cli:
        assert cli("--yes", "settings", "set", "max_concurrent_accounts=null") == 0
    assert received == [({"max_concurrent_accounts": None}, 7)]
    assert json.loads(cli.out)["version"] == 8


def _summary() -> dict[str, Any]:
    empty: dict[str, Any] = {}
    return {
        "run_id": RUN_ID,
        "operator_id": "operator_01",
        "status": "completed",
        "running": False,
        "started_at": NOW,
        "last_updated_at": NOW,
        **{
            name: empty
            for name in (
                "progress", "counts", "summary", "performance", "puzzle_metrics",
                "breakdown_by_status", "skip_reasons", "error_metrics",
                "error_frequency", "error_labels", "retry_counts", "retry_by_process",
                "retry_by_trigger", "workflow_counts", "parsing_failures",
                "parsing_failure_reasons", "customer_groups",
            )
        },
    }  # fmt: skip


def test_summary_304_is_reused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_cases, "get_run", lambda *_: SimpleNamespace())
    monkeypatch.setattr(routes, "load_projected_summary", lambda *_: _summary())
    with served(tmp_path, context()) as cli:
        argv = ["--verbose", "runs", "summary", str(RUN_ID)]
        assert cli(*argv, "--watch", "3", "--interval", "0") == 0
    printed = cli.out.splitlines()
    assert len(printed) == 1
    assert json.loads(printed[0])["status"] == "completed"
    statuses = [
        line.rsplit(" ", 1)[-1] for line in cli.err.splitlines() if "->" in line
    ]
    assert statuses == ["200", "304", "304"]


def test_summary_if_none_match(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_cases, "get_run", lambda *_: SimpleNamespace())
    monkeypatch.setattr(routes, "load_projected_summary", lambda *_: _summary())
    with served(tmp_path, context()) as cli:
        reply = UrllibTransport(cli.origin).send(
            "GET",
            f"/v1/runs/{RUN_ID}/summary",
            {"Authorization": f"Bearer {TOKEN}"},
            None,
        )
        etag = reply.header("ETag")
        assert etag
        assert cli("runs", "summary", str(RUN_ID), "--if-none-match", etag) == 0
    assert json.loads(cli.out) == {"not_modified": True, "etag": etag}


def _batch(created: bool) -> SimpleNamespace:
    record = SimpleNamespace(
        batch_id=RUN_ID,
        operator_id="operator_01",
        status="open",
        total_count=1,
        pending_count=1,
        counts={"pending": 1},
        submitted_at=NOW,
        last_activity_at=NOW,
        finished_at=None,
    )
    return SimpleNamespace(batch=record, created=created)


def test_replay_same_body_is_accepted_and_different_body_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    def create(
        _: object, operator_id: str, numbers: str, *, idempotency_key: str
    ) -> SimpleNamespace:
        calls.append((numbers, idempotency_key))
        return _batch(created=len(calls) == 1)

    monkeypatch.setattr(batch_cases, "create_batch", create)
    first, other = tmp_path / "first.txt", tmp_path / "other.txt"
    first.write_text(FULL + "\n", encoding="utf-8")
    other.write_text("9999000000000043\n", encoding="utf-8")
    argv = ["--yes", "batches", "create", "operator_01", "--input"]
    with served(tmp_path, context()) as cli:
        assert cli(*argv, str(first)) == 0
        key = calls[0][1]
        assert cli(*argv, str(first), "--replay-key", key) == 0
        assert cli(*argv, str(other), "--replay-key", key) == 2
    assert calls == [(FULL, key), (FULL, key)]
    assert "different request" in cli.err
    stored = (tmp_path / "state" / "replay-keys.json").read_text(encoding="utf-8")
    assert FULL not in stored


@pytest.mark.parametrize("show", [False, True])
def test_output_is_masked_unless_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, show: bool
) -> None:
    preview = Mock(spec=PreviewDatabase)
    row = CustomerRow(FULL, "Example Customer", NOW, "Max kuota reached", 0, None, 2)
    preview.daily.return_value = date(2026, 12, 1), 1, [row]
    monkeypatch.setattr(ControllerContext, "transaction", lambda _: nullcontext(Mock()))
    monkeypatch.setattr(
        customer_views, "require_operator", lambda *_: SimpleNamespace(slot=1)
    )
    monkeypatch.setattr(
        settings_store, "read_settings", lambda _: SimpleNamespace(mask_nik=False)
    )
    flags = ["--show-numbers"] if show else []
    with served(
        tmp_path, ControllerContext(database=Mock(), preview_database=preview)
    ) as cli:
        assert (
            cli(*flags, "customers", "daily", "operator_01", "--day", "2026-12-01") == 0
        )
    assert (FULL in cli.out) is show
    assert (MASKED in cli.out) is not show


def test_recovery_reveal_prints_only_the_number(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        recovery_review,
        "reveal_customer_number",
        lambda *_: recovery_review.CustomerNumber(True, FULL),
    )
    with served(tmp_path, context()) as cli:
        assert cli("recovery", "reveal", str(RUN_ID)) == 0
    assert cli.out == FULL + "\n"
    assert cli.err == ""


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (NotFoundError("No such operator."), 3),
        (UnavailableError("The database is unavailable."), 4),
    ],
)
def test_api_errors_map_to_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, code: int
) -> None:
    def fail(*_: object) -> None:
        raise error

    monkeypatch.setattr("src.controllers.operators.get_operator", fail)
    with served(tmp_path, context()) as cli:
        assert cli("operators", "get", "operator_01") == code
    assert str(error) in cli.err


def test_validation_error_is_refused(tmp_path: Path) -> None:
    with served(tmp_path, context()) as cli:
        assert cli("runs", "get", "not-a-uuid") == 3
    assert "invalid_request" in cli.err


def test_unreachable_api_is_unavailable(tmp_path: Path) -> None:
    with _Server(None) as url:
        pass
    cli = Cli(url, tmp_path / "state")
    assert cli("settings", "get") == 4
    assert "not reachable" in cli.err


def test_proxy_variables_are_ignored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setting_cases, "get_settings", lambda _: settings(7))
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    with http_server() as (proxy, proxy_hits), served(tmp_path, context()) as cli:
        for name in ("HTTP_PROXY", "http_proxy"):
            monkeypatch.setenv(name, proxy)
        assert cli("settings", "get") == 0
    assert proxy_hits == []
    assert json.loads(cli.out)["version"] == 7
