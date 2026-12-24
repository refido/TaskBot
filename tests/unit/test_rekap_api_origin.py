"""The Rekap data-API origin comes only from `TASKBOT_REKAP_API_ORIGIN`.

The public tree names no shop host. An HTTPS shop reads data only from the
exact configured origin, and a missing or inexact value fails closed before any
request. The loopback dummy shop and receipt recording need no value.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest

import api_worker
from src.business_workflow.operator_run import rekap_reader
from src.business_workflow.operator_run.rekap_matching import WIB, RekapError
from src.business_workflow.operator_run.rekap_reader import (
    API_ORIGIN_SETTING,
    BrowserReader,
    configured_api_origin,
    shop_origin,
    shop_origins,
)
from src.business_workflow.operator_run.rekap_receipt import ReceiptRecorder
from src.business_workflow.operator_run.rekap_run import PilotObserver, ShadowRun
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.controllers import (
    rekap_capture_job,
    run_execution,
    session_export_job,
    worker_ownership,
)
from src.database.app_store.connection import AppDatabase
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.shared import environment

SHOP = "https://shop.example.invalid"
LOOPBACK = "http://127.0.0.1:8123"
API = "https://api.shop-api.test"
MARKER = "synthetic-secret"


def _configure(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv(API_ORIGIN_SETTING, raising=False)
    else:
        monkeypatch.setenv(API_ORIGIN_SETTING, value)


@pytest.mark.parametrize(
    ("value", "origin"),
    [
        (API, ("https", "api.shop-api.test")),
        ("https://api.shop-api.test:8443", ("https", "api.shop-api.test:8443")),
        ("https://a-1.b2.shop-api.test", ("https", "a-1.b2.shop-api.test")),
    ],
)
def test_one_exact_https_origin_is_accepted(
    value: str, origin: tuple[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, value)
    assert configured_api_origin() == origin
    assert shop_origins(SHOP) == (("https", "shop.example.invalid"), origin)


REFUSED = [
    # Missing or blank.
    None,
    "",
    " ",
    # Surrounding whitespace, line breaks and quotes.
    f"{API} ",
    f" {API}",
    f"{API}\n",
    f"\t{API}",
    f'"{API}"',
    f"'{API}'",
    f"<{API}>",
    # Scheme and case.
    "http://api.shop-api.test",
    "HTTPS://api.shop-api.test",
    "https://API.shop-api.test",
    "wss://api.shop-api.test",
    "https:/api.shop-api.test",
    "//api.shop-api.test",
    "api.shop-api.test",
    # Path, query and fragment, even empty ones.
    f"{API}/",
    f"{API}/v1",
    f"{API}?",
    f"{API}?x=1",
    f"{API}#",
    f"{API}#x",
    f"{API}%2f",
    # Credentials and authority tricks.
    f"https://user@{API.removeprefix('https://')}",
    f"https://user:{MARKER}@api.shop-api.test",
    f"{API}@elsewhere.test",
    f"{API}\\@elsewhere.test",
    "https://api%2eshop-api.test",
    # Ports: default, zero, leading zero, out of range, empty or doubled.
    f"{API}:443",
    f"{API}:0",
    f"{API}:08443",
    f"{API}:65536",
    f"{API}:",
    f"{API}:8443:1",
    # Host shape.
    f"{API}.",
    "https://api..shop-api.test",
    "https://.api.shop-api.test",
    "https://-api.shop-api.test",
    "https://api-.shop-api.test",
    "https://api_x.shop-api.test",
    "https://api.shop-api.t",
    "https://api.shop-api.123",
    "https://shop-api",
    "https://localhost",
    "https://127.0.0.1",
    "https://192.0.2.10",
    "https://[2001:db8::1]",
    "https://[::1]",
    "https://*.shop-api.test",
    f"{API},https://other.test",
    "https://\uff41pi.shop-api.test",
    "https://api.xn--bcher-kva.test",
    "https://" + "a" * 64 + ".shop-api.test",
    "https://" + ".".join(["a" * 60] * 5) + ".test",
    # Placeholder and documentation names never serve the live shop.
    "https://api.your-app.example",
    "https://shop.example",
    "https://api.shop.invalid",
    "https://api.localhost",
    "https://example.com",
    "https://api.example.com",
    "https://example.net",
    "https://api.example.org",
]


@pytest.mark.parametrize("value", REFUSED)
def test_missing_inexact_or_placeholder_origin_is_refused_without_the_value(
    value: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, value)
    with pytest.raises(RekapError) as error:
        configured_api_origin()
    assert error.value.args == ("unsupported_origin",)
    with pytest.raises(RekapError) as error:
        shop_origins(SHOP)
    assert error.value.args == ("unsupported_origin",)


@pytest.mark.parametrize("value", [None, "", "https://api.shop.invalid/x", API])
def test_loopback_dummy_shop_is_unchanged(
    value: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, value)
    local = ("http", "127.0.0.1:8123")
    assert shop_origins(LOOPBACK) == (local, local)
    assert shop_origin(LOOPBACK) == local


@pytest.mark.parametrize(
    "shop", ["http://shop.example.invalid", "https://user@shop.example.invalid"]
)
def test_unsupported_shop_is_still_refused_with_a_valid_api_origin(
    shop: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, API)
    for check in (shop_origin, shop_origins):
        with pytest.raises(RekapError, match="^unsupported_origin$"):
            check(shop)
    with pytest.raises(RekapError, match="^unsupported_origin$"):
        ReceiptRecorder(shop, lambda: None)


@pytest.mark.parametrize("value", [None, "https://api.shop.invalid/x"])
def test_receipt_recording_needs_no_api_origin(
    value: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, value)
    shop = ("https", "shop.example.invalid")
    assert shop_origin(SHOP) == shop
    assert ReceiptRecorder(SHOP, lambda: None).origin == shop


@pytest.mark.parametrize("value", [None, f"https://user:{MARKER}@api.shop-api.test"])
def test_reader_and_observer_fail_closed_before_touching_the_page(
    value: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, value)
    page = Mock()
    with pytest.raises(RekapError, match="^unsupported_origin$"):
        BrowserReader(page, SHOP, Settings())
    with pytest.raises(RekapError, match="^unsupported_origin$"):
        PilotObserver(page, SHOP)
    assert page.mock_calls == []


class Logger:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def bind(self, **kwargs: Any) -> Logger:
        self.events.append(kwargs)
        return self

    def info(self, *args: object, **kwargs: object) -> None:
        pass


def _shadow(tmp_path: Path, logger: Logger) -> ShadowRun:
    now = datetime.now(WIB)
    row = SimpleNamespace(
        status="completed",
        error_label="",
        nik="3174000000001473",
        nama_pengguna="Synthetic Shopper",
        jenis_pengguna="Rumah Tangga",
        started_at=(now - timedelta(seconds=20)).isoformat(timespec="seconds"),
        finished_at=(now - timedelta(seconds=10)).isoformat(timespec="seconds"),
        puzzle_attempts=1,
    )
    reporter = SimpleNamespace(rows=[row], run_dir=str(tmp_path))
    return ShadowRun(reporter, SimpleNamespace(), logger)


@pytest.mark.parametrize("value", [None, f"https://user:{MARKER}@api.shop-api.test"])
def test_shadow_run_records_unsupported_origin_and_reads_nothing(
    value: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _configure(monkeypatch, value)
    logger = Logger()
    shadow = _shadow(tmp_path, logger)
    page = Mock()
    session = SimpleNamespace(
        prepare_rekap_shadow=lambda: True, require_page=lambda: page
    )

    shadow.observe_session(session, SHOP)
    assert shadow.pilot_state == "failed"
    assert shadow.pilot is None
    shadow.run(session, SHOP)

    assert page.mock_calls == []
    raw = (tmp_path / "rekap-shadow.json").read_text(encoding="utf-8")
    payload = json.loads(raw)
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    assert "unsupported_origin" in payload["reasons"]
    assert event["reasons"] == payload["reasons"]
    text = raw + json.dumps(event, default=str)
    assert MARKER not in text and "shop-api" not in text


def test_shadow_run_with_the_origin_installs_the_guarded_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The positive control: the same run reaches the reader with a valid value."""
    _configure(monkeypatch, API)
    installed: list[tuple[tuple[str, str], tuple[str, str]]] = []

    def install(self: BrowserReader) -> None:
        installed.append((self.origin, self.api_origin))
        raise RekapError("navigation_control_missing")

    monkeypatch.setattr(BrowserReader, "install", install)
    shadow = _shadow(tmp_path, Logger())
    session = SimpleNamespace(
        prepare_rekap_shadow=lambda: True, require_page=lambda: Mock()
    )
    shadow.run(session, SHOP)
    assert installed == [
        (("https", "shop.example.invalid"), ("https", "api.shop-api.test"))
    ]
    payload = json.loads((tmp_path / "rekap-shadow.json").read_text(encoding="utf-8"))
    assert "unsupported_origin" not in payload["reasons"]


def _register_cleanup(monkeypatch: pytest.MonkeyPatch, *names: str) -> None:
    """Undo values the dotenv loader exports with `os.environ.setdefault`."""
    for name in names:
        monkeypatch.setenv(name, "placeholder")
        monkeypatch.delenv(name)


def test_dotenv_value_reaches_the_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dotenv = tmp_path / ".env"
    dotenv.write_text(f"{API_ORIGIN_SETTING}={API}\n", encoding="utf-8")
    _register_cleanup(monkeypatch, API_ORIGIN_SETTING)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)

    values = environment.load_environment(dotenv_path=dotenv)

    assert values[API_ORIGIN_SETTING] == API
    assert shop_origins(SHOP)[1] == ("https", "api.shop-api.test")


def test_worker_passes_the_value_to_each_run_child(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`.env` → supervisor process → `api_worker.py --execute` child environment."""
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        f"{API_ORIGIN_SETTING}={API}\nURL_APPLICATION={SHOP}\n", encoding="utf-8"
    )
    _register_cleanup(monkeypatch, API_ORIGIN_SETTING, "URL_APPLICATION")
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    load = environment.load_environment
    monkeypatch.setattr(
        environment, "load_environment", lambda **_: load(dotenv_path=dotenv)
    )
    monkeypatch.setattr(api_worker, "_poll_seconds", lambda _: 0.2)
    monkeypatch.setattr(DatabaseConfig, "from_env", Mock())
    monkeypatch.setattr(AppDatabase, "for_writer", Mock())

    def supervisor_database(database: SimpleNamespace) -> SimpleNamespace:
        gate = SimpleNamespace(ensure=lambda: False)
        return SimpleNamespace(transaction=database.transaction, gate=gate)

    monkeypatch.setattr(worker_ownership, "supervisor_database", supervisor_database)
    monkeypatch.setattr(
        run_execution, "recover_interrupted_runs", Mock(return_value=[])
    )
    monkeypatch.setattr(run_execution, "apply_retention", lambda _: None)
    monkeypatch.setattr(session_export_job, "purging", nullcontext)
    monkeypatch.setattr(rekap_capture_job, "purging", nullcontext)
    run_id = uuid4()
    monkeypatch.setattr(
        run_execution,
        "claim_runs",
        Mock(return_value=[SimpleNamespace(run_id=run_id)]),
    )
    stop = tmp_path / "stop"
    children: list[dict[str, str]] = []

    def child(command: list[str], **kwargs: Any) -> int:
        children.append(dict(kwargs["env"]))
        stop.touch()
        return 0

    monkeypatch.setattr(api_worker.subprocess, "call", child)

    api_worker.supervise(stop)

    (child_environment,) = children
    assert child_environment[API_ORIGIN_SETTING] == API
    # The worker still strips the values the database owns.
    assert "URL_APPLICATION" not in child_environment
    # The run child keeps it when it drops the database-owned names.
    assert api_worker._DATABASE_OWNED.match(API_ORIGIN_SETTING) is None


def test_the_reader_module_names_no_shop_host() -> None:
    """The only HTTPS origin the reader knows is the configured one."""
    assert not hasattr(rekap_reader, "API_HOST")
