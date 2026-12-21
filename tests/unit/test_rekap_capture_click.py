"""Verify that click diagnostics describe only fixed capture outcomes."""

import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from playwright.sync_api import Error, TimeoutError

from scripts import rekap_capture
from scripts.rekap_capture_browser import (
    Capture,
    CaptureStop,
    ClickFailureDetail,
    SelectorStep,
    StopReason,
)
from src.business_workflow.operator_run.rekap_reader import API_ORIGIN_SETTING
from src.shared import settings
from src.web_automation.pages.rekap_navigation import DASHBOARD, RECAP_QUERY, REPORT

ORIGIN = "https://127.0.0.1"
LOST_ACTION = "synthetic sensitive browser error"


@pytest.fixture
def click_flow() -> tuple[Capture, Mock, Mock, Mock]:
    page = Mock(url=ORIGIN + DASHBOARD)
    target = Mock()
    target.and_.return_value.count.return_value = 0
    target.filter.return_value.count.return_value = 0
    target.evaluate.return_value = True
    return Capture(page, ORIGIN), page, target, Mock()


@pytest.mark.parametrize(
    "detail",
    [
        ClickFailureDetail.NOT_VISIBLE,
        ClickFailureDetail.FORBIDDEN_NAME,
        ClickFailureDetail.NOT_ALLOWED,
        ClickFailureDetail.CLICK_ERROR,
    ],
)
def test_report_click_failure_detail(
    click_flow: tuple[Capture, Mock, Mock, Mock], detail: ClickFailureDetail
) -> None:
    capture, page, target, marker = click_flow
    if detail == ClickFailureDetail.NOT_VISIBLE:
        target.wait_for.side_effect = TimeoutError(LOST_ACTION)
    elif detail == ClickFailureDetail.FORBIDDEN_NAME:
        target.and_.return_value.count.return_value = 1
    elif detail == ClickFailureDetail.NOT_ALLOWED:
        target.evaluate.return_value = False
    else:
        target.click.side_effect = Error(LOST_ACTION)

    with pytest.raises(CaptureStop) as failure:
        capture.navigate(
            target,
            REPORT,
            marker,
            click_step=SelectorStep.REPORT_TILE,
            marker_step=SelectorStep.RECAP_CARD,
        )

    error = failure.value
    assert error.reason == StopReason.SELECTOR_NOT_FOUND
    assert error.selector == SelectorStep.REPORT_TILE
    assert error.click_failure_detail == detail
    assert page.url == ORIGIN + DASHBOARD
    assert capture.document_target is None
    target.wait_for.assert_called_once_with(timeout=8_000)
    if detail == ClickFailureDetail.CLICK_ERROR:
        target.click.assert_called_once_with(timeout=8_000)
    else:
        target.click.assert_not_called()
    page.wait_for_url.assert_not_called()
    marker.wait_for.assert_not_called()

    capture.record_stop(
        error.reason, error.selector, click_failure_detail=error.click_failure_detail
    )
    payload, hits = capture.serialize()
    assert f'"click_failure_detail": "{detail}"' in payload
    assert LOST_ACTION not in payload
    assert not any(hits.values())


def test_click_error_after_route_change_waits_for_url_and_marker(
    click_flow: tuple[Capture, Mock, Mock, Mock],
) -> None:
    capture, page, target, marker = click_flow
    page.url = ORIGIN + REPORT

    def click(*, timeout: int) -> None:
        page.url = f"{ORIGIN}{REPORT}?{RECAP_QUERY}"
        raise TimeoutError(LOST_ACTION)

    target.click.side_effect = click
    capture.navigate(
        target,
        REPORT,
        marker,
        query=RECAP_QUERY,
        click_step=SelectorStep.RECAP_CARD,
        marker_step=SelectorStep.RECAP_TAB,
    )

    predicate = page.wait_for_url.call_args.args[0]
    assert predicate(page.url)
    assert not predicate(f"{ORIGIN}{REPORT}?mode=other")
    assert page.wait_for_url.call_args.kwargs == {
        "wait_until": "domcontentloaded",
        "timeout": 20_000,
    }
    marker.wait_for.assert_called_once_with(timeout=20_000)
    target.click.assert_called_once_with(timeout=8_000)
    assert capture.document_target is None
    assert not capture.stopped
    assert (
        capture.click_failure_detail
        == ClickFailureDetail.CLICK_ERROR_AFTER_ROUTE_CHANGE
    )


@pytest.mark.parametrize(
    ("start_query", "end_query", "reason"),
    [
        ("?mode=saleRecap", "?mode=saleRecap", StopReason.SELECTOR_NOT_FOUND),
        ("", "?mode=other", StopReason.SELECTOR_NOT_FOUND),
        ("", "/", StopReason.UNEXPECTED_ROUTE),
    ],
    ids=["already-at-target", "wrong-mode", "unexpected-route"],
)
def test_click_error_requires_change_to_the_expected_route(
    click_flow: tuple[Capture, Mock, Mock, Mock],
    start_query: str,
    end_query: str,
    reason: StopReason,
) -> None:
    capture, page, target, marker = click_flow
    page.url = ORIGIN + REPORT + start_query

    def click(*, timeout: int) -> None:
        page.url = ORIGIN + REPORT + end_query
        raise Error(LOST_ACTION)

    target.click.side_effect = click
    with pytest.raises(CaptureStop) as failure:
        capture.navigate(
            target,
            REPORT,
            marker,
            query=RECAP_QUERY,
            click_step=SelectorStep.RECAP_CARD,
            marker_step=SelectorStep.RECAP_TAB,
        )

    assert failure.value.reason == reason
    page.wait_for_url.assert_not_called()
    marker.wait_for.assert_not_called()


def test_capture_refusal_prints_click_failure_detail(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv(API_ORIGIN_SETTING, "https://api.shop-api.test")
    monkeypatch.setattr(
        settings,
        "load_environment",
        lambda *args, **kwargs: {
            "URL_APPLICATION": ORIGIN,
            "EMAIL": "synthetic@example.invalid",
            "PIN": "123456",
        },
    )
    capture = Capture(Mock(), ORIGIN)
    capture.record_stop(
        StopReason.SELECTOR_NOT_FOUND,
        SelectorStep.REPORT_TILE,
        click_failure_detail=ClickFailureDetail.CLICK_ERROR,
    )
    capture.scan.remember(LOST_ACTION, private=True, source="configuration")
    capture.requests.append({"body_schema": {LOST_ACTION: 0}})
    monkeypatch.setattr(
        rekap_capture, "capture_operator", lambda *args, **kwargs: capture
    )
    monkeypatch.setattr(rekap_capture, "logger", Mock())
    monkeypatch.setattr(sys, "argv", ["rekap_capture", "--operator", "operator_01"])

    assert rekap_capture.main() == 3
    output = capsys.readouterr()
    assert not output.out
    assert "click_failure_detail=click_error" in output.err.splitlines()[0].split()
    assert LOST_ACTION not in output.err
    assert not (tmp_path / "TaskBot").exists()
