"""The terminal API client with a fake transport (parity P1, G01).

Every value is synthetic. No server, database or shop is contacted.
"""

from __future__ import annotations

import io
import json
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from src.api import terminal_client, terminal_commands
from src.api.terminal_client import (
    NoReplyError,
    OriginError,
    ReplayStore,
    Reply,
    UnavailableError,
    parse_origin,
    request_digest,
)
from src.api.terminal_commands import Console, run

TOKEN = "unit-token-" + "t" * 40
ORIGIN = "http://127.0.0.1:9"
FULL = "9999000000000042"
MASKED = "999900****000042"
RUN_ID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
EVENT_ID = "11111111-2222-3333-4444-555555555555"
SNAPSHOT = "a" * 64
PAIR = "b" * 64


@dataclass
class Sent:
    method: str
    path: str
    headers: dict[str, str]
    body: bytes | None

    def json(self) -> object:
        assert self.body is not None
        return json.loads(self.body)


Handler = Callable[[Sent], Reply]


def ok(payload: object = None, status: int = 200, **headers: str) -> Reply:
    body = b"" if payload is None else json.dumps(payload).encode()
    return Reply(status, {key.lower(): value for key, value in headers.items()}, body)


def error(status: int, code: str = "refused") -> Reply:
    body = {"error": {"code": code, "message": "Synthetic refusal.", "items": []}}
    return ok(body, status)


@dataclass
class FakeTransport:
    routes: dict[tuple[str, str], Handler | Reply | BaseException] = field(
        default_factory=dict
    )
    sent: list[Sent] = field(default_factory=list)
    origin: str = ""

    def send(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes | None
    ) -> Reply:
        request = Sent(method, path, dict(headers), body)
        self.sent.append(request)
        route = path.split("?", 1)[0]
        target = self.routes.get((method, route))
        if target is None:
            return error(404, "not_found")
        if isinstance(target, BaseException):
            raise target
        if isinstance(target, Reply):
            return target
        return target(request)


@dataclass
class Harness:
    tmp_path: Path
    transport: FakeTransport = field(default_factory=FakeTransport)
    environ: dict[str, str] = field(
        default_factory=lambda: {"TASKBOT_API_TOKEN": TOKEN}
    )
    secrets: list[str] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)
    confirm_answer: bool = False
    confirmations: list[str] = field(default_factory=list)
    stdin_text: str = ""
    stdout: io.StringIO = field(default_factory=io.StringIO)
    stderr: io.StringIO = field(default_factory=io.StringIO)
    origins: list[str] = field(default_factory=list)

    def prompt_secret(self, label: str) -> str:
        self.prompts.append(label)
        return self.secrets.pop(0)

    def confirm(self, question: str) -> bool:
        self.confirmations.append(question)
        return self.confirm_answer

    def factory(self, origin: str) -> FakeTransport:
        self.origins.append(origin)
        self.transport.origin = origin
        return self.transport

    def __call__(self, *argv: str) -> int:
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        console = Console(
            stdout=self.stdout,
            stderr=self.stderr,
            stdin=io.StringIO(self.stdin_text),
            prompt_secret=self.prompt_secret,
            confirm=self.confirm,
        )
        return run(
            list(argv),
            environ=self.environ,
            console=console,
            transport_factory=self.factory,
            state_directory=self.tmp_path / "state",
        )

    @property
    def out(self) -> str:
        return self.stdout.getvalue()

    @property
    def err(self) -> str:
        return self.stderr.getvalue()


@pytest.fixture
def cli(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


SETTINGS = {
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
    "version": 7,
    "updated_at": "2026-12-01T00:00:00Z",
}


# --- Origin -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("http://127.0.0.1:9", "http://127.0.0.1:9"),
        ("http://127.0.0.1:9/", "http://127.0.0.1:9"),
        ("http://[::1]:9", "http://[::1]:9"),
    ],
)
def test_literal_loopback_origins_are_accepted(text: str, expected: str) -> None:
    assert parse_origin(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "http://example.com:9",
        "http://192.168.1.10:9",
        "http://127.0.0.1.example.com:9",
        "http://localhost:9",
        "http://127.1:9",
        "http://user:pass@127.0.0.1:9",
        "https://127.0.0.1:9",
        "ftp://127.0.0.1:9",
        "http://127.0.0.1:9/v1",
        "http://127.0.0.1:9?x=1",
        "http://127.0.0.1",
        "http://127.0.0.1:99999",
        "127.0.0.1:9",
    ],
)
def test_non_loopback_origin_is_refused(text: str) -> None:
    with pytest.raises(OriginError):
        parse_origin(text)


def test_cli_refuses_remote_origin_before_any_request(cli: Harness) -> None:
    assert cli("--origin", "http://example.com:9", "settings", "get") == 2
    assert cli.origins == []
    assert cli.transport.sent == []
    assert "loopback" in cli.err


def test_default_origin_uses_the_configured_port(cli: Harness) -> None:
    cli.environ["TASKBOT_API_PORT"] = "9123"
    cli.transport.routes[("GET", "/v1/health")] = ok({"status": "ok"})
    assert cli("health") == 0
    assert cli.origins == ["http://127.0.0.1:9123"]


# --- Token --------------------------------------------------------------------------------


def test_health_needs_no_token(cli: Harness) -> None:
    cli.environ.clear()
    cli.transport.routes[("GET", "/v1/health")] = ok({"status": "ok"})
    assert cli("--origin", ORIGIN, "health") == 0
    assert "authorization" not in {key.lower() for key in cli.transport.sent[0].headers}
    assert cli.prompts == []
    assert json.loads(cli.out) == {"status": "ok"}


def test_bearer_token_is_sent_and_never_printed(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS, ETag='"7"')
    assert cli("--origin", ORIGIN, "--verbose", "settings", "get") == 0
    assert cli.transport.sent[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert "GET /v1/settings" in cli.err
    assert TOKEN not in cli.out + cli.err


def test_token_comes_from_a_hidden_prompt_when_unset(cli: Harness) -> None:
    cli.environ.clear()
    cli.secrets = [TOKEN]
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS, ETag='"7"')
    assert cli("--origin", ORIGIN, "settings", "get") == 0
    assert cli.prompts == ["API token: "]
    assert cli.transport.sent[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in cli.out + cli.err


def test_token_is_not_accepted_as_an_argument(cli: Harness) -> None:
    assert cli("--origin", ORIGIN, "--token", TOKEN, "settings", "get") == 2
    assert cli.transport.sent == []
    assert TOKEN not in cli.out + cli.err


def test_empty_prompted_token_is_refused(cli: Harness) -> None:
    cli.environ.clear()
    cli.secrets = [""]
    assert cli("--origin", ORIGIN, "settings", "get") == 2
    assert cli.transport.sent == []


# --- Exit codes ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("outcome", "code"),
    [
        (ok(SETTINGS), 0),
        (error(401, "unauthorized"), 3),
        (error(404), 3),
        (error(422, "invalid_request"), 3),
        (error(503, "database_unavailable"), 4),
        (error(500, "internal"), 4),
        (UnavailableError("connection refused"), 4),
        (NoReplyError("no reply"), 4),
    ],
)
def test_read_exit_codes(
    cli: Harness, outcome: Reply | BaseException, code: int
) -> None:
    cli.transport.routes[("GET", "/v1/settings")] = outcome
    assert cli("--origin", ORIGIN, "settings", "get") == code
    if code == 3:
        assert "Synthetic refusal." in cli.err


def test_unknown_command_is_usage(cli: Harness) -> None:
    assert cli("--origin", ORIGIN, "settings", "explode") == 2
    assert cli.transport.sent == []


def test_ambiguous_write_prints_the_replay_key(cli: Harness, tmp_path: Path) -> None:
    numbers = tmp_path / "numbers.txt"
    numbers.write_text(f"{FULL}\n", encoding="utf-8")
    cli.transport.routes[("POST", "/v1/operators/operator_01/batches")] = NoReplyError(
        "reset"
    )
    assert (
        cli(
            "--origin",
            ORIGIN,
            "--yes",
            "batches",
            "create",
            "operator_01",
            "--input",
            str(numbers),
        )
        == 5
    )
    key = cli.transport.sent[0].headers["Idempotency-Key"]
    assert f"--replay-key {key}" in cli.err
    assert FULL not in cli.out + cli.err


def test_a_replay_key_drawn_as_digits_only_can_be_resent_as_printed(
    cli: Harness, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F772: 16 digits in a row are masked as a customer number."""
    monkeypatch.setattr(
        "src.api.terminal_client.secrets.token_hex", lambda size: "5" * size * 2
    )
    numbers = tmp_path / "numbers.txt"
    numbers.write_text(f"{FULL}\n", encoding="utf-8")
    path = "/v1/operators/operator_01/batches"
    argv = ("--origin", ORIGIN, "--yes", "batches", "create", "operator_01")
    cli.transport.routes[("POST", path)] = NoReplyError("reset")
    assert cli(*argv, "--input", str(numbers)) == 5
    printed = cli.err.split("--replay-key ", 1)[1].split()[0].removesuffix(".")
    cli.transport.routes[("POST", path)] = _batch_reply(201)
    assert cli(*argv, "--input", str(numbers), "--replay-key", printed) == 0
    first, second = (sent.headers["Idempotency-Key"] for sent in cli.transport.sent)
    assert first == second == printed


def test_ambiguous_non_idempotent_write_is_exit_5(cli: Harness) -> None:
    cli.transport.routes[("POST", f"/v1/runs/{RUN_ID}/cancel")] = NoReplyError("x")
    assert cli("--origin", ORIGIN, "--yes", "runs", "cancel", RUN_ID) == 5
    assert "may have been applied" in cli.err


# --- Confirmation -------------------------------------------------------------------------


def test_write_without_yes_asks_and_sends_nothing_when_declined(cli: Harness) -> None:
    cli.confirm_answer = False
    assert cli("--origin", ORIGIN, "operators", "remove", "operator_01") == 2
    assert cli.confirmations
    assert cli.transport.sent == []
    assert "operator_01" in cli.err


def test_write_with_interactive_confirmation_is_sent(cli: Harness) -> None:
    cli.confirm_answer = True
    cli.transport.routes[("DELETE", "/v1/operators/operator_01")] = ok(
        {"operator_id": "operator_01", "result": "deactivated"}
    )
    assert cli("--origin", ORIGIN, "operators", "remove", "operator_01") == 0
    assert json.loads(cli.out)["result"] == "deactivated"


# --- Settings -----------------------------------------------------------------------------


def test_settings_set_reads_etag_reviews_and_sends_if_match(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS, ETag='"7"')
    cli.transport.routes[("PATCH", "/v1/settings")] = ok(
        SETTINGS | {"headless": False, "max_concurrent_accounts": None, "version": 8},
        ETag='"8"',
    )
    code = cli(
        "--origin", ORIGIN, "--yes", "settings", "set",
        "headless=false", "max_concurrent_accounts=null",
    )  # fmt: skip
    assert code == 0
    get, patch = cli.transport.sent
    assert (get.method, patch.method) == ("GET", "PATCH")
    assert patch.headers["If-Match"] == '"7"'
    assert patch.json() == {"headless": False, "max_concurrent_accounts": None}
    assert "headless: true -> false" in cli.err
    assert "max_concurrent_accounts: 2 -> null" in cli.err
    assert json.loads(cli.out)["version"] == 8


def test_settings_set_declined_sends_only_the_read(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS, ETag='"7"')
    assert cli("--origin", ORIGIN, "settings", "set", "headless=false") == 2
    assert [request.method for request in cli.transport.sent] == ["GET"]


def test_settings_set_412_prints_server_state_and_stops(cli: Harness) -> None:
    newer = SETTINGS | {"version": 9, "headless": False}
    replies = iter([ok(SETTINGS, ETag='"7"'), ok(newer, ETag='"9"')])
    cli.transport.routes[("GET", "/v1/settings")] = lambda _: next(replies)
    cli.transport.routes[("PATCH", "/v1/settings")] = error(412, "version_mismatch")
    assert cli("--origin", ORIGIN, "--yes", "settings", "set", "mask_nik=false") == 3
    assert [request.method for request in cli.transport.sent] == ["GET", "PATCH", "GET"]
    assert json.loads(cli.out)["version"] == 9
    assert "changed meanwhile" in cli.err


@pytest.mark.parametrize("change", ["unknown=1", "headless", "=1", "version=3"])
def test_settings_set_refuses_unknown_or_malformed_changes(
    cli: Harness, change: str
) -> None:
    assert cli("--origin", ORIGIN, "--yes", "settings", "set", change) == 2
    assert cli.transport.sent == []


@pytest.mark.parametrize("raw", ["99", "9", "synthetic-secret", "null", "true", "NaN"])
def test_settings_set_says_that_an_invalid_wait_becomes_the_default(
    cli: Harness, raw: str
) -> None:
    waits = {"wait_sale_result_seconds": 15.0, "wait_puzzle_image_seconds": 5.0}
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS | waits, ETag='"7"')
    warning = {
        "field": "wait_sale_result_seconds",
        "reason": "not_a_number",
        "used_seconds": 10.0,
    }
    cli.transport.routes[("PATCH", "/v1/settings")] = ok(
        SETTINGS | waits | {"warnings": [warning], "version": 8}, ETag='"8"'
    )
    code = cli(
        "--origin", ORIGIN, "--yes", "settings", "set",
        f"wait_sale_result_seconds={raw}", "wait_puzzle_image_seconds=12.5",
    )  # fmt: skip
    assert code == 0
    assert (
        "wait_sale_result_seconds: 15.0 -> 10 (the default, because the value given is "
        "not a number from 10 to 30)"
    ) in cli.err
    assert "wait_puzzle_image_seconds: 5.0 -> 12.5" in cli.err
    assert "synthetic-secret" not in cli.err + cli.out
    assert json.loads(cli.out)["warnings"] == [warning]


def test_settings_set_without_change_is_refused(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS, ETag='"7"')
    assert cli("--origin", ORIGIN, "--yes", "settings", "set", "headless=true") == 2
    assert [request.method for request in cli.transport.sent] == ["GET"]


# --- Credentials --------------------------------------------------------------------------


def test_set_credentials_uses_hidden_prompts_only(cli: Harness) -> None:
    email, pin = "first.operator@example.com", "123456"
    cli.secrets = [email, pin]
    cli.transport.routes[("PUT", "/v1/operators/operator_01/credentials")] = ok(
        None, 204
    )
    code = cli(
        "--origin", ORIGIN, "--yes", "operators", "set-credentials", "operator_01"
    )
    assert code == 0
    assert cli.prompts == ["Operator email: ", "Operator PIN: "]
    assert cli.transport.sent[0].json() == {"email": email, "pin": pin}
    assert email not in cli.out + cli.err
    assert pin not in cli.out + cli.err


def test_operator_create_with_credentials_prompts(cli: Harness) -> None:
    cli.secrets = ["a@example.com", "654321"]
    cli.transport.routes[("POST", "/v1/operators")] = ok(
        {"operator_id": "operator_03"}, 201
    )
    code = cli(
        "--origin", ORIGIN, "--yes", "operators", "create", "operator_03",
        "--name", "Third Operator", "--table", "OPERATOR_3", "--with-credentials",
    )  # fmt: skip
    assert code == 0
    assert cli.transport.sent[0].json() == {
        "operator_id": "operator_03",
        "display_name": "Third Operator",
        "legacy_table": "OPERATOR_3",
        "active": True,
        "email": "a@example.com",
        "pin": "654321",
    }
    assert "654321" not in cli.out + cli.err


def test_credentials_are_not_accepted_as_arguments(cli: Harness) -> None:
    code = cli(
        "--origin", ORIGIN, "--yes", "operators", "set-credentials", "operator_01",
        "--pin", "123456",
    )  # fmt: skip
    assert code == 2
    assert cli.transport.sent == []


# --- Batches and replay -------------------------------------------------------------------


def _batch_reply(status: int) -> Callable[[Sent], Reply]:
    return lambda _: ok({"batch_id": RUN_ID, "operator_id": "operator_01"}, status)


def test_batch_numbers_come_from_a_file_and_never_reach_output(
    cli: Harness, tmp_path: Path
) -> None:
    numbers = tmp_path / "numbers.txt"
    numbers.write_text(
        f"{FULL}\n9999000000000043, 9999000000000044\n", encoding="utf-8"
    )
    cli.transport.routes[("POST", "/v1/operators/operator_01/batches")] = _batch_reply(
        201
    )
    code = cli(
        "--origin", ORIGIN, "--yes", "batches", "create", "operator_01",
        "--input", str(numbers),
    )  # fmt: skip
    assert code == 0
    sent = cli.transport.sent[0]
    assert sent.json() == {
        "customer_numbers": f"{FULL},9999000000000043,9999000000000044"
    }
    key = sent.headers["Idempotency-Key"]
    assert 8 <= len(key) <= 128
    assert key in cli.err
    assert "3 entries" in cli.err
    assert FULL not in cli.out + cli.err
    stored = (tmp_path / "state" / "replay-keys.json").read_text(encoding="utf-8")
    assert FULL not in stored
    assert key in stored
    assert request_digest("POST", sent.path, sent.body or b"") in stored


def test_batch_numbers_from_stdin(cli: Harness) -> None:
    cli.stdin_text = FULL
    cli.transport.routes[("POST", "/v1/operators/operator_01/batches")] = _batch_reply(
        201
    )
    code = cli(
        "--origin", ORIGIN, "--yes", "batches", "create", "operator_01", "--input", "-"
    )
    assert code == 0
    assert cli.transport.sent[0].json() == {"customer_numbers": FULL}


def test_batch_numbers_on_argv_are_refused(cli: Harness) -> None:
    code = cli("--origin", ORIGIN, "--yes", "batches", "create", "operator_01", FULL)
    assert code == 2
    assert cli.transport.sent == []
    assert FULL not in cli.out + cli.err


def test_stdin_input_needs_yes(cli: Harness) -> None:
    cli.stdin_text = FULL
    cli.confirm_answer = True
    code = cli("--origin", ORIGIN, "batches", "create", "operator_01", "--input", "-")
    assert code == 2
    assert cli.transport.sent == []


def test_replay_with_the_same_body_resends_the_key(
    cli: Harness, tmp_path: Path
) -> None:
    numbers = tmp_path / "numbers.txt"
    numbers.write_text(FULL, encoding="utf-8")
    route = ("POST", "/v1/operators/operator_01/batches")
    cli.transport.routes[route] = NoReplyError("reset")
    argv = ["--origin", ORIGIN, "--yes", "batches", "create", "operator_01"]
    assert cli(*argv, "--input", str(numbers)) == 5
    key = cli.transport.sent[0].headers["Idempotency-Key"]
    cli.transport.routes[route] = _batch_reply(200)
    assert cli(*argv, "--input", str(numbers), "--replay-key", key) == 0
    assert cli.transport.sent[1].headers["Idempotency-Key"] == key
    assert cli.transport.sent[1].body == cli.transport.sent[0].body


def test_replay_with_a_different_body_is_refused_locally(
    cli: Harness, tmp_path: Path
) -> None:
    first, second = tmp_path / "first.txt", tmp_path / "second.txt"
    first.write_text(FULL, encoding="utf-8")
    second.write_text("9999000000000043", encoding="utf-8")
    route = ("POST", "/v1/operators/operator_01/batches")
    cli.transport.routes[route] = _batch_reply(201)
    argv = ["--origin", ORIGIN, "--yes", "batches", "create", "operator_01"]
    assert cli(*argv, "--input", str(first)) == 0
    key = cli.transport.sent[0].headers["Idempotency-Key"]
    assert cli(*argv, "--input", str(second), "--replay-key", key) == 2
    assert len(cli.transport.sent) == 1
    assert "different request" in cli.err


def test_replay_to_a_different_operator_is_refused_locally(
    cli: Harness, tmp_path: Path
) -> None:
    numbers = tmp_path / "numbers.txt"
    numbers.write_text(FULL, encoding="utf-8")
    cli.transport.routes[("POST", "/v1/operators/operator_01/batches")] = _batch_reply(
        201
    )
    assert (
        cli(
            "--origin",
            ORIGIN,
            "--yes",
            "batches",
            "create",
            "operator_01",
            "--input",
            str(numbers),
        )
        == 0
    )
    key = cli.transport.sent[0].headers["Idempotency-Key"]
    code = cli(
        "--origin", ORIGIN, "--yes", "batches", "create", "operator_02",
        "--input", str(numbers), "--replay-key", key,
    )  # fmt: skip
    assert code == 2
    assert len(cli.transport.sent) == 1


def test_replay_with_an_unknown_key_is_refused_locally(
    cli: Harness, tmp_path: Path
) -> None:
    numbers = tmp_path / "numbers.txt"
    numbers.write_text(FULL, encoding="utf-8")
    code = cli(
        "--origin", ORIGIN, "--yes", "batches", "create", "operator_01",
        "--input", str(numbers), "--replay-key", "cli-unknown-key",
    )  # fmt: skip
    assert code == 2
    assert cli.transport.sent == []


def test_replay_store_keeps_digests_only(tmp_path: Path) -> None:
    store = ReplayStore(tmp_path / "state")
    digest = request_digest("POST", "/v1/runs", b'{"a":1}')
    store.remember("cli-key-0001", digest)
    assert ReplayStore(tmp_path / "state").lookup("cli-key-0001") == digest
    assert store.lookup("cli-key-0002") is None
    assert '{"a":1}' not in (tmp_path / "state" / "replay-keys.json").read_text("utf-8")


def test_replay_store_ignores_a_corrupt_file(tmp_path: Path) -> None:
    state = tmp_path / "state"
    state.mkdir()
    (state / "replay-keys.json").write_text("{not json", encoding="utf-8")
    store = ReplayStore(state)
    assert store.lookup("cli-key-0001") is None
    store.remember("cli-key-0001", "0" * 64)
    assert store.lookup("cli-key-0001") == "0" * 64


def test_request_digest_covers_method_path_and_body() -> None:
    base = request_digest("POST", "/v1/runs", b"{}")
    assert base != request_digest("PUT", "/v1/runs", b"{}")
    assert base != request_digest("POST", "/v1/runs/x", b"{}")
    assert base != request_digest("POST", "/v1/runs", b"{ }")
    assert len(base) == 64


# --- Masking ------------------------------------------------------------------------------


def test_output_is_masked_by_default(cli: Harness) -> None:
    rows = [{"position": 1, "customer_number": FULL, "state": "pending"}]
    cli.transport.routes[("GET", f"/v1/batches/{RUN_ID}/items")] = ok(rows)
    assert cli("--origin", ORIGIN, "batches", "items", RUN_ID) == 0
    assert FULL not in cli.out
    assert MASKED in cli.out


def test_show_numbers_prints_the_server_values(cli: Harness) -> None:
    rows = [{"position": 1, "customer_number": FULL, "state": "pending"}]
    cli.transport.routes[("GET", f"/v1/batches/{RUN_ID}/items")] = ok(rows)
    assert cli("--origin", ORIGIN, "--show-numbers", "batches", "items", RUN_ID) == 0
    assert FULL in cli.out


def test_table_output_is_masked(cli: Harness) -> None:
    rows = [{"position": 1, "customer_number": FULL, "state": "pending"}]
    cli.transport.routes[("GET", f"/v1/batches/{RUN_ID}/items")] = ok(rows)
    assert cli("--origin", ORIGIN, "--format", "table", "batches", "items", RUN_ID) == 0
    lines = cli.out.splitlines()
    assert lines[0].split() == ["position", "customer_number", "state"]
    assert MASKED in lines[1]
    assert FULL not in cli.out


def test_errors_are_masked(cli: Harness) -> None:
    body = {"error": {"code": "x", "message": f"bad {FULL}", "items": []}}
    cli.transport.routes[("GET", "/v1/settings")] = ok(body, 409)
    assert cli("--origin", ORIGIN, "settings", "get") == 3
    assert FULL not in cli.err


def test_mask_numbers_walks_nested_values() -> None:
    value = {"a": [FULL, {"b": f"x{FULL}y"}], "c": 1, FULL: True}
    masked = terminal_commands.mask_numbers(value)
    assert FULL not in json.dumps(masked)
    assert masked["c"] == 1


def test_recovery_reveal_prints_only_the_number(cli: Harness) -> None:
    path = f"/v1/recovery/events/{EVENT_ID}/customer-number"
    cli.transport.routes[("GET", path)] = ok(
        {"available": True, "customer_number": FULL}, CacheControl="no-store"
    )
    assert cli("--origin", ORIGIN, "recovery", "reveal", EVENT_ID) == 0
    assert cli.out == FULL + "\n"


def test_recovery_reveal_unavailable_prints_nothing(cli: Harness) -> None:
    path = f"/v1/recovery/events/{EVENT_ID}/customer-number"
    cli.transport.routes[("GET", path)] = ok(
        {"available": False, "customer_number": None}
    )
    assert cli("--origin", ORIGIN, "recovery", "reveal", EVENT_ID) == 3
    assert cli.out == ""


def test_recovery_reveal_429_reports_retry_after(cli: Harness) -> None:
    path = f"/v1/recovery/events/{EVENT_ID}/customer-number"
    reply = error(429, "rate_limited")
    reply.headers["retry-after"] = "12"
    cli.transport.routes[("GET", path)] = reply
    assert cli("--origin", ORIGIN, "recovery", "reveal", EVENT_ID) == 3
    assert "12" in cli.err
    assert cli.out == ""


# --- Conditional summary ------------------------------------------------------------------


def test_summary_if_none_match_reuses_on_304(cli: Harness) -> None:
    path = f"/v1/runs/{RUN_ID}/summary"
    cli.transport.routes[("GET", path)] = ok(None, 304, ETag='"abc"')
    assert (
        cli("--origin", ORIGIN, "runs", "summary", RUN_ID, "--if-none-match", '"abc"')
        == 0
    )
    assert cli.transport.sent[0].headers["If-None-Match"] == '"abc"'
    assert json.loads(cli.out) == {"not_modified": True, "etag": '"abc"'}


def test_summary_watch_prints_only_changes(cli: Harness) -> None:
    path = f"/v1/runs/{RUN_ID}/summary"
    first = ok({"run_id": RUN_ID, "status": "running"}, ETag='"one"')
    second = ok({"run_id": RUN_ID, "status": "completed"}, ETag='"two"')
    replies = iter([first, ok(None, 304, ETag='"one"'), second])
    cli.transport.routes[("GET", path)] = lambda _: next(replies)
    code = cli(
        "--origin", ORIGIN, "runs", "summary", RUN_ID,
        "--watch", "3", "--interval", "0",
    )  # fmt: skip
    assert code == 0
    sent = cli.transport.sent
    assert "If-None-Match" not in sent[0].headers
    assert sent[1].headers["If-None-Match"] == '"one"'
    assert sent[2].headers["If-None-Match"] == '"one"'
    printed = [json.loads(line) for line in cli.out.splitlines()]
    assert [item["status"] for item in printed] == ["running", "completed"]


# --- Every operation has a command --------------------------------------------------------

Q = "?"

COMMANDS: list[tuple[list[str], str, str]] = [
    (["health"], "GET", "/v1/health"),
    (["settings", "get"], "GET", "/v1/settings"),
    (["settings", "set", "headless=false"], "PATCH", "/v1/settings"),
    (["settings", "history", "--limit", "5"], "GET", "/v1/settings/history?limit=5"),
    (["operators", "list"], "GET", "/v1/operators"),
    (["runs", "holds", "--limit", "5"], "GET", "/v1/rekap-holds?limit=5"),
    (["runs", "worker"], "GET", "/v1/worker"),
    (
        ["runs", "evidence", "--day", "2026-12-16"],
        "GET",
        "/v1/run-evidence?day=2026-12-16",
    ),
    (["operators", "get", "operator_01"], "GET", "/v1/operators/operator_01"),
    (
        ["operators", "create", "operator_03", "--name", "Third"],
        "POST",
        "/v1/operators",
    ),
    (
        ["operators", "edit", "operator_01", "--name", "First", "--active", "false"],
        "PATCH",
        "/v1/operators/operator_01",
    ),
    (["operators", "remove", "operator_01"], "DELETE", "/v1/operators/operator_01"),
    (
        ["operators", "set-credentials", "operator_01"],
        "PUT",
        "/v1/operators/operator_01/credentials",
    ),
    (
        [
            "customers",
            "preview",
            "operator_01",
            "--limit",
            "10",
            "--first-processing-day",
        ],
        "GET",
        "/v1/operators/operator_01/queue-preview?limit=10&first_processing_day=true",
    ),
    (
        ["customers", "anomalies", "operator_01", "--limit", "5", "--offset", "10"],
        "GET",
        "/v1/operators/operator_01/anomalies?limit=5&offset=10",
    ),
    (
        [
            "customers",
            "return",
            "operator_01",
            EVENT_ID,
            "--fingerprint",
            SNAPSHOT,
        ],
        "POST",
        f"/v1/operators/operator_01/anomalies/{EVENT_ID}/return",
    ),
    (
        [
            "customers",
            "daily",
            "operator_01",
            "--day",
            "2026-12-01",
            "--limit",
            "5",
            "--offset",
            "10",
        ],
        "GET",
        "/v1/operators/operator_01/daily?day=2026-12-01&limit=5&offset=10",
    ),
    (["customers", "search", "--area", "outside"], "POST", "/v1/customers/search"),
    (["customers", "counts"], "GET", "/v1/customers/status-counts"),
    (
        [
            "dedupe",
            "preview",
            "--limit",
            "10",
            "--offset",
            "20",
            "--snapshot",
            SNAPSHOT,
        ],
        "GET",
        f"/v1/deduplication/preview?limit=10&offset=20&snapshot_id={SNAPSHOT}",
    ),
    (
        [
            "dedupe",
            "prepare",
            "--snapshot",
            SNAPSHOT,
            "--pair",
            PAIR,
            "--operator-approved",
        ],
        "POST",
        "/v1/deduplication/plans",
    ),
    (
        ["dedupe", "confirm", RUN_ID, "--owner-confirmed", "--no-cli-active"],
        "POST",
        f"/v1/deduplication/plans/{RUN_ID}/confirm",
    ),
    (["dedupe", "job", RUN_ID], "GET", f"/v1/deduplication/jobs/{RUN_ID}"),
    (["dedupe", "cancel", RUN_ID], "POST", f"/v1/deduplication/jobs/{RUN_ID}/cancel"),
    (
        ["batches", "create", "operator_01", "--input", "-"],
        "POST",
        "/v1/operators/operator_01/batches",
    ),
    (
        [
            "batches",
            "list",
            "--operator",
            "operator_01",
            "--status",
            "open",
            "--limit",
            "5",
            "--offset",
            "1",
        ],
        "GET",
        "/v1/batches?operator_id=operator_01&status=open&limit=5&offset=1",
    ),
    (["batches", "get", RUN_ID], "GET", f"/v1/batches/{RUN_ID}"),
    (["batches", "delete", RUN_ID], "DELETE", f"/v1/batches/{RUN_ID}"),
    (
        [
            "batches",
            "items",
            RUN_ID,
            "--state",
            "skipped",
            "--skip-reason",
            "empty",
            "--limit",
            "5",
            "--offset",
            "2",
        ],
        "GET",
        f"/v1/batches/{RUN_ID}/items?state=skipped&skip_reason=empty&limit=5&offset=2",
    ),
    (
        ["runs", "start", "operator_01", "--batch-id", RUN_ID],
        "POST",
        "/v1/operators/operator_01/runs",
    ),
    (["runs", "start-all", "--operator", "operator_01"], "POST", "/v1/runs"),
    (
        [
            "runs",
            "list",
            "--operator",
            "operator_01",
            "--status",
            "queued",
            "--limit",
            "5",
            "--offset",
            "0",
        ],
        "GET",
        "/v1/runs?operator_id=operator_01&status=queued&limit=5&offset=0",
    ),
    (["runs", "get", RUN_ID], "GET", f"/v1/runs/{RUN_ID}"),
    (["runs", "items", RUN_ID], "GET", f"/v1/runs/{RUN_ID}/items"),
    (["runs", "totals", RUN_ID], "GET", f"/v1/runs/{RUN_ID}/totals"),
    (["runs", "summary", RUN_ID], "GET", f"/v1/runs/{RUN_ID}/summary"),
    (
        ["runs", "group", RUN_ID, "completed", "--limit", "5", "--offset", "5"],
        "GET",
        f"/v1/runs/{RUN_ID}/summary/customers?group=completed&limit=5&offset=5",
    ),
    (["runs", "cancel", RUN_ID], "POST", f"/v1/runs/{RUN_ID}/cancel"),
    (["recovery", "list"], "GET", "/v1/recovery/events"),
    (["recovery", "show", EVENT_ID], "GET", f"/v1/recovery/events/{EVENT_ID}"),
    (
        ["recovery", "reveal", EVENT_ID],
        "GET",
        f"/v1/recovery/events/{EVENT_ID}/customer-number",
    ),
]


@pytest.mark.parametrize(
    ("argv", "method", "target"), COMMANDS, ids=[" ".join(c[0][:2]) for c in COMMANDS]
)
def test_every_command_maps_to_its_operation(
    cli: Harness, argv: list[str], method: str, target: str
) -> None:
    path = target.split(Q, 1)[0]
    cli.secrets = ["a@example.com", "123456"]
    cli.stdin_text = FULL
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS, ETag='"7"')
    cli.transport.routes[(method, path)] = (
        ok(SETTINGS, ETag='"7"')
        if path == "/v1/settings"
        else ok({"available": True, "customer_number": FULL})
        if path.endswith("/customer-number")
        else ok({"status": "ok"})
    )
    assert cli("--origin", ORIGIN, "--yes", *argv) == 0, cli.err
    sent = cli.transport.sent[-1]
    assert (sent.method, sent.path) == (method, target)
    auth = sent.headers.get("Authorization")
    assert auth == (None if path == "/v1/health" else f"Bearer {TOKEN}")


def test_command_table_covers_every_schema_operation() -> None:
    from src.api.http import create_app
    from src.controllers import ControllerContext

    app = create_app(lambda: ControllerContext(database=None), token=TOKEN)  # type: ignore[arg-type]  # never called: only the schema is read
    schema = app.openapi()
    operations = {
        (method.upper(), path)
        for path, item in schema["paths"].items()
        for method in item
    }
    covered = {
        (method, _template(target.split(Q, 1)[0])) for _, method, target in COMMANDS
    }
    assert operations == covered
    assert len(operations) == 41


def _template(path: str) -> str:
    replacements = {
        "/operators/operator_01": "/operators/{operator_id}",
        f"/batches/{RUN_ID}": "/batches/{batch_id}",
        f"/runs/{RUN_ID}": "/runs/{run_id}",
        f"/recovery/events/{EVENT_ID}": "/recovery/events/{event_id}",
        f"/anomalies/{EVENT_ID}": "/anomalies/{review_id}",
        f"/plans/{RUN_ID}": "/plans/{plan_id}",
        f"/jobs/{RUN_ID}": "/jobs/{job_id}",
    }
    for concrete, template in replacements.items():
        path = path.replace(concrete, template)
    return path


# --- Request bodies -----------------------------------------------------------------------


def _capture(cli: Harness, method: str, path: str, *argv: str) -> object:
    cli.transport.routes[(method, path)] = ok({"status": "ok"}, 202)
    assert cli("--origin", ORIGIN, "--yes", *argv) == 0, cli.err
    return cli.transport.sent[-1].json()


def test_run_start_body_includes_only_given_options(cli: Harness) -> None:
    body = _capture(
        cli, "POST", "/v1/operators/operator_01/runs",
        "runs", "start", "operator_01", "--source", "database_queue",
        "--area", "outside", "--outside-sales", "3,4,closed", "--max-items", "2",
        "--first-processing-day",
    )  # fmt: skip
    assert body == {
        "source": "database_queue",
        "area": "outside",
        "outside_sales": {"inside": 3, "outside": 4, "closed": True},
        "max_items": 2,
        "first_processing_day": True,
    }
    assert "Idempotency-Key" in cli.transport.sent[-1].headers


def test_run_start_all_reads_inline_numbers_from_files(
    cli: Harness, tmp_path: Path
) -> None:
    numbers = tmp_path / "op1.txt"
    numbers.write_text(f"{FULL}\n", encoding="utf-8")
    body = _capture(
        cli, "POST", "/v1/runs",
        "runs", "start-all", "--operator", "operator_01", "--operator", "operator_02",
        "--input", f"operator_01={numbers}", "--outside", "operator_02=1,2,open",
        "--max-items", "4",
    )  # fmt: skip
    assert body == {
        "operator_ids": ["operator_01", "operator_02"],
        "customer_numbers": {"operator_01": FULL},
        "outside_sales": {"operator_02": {"inside": 1, "outside": 2, "closed": False}},
        "max_items": 4,
    }
    assert FULL not in cli.out + cli.err
    assert "operator_01: 1 entries" in cli.err


def test_run_start_all_names_one_batch_per_operator(cli: Harness) -> None:
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    body = _capture(
        cli, "POST", "/v1/runs",
        "runs", "start-all", "--batch", f"operator_01={first}",
        "--batch", f"operator_02={second}", "--max-items", "4",
    )  # fmt: skip
    assert body == {
        "batch_ids": {"operator_01": first, "operator_02": second},
        "max_items": 4,
    }
    # Both batches are in the review the owner confirms.
    assert first in cli.err and second in cli.err


def test_run_start_all_refuses_two_batches_for_one_operator(cli: Harness) -> None:
    arguments = [f"operator_01={uuid.uuid4()}" for _ in range(2)]
    code = cli(
        "--origin", ORIGIN, "--yes", "runs", "start-all",
        "--batch", arguments[0], "--batch", arguments[1],
    )  # fmt: skip
    assert code == 2
    assert cli.transport.sent == []


def test_run_start_all_rejects_numbers_in_the_input_argument(cli: Harness) -> None:
    code = cli(
        "--origin",
        ORIGIN,
        "--yes",
        "runs",
        "start-all",
        "--input",
        f"operator_01={FULL}",
    )
    assert code == 2
    assert cli.transport.sent == []
    assert FULL not in cli.out + cli.err


def test_customer_search_reads_numbers_from_a_file(
    cli: Harness, tmp_path: Path
) -> None:
    numbers = tmp_path / "numbers.txt"
    numbers.write_text(f"{FULL}\n", encoding="utf-8")
    body = _capture(
        cli, "POST", "/v1/customers/search",
        "customers", "search", "--operator", "operator_01", "--status", "Max kuota reached",
        "--exclude-status", "", "--status-code", "409", "--quota-min", "1", "--quota-max", "5",
        "--max-quota-min", "2", "--max-quota-max", "9", "--updated-from", "2026-12-01",
        "--updated-to", "2026-12-02", "--sort", "max_quota_asc", "--limit", "10",
        "--offset", "3", "--numbers", str(numbers),
    )  # fmt: skip
    assert body == {
        "operator_ids": ["operator_01"],
        "statuses": ["Max kuota reached"],
        "exclude_statuses": [""],
        "status_codes": [409],
        "quota_min": 1,
        "quota_max": 5,
        "max_quota_min": 2,
        "max_quota_max": 9,
        "updated_from": "2026-12-01",
        "updated_to": "2026-12-02",
        "sort": "max_quota_asc",
        "limit": 10,
        "offset": 3,
        "customer_numbers": [FULL],
    }
    assert cli.confirmations == []


def test_customer_search_is_a_read_without_confirmation(cli: Harness) -> None:
    cli.transport.routes[("POST", "/v1/customers/search")] = ok({"rows": []})
    assert cli("--origin", ORIGIN, "customers", "search") == 0
    assert cli.confirmations == []
    assert cli.transport.sent[0].json() == {}


def test_a_customer_return_sends_the_reviewed_fingerprint(cli: Harness) -> None:
    path = f"/v1/operators/operator_01/anomalies/{EVENT_ID}/return"
    cli.transport.routes[("POST", path)] = ok({"review_id": EVENT_ID})
    command = ("--origin", ORIGIN, "customers", "return", "operator_01", EVENT_ID)
    # Nothing is sent without the reviewed fingerprint or without the confirmation.
    assert cli(*command) == 2
    assert cli(*command, "--fingerprint", SNAPSHOT) == 2
    assert cli.transport.sent == []
    cli.confirm_answer = True
    assert cli(*command, "--fingerprint", SNAPSHOT) == 0
    (sent,) = cli.transport.sent
    assert sent.headers["If-Match"] == f'"{SNAPSHOT}"'
    assert sent.json() == {"decision": "return_to_queue", "source": "cli"}
    assert "next full month" in cli.err


def test_dedupe_bodies(cli: Harness) -> None:
    prepare = _capture(
        cli, "POST", "/v1/deduplication/plans",
        "dedupe", "prepare", "--snapshot", SNAPSHOT, "--pair", PAIR, "--pair", "c" * 64,
        "--operator-approved",
    )  # fmt: skip
    assert prepare == {
        "snapshot_id": SNAPSHOT,
        "selections": [
            {"pair_id": PAIR, "operator_approved": True},
            {"pair_id": "c" * 64, "operator_approved": True},
        ],
    }
    confirm = _capture(
        cli, "POST", f"/v1/deduplication/plans/{RUN_ID}/confirm",
        "dedupe", "confirm", RUN_ID, "--owner-confirmed", "--no-cli-active",
    )  # fmt: skip
    assert confirm == {"owner_confirmed": True, "no_cli_active": True}
    assert cli.transport.sent[-1].headers["Idempotency-Key"]


@pytest.mark.parametrize(
    "argv",
    [
        ["dedupe", "prepare", "--snapshot", SNAPSHOT, "--pair", PAIR],
        ["dedupe", "confirm", RUN_ID, "--owner-confirmed"],
        ["dedupe", "confirm", RUN_ID, "--no-cli-active"],
    ],
)
def test_dedupe_attestations_are_required(cli: Harness, argv: list[str]) -> None:
    assert cli("--origin", ORIGIN, "--yes", *argv) == 2
    assert cli.transport.sent == []


def test_operator_edit_needs_a_change(cli: Harness) -> None:
    assert cli("--origin", ORIGIN, "--yes", "operators", "edit", "operator_01") == 2
    assert cli.transport.sent == []


def test_path_values_are_quoted(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/operators/a%2F..%2Fb")] = ok({"status": "ok"})
    assert cli("--origin", ORIGIN, "operators", "get", "a/../b") == 0
    assert cli.transport.sent[0].path == "/v1/operators/a%2F..%2Fb"


def test_state_directory_defaults_under_localappdata(tmp_path: Path) -> None:
    environ = {"LOCALAPPDATA": str(tmp_path)}
    directory = terminal_client.default_state_directory(environ, windows=True)
    assert directory == tmp_path / "TaskBot" / "api-client"
    posix = terminal_client.default_state_directory(
        {"XDG_STATE_HOME": str(tmp_path)}, windows=False
    )
    assert posix == tmp_path / "taskbot" / "api-client"


def test_settings_fields_match_the_patch_model() -> None:
    from src.api.http.models import SettingsPatch

    assert set(terminal_commands.SETTINGS_FIELDS) == set(SettingsPatch.model_fields)


def test_help_exits_zero_without_a_request(cli: Harness) -> None:
    assert cli("runs", "--help") == 0
    assert "start-all" in cli.out
    assert cli.transport.sent == []


def test_entry_point_reads_only_the_client_keys(tmp_path: Path) -> None:
    from scripts.taskbot_api import client_environment

    dotenv = tmp_path / "synthetic.env"
    dotenv.write_text(
        f"TASKBOT_API_TOKEN={TOKEN}\nTASKBOT_API_PORT=9001\nDB_PASSWORD=synthetic\n"
        f"NIK_1={FULL}\n",
        encoding="utf-8",
    )
    assert client_environment({}, dotenv) == {
        "TASKBOT_API_TOKEN": TOKEN,
        "TASKBOT_API_PORT": "9001",
    }
    assert client_environment({"TASKBOT_API_PORT": "9002"}, dotenv) == {
        "TASKBOT_API_TOKEN": TOKEN,
        "TASKBOT_API_PORT": "9002",
    }
    assert client_environment({"PYTHON_DOTENV_DISABLED": "1"}, dotenv) == {}


# --- Review RP1 follow-ups ----------------------------------------------------------------

CONTROL_TOKEN = "tok-" + "q" * 20 + "\nSECRETPART-" + "z" * 20


def _token_parts_absent(text: str) -> bool:
    return all(part not in text for part in ("q" * 8, "SECRETPART", "z" * 8))


@pytest.mark.parametrize("source", ["environment", "prompt"])
def test_token_with_a_control_character_is_refused_unprinted(
    cli: Harness, source: str
) -> None:
    if source == "environment":
        cli.environ["TASKBOT_API_TOKEN"] = CONTROL_TOKEN
    else:
        cli.environ.clear()
        cli.secrets = ["tok-" + "q" * 20 + "\x07SECRETPART"]
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS, ETag='"7"')
    assert cli("--origin", ORIGIN, "settings", "get") == 2
    assert cli.transport.sent == []
    assert _token_parts_absent(cli.out + cli.err)
    assert "cannot be sent" in cli.err


def test_transport_turns_an_invalid_header_into_a_silent_error() -> None:
    transport = terminal_client.UrllibTransport("http://127.0.0.1:9")
    with pytest.raises(terminal_client.TransportError) as caught:
        transport.send(
            "GET", "/v1/settings", {"Authorization": f"Bearer {CONTROL_TOKEN}"}, None
        )
    assert _token_parts_absent(str(caught.value))
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


def test_invalid_request_from_the_transport_is_usage(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/settings")] = terminal_client.InvalidRequestError(
        "x"
    )
    assert cli("--origin", ORIGIN, "settings", "get") == 2
    assert "nothing sent" in cli.err


def test_settings_set_sends_exactly_the_reviewed_changes(cli: Harness) -> None:
    cli.transport.routes[("GET", "/v1/settings")] = ok(SETTINGS, ETag='"7"')
    cli.transport.routes[("PATCH", "/v1/settings")] = ok(
        SETTINGS | {"mask_nik": False, "version": 8}
    )
    code = cli(
        "--origin", ORIGIN, "--yes", "settings", "set", "headless=true", "mask_nik=false"
    )  # fmt: skip
    assert code == 0
    assert cli.transport.sent[1].json() == {"mask_nik": False}
    assert "headless" not in cli.err


@pytest.mark.parametrize(
    "argv",
    [
        ["customers", "search", "--max=SECRET-TOKEN-VALUE"],
        ["customers", "search", "--max", "SECRET-TOKEN-VALUE"],
        ["batches", "list", "--off=SECRET-TOKEN-VALUE"],
        ["--sh=SECRET-TOKEN-VALUE", "health"],
    ],
)
def test_abbreviated_options_never_echo_values(cli: Harness, argv: list[str]) -> None:
    assert cli("--origin", ORIGIN, *argv) == 2
    assert cli.transport.sent == []
    assert "SECRET" not in cli.out + cli.err


def test_parsers_refuse_abbreviations(cli: Harness) -> None:
    assert cli("--origin", ORIGIN, "--ye", "health") == 2
    assert cli.transport.sent == []


@pytest.mark.parametrize(
    ("argv", "reply"),
    [
        (["settings", "get"], Reply(200, {}, b"<html>not json")),
        (["runs", "summary", RUN_ID], Reply(200, {"etag": '"a"'}, b"{broken")),
        (["settings", "set", "headless=false"], ok({"headless": True})),
    ],
)
def test_malformed_replies_exit_cleanly(
    cli: Harness, argv: list[str], reply: Reply
) -> None:
    path = "/v1/settings" if argv[0] == "settings" else f"/v1/runs/{RUN_ID}/summary"
    cli.transport.routes[("GET", path)] = reply
    assert cli("--origin", ORIGIN, "--yes", *argv) == 4
    assert "not valid" in cli.err
    assert "Traceback" not in cli.err


def test_port_zero_is_refused() -> None:
    with pytest.raises(OriginError):
        parse_origin("http://127.0.0.1:0")


@pytest.mark.parametrize("text", ["http://127.0.0.1:1\t2", "http://127.0.0.1:9\n"])
def test_control_characters_in_the_origin_are_refused(text: str) -> None:
    with pytest.raises(OriginError):
        parse_origin(text)


def test_dedupe_prepare_review_lists_the_pair_ids(cli: Harness) -> None:
    other = "c" * 64
    cli.transport.routes[("POST", "/v1/deduplication/plans")] = ok(
        {"plan_id": "p"}, 201
    )
    code = cli(
        "--origin", ORIGIN, "--yes", "dedupe", "prepare", "--snapshot", SNAPSHOT,
        "--pair", PAIR, "--pair", other, "--operator-approved",
    )  # fmt: skip
    assert code == 0
    assert PAIR in cli.err
    assert other in cli.err
