"""Guard the isolated GUI rehearsal's worker browser and synthetic puzzle."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit


def install() -> None:
    import psycopg2
    from playwright.sync_api import Browser, BrowserType, Route

    from src.business_workflow.customer_transaction.transaction_processor import (
        TransactionProcessor,
    )
    from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome

    origin = os.environ["TASKBOT_GUI_RUNS_SHOP"]
    shop = urlsplit(origin)
    assert shop.port not in {None, 0, 8765}
    assert origin == f"http://127.0.0.1:{shop.port}"
    assert os.environ["PYTHON_DOTENV_DISABLED"] == "1"
    db = os.environ["DB_NAME"]
    suffix = db.removeprefix("taskbot_quota_test_")
    assert db.startswith("taskbot_quota_test_") and 8 <= len(suffix) <= 12
    assert all(char in "0123456789abcdef" for char in suffix)
    open_connection = psycopg2.connect

    def guarded_connect(*args, **kwargs):
        if (
            args
            or kwargs.get("host") != "127.0.0.1"
            or str(kwargs.get("port")) != "55432"
            or kwargs.get("dbname") not in {db, "postgres"}
        ):
            raise RuntimeError("Unexpected isolated worker database destination")
        return open_connection(**kwargs)

    patch.object(psycopg2, "connect", guarded_connect).start()
    launch = BrowserType.launch
    new_context = Browser.new_context

    def guarded_launch(browser, **kwargs):
        if browser.name != "firefox" or os.environ["URL_APPLICATION"] != origin:
            raise RuntimeError("Unexpected isolated worker browser or destination")
        return launch(
            browser,
            **kwargs,
            proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1"},
            firefox_user_prefs={
                "network.captive-portal-service.enabled": False,
                "network.connectivity-service.enabled": False,
                "network.dns.disablePrefetch": True,
                "network.proxy.failover_direct": False,
                "network.trr.mode": 5,
                "media.peerconnection.enabled": False,
            },
        )

    def guarded_context(browser, **kwargs):
        context = new_context(browser, **kwargs, service_workers="block")

        def local_only(route: Route) -> None:
            url = urlsplit(route.request.url)
            if (url.scheme, url.hostname, url.port) == ("http", "127.0.0.1", shop.port):
                route.continue_()
            else:
                route.abort()

        context.route("**/*", local_only)
        context.route_web_socket("**/*", lambda route: route.close())
        return context

    class FixturePuzzle:
        def __init__(self, page) -> None:
            self.page = page

        def solve(self, _number: str) -> PuzzleSolveOutcome:
            marker = self.page.locator('meta[name="phase1-fixture"]')
            # A sale lands on the receipt route (DEC-073), as in tests/harness/entry.py;
            # an unclear outcome stays on the submission page.
            url = urlsplit(self.page.url)
            if (
                f"{url.scheme}://{url.netloc}" != origin
                or url.path not in ("/submit", "/merchant/app/sale/struk")
                or marker.count() != 1
                or marker.get_attribute("content") != "locally-submitted"
            ):
                raise RuntimeError(
                    "Fixture puzzle requires a local synthetic submission"
                )
            return PuzzleSolveOutcome(solved=True, attempts=1)

    patch.object(BrowserType, "launch", guarded_launch).start()
    patch.object(Browser, "new_context", guarded_context).start()
    patch.object(
        TransactionProcessor,
        "_get_puzzle_service",
        lambda self: FixturePuzzle(self.page),
    ).start()


if sys.argv[1:2] == ["--execute"] and Path(sys.argv[0]).name == "api_worker.py":
    try:
        assert (
            Path(sys.argv[0]).resolve()
            == (
                Path(os.environ["TASKBOT_GUI_RUNS_PROJECT"]) / "api_worker.py"
            ).resolve()
        )
        install()
    except Exception:  # noqa: BLE001 - Python otherwise continues after sitecustomize fails.
        print(
            "Isolated worker guard could not initialize.", file=sys.stderr, flush=True
        )
        os._exit(65)
