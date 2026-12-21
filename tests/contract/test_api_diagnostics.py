"""`GET /v1/diagnostics/logging`: effective logging levels, read-only (LG1).

The router is built here without `app.py`; the integrator registers it with
`register_diagnostics`. Every value is synthetic.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from fastapi import FastAPI

from src.api.http import create_app
from src.api.http.diagnostics_routes import register_diagnostics

TOKEN = "test-token-" + "x" * 40
AUTH = {"Authorization": f"Bearer {TOKEN}"}
URL = "/v1/diagnostics/logging"


class Reply:
    def __init__(self, status: int, headers: dict[str, str], body: bytes) -> None:
        self.status_code = status
        self.headers = headers
        self.text = body.decode("utf-8")

    def json(self) -> Any:
        return json.loads(self.text)


class Client:
    """Calls the ASGI app directly; the project has no HTTP test client installed."""

    def __init__(self, app: FastAPI) -> None:
        self.app = app

    def _call(self, method: str, path: str, headers: Mapping[str, str] | None) -> Reply:
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "headers": [
                (key.lower().encode(), value.encode())
                for key, value in (headers or {}).items()
            ],
            "client": ("127.0.0.1", 50000),
            "server": ("127.0.0.1", 8000),
        }
        sent: list[dict[str, Any]] = []

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict[str, Any]) -> None:
            sent.append(message)

        # Another test in the full suite can leave an event loop running in this
        # thread, so the app runs on its own thread with its own loop.
        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(
                asyncio.run,
                self.app(scope, receive, send),  # type: ignore[arg-type]
            ).result()
        start = next(item for item in sent if item["type"] == "http.response.start")
        body = b"".join(
            item.get("body", b"")
            for item in sent
            if item["type"] == "http.response.body"
        )
        reply_headers = {
            key.decode().lower(): value.decode() for key, value in start["headers"]
        }
        return Reply(start["status"], reply_headers, body)

    def get(self, path: str, headers: Mapping[str, str] | None = None) -> Reply:
        return self._call("GET", path, headers)

    def post(self, path: str, headers: Mapping[str, str] | None = None) -> Reply:
        return self._call("POST", path, headers)

    def put(self, path: str, headers: Mapping[str, str] | None = None) -> Reply:
        return self._call("PUT", path, headers)

    def patch(self, path: str, headers: Mapping[str, str] | None = None) -> Reply:
        return self._call("PATCH", path, headers)

    def delete(self, path: str, headers: Mapping[str, str] | None = None) -> Reply:
        return self._call("DELETE", path, headers)


def _client(environ: Mapping[str, str]) -> tuple[Client, FastAPI]:
    app = create_app(Mock(), token=TOKEN)
    register_diagnostics(app, environ)
    return Client(app), app


def test_switch_off_is_404_even_with_a_token() -> None:
    client, app = _client({})
    assert client.get(URL, headers=AUTH).status_code == 404
    assert client.get(URL).status_code == 404
    assert URL not in app.openapi()["paths"]


@pytest.mark.parametrize("value", ["", "0", "false", "no", "2"])
def test_only_one_turns_the_switch_on(value: str) -> None:
    client, _ = _client({"TASKBOT_API_DIAGNOSTICS": value})
    assert client.get(URL, headers=AUTH).status_code == 404


def test_switch_off_leaves_the_openapi_document_unchanged() -> None:
    plain = create_app(Mock(), token=TOKEN).openapi()
    _, app = _client({"TASKBOT_API_DIAGNOSTICS": "0"})
    assert app.openapi() == plain


@pytest.mark.parametrize("value", ["1", "true", " TRUE "])
def test_switch_on_requires_the_token(value: str) -> None:
    client, _ = _client({"TASKBOT_API_DIAGNOSTICS": value})
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get(URL, headers=AUTH).status_code == 200


def test_default_levels_and_headers() -> None:
    client, _ = _client({"TASKBOT_API_DIAGNOSTICS": "1"})
    response = client.get(URL, headers=AUTH)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "source": "api_process_configuration",
        "run_logs": {
            "console": {"level": "INFO", "origin": "default"},
            "files": {"level": "DEBUG", "origin": "default"},
        },
        "api_server": {"level": "INFO", "origin": "fixed"},
        "launcher_output": {"level": "INFO", "origin": "fixed"},
    }


def test_configured_levels() -> None:
    client, _ = _client(
        {
            "TASKBOT_API_DIAGNOSTICS": "1",
            "LOG_LEVEL": "warning",
            "LOG_FILE_LEVEL": "Error",
        }
    )
    body = client.get(URL, headers=AUTH).json()
    assert body["run_logs"] == {
        "console": {"level": "WARNING", "origin": "configured"},
        "files": {"level": "ERROR", "origin": "configured"},
    }


def test_unrecognized_value_is_not_echoed() -> None:
    secret = "C:\\Users\\someone\\" + "s3cret-" + "q" * 30
    client, _ = _client(
        {
            "TASKBOT_API_DIAGNOSTICS": "1",
            "LOG_LEVEL": secret,
            "LOG_FILE_LEVEL": "tok-" + "z" * 40,
            "LOG_ROTATION": "C:\\logs",
            "TASKBOT_API_TOKEN": TOKEN,
        }
    )
    response = client.get(URL, headers=AUTH)
    assert response.status_code == 200
    assert response.json()["run_logs"] == {
        "console": {"level": None, "origin": "unrecognized"},
        "files": {"level": None, "origin": "unrecognized"},
    }
    for forbidden in (secret, "tok-", "C:\\logs", "s3cret", TOKEN):
        assert forbidden not in response.text


def test_response_values_stay_inside_the_allow_list() -> None:
    client, _ = _client({"TASKBOT_API_DIAGNOSTICS": "1", "LOG_LEVEL": "debug"})
    body = client.get(URL, headers=AUTH).json()
    names = {"TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL", None}
    origins = {"default", "configured", "fixed", "unrecognized"}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "level" in node:
                assert node["level"] in names
                assert node["origin"] in origins
                assert set(node) == {"level", "origin"}
            else:
                for value in node.values():
                    walk(value)

    walk({key: value for key, value in body.items() if key != "source"})
    assert set(body) == {"source", "run_logs", "api_server", "launcher_output"}
    assert body["source"] == "api_process_configuration"


def test_route_reads_the_mapping_passed_at_start_not_os_environ(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOG_LEVEL", "CRITICAL")
    monkeypatch.setenv("LOG_FILE_LEVEL", "CRITICAL")
    monkeypatch.setenv("TASKBOT_API_DIAGNOSTICS", "0")
    client, _ = _client({"TASKBOT_API_DIAGNOSTICS": "1"})
    body = client.get(URL, headers=AUTH).json()
    assert body["run_logs"]["console"]["level"] == "INFO"
    assert body["run_logs"]["files"]["level"] == "DEBUG"


def test_mapping_changed_after_start_is_not_reflected() -> None:
    environ = {"TASKBOT_API_DIAGNOSTICS": "1", "LOG_LEVEL": "WARNING"}
    client, _ = _client(environ)
    environ["LOG_LEVEL"] = "ERROR"
    body = client.get(URL, headers=AUTH).json()
    assert body["run_logs"]["console"]["level"] == "WARNING"


def test_route_is_not_on_the_health_endpoint() -> None:
    _, app = _client({"TASKBOT_API_DIAGNOSTICS": "1"})
    health = json.dumps(app.openapi()["paths"]["/v1/health"])
    assert "run_logs" not in health
    assert "LoggingLevels" not in health
    assert "/v1/health/logging" not in app.openapi()["paths"]


def test_only_get_is_allowed() -> None:
    client, _ = _client({"TASKBOT_API_DIAGNOSTICS": "1"})
    for method in ("post", "put", "patch", "delete"):
        assert getattr(client, method)(URL, headers=AUTH).status_code == 405


def test_route_opens_no_database_context() -> None:
    factory = Mock()
    app = create_app(factory, token=TOKEN)
    register_diagnostics(app, {"TASKBOT_API_DIAGNOSTICS": "1"})
    assert Client(app).get(URL, headers=AUTH).status_code == 200
    factory.assert_not_called()


def test_handler_refuses_when_the_router_is_mounted_without_the_switch() -> None:
    from src.api.http.diagnostics_routes import router

    app = create_app(Mock(), token=TOKEN)
    app.include_router(router)
    assert Client(app).get(URL, headers=AUTH).status_code == 404
    app.state.diagnostics_environ = {"TASKBOT_API_DIAGNOSTICS": "0"}
    assert Client(app).get(URL, headers=AUTH).status_code == 404


def test_app_state_keeps_only_the_three_keys_the_route_reads() -> None:
    environ = {
        "TASKBOT_API_DIAGNOSTICS": "1",
        "LOG_LEVEL": "warning",
        "LOG_FILE_LEVEL": "error",
        "TASKBOT_API_TOKEN": TOKEN,
        "TASKBOT_SECRET_KEY": "k" * 44,
        "DB_PASSWORD": "synthetic-password",
        "LOG_ROTATION": "1 KB",
    }
    _, app = _client(environ)
    kept = app.state.diagnostics_environ
    assert dict(kept) == {
        "TASKBOT_API_DIAGNOSTICS": "1",
        "LOG_LEVEL": "warning",
        "LOG_FILE_LEVEL": "error",
    }
    with pytest.raises(TypeError):
        kept["LOG_LEVEL"] = "debug"


def test_a_bad_value_never_reaches_an_error_message_or_the_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """If the resolver ever returned a raw value, validation must not quote it."""
    from pydantic import ValidationError

    from src.api.http import diagnostics_routes
    from src.shared.logging_levels import LevelSetting

    secret = "SECRETPATHVALUE-C:/x/y"
    monkeypatch.setattr(
        diagnostics_routes,
        "effective_run_levels",
        lambda environ: SimpleNamespace(
            console=LevelSetting(secret, "unrecognized"),
            files=LevelSetting("DEBUG", "default"),
        ),
    )
    client, _ = _client({"TASKBOT_API_DIAGNOSTICS": "1"})
    with caplog.at_level("DEBUG"):
        try:
            reply = client.get(URL, headers=AUTH)
        except ValidationError as error:
            assert secret not in str(error)
            assert secret not in repr(error)
        else:
            assert secret not in reply.text
    assert secret not in caplog.text
    for model in (
        diagnostics_routes.LevelView,
        diagnostics_routes.LoggingLevels,
        diagnostics_routes.RunLogLevels,
    ):
        assert model.model_config.get("hide_input_in_errors") is True
        with pytest.raises(ValidationError) as caught:
            model.model_validate({"level": secret, "origin": secret})
        assert secret not in str(caught.value)


def test_launcher_identity_is_opt_in_and_authenticated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import uuid

    from src.controllers import runs

    monkeypatch.setattr(runs, "list_runs", lambda *args, **kwargs: [])
    app = create_app(lambda: Mock(), token=TOKEN)
    header = "x-taskbot-launcher"
    app.state.launcher_id = str(uuid.uuid4())
    client = Client(app)
    assert header not in client.get("/v1/runs", headers={header: "identify"}).headers
    assert header not in client.get("/v1/runs", headers=AUTH).headers
    headers = {**AUTH, header: "identify"}
    assert (
        client.get("/v1/runs", headers=headers).headers[header] == app.state.launcher_id
    )
    app.state.launcher_id = "invalid"
    assert header not in client.get("/v1/runs", headers=headers).headers
