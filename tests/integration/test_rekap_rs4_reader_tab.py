"""Exercise the real Firefox context guard against a loopback-only shop."""

import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import Thread
from time import sleep
from types import SimpleNamespace

import pytest
from playwright.sync_api import BrowserType, Error

from scripts.rekap_shadow_evidence import print_goto_facts
from src.business_workflow.operator_run.rekap_reader import BrowserReader
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.web_automation.browser_session import playwright_session
from src.web_automation.pages.rekap_navigation import DASHBOARD

SECRET_PATH = "synthetic-private-path"
SECRET_QUERY = "synthetic-private-query"
SECRET_FRAGMENT = "synthetic-private-fragment"
INTERRUPTION = f"/{SECRET_PATH}?token={SECRET_QUERY}#{SECRET_FRAGMENT}"


@pytest.fixture
def guarded_shop(monkeypatch, playwright):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "harness"))
    from loopback import HOST, LoopbackHTTPServer

    hits: list[tuple[str, str]] = []

    class Shop(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            hits.append(("GET", self.path))
            if self.path == DASHBOARD:
                assert self.headers.get("Cookie") == "session=fixture"
                sleep(0.15)  # Give the operator tab time to issue its queued requests.
            self.send_response(200)
            if self.path == "/":
                self.send_header("Set-Cookie", "session=fixture; Path=/")
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(
                b'<html><title>Fixture</title><link rel="icon" href="data:,"></html>'
            )

        def do_POST(self):
            hits.append(("POST", self.path))
            self.send_response(200)
            self.end_headers()

    with LoopbackHTTPServer((HOST, 0), Shop) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        launch = BrowserType.launch

        def launch_loopback(browser_type, **kwargs):
            return launch(
                browser_type,
                proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1,localhost"},
                **kwargs,
            )

        monkeypatch.setattr(BrowserType, "launch", launch_loopback)
        # Other suites may already own a sync Playwright dispatcher on this thread.
        # Reuse the pytest fixture and leave its teardown to pytest.
        driver = SimpleNamespace(firefox=playwright.firefox, stop=lambda: None)
        monkeypatch.setattr(
            playwright_session,
            "sync_playwright",
            lambda: SimpleNamespace(start=lambda: driver),
        )
        try:
            config = SimpleNamespace(headless=True)
            with playwright_session.PlaywrightSession(
                config, rekap_shadow=True
            ) as session:
                origin = f"http://127.0.0.1:{server.server_port}"
                operator = session.require_page()
                operator.goto(origin)
                reader = BrowserReader(operator, origin, Settings())
                try:
                    assert session.prepare_rekap_shadow()
                    reader.install()
                    yield SimpleNamespace(
                        origin=origin,
                        operator=operator,
                        reader=reader,
                        hits=hits,
                    )
                finally:
                    reader.finish()
        finally:
            server.shutdown()
            thread.join()


def test_operator_requests_never_reach_shop_before_during_or_after_read(
    guarded_shop, capsys, monkeypatch
) -> None:
    shop = guarded_shop
    reader = shop.reader
    operator = shop.operator
    assert reader.page.context is operator.context
    assert len(operator.context.pages) == 2

    with pytest.raises(Error):
        operator.goto(shop.origin + INTERRUPTION)
    assert reader.first_refused_navigation_class == "same_origin_other"
    assert reader.first_refused_navigation_source == "operator_main_frame"
    assert reader.first_refused_navigation_phase == "before_goto"
    assert reader.intended_dashboard_seen is False

    send = reader._send

    def send_dashboard_with_operator_traffic(route, **kwargs):
        # The dashboard is routed, and the reader's goto is still pending while
        # the original tab attempts each operation. Await the fetch refusals so
        # Firefox cannot cancel those requests before the guard sees them.
        operator.evaluate("""async () => {
            window.open('/popup', '_blank');
            new WebSocket(location.origin.replace('http', 'ws') + '/guarded-socket');
            const frame = document.createElement('iframe');
            const loaded = new Promise(resolve => {
                frame.onload = resolve;
                setTimeout(resolve, 300);
            });
            frame.src = '/operator-frame';
            document.body.append(frame);
            await Promise.allSettled([
                loaded, fetch('/operator-read'), fetch('/submit', {method: 'POST'}),
            ]);
        }""")
        with pytest.raises(Error):
            operator.goto(shop.origin + "/operator-navigation")
        return send(route, **kwargs)

    with monkeypatch.context() as during_goto:
        during_goto.setattr(reader, "_send", send_dashboard_with_operator_traffic)
        reader._goto(shop.origin + DASHBOARD)
    reader.page.evaluate(
        """async badOrigin => {
        const frame = document.createElement('iframe');
        frame.src = '/reader-frame';
        document.body.append(frame);
        await Promise.allSettled([
            fetch('/reader-override', {headers: {'X-HTTP-Method-Override': 'POST'}}),
            fetch(badOrigin + '/bad-origin'),
            navigator.serviceWorker.register('/guarded-service-worker'),
        ]);
    }""",
        shop.origin.replace("127.0.0.1", "localhost"),
    )
    reader.page.wait_for_timeout(250)

    assert reader.failure is None
    assert reader.intended_dashboard_seen is True
    assert reader.intended_dashboard_status_class == "2xx"
    assert reader.guard_aborts_by_source["operator_main_frame"] >= 4
    assert reader.guard_aborts_by_source["operator_subframe"] == 1
    assert reader.guard_aborts_by_source["reader_subframe"] == 1
    assert reader.guard_aborts_by_source["reader_main_frame"] == 2
    assert reader.guard_aborts_by_source["unknown"] >= 1
    assert reader.guard_aborts["non_get"]["other"] >= 1
    assert reader.guard_aborts["method_override"]["ui_read"] == 1
    reader.finish()
    assert reader.page.is_closed() and not operator.is_closed()
    with pytest.raises(Error):
        operator.goto(shop.origin + "/after-reader-close")
    assert shop.hits == [("GET", "/"), ("GET", DASHBOARD)]

    facts = {
        "first_refused_navigation_class": reader.first_refused_navigation_class,
        "first_refused_navigation_source": reader.first_refused_navigation_source,
        "first_refused_navigation_phase": reader.first_refused_navigation_phase,
        "guard_aborts_by_source": reader.guard_aborts_by_source,
    }
    print_goto_facts(facts)
    published = json.dumps(facts) + capsys.readouterr().out
    for secret in (SECRET_PATH, SECRET_QUERY, SECRET_FRAGMENT):
        assert secret not in published


@pytest.mark.parametrize("phase", ["in_goto", "drain"])
def test_firefox_pairs_refused_operator_navigation_with_goto_phase(
    guarded_shop, monkeypatch, phase
) -> None:
    shop = guarded_shop
    reader = shop.reader

    def canceled_goto(*_args, **_kwargs):
        # Model a canceled goto and use real Firefox routing for the late request.
        shop.operator.evaluate(
            "path => setTimeout(() => { location.href = path; }, 50)", INTERRUPTION
        )
        raise Error("Page.goto: NS_BINDING_ABORTED")

    if phase == "drain":
        monkeypatch.setattr(reader.page, "goto", canceled_goto)
        with pytest.raises(Error):
            reader._goto(shop.origin + DASHBOARD)
    else:
        shop.operator.evaluate(
            "path => setTimeout(() => { location.href = path; }, 50)", INTERRUPTION
        )
        reader._goto(shop.origin + DASHBOARD)

    assert reader.first_refused_navigation_class == "same_origin_other"
    assert reader.first_refused_navigation_source == "operator_main_frame"
    assert reader.first_refused_navigation_phase == phase
    assert reader.intended_dashboard_seen is (phase == "in_goto")
    assert reader.failure is None
    expected = [("GET", "/")]
    if phase == "in_goto":
        expected.append(("GET", DASHBOARD))
    assert shop.hits == expected
