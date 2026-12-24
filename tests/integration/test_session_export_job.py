"""The session export with the real exporter and a real browser (parity P10).

The worker loop, its `--login` process, the exporter of the CLI and Chromium are real. The
shop is the loopback `DummyShop`, with synthetic secrets in a cookie, in the storage, in a
request and in the page title. The queue, the logins and the stand-in for the exporter are
tested in `tests/contract/test_session_export_worker_postgres.py`, whose owner and worker
this uses. Opt-in like those tests, and it also needs Playwright's Chromium.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TESTS / "contract"), str(TESTS / "harness")]

from shop import EMAIL, PIN, DummyShop, Handler
from test_session_export_worker_postgres import (
    OPERATOR,
    Desk,
    database,  # noqa: F401 - pytest fixture
    desk,  # noqa: F401 - pytest fixture
    files,
)

from src.controllers import operators, session_export_job
from src.controllers.context import PROJECT_ROOT
from src.controllers.session_export_files import FILES
from src.controllers.settings import update_settings

COOKIE, STORED, REQUESTED, TITLE = (
    f"sentinel-{name}-secret" for name in ("cookie", "stored", "requested", "title")
)
SECRETS = (COOKIE, STORED, REQUESTED, TITLE)


class SecretPages(Handler):
    """The dummy shop, whose pages also leave what a real session has."""

    def page(self, html: str, *, login: bool = False) -> None:
        script = (
            f"document.title='{TITLE}';"
            f"document.cookie='token={COOKIE}; path=/';"
            f"localStorage.setItem('token','{STORED}');"
            f"sessionStorage.setItem('token','{STORED}');"
            f"fetch('/ledger',{{headers:{{'X-Token':'{REQUESTED}'}}}}).then(answer=>answer.text());"
        )
        super().page(f"{html}<script>{script}</script>", login=login)


@pytest.fixture
def shop() -> Iterator[DummyShop]:
    server = DummyShop(0)
    server.RequestHandlerClass = SecretPages
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture
def owner(desk: Desk, shop: DummyShop) -> Desk:  # noqa: F811 - fixture
    """The owner of an operator with an account in the dummy shop."""
    desk.monkeypatch.delenv("PYTHONPATH")  # No stand-in for the exporter.
    operators.set_credentials(desk.api, OPERATOR, email=EMAIL, pin=PIN)
    update_settings(desk.api, {"url_application": shop.origin}, expected_version=2)
    return desk


def logins(shop: DummyShop) -> int:
    return shop.requests.count(("POST", "/home"))


def reports() -> set[Path]:
    return set((PROJECT_ROOT / "reports").glob("*"))


def test_the_real_exporter_stores_one_session_in_the_private_folder(
    owner: Desk, shop: DummyShop, capfd: pytest.CaptureFixture[str]
) -> None:
    before = reports()
    job_id = owner.ask()

    owner.supervise(turns=3)

    assert owner.ended(job_id) == ("succeeded", "exported")
    assert logins(shop) == 1
    assert shop.events == [[OPERATOR, "login", ""]], "nothing is sold"
    (export,) = session_export_job.list_exports()
    assert set(export.files) == set(FILES)
    assert export.counts["cookie_count"] == 2
    assert export.counts["local_storage_items"] == 1
    assert export.counts["session_storage_items"] == 1
    assert export.counts["storage_origins"] == 1
    assert export.counts["xhr_count"] >= 1

    root = Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "session-exports"
    stored = {path.name: path for path in root.rglob("*.json")}
    assert set(FILES) <= set(stored)
    cookies = json.loads(stored["cookies_playwright.json"].read_bytes())
    assert COOKIE in json.dumps(cookies)
    assert STORED in stored["web_storage.json"].read_text(encoding="utf-8")
    assert REQUESTED in stored["network_xhr.json"].read_text(encoding="utf-8")
    # The files are the only place that has any of it.
    shown = capfd.readouterr()
    said = owner.stored() + shown.out + shown.err + repr(export)
    for private in (*SECRETS, EMAIL, PIN, shop.origin):
        assert private not in said
    assert reports() == before
    assert not [path for path in root.rglob("*") if path.name == "temporary"]

    # The browser is gone, so all of it can be deleted.
    session_export_job.delete_export(export.name)
    assert files() == []


def test_a_refused_login_is_tried_once_and_leaves_nothing(
    owner: Desk, shop: DummyShop, capfd: pytest.CaptureFixture[str]
) -> None:
    operators.set_credentials(owner.api, OPERATOR, email=EMAIL, pin="fixture-wrong")
    job_id = owner.ask()

    owner.supervise(turns=3)
    owner.supervise(turns=2)

    assert owner.ended(job_id) == ("failed", "export_failed")
    assert logins(shop) == 1
    assert session_export_job.list_exports() == []
    assert files() == []
    assert owner.lease_is_free()
    shown = capfd.readouterr()
    assert "fixture-wrong" not in owner.stored() + shown.out + shown.err


def test_a_missing_browser_says_so_before_any_login(
    owner: Desk, shop: DummyShop, tmp_path: Path
) -> None:
    owner.monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "none"))
    job_id = owner.ask()

    owner.supervise()

    assert owner.ended(job_id) == ("failed", "browser_missing")
    assert shop.requests == []
    assert files() == []


def test_a_stop_during_the_login_ends_the_real_browser(
    owner: Desk, shop: DummyShop
) -> None:
    job_id = owner.ask()

    def stop() -> None:
        while ("GET", "/") not in shop.requests:
            threading.Event().wait(0.02)
        owner.stop.touch()

    threading.Thread(target=stop, daemon=True).start()
    owner.supervise(turns=9)

    assert owner.ended(job_id) == ("interrupted", "worker_stopped")
    # Windows deletes no open file: the browser had its profile here.
    assert files() == []
    assert owner.lease_is_free()
