"""P5b: `GET /v1/rekap-holds` lists open holds and needs the token. Every value is synthetic."""

import json
import uuid
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from playwright.sync_api import Playwright
from test_api_http import TOKEN, _Server

from src.controllers import ControllerContext
from src.controllers import rekap_holds as hold_cases
from src.database.app_store import batch_store
from src.database.app_store.connection import AppDatabase

NUMBER = "9999000000000001"
OTHER = "9999000000000002"


def _context() -> ControllerContext:
    database = Mock(spec=AppDatabase)
    database.transaction = Mock(side_effect=lambda **_: nullcontext(object()))
    return ControllerContext(database=database)


def _get(playwright: Playwright, origin: str, path: str, token: str | None = TOKEN):
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    request = playwright.request.new_context(
        base_url=origin, extra_http_headers=headers
    )
    try:
        response = request.get(path)
        return SimpleNamespace(status=response.status, text=response.text())
    finally:
        request.dispose()


def test_switch_off_says_disabled_and_reads_nothing(monkeypatch, playwright):
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    reader = Mock(side_effect=AssertionError("must not read"))
    monkeypatch.setattr(batch_store, "open_holds", reader)
    context = _context()
    with _Server(context) as origin:
        response = _get(playwright, origin, "/v1/rekap-holds")
    assert response.status == 200
    body = json.loads(response.text)
    assert body["enabled"] is False
    assert body["operators"] == []
    assert "overdue_after_hours" not in body
    reader.assert_not_called()
    context.database.transaction.assert_not_called()


NOW = datetime(2026, 12, 6, 10, 0, tzinfo=hold_cases.WIB)
HELD_YESTERDAY = datetime(2026, 12, 5, 23, 59, tzinfo=hold_cases.WIB)
HELD_TODAY = datetime(2026, 12, 6, 0, 0, tzinfo=hold_cases.WIB)


def _two_holds(monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    monkeypatch.setattr(hold_cases, "_utcnow", lambda: NOW.astimezone(UTC))
    monkeypatch.setattr(
        batch_store,
        "open_holds",
        lambda _: [
            (uuid.UUID(int=1), "operator_01", NUMBER, HELD_YESTERDAY),
            (uuid.UUID(int=2), "operator_01", OTHER, HELD_TODAY),
        ],
    )


def test_switch_on_lists_holds_with_masked_numbers_in_wib(monkeypatch, playwright):
    _two_holds(monkeypatch)
    context = _context()
    with _Server(context) as origin:
        response = _get(playwright, origin, "/v1/rekap-holds")
        text = response.text
    assert response.status == 200
    assert NUMBER not in text and OTHER not in text
    body = json.loads(text)
    (operator,) = body["operators"]
    assert operator["operator_id"] == "operator_01"
    assert (operator["open_count"], operator["overdue_count"]) == (2, 1)
    assert operator["oldest_age_seconds"] == 10 * 3600 + 60
    first, second = operator["holds"]
    assert first["customer_number"] == "999900****000001"
    assert first["overdue"] is True and second["overdue"] is False
    assert first["held_at"] == "2026-12-05T23:59:00+07:00"
    assert body["checked_at"] == "2026-12-06T10:00:00+07:00"
    assert set(first) == {
        "run_id",
        "held_at",
        "customer_number",
        "age_seconds",
        "overdue",
    }
    context.database.transaction.assert_called_once_with(readonly=True)


def test_limit_reaches_the_controller_and_caps_only_the_listing(
    monkeypatch, playwright
):
    _two_holds(monkeypatch)
    with _Server(_context()) as origin:
        response = _get(playwright, origin, "/v1/rekap-holds?limit=1")
    (operator,) = json.loads(response.text)["operators"]
    assert (operator["open_count"], operator["overdue_count"]) == (2, 1)
    assert len(operator["holds"]) == 1
    assert operator["holds"][0]["overdue"] is True


def test_the_view_needs_the_token(playwright):
    with _Server(_context()) as origin:
        assert _get(playwright, origin, "/v1/rekap-holds", token=None).status == 401


@pytest.mark.parametrize("limit", ["0", "1001", "x"])
def test_limit_is_validated(playwright, limit):
    with _Server(_context()) as origin:
        assert _get(playwright, origin, f"/v1/rekap-holds?limit={limit}").status == 422
