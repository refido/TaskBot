"""What Firefox writes to its temporary profile about a number that somebody typed.

A Rekap capture types a customer number (parity P11, DEC-065). A crash leaves that profile,
so the number must not be in it. A real browser and a page on this PC; the number is
synthetic.
"""

from __future__ import annotations

import tempfile
import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from src.controllers import rekap_capture_job
from src.shared.config import Config
from src.shared.settings import AccountSettings, AppSettings
from src.web_automation.browser_session.playwright_session import PlaywrightSession

# Without a run of one digit, so a packed file still has them as they are.
TYPED = "9917253846027183"
SHOWN = "9948162730594826"  # The page puts it into its address and its title.
SENT = "zqx-sent-7"  # Not in anything else that Firefox writes.
PAGE = b"<form method=post action=/zqx-sent-7><input id=number name=number></form>"


class Shop(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Cache-Control", "max-age=3600")
        self.send_header("Content-Length", str(len(PAGE)))
        self.end_headers()
        self.wfile.write(PAGE)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.do_GET()

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def address() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Shop)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


# In a whole session pytest's own Playwright already runs on this thread, and a second one
# cannot start there. It runs here too, so the file fails alone when it needs that thread.
@pytest.mark.usefixtures("playwright")
@pytest.mark.parametrize("browser", ["ordinary", "private input", "Rekap capture"])
def test_what_the_browser_writes_down(
    address: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, browser: str
) -> None:
    for name in ("TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setattr(tempfile, "tempdir", None)
    account = AccountSettings("owner@example.invalid", "000000", ())
    config = Config(AppSettings(address, (account,)))

    def files_with(text: str) -> set[str]:
        found = set()
        for path in tmp_path.rglob("*"):
            with suppress(OSError):
                if path.is_file() and text.encode() in path.read_bytes():
                    parts = path.relative_to(tmp_path).parts
                    name = path.name.removesuffix(".tmp")
                    name = name.split("-")[0].replace(".baklz4", ".jsonlz4")
                    found.add("cache2" if "cache2" in parts else name)
        return found

    closed = threading.Event()
    at_the_end: set[str] = set()

    def look_at_the_end() -> None:
        """The last file is there for a moment only, before the profile goes."""
        while not closed.is_set():
            for path in tmp_path.glob("playwright_firefox*/sessionstore.jsonlz4*"):
                with suppress(OSError):
                    if path.is_file():
                        at_the_end.add("written")
                        content = path.read_bytes()
                        at_the_end.update(
                            text for text in (TYPED, SHOWN) if text.encode() in content
                        )

    looking = threading.Thread(target=look_at_the_end, daemon=True)
    typed: set[str] = set()
    shown: set[str] = set()

    def browse() -> None:
        with PlaywrightSession(config, private_input=browser != "ordinary") as session:
            page = session.require_page()
            page.goto(address)
            number = TYPED
            if browser == "Rekap capture":
                number = rekap_capture_job.unwritten(TYPED, tmp_path)()
            # All of it before Firefox writes its open pages for the first time.
            page.fill("#number", number)
            page.press("#number", "Enter")
            page.wait_for_url(f"**/{SENT}")
            page.fill("#number", number)
            page.evaluate("address => fetch(address)", f"/data?number={number}")
            search = page.context.new_page()
            search.goto(address)
            search.evaluate(
                "number => { history.pushState(null, '', '?search=' + number);"
                " document.title = number; }",
                SHOWN,
            )
            deadline = time.monotonic() + (20 if browser == "Rekap capture" else 45)
            while time.monotonic() < deadline:
                shown.update(files_with(SHOWN))
                typed.update(files_with(TYPED))
                stored = typed & shown if browser == "ordinary" else shown
                if "recovery.jsonlz4" in stored:
                    break
                page.wait_for_timeout(200)
                # Firefox can miss what was typed just after the page changed.
                page.fill("#number", number)
            looking.start()

    try:
        with ThreadPoolExecutor(max_workers=1) as alone:
            alone.submit(browse).result()
    finally:  # Or it goes on looking in the tests that follow.
        closed.set()
        if looking.is_alive():
            looking.join(10)

    if browser == "ordinary":
        assert typed == {"recovery.jsonlz4", "cache2", "formhistory.sqlite"}
        assert shown == {"recovery.jsonlz4", "places.sqlite"}
        assert {"written", SHOWN} <= at_the_end
    elif browser == "private input":
        # Still true for the command line: what the page shows in its own address.
        assert (typed, shown) == (set(), {"recovery.jsonlz4"})
        assert at_the_end == {"written", SHOWN}
    else:
        assert typed == shown == at_the_end == set()
    assert list(tmp_path.glob("playwright_firefox*")) == []


def test_without_a_browser_of_its_own_the_capture_gets_no_number(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="one browser"):
        rekap_capture_job.unwritten(TYPED, tmp_path)()
