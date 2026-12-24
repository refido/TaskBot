"""The operator API over real HTTP, driven by Playwright (API Q8).

A Uvicorn server runs on loopback in a thread. Playwright's `APIRequestContext` sends the
requests, and a Playwright page opens Swagger UI. Data routes need the disposable
PostgreSQL database (`TASKBOT_QUOTA_TEST_DB`); the token and docs checks do not. The
docs page gets its Swagger files from this PC (`tests/harness/swagger_assets.py`). Every
value is synthetic.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, nullcontext
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import psycopg2
import pytest
import uvicorn
from playwright.sync_api import (
    APIRequestContext,
    BrowserContext,
    Error,
    Page,
    Playwright,
    expect,
    sync_playwright,
)

import api_server
from src.api.http import create_app
from src.controllers import ControllerContext, customer_views
from src.controllers import deduplication as dedupe_cases
from src.controllers.errors import NotFoundError
from src.database.app_store import settings_store
from src.database.app_store.connection import AppDatabase
from src.database.deduplication_rows import Pair, RowDetails
from src.database.operator_customer_views import (
    CustomerRow,
    CustomerSearch,
    PreviewDatabase,
    QueueRow,
    SearchRow,
    StatusCounts,
    StatusGroup,
)
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.shared.credential_cipher import CredentialCipher, generate_key

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))
import swagger_assets  # the harness folder is not a package

TOKEN = "test-token-" + "x" * 40
ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / "db_query" / "migrations" / "004-taskbot-app.sql"
UNDO = ROOT / "db_query" / "migrations" / "004-taskbot-app.undo.sql"
FULL_NUMBER = re.compile(r"(?<![0-9])[0-9]{16}(?![0-9])")


def number(index: int) -> str:
    return f"9999{index:012d}"


def _connect(database: str) -> Any:
    return psycopg2.connect(
        host="127.0.0.1", port=55432, dbname=database, connect_timeout=3
    )


def _run_script(database: str, path: Path) -> None:
    with closing(_connect(database)) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute(path.read_text(encoding="utf-8"))


class _Server:
    def __init__(
        self,
        context: ControllerContext | None,
        *,
        log_level: str = "warning",
        environ: Mapping[str, str] | None = None,
    ) -> None:
        def no_database() -> Any:
            raise AssertionError("This test must not reach the database.")

        def factory() -> ControllerContext:
            return context or ControllerContext(database=AppDatabase(no_database))

        config = uvicorn.Config(
            create_app(factory, token=TOKEN, environ=environ),
            host="127.0.0.1",
            port=0,
            log_level=log_level,
            timeout_graceful_shutdown=5,
        )
        self.server = uvicorn.Server(config)

    def __enter__(self) -> str:
        self.listener = self.server.config.bind_socket()
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.listener]}, daemon=True
        )
        try:
            self.thread.start()
            deadline = time.monotonic() + 10
            while not self.server.started:
                if not self.thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Uvicorn did not start")
                time.sleep(0.05)
            return f"http://127.0.0.1:{self.port}"
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_: object) -> None:
        try:
            self.server.should_exit = True
            if self.thread.ident is not None:
                self.thread.join(timeout=10)
            assert not self.thread.is_alive(), "Uvicorn did not stop"
        finally:
            self.listener.close()


@pytest.fixture
def no_database_url() -> Iterator[str]:
    with _Server(None) as url:
        yield url


@pytest.fixture
def page(new_context: Callable[..., BrowserContext]) -> Iterator[Page]:
    """A page that gets the pinned Swagger files from this PC and never leaves it."""
    files = swagger_assets.read(swagger_assets.folder())
    context = new_context(service_workers="block")
    refused = swagger_assets.answer(context, files)
    yield context.new_page()
    assert refused == []


@pytest.fixture
def database_url(tmp_path: Path) -> Iterator[str]:
    database = os.getenv("TASKBOT_QUOTA_TEST_DB")
    if not database:
        pytest.skip(
            "Set TASKBOT_QUOTA_TEST_DB to opt in to the isolated PostgreSQL tests"
        )
    if not database.startswith("taskbot_quota_test_"):
        pytest.fail("Expected a disposable taskbot_quota_test_ database")
    with closing(_connect(database)) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_setting('cluster_name')")
            assert cursor.fetchone() == ("taskbot_phase1",)
            cursor.execute("DROP SCHEMA IF EXISTS taskbot_app CASCADE")
            for table in ("OPERATOR_1", "OPERATOR_2"):
                cursor.execute(f'DROP TABLE IF EXISTS public."{table}"')
                cursor.execute(OperatorDatabaseManager._create_table_sql(table))
    _run_script(database, SCHEMA)
    context = ControllerContext(
        database=AppDatabase(lambda: _connect(database)),
        cipher=CredentialCipher(generate_key()),
        reports_root=tmp_path / "reports",
    )
    try:
        with _Server(context) as url:
            yield url
    finally:
        _run_script(database, UNDO)
        with (
            closing(_connect(database)) as connection,
            connection,
            connection.cursor() as cursor,
        ):
            cursor.execute(
                'DROP TABLE IF EXISTS public."OPERATOR_1", public."OPERATOR_2"'
            )


@contextmanager
def _client(
    playwright: Playwright, url: str, token: str | None = TOKEN
) -> Iterator[APIRequestContext]:
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    client = playwright.request.new_context(base_url=url, extra_http_headers=headers)
    try:
        yield client
    finally:
        client.dispose()


@pytest.fixture
def no_database_client(
    playwright: Playwright, no_database_url: str
) -> Iterator[APIRequestContext]:
    with _client(playwright, no_database_url) as client:
        yield client


@pytest.fixture
def client(playwright: Playwright, database_url: str) -> Iterator[APIRequestContext]:
    with _client(playwright, database_url) as request_context:
        yield request_context


def _error(response: Any) -> dict[str, Any]:
    body: dict[str, Any] = response.json()["error"]
    return body


# --- Without a database -------------------------------------------------------------------


def test_api_startup_logs_why_customer_views_are_disabled(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    source = {
        "DB_HOST": "db.example",
        "DB_PORT": "5432",
        "DB_NAME": "example_database",
        "DB_API_USER": "example_api",
        "DB_USER": "example_writer",
        "TASKBOT_API_TOKEN": TOKEN,
    }
    monkeypatch.setattr(api_server, "load_environment", lambda **_: source)
    monkeypatch.setattr(api_server.uvicorn, "run", Mock())
    logger = logging.getLogger("uvicorn.error")
    monkeypatch.setattr(logger, "handlers", [caplog.handler])
    monkeypatch.setattr(logger, "propagate", False)
    caplog.set_level(logging.WARNING, logger=logger.name)
    for user in ("", "example_api", "example_writer", "example_preview"):
        if user:
            source["DB_PREVIEW_USER"] = user
        caplog.clear()
        api_server.main()
        expected = (
            [
                "Customer views are disabled because DB_PREVIEW_USER is unset or is not a separate login."
            ]
            if user != "example_preview"
            else []
        )
        assert caplog.messages == expected


def test_every_data_route_needs_the_token(
    playwright: Playwright, no_database_url: str
) -> None:
    for token in (None, "wrong-token-" + "y" * 40):
        with _client(playwright, no_database_url, token) as client:
            for method, path in (
                ("get", "/v1/settings"),
                ("get", "/v1/operators"),
                ("get", "/v1/operators/operator_01/queue-preview"),
                ("get", "/v1/operators/operator_01/daily"),
                ("get", "/v1/operators/operator_01/anomalies"),
                (
                    "post",
                    f"/v1/operators/operator_01/anomalies/{uuid.UUID(int=1)}/return",
                ),
                ("post", "/v1/customers/search"),
                ("get", "/v1/customers/status-counts"),
                ("get", "/v1/deduplication/preview"),
                ("post", "/v1/deduplication/plans"),
                (
                    "post",
                    "/v1/deduplication/plans/00000000-0000-0000-0000-000000000001/confirm",
                ),
                ("get", "/v1/deduplication/jobs/00000000-0000-0000-0000-000000000001"),
                (
                    "post",
                    "/v1/deduplication/jobs/00000000-0000-0000-0000-000000000001/cancel",
                ),
                ("post", "/v1/operators/operator_01/batches"),
                ("post", "/v1/operators/operator_01/runs"),
                ("get", "/v1/runs"),
                ("post", "/v1/runs"),
            ):
                response = getattr(client, method)(path)
                assert response.status == 401, (method, path)
                assert response.headers["www-authenticate"] == "Bearer"
                assert _error(response)["code"] == "unauthorized"


@pytest.mark.parametrize(
    "suffix",
    [
        "queue-preview?limit=0",
        "queue-preview?limit=101",
        "anomalies?limit=201",
        "anomalies?offset=-1",
        "daily?limit=501",
        "daily?offset=-1",
        "daily?day=2026-02-29",
        "daily?day=20261201",
        "daily?day=2026-12-01T00:00:00",
    ],
)
def test_customer_view_rejects_invalid_parameters(
    no_database_client: APIRequestContext, suffix: str
) -> None:
    reply = no_database_client.get(f"/v1/operators/operator_01/{suffix}")
    assert reply.status == 422
    assert _error(reply)["code"] == "invalid_request"


@pytest.mark.parametrize("mask", [True, False])
def test_customer_views_shape_rows_and_honor_masking(
    playwright: Playwright, monkeypatch: pytest.MonkeyPatch, mask: bool
) -> None:
    business_day = date(2026, 12, 1)
    updated_at = datetime(2026, 11, 30, 17, tzinfo=UTC)
    row = (
        "3573050000000001",
        "Example Customer",
        updated_at,
        "Max kuota reached",
        0,
        None,
        2,
    )
    preview = Mock(spec=PreviewDatabase)
    preview.queue.return_value = (
        business_day,
        0,
        1,
        [QueueRow(*row, None, "Review example")],
    )
    preview.daily.return_value = business_day, 12, [CustomerRow(*row)]
    monkeypatch.setattr(ControllerContext, "transaction", lambda _: nullcontext(Mock()))
    monkeypatch.setattr(
        customer_views, "require_operator", lambda *_: SimpleNamespace(slot=2)
    )
    monkeypatch.setattr(
        settings_store,
        "read_settings",
        lambda _: SimpleNamespace(mask_nik=mask),
    )
    context = ControllerContext(database=Mock(), preview_database=preview)
    base = "/v1/operators/example"
    with _Server(context) as url, _client(playwright, url) as client:
        queue = client.get(base + "/queue-preview?first_processing_day=true")
        daily = client.get(base + "/daily?day=2026-12-01&offset=2&limit=3")
        queue_body, daily_body = queue.json(), daily.json()
    fields = {
        "nik": "357305****000001" if mask else row[0],
        "name": "Example Customer",
        "updated_at": "2026-11-30T17:00:00Z",
        "status_description": "Max kuota reached",
        "status_code": 0,
        "last_transaction_at": None,
        "quota": 2,
    }
    assert queue.status == daily.status == 200
    assert (
        queue.headers["cache-control"] == daily.headers["cache-control"] == "no-store"
    )
    assert queue_body == {
        "business_day": "2026-12-01",
        "first_processing_day": True,
        "eligible_count": 0,
        "total_count": 1,
        "rows": [fields | {"position": None, "reason": "Review example"}],
    }
    assert daily_body == {
        "day": "2026-12-01",
        "offset": 2,
        "limit": 3,
        "total": 12,
        "rows": [fields],
    }
    preview.queue.assert_called_once_with(2, first_processing_day=True, limit=100)
    preview.daily.assert_called_once_with(2, day=business_day, limit=3, offset=2)


def test_customer_views_return_only_safe_errors(
    playwright: Playwright, monkeypatch: pytest.MonkeyPatch
) -> None:
    def resolve(_: object, operator_id: str) -> SimpleNamespace:
        if operator_id == "unknown":
            raise NotFoundError("No operator has this ID.", code="operator_not_found")
        return SimpleNamespace(slot=1 if operator_id == "example" else 3)

    monkeypatch.setattr(ControllerContext, "transaction", lambda _: nullcontext(Mock()))
    monkeypatch.setattr(customer_views, "require_operator", resolve)
    monkeypatch.setattr(
        settings_store,
        "read_settings",
        lambda _: SimpleNamespace(mask_nik=True),
    )
    failing = Mock(spec=PreviewDatabase)
    failing.queue.side_effect = failing.daily.side_effect = psycopg2.OperationalError(
        "private connection details"
    )
    for database in (None, failing):
        context = ControllerContext(database=Mock(), preview_database=database)
        with _Server(context) as url, _client(playwright, url) as client:
            for suffix in ("queue-preview", "daily"):
                for operator, status, code in (
                    ("unknown", 404, "operator_not_found"),
                    ("example", 503, "preview_unavailable"),
                    ("other", 422, "unsupported_operator_table"),
                ):
                    response = client.get(f"/v1/operators/{operator}/{suffix}")
                    assert response.status == status
                    assert _error(response)["code"] == code
                    assert "private connection details" not in response.text()


@pytest.mark.parametrize(
    "body",
    [
        {"limit": 0},
        {"limit": 101},
        {"limit": "10"},
        {"offset": -1},
        {"offset": 2**63},
        {"area": "everywhere"},
        {"sort": "name"},
        {"operator_ids": []},
        {"operator_ids": ["operator_01", "operator_01"]},
        {"operator_ids": ["operator_01", "operator_02", "operator_03"]},
        {"updated_from": "2026-02-29"},
        {"updated_to": "20261201"},
        {"updated_to": "2026-12-01T00:00:00"},
        {"updated_from": "2026-12-02", "updated_to": "2026-12-01"},
        {"customer_numbers": []},
        {"customer_numbers": [number(1)] * 101},
        {"customer_numbers": [int(number(1))]},
        {"customer_numbers": [number(1) + "0"]},
        {number(1): "Example Customer"},
        {"quota_min": 5, "quota_max": 3},
        {"max_quota_min": 5, "max_quota_max": 3},
        {"status_codes": ["409"]},
        {"status_codes": [2**31]},
        {"statuses": ["bad\x00input"]},
        {"exclude_statuses": []},
        {"exclude_statuses": ["bad\x00input"]},
    ],
)
def test_customer_search_validation_keeps_request_values_private(
    no_database_client: APIRequestContext, body: dict[str, Any]
) -> None:
    response = no_database_client.post("/v1/customers/search", data=body)
    assert response.status == 422
    assert _error(response)["code"] == "invalid_request"
    assert number(1) not in response.text()
    assert "Example Customer" not in response.text()


@pytest.mark.parametrize("mask", [True, False])
def test_customer_search_uses_body_and_keeps_customer_data_out_of_access_log(
    playwright: Playwright,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    mask: bool,
) -> None:
    customer = number(42)
    name = "Example Search Customer"
    preview = Mock(spec=PreviewDatabase)
    preview.search.return_value = (
        8,
        [
            SearchRow(
                customer,
                name,
                datetime(2026, 11, 30, 17, tzinfo=UTC),
                "",
                0,
                None,
                5,
                "OPERATOR_2",
            ),
            SearchRow("42", name, None, "", 0, None, 0, "OPERATOR_1"),
        ],
    )
    monkeypatch.setattr(ControllerContext, "transaction", lambda _: nullcontext(Mock()))
    monkeypatch.setattr(
        customer_views, "require_operator", lambda *_: SimpleNamespace(slot=2)
    )
    monkeypatch.setattr(
        settings_store, "read_settings", lambda _: SimpleNamespace(mask_nik=mask)
    )
    context = ControllerContext(database=Mock(), preview_database=preview)
    server = _Server(context, log_level="info")
    for logger_name in ("uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(logger_name)
        monkeypatch.setattr(logger, "handlers", [caplog.handler])
        caplog.set_level(logging.INFO, logger=logger_name)
    path = "/v1/customers/search"
    with server as url, _client(playwright, url) as client:
        response = client.post(
            path,
            data={
                "operator_ids": ["example"],
                "area": "outside",
                "exclude_statuses": ["Processed"],
                "customer_numbers": [customer, "0000000000000042"],
                "updated_from": "2026-12-01",
                "limit": 2,
                "offset": 1,
            },
        )
        reply_text = response.text()
        result = response.json()
    assert response.status == 200
    assert response.url == url + path
    assert response.headers["cache-control"] == "no-store"
    assert (result["total"], result["limit"], result["offset"]) == (8, 2, 1)
    assert result["rows"][0] == {
        "nik": "999900****000042" if mask else customer,
        "name": name,
        "updated_at": "2026-11-30T17:00:00Z",
        "status_description": "",
        "status_code": 0,
        "last_transaction_at": None,
        "quota": 5,
        "source_table": "OPERATOR_2",
    }
    assert result["rows"][1]["nik"] == ("****" if mask else "42")
    if mask:
        assert customer not in reply_text
        assert "0000000000000042" not in reply_text
    assert any(
        record.name == "uvicorn.access" and f"POST {path} HTTP" in record.message
        for record in caplog.records
    )
    assert customer not in caplog.text
    assert name not in caplog.text
    preview.search.assert_called_once_with(
        (2,),
        CustomerSearch(
            area="outside",
            exclude_statuses=["Processed"],
            updated_from=date(2026, 12, 1),
            customer_numbers=[int(customer), 42],
            limit=2,
            offset=1,
        ),
    )


def test_customer_status_counts_shape(playwright: Playwright) -> None:
    preview = Mock(spec=PreviewDatabase)
    preview.status_counts.return_value = StatusCounts(
        {"OPERATOR_1": 2, "OPERATOR_2": 0},
        [
            StatusGroup(
                "OPERATOR_1", "Example Operator", True, 409, "Max kuota reached", 2
            )
        ],
    )
    context = ControllerContext(database=Mock(), preview_database=preview)
    with _Server(context) as url, _client(playwright, url) as client:
        response = client.get("/v1/customers/status-counts")
        result = response.json()
    assert response.status == 200
    assert response.headers["cache-control"] == "no-store"
    assert result == {
        "totals": {"OPERATOR_1": 2, "OPERATOR_2": 0},
        "groups": [
            {
                "source_table": "OPERATOR_1",
                "operator": "Example Operator",
                "conflict": True,
                "status_code": 409,
                "status_description": "Max kuota reached",
                "count": 2,
            }
        ],
    }


def test_dedupe_validation_requires_approvals_and_hides_extra_keys(
    no_database_client: APIRequestContext,
) -> None:
    opaque_id = "a" * 64
    private = number(42)
    headers = {"Idempotency-Key": "example-approval"}
    for selection in (
        {"pair_id": opaque_id, "operator_approved": False},
        {"pair_id": opaque_id, "operator_approved": True, private: "synthetic"},
    ):
        response = no_database_client.post(
            "/v1/deduplication/plans",
            headers=headers,
            data={"snapshot_id": opaque_id, "selections": [selection]},
        )
        assert response.status == 422
        assert private not in response.text()
    response = no_database_client.post(
        "/v1/deduplication/plans/00000000-0000-0000-0000-000000000001/confirm",
        headers=headers,
        data={"owner_confirmed": True, "no_cli_active": False},
    )
    assert response.status == 422


def test_dedupe_preview_masks_customer_number_and_uses_no_customer_url(
    playwright: Playwright,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    private = number(42)
    first = RowDetails(
        "0" * 64, datetime(2026, 12, 1, tzinfo=UTC), None, None, 1, 0, ""
    )
    second = RowDetails(
        "1" * 64, datetime(2026, 12, 2, tzinfo=UTC), None, None, 2, 0, ""
    )
    pair = Pair(int(private), first, second)
    monkeypatch.setattr(ControllerContext, "transaction", lambda _: nullcontext(Mock()))
    monkeypatch.setattr(dedupe_cases, "registry_ids", lambda _: {})
    monkeypatch.setattr(
        settings_store, "read_settings", lambda _: SimpleNamespace(mask_nik=True)
    )
    monkeypatch.setattr(
        dedupe_cases,
        "_snapshot",
        lambda *_: ("a" * 64, [pair], {"inside": [0, 0], "outside": [1, 1]}, set()),
    )
    context = ControllerContext(database=Mock(), preview_database=Mock())
    server = _Server(context, log_level="info")
    for logger_name in ("uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(logger_name)
        monkeypatch.setattr(logger, "handlers", [caplog.handler])
        caplog.set_level(logging.INFO, logger=logger_name)
    with server as url, _client(playwright, url) as client:
        response = client.get("/v1/deduplication/preview")
        assert response.status == 200
        assert response.url == url + "/v1/deduplication/preview"
        assert response.headers["cache-control"] == "no-store"
        assert private not in response.text()
        row = response.json()["rows"][0]
    assert row["nik"] == "999900****000042"
    assert row["keep_table"] == "OPERATOR_2"
    assert row["safe"]
    assert "fingerprint" not in row["operator_1"]
    assert any(
        "GET /v1/deduplication/preview HTTP" in record.message
        for record in caplog.records
    )
    assert private not in caplog.text


@pytest.mark.parametrize("configured", [False, True])
def test_customer_search_and_counts_keep_preview_unavailable(
    playwright: Playwright, monkeypatch: pytest.MonkeyPatch, configured: bool
) -> None:
    monkeypatch.setattr(ControllerContext, "transaction", lambda _: nullcontext(Mock()))
    monkeypatch.setattr(
        settings_store, "read_settings", lambda _: SimpleNamespace(mask_nik=True)
    )
    failing = Mock(spec=PreviewDatabase)
    private = number(99)
    failing.search.side_effect = failing.status_counts.side_effect = (
        psycopg2.OperationalError(private)
    )
    context = ControllerContext(
        database=Mock(), preview_database=failing if configured else None
    )
    with _Server(context) as url, _client(playwright, url) as client:
        search = client.post(
            "/v1/customers/search", data={"customer_numbers": [private]}
        )
        counts = client.get("/v1/customers/status-counts")
        for response in (search, counts):
            assert response.status == 503
            assert _error(response)["code"] == "preview_unavailable"
            assert private not in response.text()
    if configured:
        failing.search.assert_called_once_with(
            (1, 2), CustomerSearch(customer_numbers=[int(private)])
        )


def test_validation_errors_never_echo_values(
    no_database_client: APIRequestContext,
) -> None:
    client = no_database_client
    secret_number = number(42)
    response = client.post(
        "/v1/operators/operator_01/batches",
        headers={"Idempotency-Key": "validation-key-1"},
        data=({"customer_numbers": int(secret_number), "pin": "123456"}),
    )
    assert response.status == 422
    assert secret_number not in response.text() and "123456" not in response.text()
    reasons = {(item["field"], item["reason"]) for item in _error(response)["items"]}
    assert ("customer_numbers", "string_type") in reasons
    assert ("pin", "extra_forbidden") in reasons


def test_body_over_one_mebibyte_is_refused(
    no_database_client: APIRequestContext,
) -> None:
    client = no_database_client
    response = client.post(
        "/v1/operators/operator_01/batches",
        headers={
            "Idempotency-Key": "large-body-key",
            "Content-Type": "application/json",
        },
        data=({"customer_numbers": "1" * (1024 * 1024 + 10)}),
    )
    assert response.status == 413
    assert _error(response)["code"] == "too_large"


def test_swagger_ui_opens_and_shows_authorize(page: Page, no_database_url: str) -> None:
    page.goto(f"{no_database_url}/v1/docs")
    page.wait_for_selector(".swagger-ui .info .title", timeout=30_000)
    assert "TaskBot operator API" in page.inner_text(".swagger-ui .info .title")
    assert page.locator("button.authorize").count() == 1


def test_swagger_ui_shows_example_placeholders(
    page: Page, no_database_url: str
) -> None:
    page.goto(f"{no_database_url}/v1/docs")
    block = page.locator(".opblock").filter(has=page.locator('[data-path="/v1/runs"]'))
    block = block.filter(has=page.locator(".opblock-summary-method", has_text="POST"))
    block.locator(".opblock-summary").click()
    block.get_by_role("button", name="Try it out").click()
    key = block.locator('tr[data-param-name="Idempotency-Key"] input')
    today = page.evaluate(
        "(() => { const d = new Date(); return [d.getFullYear(), "
        "String(d.getMonth() + 1).padStart(2, '0'), "
        "String(d.getDate()).padStart(2, '0')].join('-'); })()"
    )
    expect(key).to_have_attribute("placeholder", f"e.g. {today}-run-1")
    # Only a hint: the input stays empty, so no stale example key is ever sent.
    expect(key).to_have_value("")


def test_swagger_customer_search_shows_body_placeholder(
    page: Page, no_database_url: str
) -> None:
    page.goto(f"{no_database_url}/v1/docs")
    block = page.locator(".opblock").filter(
        has=page.locator('[data-path="/v1/customers/search"]')
    )
    block.locator(".opblock-summary").click()
    block.get_by_role("button", name="Try it out").click()
    expect(block.locator("textarea")).to_have_attribute(
        "placeholder",
        re.compile(r'^e\.g\. \{"updated_from":"\d{4}-\d{2}-\d{2}","limit":100\}$'),
    )


def test_loopback_fixture_releases_client_thread_and_port(
    playwright: Playwright,
) -> None:
    threads_before = set(threading.enumerate())
    server = _Server(None)
    with (
        pytest.raises(RuntimeError, match="synthetic fixture failure"),
        server as url,
        _client(playwright, url) as request,
    ):
        assert request.get("/v1/openapi.json").status == 200
        raise RuntimeError("synthetic fixture failure")

    with pytest.raises(Error, match="Target page, context or browser has been closed"):
        request.get("/v1/openapi.json")
    assert not server.thread.is_alive()
    assert server.listener.fileno() == -1
    with (
        pytest.raises(ConnectionRefusedError),
        closing(socket.create_connection(("127.0.0.1", server.port), timeout=3)),
    ):
        pass
    assert set(threading.enumerate()) <= threads_before


# --- With the disposable database ---------------------------------------------------------


def test_operator_batch_and_run_flow(client: APIRequestContext) -> None:
    assert client.get("/v1/health").json() == {"status": "ok"}

    created = client.post(
        "/v1/operators",
        data=(
            {
                "operator_id": "operator_01",
                "display_name": "First Operator",
                "email": "first.operator@example.com",
                "pin": "123456",
            }
        ),
    )
    assert created.status == 201, created.text()
    operator = created.json()
    assert operator["has_credentials"] and operator["legacy_table"] == "OPERATOR_1"
    listing = client.get("/v1/operators").text()
    assert "first.operator@example.com" not in listing and "123456" not in listing

    raw = ",".join([number(1), "", number(1), "12345", number(2)])
    first = client.post(
        "/v1/operators/operator_01/batches",
        headers={"Idempotency-Key": "http-batch-key-1"},
        data=({"customer_numbers": raw}),
    )
    assert first.status == 201, first.text()
    batch = first.json()
    assert (batch["total_count"], batch["pending_count"]) == (5, 2)
    assert batch["counts"]["skip_reasons"] == {
        "duplicate_in_batch": 1,
        "empty": 1,
        "invalid_format": 1,
    }
    assert first.headers["location"] == f"/v1/batches/{batch['batch_id']}"
    replay = client.post(
        "/v1/operators/operator_01/batches",
        headers={"Idempotency-Key": "http-batch-key-1"},
        data=({"customer_numbers": raw}),
    )
    assert replay.status == 200 and replay.json()["batch_id"] == batch["batch_id"]
    reused = client.post(
        "/v1/operators/operator_01/batches",
        headers={"Idempotency-Key": "http-batch-key-1"},
        data=({"customer_numbers": number(3)}),
    )
    assert reused.status == 409 and _error(reused)["code"] == "idempotency_key_reused"

    items = client.get(f"/v1/batches/{batch['batch_id']}/items?state=pending")
    assert [item["customer_number"] for item in items.json()] == [
        "999900****000001",
        "999900****000002",
    ]
    assert FULL_NUMBER.search(items.text()) is None

    run = client.post(
        "/v1/operators/operator_01/runs",
        headers={"Idempotency-Key": "http-run-key-1"},
        data=({"batch_id": batch["batch_id"], "max_items": 10}),
    )
    assert run.status == 202, run.text()
    assert run.json()["status"] == "queued"
    assert run.headers["location"] == f"/v1/runs/{run.json()['run_id']}"
    not_started = client.get(f"/v1/runs/{run.json()['run_id']}/totals")
    assert (
        not_started.status == 409 and _error(not_started)["code"] == "run_not_started"
    )
    cancelled = client.post(f"/v1/runs/{run.json()['run_id']}/cancel")
    assert cancelled.status == 200 and cancelled.json()["status"] == "cancelled"
    missing = client.get("/v1/runs/00000000-0000-0000-0000-000000000000")
    assert missing.status == 404


def test_settings_need_the_current_version(client: APIRequestContext) -> None:
    current = client.get("/v1/settings")
    assert current.headers["etag"] == '"1"'
    changed = client.patch(
        "/v1/settings",
        headers={"If-Match": '"1"'},
        data=({"headless": False, "url_application": "http://127.0.0.1:8001"}),
    )
    assert changed.status == 200, changed.text()
    assert changed.json()["version"] == 2 and changed.json()["headless"] is False
    stale = client.patch(
        "/v1/settings", headers={"If-Match": '"1"'}, data=({"headless": True})
    )
    assert stale.status == 412 and _error(stale)["code"] == "version_mismatch"
    refused = client.patch(
        "/v1/settings",
        headers={"If-Match": '"2"'},
        data=({"url_application": "http://shop.example"}),
    )
    assert refused.status == 422
    assert _error(refused)["items"] == [
        {"position": None, "field": "url_application", "reason": "https_required"}
    ]


def test_run_totals_and_items_are_the_run_operators(
    client: APIRequestContext, tmp_path: Path
) -> None:
    """One worker process may write several operators into one report folder."""
    client.post(
        "/v1/operators",
        data={
            "operator_id": "operator_01",
            "display_name": "First Operator",
            "email": "first.operator@example.com",
            "pin": "123456",
        },
    )
    batch = client.post(
        "/v1/operators/operator_01/batches",
        headers={"Idempotency-Key": "totals-batch-1"},
        data={"customer_numbers": number(1)},
    ).json()
    run = client.post(
        "/v1/operators/operator_01/runs",
        headers={"Idempotency-Key": "totals-run-1"},
        data={"batch_id": batch["batch_id"]},
    ).json()
    report_run_id = "20261128_090000_beef"
    run_dir = tmp_path / "reports" / "2026" / "11" / "28" / report_run_id
    for operator_id, completed in (("operator_01", 1), ("operator_02", 5)):
        folder = run_dir / "operators" / operator_id
        folder.mkdir(parents=True)
        (folder / "items.jsonl").write_text(
            json.dumps(
                {
                    "nik": "999900****000001",
                    "status": "completed",
                    "operator_id": operator_id,
                }
            )
            + "\n",
            encoding="utf-8",
        )
    outcomes = {
        "operator_01": {"status": "completed", "counts": {"completed": 1, "total": 1}},
        "operator_02": {"status": "completed", "counts": {"completed": 5, "total": 5}},
    }
    (run_dir / "run_meta.json").write_text(
        json.dumps(
            {
                "run_id": report_run_id,
                "started_at": "2026-11-28T09:00:00+07:00",
                "ended_at": "2026-11-28T09:10:00+07:00",
                "status": "completed",
                "operators": ["operator_01", "operator_02"],
                "operator_summaries": {},
                "account_outcomes": outcomes,
            }
        ),
        encoding="utf-8",
    )
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    with (
        closing(_connect(database)) as connection,
        connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE taskbot_app.run SET status = 'completed', report_run_id = %s "
            "WHERE run_id = %s",
            (report_run_id, run["run_id"]),
        )
    totals = client.get(f"/v1/runs/{run['run_id']}/totals")
    assert totals.status == 200, totals.text()
    body = totals.json()
    assert [item["operator_id"] for item in body["operators"]] == ["operator_01"]
    assert (body["completed"], body["skipped"], body["failed"]) == (1, 0, 0)
    items = client.get(f"/v1/runs/{run['run_id']}/items").json()
    assert [(item["nik"], item["status"]) for item in items] == [
        ("999900****000001", "completed")
    ]


def _add_operators(client: APIRequestContext, *operator_ids: str) -> None:
    for operator_id in operator_ids:
        response = client.post(
            "/v1/operators",
            data={
                "operator_id": operator_id,
                "display_name": operator_id,
                "email": f"{operator_id}@example.com",
                "pin": "123456",
            },
        )
        assert response.status == 201, response.text()


def _set_database_switch(client: APIRequestContext, enabled: bool) -> None:
    current = client.get("/v1/settings")
    changed = client.patch(
        "/v1/settings",
        headers={"If-Match": current.headers["etag"]},
        data={"database_queue_enabled": enabled},
    )
    assert changed.status == 200, changed.text()


def _queue_all(client: APIRequestContext, payload: dict[str, Any], key: str) -> Any:
    return client.post("/v1/runs", headers={"Idempotency-Key": key}, data=payload)


def test_run_all_input_atomic_and_idempotent(client: APIRequestContext) -> None:
    _add_operators(client, "operator_01", "operator_02", "operator_03", "operator_04")
    for index in (2, 3, 4):
        operator_id = "operator_02" if index == 2 else "operator_03"
        response = client.post(
            f"/v1/operators/{operator_id}/batches",
            headers={"Idempotency-Key": f"open-batch-{index}"},
            data={"customer_numbers": number(index)},
        )
        assert response.status == 201, response.text()
        if index == 2:
            batch_id = response.json()["batch_id"]
    assert (
        client.patch("/v1/operators/operator_04", data={"active": False}).status == 200
    )

    mismatch = _queue_all(client, {"first_processing_day": False}, "input-test")
    assert (
        mismatch.status == 409
        and _error(mismatch)["code"] == "field_not_allowed_in_mode"
    )
    assert "input mode" in _error(mismatch)["message"]
    rollback = _queue_all(
        client,
        {
            "customer_numbers": {"operator_01": number(1)},
            "operator_ids": ["operator_01", "operator_04"],
        },
        "input-test",
    )
    assert rollback.status == 409 and _error(rollback)["code"] == "operator_inactive"
    assert client.get("/v1/runs").json() == []
    assert client.get("/v1/batches", params={"operator_id": "operator_01"}).json() == []

    payload = {"customer_numbers": {"operator_01": number(1)}, "max_items": 1}
    queued = _queue_all(client, payload, "input-test")
    assert queued.status == 202, queued.text()
    result = queued.json()
    assert result["mode"] == "input"
    assert result["skipped"] == [
        {"operator_id": "operator_03", "reason": "batch_ambiguous"},
        {"operator_id": "operator_04", "reason": "operator_inactive"},
    ]
    inline, reused = result["runs"]
    assert (inline["operator_id"], inline["source"], inline["max_items"]) == (
        "operator_01",
        "batch",
        1,
    )
    assert (reused["operator_id"], reused["batch_id"]) == ("operator_02", batch_id)
    assert client.get(f"/v1/batches/{inline['batch_id']}").json()["pending_count"] == 1

    _add_operators(client, "operator_05")
    _set_database_switch(client, True)
    replay = _queue_all(client, payload, "input-test")
    assert replay.status == 200 and replay.json()["runs"] == result["runs"]
    assert replay.json()["mode"] == "input"
    conflict = _queue_all(client, {**payload, "max_items": 2}, "input-test")
    assert (
        conflict.status == 409 and _error(conflict)["code"] == "idempotency_key_reused"
    )
    assert len(client.get("/v1/runs").json()) == 2


def test_run_all_database_outside_and_single_run_area(
    client: APIRequestContext,
) -> None:
    _add_operators(client, "operator_01", "operator_02", "operator_03")
    _set_database_switch(client, True)
    mismatch = _queue_all(
        client, {"customer_numbers": {"operator_01": number(1)}}, "mode-test"
    )
    assert (
        mismatch.status == 409
        and _error(mismatch)["code"] == "field_not_allowed_in_mode"
    )
    assert "database_queue mode" in _error(mismatch)["message"]

    bad_key = number(6)
    bad = _queue_all(client, {"outside_sales": {bad_key: {}}}, "keys-test")
    assert bad.status == 422 and bad_key not in bad.text()
    assert client.post("/v1/runs", data={}).status == 422
    headers = {"Idempotency-Key": "area-validation"}
    route = "/v1/operators/operator_02/runs"
    batch_area = client.post(route, headers=headers, data={"area": "inside"})
    assert (
        batch_area.status == 409
        and _error(batch_area)["code"] == "field_not_allowed_in_mode"
    )
    outside = {"source": "database_queue", "area": "outside"}
    missing = client.post(route, headers=headers, data=outside)
    assert missing.status == 409 and _error(missing)["code"] == "outside_sales_required"
    invalid = client.post(
        route,
        headers=headers,
        data={
            **outside,
            "outside_sales": {"inside": -1, "outside": True, "closed": "false"},
        },
    )
    assert invalid.status == 422
    explicit = _queue_all(
        client, {"area": "outside", "operator_ids": ["operator_02"]}, "outside-test"
    )
    assert (
        explicit.status == 409 and _error(explicit)["code"] == "outside_sales_required"
    )
    assert client.get("/v1/runs").json() == []

    sales = {"inside": 20, "outside": 3, "closed": False}
    outside_all = _queue_all(
        client,
        {
            "area": "outside",
            "first_processing_day": True,
            "outside_sales": {"operator_01": sales},
        },
        "outside-test",
    )
    assert outside_all.status == 202, outside_all.text()
    result = outside_all.json()
    assert result["mode"] == "database_queue"
    assert result["skipped"] == [
        {"operator_id": "operator_02", "reason": "outside_sales_required"},
        {"operator_id": "operator_03", "reason": "unsupported_database_operator"},
    ]
    (run,) = result["runs"]
    assert (
        run["first_processing_day"]
        and run["area"] == "outside"
        and run["outside_sales"] == sales
    )
    assert client.get(f"/v1/runs/{run['run_id']}").json() == run
    inside_all = _queue_all(client, {}, "inside-test")
    assert inside_all.status == 202, inside_all.text()
    assert [item["area"] for item in inside_all.json()["runs"]] == ["inside"]
    assert inside_all.json()["skipped"][0] == {
        "operator_id": "operator_01",
        "reason": "operator_busy",
    }
    single = client.post(
        route, headers=headers, data={**outside, "outside_sales": sales}
    )
    assert single.status == 202 and single.json()["outside_sales"] == sales
    _set_database_switch(client, False)
    cancelled = client.get(f"/v1/runs/{run['run_id']}").json()
    assert (cancelled["status"], cancelled["status_reason"]) == (
        "cancelled",
        "database_queue_disabled",
    )
    idle = _queue_all(client, {}, "input-idle")
    assert idle.status == 409 and _error(idle)["code"] == "nothing_to_run"


def _open_batch(client: APIRequestContext, operator_id: str, index: int) -> str:
    response = client.post(
        f"/v1/operators/{operator_id}/batches",
        headers={"Idempotency-Key": f"named-batch-{index}"},
        data={"customer_numbers": number(index)},
    )
    assert response.status == 201, response.text()
    return str(response.json()["batch_id"])


@pytest.mark.parametrize("database_mode", [False, True], ids=["input", "database"])
def test_run_all_queues_the_named_batch_of_each_operator(
    client: APIRequestContext, database_mode: bool
) -> None:
    _add_operators(client, "operator_01", "operator_02", "operator_03")
    # operator_01 has two open batches, which the unnamed form refuses as ambiguous.
    other = _open_batch(client, "operator_01", 1)
    first = _open_batch(client, "operator_01", 2)
    second = _open_batch(client, "operator_02", 3)
    _open_batch(client, "operator_03", 4)
    _set_database_switch(client, database_mode)

    payload = {
        "batch_ids": {"operator_02": second, "operator_01": first},
        "max_items": 1,
    }
    queued = _queue_all(client, payload, "named-batches")
    assert queued.status == 202, queued.text()
    result = queued.json()
    assert (result["mode"], result["skipped"]) == ("input", [])
    assert [
        (
            run["operator_id"],
            run["source"],
            run["batch_id"],
            run["max_items"],
            run["status"],
        )
        for run in result["runs"]
    ] == [
        ("operator_01", "batch", first, 1, "queued"),
        ("operator_02", "batch", second, 1, "queued"),
    ]

    replay = _queue_all(client, payload, "named-batches")
    assert replay.status == 200 and replay.json() == result
    swapped = _queue_all(
        client,
        {**payload, "batch_ids": {"operator_01": other, "operator_02": second}},
        "named-batches",
    )
    assert swapped.status == 409
    assert _error(swapped)["code"] == "idempotency_key_reused"

    # Cancelling one run leaves the other operator's run queued.
    one, two = result["runs"]
    assert client.post(f"/v1/runs/{one['run_id']}/cancel").status == 200
    assert client.get(f"/v1/runs/{two['run_id']}").json()["status"] == "queued"
    assert len(client.get("/v1/runs").json()) == 2


def test_run_all_named_batches_queue_nothing_when_one_cannot_run(
    client: APIRequestContext,
) -> None:
    operator_ids = ("operator_01", "operator_02", "operator_03")
    _add_operators(client, *operator_ids)
    first = _open_batch(client, "operator_01", 1)
    second = _open_batch(client, "operator_02", 2)
    spare = _open_batch(client, "operator_02", 3)
    inactive = _open_batch(client, "operator_03", 4)
    assert (
        client.patch("/v1/operators/operator_03", data={"active": False}).status == 200
    )
    busy = client.post(
        "/v1/operators/operator_02/runs",
        headers={"Idempotency-Key": "named-busy"},
        data={"source": "batch", "batch_id": spare},
    )
    assert busy.status == 202, busy.text()
    before = client.get("/v1/runs").json()

    def refused(batch_ids: dict[str, str], operator_id: str, code: str) -> None:
        answer = _queue_all(client, {"batch_ids": batch_ids}, "named-refused")
        assert answer.status == 409, answer.text()
        error = _error(answer)
        assert (error["code"], error["items"]) == (
            code,
            [{"field": operator_id, "position": None, "reason": code}],
        )
        assert client.get("/v1/runs").json() == before

    refused(
        {"operator_01": first, "operator_02": second}, "operator_02", "operator_busy"
    )
    refused(
        {"operator_01": first, "operator_03": inactive},
        "operator_03",
        "operator_inactive",
    )
    refused(
        {"operator_01": first, "operator_09": second},
        "operator_09",
        "operator_not_found",
    )
    assert client.post(f"/v1/runs/{busy.json()['run_id']}/cancel").status == 200
    before = client.get("/v1/runs").json()
    # Another operator's batch, and one batch for both operators.
    refused(
        {"operator_01": second, "operator_02": spare}, "operator_01", "batch_not_found"
    )
    refused(
        {"operator_01": first, "operator_02": first}, "operator_02", "batch_not_found"
    )
    refused(
        {"operator_01": first, "operator_02": str(uuid.uuid4())},
        "operator_02",
        "batch_not_found",
    )

    named = {"operator_01": first}
    for extra, field in (
        ({"operator_ids": ["operator_01", "operator_02"]}, "operator_ids"),
        ({"customer_numbers": {"operator_02": number(9)}}, "customer_numbers"),
        ({"area": "inside"}, "area"),
        ({"first_processing_day": False}, "first_processing_day"),
    ):
        mixed = _queue_all(client, {"batch_ids": named, **extra}, "named-refused")
        assert mixed.status == 409, mixed.text()
        assert _error(mixed)["code"] == "field_not_allowed_in_mode"
        assert _error(mixed)["items"] == [
            {"field": field, "position": None, "reason": "batch"}
        ]
    invalid = _queue_all(
        client, {"batch_ids": {"operator_01": number(9)}}, "named-refused"
    )
    assert invalid.status == 422 and "operator_01" not in invalid.text()
    assert client.get("/v1/runs").json() == before
    # The refusals reserved neither the key nor the batches.
    accepted = _queue_all(
        client,
        # An empty map of the other fields counts as omitted, also beside named batches.
        {
            "batch_ids": {"operator_01": first, "operator_02": second},
            "customer_numbers": {},
            "outside_sales": {},
        },
        "named-refused",
    )
    assert accepted.status == 202, accepted.text()


@pytest.mark.parametrize("database_mode", [False, True], ids=["input", "database"])
@pytest.mark.parametrize("batch_ids", [None, {}], ids=["null", "empty"])
def test_run_all_refuses_named_batches_that_name_none(
    client: APIRequestContext, database_mode: bool, batch_ids: dict[str, str] | None
) -> None:
    operator_ids = ("operator_01", "operator_02")
    _add_operators(client, *operator_ids)
    for index, operator_id in enumerate(operator_ids, 1):
        _open_batch(client, operator_id, index)
    _set_database_switch(client, database_mode)

    refused = _queue_all(client, {"batch_ids": batch_ids}, "names-none")
    assert refused.status == 422, refused.text()
    assert _error(refused)["items"][0]["field"] == "batch_ids"
    assert client.get("/v1/runs").json() == []

    # Both operators were eligible, so a fallback would have queued them. Omitting the
    # field still does, and the refusal did not take the key.
    omitted = _queue_all(client, {}, "names-none")
    assert omitted.status == 202, omitted.text()
    assert [run["operator_id"] for run in omitted.json()["runs"]] == list(operator_ids)


@pytest.mark.parametrize("database_mode", [False, True], ids=["input", "database"])
def test_run_all_empty_maps_replay_as_omitted(
    client: APIRequestContext, database_mode: bool
) -> None:
    operator_ids = ["operator_01", "operator_02"]
    _add_operators(client, *operator_ids)
    if database_mode:
        _set_database_switch(client, True)
    else:
        for index, operator_id in enumerate(operator_ids):
            batch = client.post(
                f"/v1/operators/{operator_id}/batches",
                headers={"Idempotency-Key": f"open-empty-map-batch-{index}"},
                data={"customer_numbers": number(index + 1)},
            )
            assert batch.status == 201, batch.text()

    sales = {"inside": 20, "outside": 3, "closed": False}
    mismatch = _queue_all(
        client,
        {"outside_sales": {"operator_01": sales}},
        "empty-map-mismatch",
    )
    assert mismatch.status == 409
    assert _error(mismatch)["code"] == "field_not_allowed_in_mode"

    for index, operator_id in enumerate(operator_ids):
        payload: dict[str, Any] = {"operator_ids": [operator_id], "max_items": 1}
        if database_mode:
            payload["area"] = "inside"
        with_empty_maps = {**payload, "customer_numbers": {}, "outside_sales": {}}
        first, retry = (
            (with_empty_maps, payload) if index == 0 else (payload, with_empty_maps)
        )
        key = f"empty-map-replay-{index}"
        queued = _queue_all(client, first, key)
        assert queued.status == 202, queued.text()
        result = queued.json()
        assert result["mode"] == ("database_queue" if database_mode else "input")
        assert [run["operator_id"] for run in result["runs"]] == [operator_id]
        replay = _queue_all(client, retry, key)
        assert replay.status == 200, replay.text()
        assert replay.json()["runs"] == result["runs"]

    assert len(client.get("/v1/runs").json()) == 2


def test_run_all_replays_legacy_input_digest_with_empty_customer_map(
    client: APIRequestContext,
) -> None:
    _add_operators(client, "operator_01")
    batch = client.post(
        "/v1/operators/operator_01/batches",
        headers={"Idempotency-Key": "legacy-empty-map-batch"},
        data={"customer_numbers": number(1)},
    )
    assert batch.status == 201, batch.text()
    key = "legacy-empty-map"
    queued = _queue_all(client, {}, key)
    assert queued.status == 202, queued.text()
    runs = queued.json()["runs"]
    old_digest = hashlib.sha256(
        json.dumps({"customer_numbers": {}}, sort_keys=True).encode("utf-8")
    ).digest()
    with (
        closing(_connect(os.environ["TASKBOT_QUOTA_TEST_DB"])) as connection,
        connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "UPDATE taskbot_app.run SET request_digest = %s WHERE run_id = %s",
            (old_digest, runs[0]["run_id"]),
        )
        assert cursor.rowcount == 1

    retries: tuple[dict[str, Any], ...] = (
        {},
        {"customer_numbers": {}, "outside_sales": {}},
    )
    for payload in retries:
        replay = _queue_all(client, payload, key)
        assert replay.status == 200, replay.text()
        assert replay.json()["runs"] == runs


def test_run_all_inline_intake_errors_match_batch_endpoint(
    client: APIRequestContext,
) -> None:
    _add_operators(client, "operator_01", "operator_02")
    current = client.get("/v1/settings")
    changed = client.patch(
        "/v1/settings",
        headers={"If-Match": current.headers["etag"]},
        data={"max_batch_size": 1},
    )
    assert changed.status == 200, changed.text()
    for value, code in (
        ("", "empty_list"),
        (f"{number(2)},{number(3)}", "too_many_entries"),
    ):
        batch = client.post(
            "/v1/operators/operator_02/batches",
            headers={"Idempotency-Key": "intake-errors"},
            data={"customer_numbers": value},
        )
        run_all = _queue_all(
            client,
            {
                "customer_numbers": {"operator_01": number(1), "operator_02": value},
            },
            "run-all-intake-errors",
        )
        assert batch.status == run_all.status == 422
        assert _error(batch)["code"] == code
        assert batch.json() == run_all.json()
        assert client.get("/v1/runs").json() == []
        assert client.get("/v1/batches").json() == []


def test_batch_accepts_configured_maximum_entries(client: APIRequestContext) -> None:
    _add_operators(client, "operator_01")
    settings = client.get("/v1/settings")
    assert settings.status == 200, settings.text()
    limit = settings.json()["max_batch_size"]
    assert limit == 50_000
    customer_numbers = ",".join(number(index) for index in range(1, limit + 1))
    route = "/v1/operators/operator_01/batches"
    headers = {"Idempotency-Key": "maximum-entries"}

    too_many = client.post(
        route,
        headers=headers,
        data={"customer_numbers": f"{customer_numbers},{number(limit + 1)}"},
    )
    assert too_many.status == 422, too_many.text()
    assert _error(too_many)["code"] == "too_many_entries"
    assert client.get("/v1/batches").json() == []

    accepted = client.post(
        route, headers=headers, data={"customer_numbers": customer_numbers}
    )
    assert accepted.status == 201, accepted.text()
    batch = accepted.json()
    assert (batch["total_count"], batch["pending_count"]) == (limit, limit)
    location = accepted.headers["location"]
    assert client.get(location).json() == batch
    items = client.get(f"{location}/items", params={"limit": 1, "offset": limit - 1})
    assert items.status == 200, items.text()
    (last_item,) = items.json()
    assert (last_item["position"], last_item["state"]) == (limit, "pending")


def test_batch_customer_numbers_field_length_boundary(
    client: APIRequestContext,
) -> None:
    _add_operators(client, "operator_01")
    prefix = f"{number(1)},"
    # Use a malformed second entry so the field length varies independently of the
    # number of entries. Non-ASCII text also distinguishes characters from wire bytes.
    field_length = 900_000
    entries = prefix + "x" * (field_length - len(prefix) - 1) + "é"
    route = "/v1/operators/operator_01/batches"
    headers = {"Idempotency-Key": "customer-field-length"}
    too_long = client.post(
        route, headers=headers, data={"customer_numbers": entries + "é"}
    )
    assert too_long.status == 422, too_long.text()
    error = _error(too_long)
    assert error["code"] == "invalid_request"
    assert error["items"] == [
        {"position": None, "field": "customer_numbers", "reason": "string_too_long"}
    ]
    assert number(1) not in too_long.text()
    assert client.get("/v1/batches").json() == []

    accepted = client.post(route, headers=headers, data={"customer_numbers": entries})
    assert accepted.status == 201, accepted.text()
    batch = accepted.json()
    assert (batch["total_count"], batch["pending_count"]) == (2, 1)
    assert batch["counts"]["skip_reasons"] == {"invalid_format": 1}


def test_batch_body_at_one_mebibyte_and_one_byte_over(
    client: APIRequestContext,
) -> None:
    _add_operators(client, "operator_01")
    route = "/v1/operators/operator_01/batches"
    headers = {
        "Idempotency-Key": "batch-byte-limit",
        "Content-Type": "application/json",
    }
    payload = json.dumps({"customer_numbers": number(1)}).encode("utf-8")
    # JSON whitespace holds the field content and entry count constant.
    at_limit = payload.ljust(1024 * 1024)
    over_limit = client.post(route, headers=headers, data=at_limit + b" ")
    assert over_limit.status == 413, over_limit.text()
    assert _error(over_limit)["code"] == "too_large"
    assert client.get("/v1/batches").json() == []

    accepted = client.post(route, headers=headers, data=at_limit)
    assert accepted.status == 201, accepted.text()
    batch = accepted.json()
    assert (batch["total_count"], batch["pending_count"]) == (1, 1)


@pytest.mark.parametrize("operation", ["batch", "operator-run", "run-all"])
def test_concurrent_idempotent_posts_create_one_resource(
    client: APIRequestContext, database_url: str, operation: str
) -> None:
    _add_operators(client, "operator_01")
    batch_route = "/v1/operators/operator_01/batches"
    batch_payload: dict[str, object] = {"customer_numbers": number(1)}
    payload: dict[str, object]
    if operation == "batch":
        route = batch_route
        payload = batch_payload
        list_route, id_field, created_status = "/v1/batches", "batch_id", 201
    elif operation == "operator-run":
        seed = client.post(
            batch_route, headers={"Idempotency-Key": "seed-batch"}, data=batch_payload
        )
        assert seed.status == 201, seed.text()
        route = "/v1/operators/operator_01/runs"
        payload = {"batch_id": seed.json()["batch_id"]}
        list_route, id_field, created_status = "/v1/runs", "run_id", 202
    else:
        route = "/v1/runs"
        payload = {"customer_numbers": {"operator_01": number(1)}}
        list_route, id_field, created_status = "/v1/runs", "run_id", 202

    headers = {"Idempotency-Key": "concurrent-submission"}
    gate = threading.Barrier(2, timeout=15)

    def submit() -> tuple[int, str]:
        # Sync Playwright handles live on the thread that created them.
        with sync_playwright() as playwright, _client(playwright, database_url) as peer:
            gate.wait()
            response = peer.post(route, headers=headers, data=payload)
            return response.status, response.text()

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(submit) for _ in range(gate.parties)]
        results = [request.result() for request in pending]

    (replay_status, replay_text), (actual_created_status, created_text) = sorted(
        results, key=lambda result: result[0]
    )
    assert (replay_status, actual_created_status) == (200, created_status), results
    created_body = json.loads(created_text)
    assert json.loads(replay_text) == created_body
    if operation == "run-all":
        (created,) = created_body["runs"]
    else:
        created = created_body
    listed = client.get(list_route)
    assert listed.status == 200, listed.text()
    assert [item[id_field] for item in listed.json()] == [created[id_field]]
    replay = client.post(route, headers=headers, data=payload)
    assert replay.status == 200, replay.text()
    assert replay.json() == created_body
    if operation == "run-all":
        batches = client.get("/v1/batches")
        assert batches.status == 200, batches.text()
        assert [item["batch_id"] for item in batches.json()] == [created["batch_id"]]
