"""Synthetic browser coverage for a report click that outlives its action."""

from datetime import date

import pytest
from playwright.sync_api import Locator, Page, Route

from scripts.rekap_capture_browser import Capture
from src.web_automation.pages.rekap_navigation import DASHBOARD, REPORT, REPORT_TILE

ORIGIN = "http://127.0.0.1"
RENDER_DELAY_MS = 9_500


class ReportRangeReached(Exception):
    """Stop this fixture when the capture reaches the next stage."""


def test_report_click_timeout_recovers_after_delayed_render(
    synthetic_page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    def dashboard(route: Route) -> None:
        route.fulfill(
            content_type="text/html",
            body=f"""
              <button type="button" onclick="openReport()">{REPORT_TILE}</button>
              <script>
                function openReport() {{
                  history.pushState(null, '', '{REPORT}');
                  setTimeout(() => {{
                    document.body.innerHTML =
                      '<button type="button" data-testid="btnSaleRecap">Rekap Penjualan</button>';
                  }}, {RENDER_DELAY_MS});
                  // Keep the click handler active after the same-document navigation.
                  const end = performance.now() + 1800;
                  while (performance.now() < end) {{}}
                }}
              </script>
            """,
        )

    page = synthetic_page
    dashboard_url = ORIGIN + DASHBOARD
    page.route(dashboard_url, dashboard, times=1)
    page.goto(dashboard_url)
    capture = Capture(page, dashboard_url)
    capture.enable_read_only()
    locator_click = Locator.click

    def click_with_test_deadline(target: Locator, *, timeout: float) -> None:
        assert timeout == 8_000
        # A cold browser can need longer than the short deadline to call the button
        # stable. Wait for that first, without clicking, so that the deadline covers
        # only the sent click (F808).
        locator_click(target, trial=True, timeout=timeout)
        # Trigger Playwright's real action timeout with a short-running handler.
        locator_click(target, timeout=750)

    def report_range(day: date | None) -> None:
        assert capture.stage == "report_range"
        assert page.get_by_test_id("btnSaleRecap").is_visible()
        raise ReportRangeReached

    monkeypatch.setattr(Locator, "click", click_with_test_deadline)
    monkeypatch.setattr(capture, "apply_date", report_range)

    with pytest.raises(ReportRangeReached):
        capture.run(None, None)

    assert capture.summary()["click_failure_detail"] == "click_error_after_route_change"
    payload, hits = capture.serialize()
    assert '"click_failure_detail": "click_error_after_route_change"' in payload
    assert "TimeoutError" not in payload
    assert not any(hits.values())
