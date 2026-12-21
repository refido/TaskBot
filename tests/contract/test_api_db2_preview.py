"""The DB2 preview routes over ASGI: switch, bearer, no-store, privacy of the manual list (P9).

The app is called directly as an ASGI application, so no port is opened. Every number is
synthetic and the preview login is replaced by a stand-in that serves a fixed list.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi import FastAPI

from src.api.http import create_app
from src.api.http import db2_preview_routes as routes
from src.api.http.db2_preview_routes import (
    SWITCH,
    db2_preview_enabled,
    register_db2_preview,
)
from src.controllers import db2_preview
from src.controllers.context import ControllerContext
from src.database.customer_selection_preview import PreviewRow
from src.database.db2_preview_views import Db2Page, Db2Snapshot
from src.database.operator_customer_views import PreviewDatabase

TOKEN = "t" * 32
BASE = 3_573_050_000_000_000
DAY = date(2026, 12, 1)
OPERATOR = "/v1/operators/operator_01"


def _rows(eligible: int, review: int = 0) -> list[PreviewRow]:
    rows: list[PreviewRow] = [
        (i, BASE + i, f"Customer {i}", "Oldest update first")
        for i in range(1, eligible + 1)
    ]
    rows += [
        (None, BASE + 500 + i, f"Customer {500 + i}", "Missing update time")
        for i in range(review)
    ]
    return rows


class Served:
    rows: list[PreviewRow]
    day: date
    mask: bool

    def __init__(self) -> None:
        self.rows = _rows(3, 1)
        self.day = DAY
        self.mask = True


@pytest.fixture
def logs(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    """Capture `uvicorn.error` directly: uvicorn's own logging setup stops it propagating."""
    logger = logging.getLogger("uvicorn.error")
    previous = logger.level
    logger.addHandler(caplog.handler)
    logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    try:
        yield caplog
    finally:
        logger.removeHandler(caplog.handler)
        logger.setLevel(previous)


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> Served:
    served = Served()
    monkeypatch.setattr(
        db2_preview,
        "read_page",
        lambda _db, **_kw: Db2Page(served.day, list(served.rows), {}),
    )
    monkeypatch.setattr(
        db2_preview,
        "read_snapshot",
        lambda _db, **_kw: Db2Snapshot(served.day, list(served.rows)),
    )
    monkeypatch.setattr(db2_preview, "_slot_and_mask", lambda *_: (1, served.mask))
    monkeypatch.setattr(db2_preview, "_operator_slot", lambda *_: 1)
    return served


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """The synthetic business day is 2026-12-01, so the state's clock must agree."""
    noon = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)
    monkeypatch.setattr(
        routes, "Db2PreviewState", lambda: db2_preview.Db2PreviewState(now=lambda: noon)
    )


def _app(*, enabled: bool = True) -> FastAPI:
    context = ControllerContext(
        database=Mock(),
        preview_database=PreviewDatabase(
            "localhost", 5432, "synthetic", "preview_user"
        ),
    )
    app = create_app(lambda: context, token=TOKEN)
    register_db2_preview(app, {SWITCH: "1" if enabled else "0"})
    return app


async def _call(
    app: FastAPI,
    method: str,
    path: str,
    *,
    query: str = "",
    body: Any = None,
    token: str | None = TOKEN,
    raw_body: bytes | None = None,
) -> tuple[int, dict[str, str], Any]:
    payload = (
        raw_body
        if raw_body is not None
        else (b"" if body is None else json.dumps(body).encode())
    )
    headers = [(b"host", b"127.0.0.1"), (b"content-length", str(len(payload)).encode())]
    if payload:
        headers.append((b"content-type", b"application/json"))
    if token is not None:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "headers": headers,
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 80),
    }
    messages: list[dict[str, Any]] = []
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": payload, "more_body": False}
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    await app(scope, receive, send)  # type: ignore[arg-type]
    start = next(m for m in messages if m["type"] == "http.response.start")
    data = b"".join(
        m.get("body", b"") for m in messages if m["type"] == "http.response.body"
    )
    response_headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    parsed = json.loads(data) if data else None
    return start["status"], response_headers, parsed


def call(
    app: FastAPI, method: str, path: str, **kwargs: Any
) -> tuple[int, dict[str, str], Any]:
    # A fresh thread: another test may leave an event loop running in this one.
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, _call(app, method, path, **kwargs)).result()


# --- The switch ---------------------------------------------------------------------------


def test_switch_defaults_off_and_rejects_unknown_values() -> None:
    assert db2_preview_enabled({}) is False
    assert db2_preview_enabled({SWITCH: "0"}) is False
    assert db2_preview_enabled({SWITCH: "FALSE"}) is False
    assert db2_preview_enabled({SWITCH: "1"}) is True
    assert db2_preview_enabled({SWITCH: "true"}) is True
    with pytest.raises(ValueError, match=SWITCH):
        db2_preview_enabled({SWITCH: "yes"})


@pytest.mark.parametrize("value", ["1", "true"])
def test_without_a_mapping_the_switch_is_off_and_the_process_is_not_read(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(SWITCH, value)
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED", raising=False)
    monkeypatch.setattr(
        "dotenv.load_dotenv", lambda *_, **__: pytest.fail(".env was loaded")
    )
    assert db2_preview_enabled(None) is False
    app = create_app(lambda: Mock(), token=TOKEN)
    before = app.openapi()["paths"].keys()
    assert register_db2_preview(app, None) is False
    app.openapi_schema = None
    assert app.openapi()["paths"].keys() == before


def test_an_invalid_switch_value_stops_the_registration_and_names_it() -> None:
    app = create_app(lambda: Mock(), token=TOKEN)
    with pytest.raises(ValueError, match=SWITCH):
        register_db2_preview(app, {SWITCH: "maybe"})


def test_the_gui_route_check_answers_without_reading_anything(served: Served) -> None:
    """The desktop asks with `limit=0`: 422 when the route exists, 404 when it does not."""
    database = Mock()
    context = ControllerContext(database=database, preview_database=None)
    on = create_app(lambda: context, token=TOKEN)
    register_db2_preview(on, {SWITCH: "1"})
    probe = "/v1/operators/probe/db2-preview"
    status, _, body = call(on, "GET", probe, query="limit=0")
    assert (status, body["error"]["code"]) == (422, "invalid_request")
    status, _, body = call(_app(enabled=False), "GET", probe, query="limit=0")
    assert (status, body["error"]["code"]) == (404, "not_found")
    assert database.mock_calls == []


def test_switch_off_answers_404_and_leaves_openapi_unchanged() -> None:
    plain = create_app(lambda: Mock(), token=TOKEN)
    off = _app(enabled=False)
    assert off.openapi() == plain.openapi()
    for method, path in (
        ("GET", f"{OPERATOR}/db2-preview"),
        ("POST", f"{OPERATOR}/db2-preview/manual-comparison"),
        ("POST", f"{OPERATOR}/db2-preview/day-comparisons"),
        ("POST", "/v1/db2-preview/day-comparisons/x/close"),
        ("DELETE", "/v1/db2-preview/day-comparisons/x"),
    ):
        status, _, body = call(off, method, path)
        assert status == 404, path
        assert body["error"]["code"] == "not_found"


def test_switch_on_adds_only_new_paths() -> None:
    plain = create_app(lambda: Mock(), token=TOKEN).openapi()
    on = _app().openapi()
    assert set(plain["paths"]) < set(on["paths"])
    assert {p for p in on["paths"] if p not in plain["paths"]} == {
        "/v1/operators/{operator_id}/db2-preview",
        "/v1/operators/{operator_id}/db2-preview/manual-comparison",
        "/v1/operators/{operator_id}/db2-preview/day-comparisons",
        "/v1/db2-preview/day-comparisons/{comparison_id}/close",
        "/v1/db2-preview/day-comparisons/{comparison_id}",
    }
    for path in plain["paths"]:
        assert on["paths"][path] == plain["paths"][path]


# --- Bearer and no-store ------------------------------------------------------------------

ROUTES: tuple[tuple[str, str, Any], ...] = (
    ("GET", f"{OPERATOR}/db2-preview", None),
    ("POST", f"{OPERATOR}/db2-preview/manual-comparison", {"customer_numbers": "1"}),
    ("POST", f"{OPERATOR}/db2-preview/day-comparisons", {}),
    (
        "POST",
        "/v1/db2-preview/day-comparisons/00000000-0000-4000-8000-000000000000/close",
        None,
    ),
    (
        "DELETE",
        "/v1/db2-preview/day-comparisons/00000000-0000-4000-8000-000000000000",
        None,
    ),
)


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
@pytest.mark.parametrize("token", [None, "wrong" * 8])
def test_every_route_needs_the_bearer_token(
    served: Served, method: str, path: str, body: Any, token: str | None
) -> None:
    status, headers, _ = call(_app(), method, path, body=body, token=token)
    assert status == 401
    assert headers["cache-control"] == "no-store"


@pytest.mark.parametrize(("method", "path", "body"), ROUTES)
def test_every_route_answers_no_store(
    served: Served, method: str, path: str, body: Any
) -> None:
    status, headers, _ = call(_app(), method, path, body=body)
    assert status in {200, 201, 204, 404}
    assert headers["cache-control"] == "no-store"


def test_errors_are_no_store_too(served: Served) -> None:
    status, headers, body = call(
        _app(), "GET", f"{OPERATOR}/db2-preview", query="area=outside"
    )
    assert status == 422
    assert body["error"]["code"] == "outside_inputs_required"
    assert headers["cache-control"] == "no-store"


# --- Lists --------------------------------------------------------------------------------


def test_list_contract(served: Served) -> None:
    status, headers, body = call(
        _app(), "GET", f"{OPERATOR}/db2-preview", query="limit=2&offset=1"
    )
    assert status == 200
    assert headers["cache-control"] == "no-store"
    assert {k: v for k, v in body.items() if k not in {"rows", "order_token"}} == {
        "business_day": "2026-12-01",
        "area": "inside",
        "first_processing_day": False,
        "eligible_count": 3,
        "review_count": 1,
        "total_count": 4,
        "outside_gate": None,
        "outside_target_reached": None,
        "limit": 2,
        "offset": 1,
    }
    assert [(r["position"], r["nik"]) for r in body["rows"]] == [
        (2, "357305****000002"),
        (3, "357305****000003"),
    ]
    assert len(body["order_token"]) == 32


def test_list_unmasked_only_when_mask_nik_is_off(served: Served) -> None:
    served.mask = False
    _, _, body = call(_app(), "GET", f"{OPERATOR}/db2-preview", query="limit=1")
    assert body["rows"][0]["nik"] == str(BASE + 1)


def test_outside_list_and_parameter_errors(served: Served) -> None:
    app = _app()
    status, _, body = call(
        app,
        "GET",
        f"{OPERATOR}/db2-preview",
        query="area=outside&inside_sales=5&outside_sales=5&outside_state=open",
    )
    assert status == 200
    assert body["outside_gate"] == "Outside selection closed for this month"
    assert body["outside_target_reached"] is True
    for query, code in (
        ("area=inside&inside_sales=1", "outside_inputs_not_allowed"),
        ("area=outside&inside_sales=1", "outside_inputs_required"),
    ):
        status, _, body = call(app, "GET", f"{OPERATOR}/db2-preview", query=query)
        assert (status, body["error"]["code"]) == (422, code)
    for query in (
        "limit=0",
        "limit=201",
        "offset=-1",
        "offset=100001",
        "area=middle",
        "area=outside&inside_sales=100001&outside_sales=1&outside_state=open",
        "area=outside&inside_sales=1&outside_sales=1&outside_state=maybe",
    ):
        status, _, body = call(app, "GET", f"{OPERATOR}/db2-preview", query=query)
        assert status == 422, query
        assert body["error"]["code"] == "invalid_request"


def test_missing_preview_login_is_503(served: Served) -> None:
    context = ControllerContext(database=Mock(), preview_database=None)
    app = create_app(lambda: context, token=TOKEN)
    register_db2_preview(app, {SWITCH: "1"})
    status, headers, body = call(app, "GET", f"{OPERATOR}/db2-preview")
    assert status == 503
    assert body["error"]["code"] == "preview_unavailable"
    assert headers["cache-control"] == "no-store"


# --- Manual comparison --------------------------------------------------------------------


def test_manual_comparison_returns_counts_only(served: Served) -> None:
    listed = ",".join(str(BASE + i) for i in (1, 2, 9))
    status, headers, body = call(
        _app(),
        "POST",
        f"{OPERATOR}/db2-preview/manual-comparison",
        body={"customer_numbers": listed},
    )
    assert status == 200
    assert headers["cache-control"] == "no-store"
    assert body == {
        "business_day": "2026-12-01",
        "area": "inside",
        "manual_entries": 3,
        "duplicate_entries": 0,
        "eligible_preview": 3,
        "compared_prefix": 3,
        "shared": 2,
        "manual_only": 1,
        "preview_only": 1,
        "manual_only_reasons": [{"reason": "Absent from selected area", "count": 1}],
        "relative_order": "matches",
        "exact_match": False,
    }
    assert str(BASE) not in json.dumps(body)


def test_planted_number_never_appears_in_responses_errors_or_logs(
    served: Served, logs: pytest.LogCaptureFixture
) -> None:
    planted = str(BASE + 31337)
    app = _app()
    responses = [
        call(
            app,
            "POST",
            f"{OPERATOR}/db2-preview/manual-comparison",
            body={"customer_numbers": f"{planted},{BASE + 1}"},
        ),
        call(
            app,
            "POST",
            f"{OPERATOR}/db2-preview/manual-comparison",
            body={"customer_numbers": f"{planted},abc"},
        ),
        call(
            app,
            "POST",
            f"{OPERATOR}/db2-preview/manual-comparison",
            body={"customer_numbers": f"{planted}", "area": "outside"},
        ),
        call(
            app,
            "POST",
            f"{OPERATOR}/db2-preview/manual-comparison",
            body={"customer_numbers": [planted]},
        ),
        call(
            app,
            "POST",
            f"{OPERATOR}/db2-preview/manual-comparison",
            body={"customer_numbers": "1", planted: planted},
        ),
        call(
            app,
            "POST",
            f"{OPERATOR}/db2-preview/manual-comparison",
            raw_body=f'{{"customer_numbers": "{planted}", '.encode(),
        ),
    ]
    assert [status for status, _, _ in responses] == [200, 422, 422, 422, 422, 422]
    for status, headers, body in responses:
        assert planted not in json.dumps(body)
        assert planted not in json.dumps(headers)
    assert responses[1][2]["error"]["items"] == [
        {"position": 2, "field": "customer_numbers", "reason": "not_a_decimal_number"}
    ]
    assert planted not in logs.text


def test_manual_list_is_in_the_body_not_the_url(served: Served) -> None:
    status, _, _ = call(
        _app(),
        "GET",
        f"{OPERATOR}/db2-preview/manual-comparison",
        query=f"customer_numbers={BASE}",
    )
    assert status == 405


def test_manual_request_models_forbid_unknown_fields(served: Served) -> None:
    status, _, body = call(
        _app(),
        "POST",
        f"{OPERATOR}/db2-preview/manual-comparison",
        body={"customer_numbers": "1", "extra": 1},
    )
    assert status == 422
    assert body["error"]["items"] == [
        {"position": None, "field": None, "reason": "extra_forbidden"}
    ]


# --- Day comparison -----------------------------------------------------------------------


def test_day_comparison_lifecycle(served: Served) -> None:
    app = _app()
    status, headers, opened = call(
        app, "POST", f"{OPERATOR}/db2-preview/day-comparisons", body={}
    )
    assert status == 201
    assert headers["cache-control"] == "no-store"
    assert opened["eligible_count"] == 3
    assert opened["business_day"] == "2026-12-01"
    assert opened["expires_at"].endswith("+07:00") or "T" in opened["expires_at"]
    status, _, body = call(
        app, "POST", f"{OPERATOR}/db2-preview/day-comparisons", body={}
    )
    assert (status, body["error"]["code"]) == (409, "comparison_open")

    served.rows = _rows(2, 2)
    path = f"/v1/db2-preview/day-comparisons/{opened['comparison_id']}/close"
    status, headers, result = call(app, "POST", path)
    assert status == 200
    assert headers["cache-control"] == "no-store"
    assert result["eligible_before"] == 3
    assert result["eligible_after"] == 2
    assert (result["added"], result["removed"]) == (0, 1)
    assert result["relative_order"] == "unchanged"
    assert str(BASE) not in json.dumps(result)
    status, _, body = call(app, "POST", path)
    assert (status, body["error"]["code"]) == (404, "comparison_not_found")


def test_day_change_conflicts(served: Served) -> None:
    app = _app()
    _, _, opened = call(app, "POST", f"{OPERATOR}/db2-preview/day-comparisons", body={})
    served.day = date(2026, 12, 2)
    status, _, body = call(
        app, "POST", f"/v1/db2-preview/day-comparisons/{opened['comparison_id']}/close"
    )
    assert (status, body["error"]["code"]) == (409, "wib_day_changed")
    status, _, _ = call(
        app, "DELETE", f"/v1/db2-preview/day-comparisons/{opened['comparison_id']}"
    )
    assert status == 404


def test_discard(served: Served) -> None:
    app = _app()
    _, _, opened = call(app, "POST", f"{OPERATOR}/db2-preview/day-comparisons", body={})
    path = f"/v1/db2-preview/day-comparisons/{opened['comparison_id']}"
    assert call(app, "DELETE", path)[0] == 204
    assert call(app, "DELETE", path)[0] == 404


def test_restart_loses_the_comparison(served: Served) -> None:
    _, _, opened = call(
        _app(), "POST", f"{OPERATOR}/db2-preview/day-comparisons", body={}
    )
    status, _, body = call(
        _app(),
        "POST",
        f"/v1/db2-preview/day-comparisons/{opened['comparison_id']}/close",
    )
    assert status == 404
    assert "start again" in body["error"]["message"]
