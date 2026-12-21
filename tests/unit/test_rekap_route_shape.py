from unittest.mock import MagicMock

from scripts.rekap_capture_browser import Capture
from src.web_automation.pages.rekap_navigation import REPORT, is_report_route


def test_rekap_tabs_can_change_the_query_and_fragment() -> None:
    origin = ("https", "example.invalid")
    assert is_report_route(f"https://example.invalid{REPORT}?sort=latest#tab", origin)
    assert not is_report_route(
        f"https://example.invalid{REPORT}/?mode=saleRecap", origin
    )
    assert not is_report_route(f"https://other.invalid{REPORT}?mode=saleRecap", origin)


def test_rekap_shape_contains_only_structural_keys_and_mode() -> None:
    page = MagicMock()
    capture = Capture(page, "https://example.invalid")
    capture.read_only = True
    page.main_frame.url = (
        f"https://example.invalid{REPORT}?mode=saleRecap&search=private#secret"
    )
    capture.on_navigation(page.main_frame)
    assert capture.report_routes == [
        {
            "query_keys": ["mode", "search"],
            "mode": ["saleRecap"],
            "has_fragment": True,
            "has_trailing_slash": False,
        }
    ]
    page.main_frame.url = f"https://example.invalid{REPORT}/?mode=private"
    capture.on_navigation(page.main_frame)
    assert capture.route_stop == {
        "query_keys": ["mode"],
        "mode": [7],
        "has_fragment": False,
        "has_trailing_slash": True,
    }


def test_recap_arrival_needs_sale_recap_but_tabs_may_change_it_later() -> None:
    capture = Capture(MagicMock(), "https://example.invalid")
    base = f"https://example.invalid{REPORT}"
    recap = (REPORT, "mode=saleRecap")
    assert capture.arrived(f"{base}?mode=saleRecap", *recap)
    assert capture.arrived(f"{base}?mode=saleRecap&tab=detail#rows", *recap)
    for url in (base, f"{base}?tab=detail", f"{base}?mode=overview"):
        assert not capture.arrived(url, *recap)
        assert capture.matches_route(url, *recap)
    assert not capture.arrived(f"{base}?mode=saleRecap&mode=x", *recap)
    assert not capture.arrived(f"https://other.invalid{REPORT}?mode=saleRecap", *recap)
