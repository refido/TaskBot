"""Verify that only the return-home step may press the receipt's home button."""

import re
from unittest.mock import Mock

import pytest

from scripts.rekap_capture_browser import Capture, SelectorStep
from src.web_automation.pages.rekap_navigation import DASHBOARD, DETAIL

ORIGIN = "https://127.0.0.1"
RECEIPT = DETAIL + "?receipt=true&transactionId=synthetic"
HOME = "KEMBALI KE HALAMAN UTAMA"
ALWAYS_FORBIDDEN = ("Catat Penjualan", "icon-sale Catat Penjualan", "KELUAR")


def forbidden_names(path: str, step: SelectorStep) -> re.Pattern[str]:
    page = Mock(url=ORIGIN + path)
    target = Mock()
    target.and_.return_value.count.return_value = 0
    target.filter.return_value.count.return_value = 0
    target.evaluate.return_value = True
    Capture(page, ORIGIN).click(target, step)
    target.click.assert_called_once_with(timeout=8_000)
    (pattern,) = [
        call.kwargs["name"]
        for call in page.get_by_role.call_args_list
        if call.args == ("button",) and isinstance(call.kwargs["name"], re.Pattern)
    ]
    return pattern


def test_return_home_on_the_detail_route_may_press_only_the_home_button() -> None:
    pattern = forbidden_names(RECEIPT, SelectorStep.RETURN_HOME)
    assert not pattern.search(HOME)
    assert all(pattern.search(name) for name in ALWAYS_FORBIDDEN)


@pytest.mark.parametrize(
    ("path", "step"),
    [
        (DASHBOARD, SelectorStep.RETURN_HOME),
        (RECEIPT, SelectorStep.HISTORY_ROW),
        (DASHBOARD, SelectorStep.REPORT_TILE),
    ],
    ids=["return-home-off-detail", "other-step-on-detail", "other-step-off-detail"],
)
def test_home_button_stays_forbidden_elsewhere(path: str, step: SelectorStep) -> None:
    pattern = forbidden_names(path, step)
    assert pattern.search(HOME)
    assert pattern.search(HOME.lower())
    assert all(pattern.search(name) for name in ALWAYS_FORBIDDEN)
