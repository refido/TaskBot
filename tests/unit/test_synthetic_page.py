import os
import subprocess
import sys
from pathlib import Path

from conftest import _new_synthetic_page
from playwright.sync_api import Error, sync_playwright


def test_synthetic_page_refuses_external_websocket() -> None:
    # A deadlocked Playwright sync callback can also prevent browser-side timers
    # and Playwright timeouts from returning. Bound the whole probe separately.
    script = Path(__file__).resolve()
    subprocess.run(
        [sys.executable, str(script)],
        env={**os.environ, "PYTHONPATH": str(script.parents[1])},
        check=True,
        timeout=20,
    )


def _probe_websocket() -> None:
    target = "wss://fixture.invalid/socket"
    with sync_playwright() as playwright:
        # The probe must stay offline even if fixture routing regresses.
        browser = playwright.chromium.launch(
            args=["--host-resolver-rules=MAP * ~NOTFOUND", "--no-proxy-server"]
        )
        try:
            page = _new_synthetic_page(browser.new_context(service_workers="block"))
            page.set_content("<p>WebSocket probe</p>")
            try:
                page.evaluate("url => { new WebSocket(url); }", target)
            except Error as exc:
                assert "SecurityError: Synthetic pages disable WebSockets" in str(exc)
            else:
                raise AssertionError("The synthetic page allowed WebSocket creation")
        finally:
            browser.close()


if __name__ == "__main__":
    _probe_websocket()
