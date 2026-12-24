"""Every API operation over loopback HTTP and disposable PostgreSQL (#19, W18).

Each operation of `docs/api/openapi.json` (every optional switch off) and
`docs/api/openapi-all-switches.json` needs one `Matrix.check` in this file. A check sends
the same request without a token, and with the operation's switch off, before the one that
succeeds, so a refusal that had an effect fails it. The tests before the matrices need no
database: a route without a check also fails in a run that skips PostgreSQL.
"""

import ast
import json
import re
from collections.abc import Callable, Iterator, Mapping
from collections.abc import Set as AbstractSet
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import iter_route_contexts
from playwright.sync_api import APIRequestContext, APIResponse, Playwright
from test_api_http import _client, _Server, number
from test_api_switches import (
    CAPTURE,
    DB2,
    DIAGNOSTICS,
    EXPORT,
    MAINTENANCE,
    MANUAL,
    NEEDS,
    OWNER,
    RECOVERY,
    STANDALONE,
)
from test_customer_anomalies_api_postgres import month
from test_customer_anomalies_postgres import WIB
from test_deduplication_postgres import (
    MIGRATIONS,
    NUMBER_BASE,
    ROOT,
    Fixture,
    database,  # noqa: F401 - pytest fixture
    seed,
)

import api_server
from src.api.http.switches import OPTIONAL_SWITCHES, all_switches_on
from src.controllers import ControllerContext
from src.controllers.runs import items_path
from src.controllers.session_export_files import COUNTS, FILES, SessionExports
from src.database.app_store.connection import AppDatabase
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.shared.credential_cipher import CredentialCipher, generate_key
from src.shared.owner_passphrase import create
from src.shared.rekap_policy import write_run_policy

SPEC = ROOT / "docs/api/openapi.json"
SWITCHED_SPEC = SPEC.with_name("openapi-all-switches.json")
# The app also serves the document itself and Swagger UI. Both hold no data.
UNDOCUMENTED = {"GET /v1/openapi.json", "HEAD /v1/openapi.json", "GET /v1/docs"}
METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
HEALTH = "GET /v1/health"
MISSING = str(UUID(int=0))
OP = "operator_01"
REPORT = "20261128_090000_beef"
SYNCED = "20261128_110000_beef"
PASSPHRASE = "synthetic owner phrase"
START = "2026-11-28T09:00:00+07:00"
RECEIPT = "2026-11-28T09:05:00+07:00"
SECOND = "operator_02"
BOTH = "Customer appears under both operators"
# The run's own Rekap limits; the backend of this test has the check off.
LIMITS = {
    "seconds": 90,
    "requests": 25,
    "interval_ms": 750,
    "rereads": 1,
    "reread_seconds": 12,
    "skew": 7,
    "window_seconds": 240,
}
CHECKS = ["full_number_searched", "no_row_in_window", "rekap_day_checked"]


def operations(spec: dict[str, Any]) -> dict[str, set[str]]:
    return {
        f"{method.upper()} {path}": set(operation["responses"])
        for path, item in spec["paths"].items()
        for method, operation in item.items()
        if method in METHODS
    }


def require_coverage(expected: AbstractSet[str], checked: AbstractSet[str]) -> None:
    assert expected == checked, "\n".join(sorted(expected ^ checked))


def documented(path: Path) -> dict[str, set[str]]:
    return operations(json.loads(path.read_text(encoding="utf-8")))


def served(app: FastAPI) -> set[str]:
    """Every route the app answers, also one that is hidden from its document.

    A loop over `app.routes` is not enough: FastAPI keeps an included router as one
    entry there, so its routes would go unnoticed.
    """
    return {
        f"{method} {route.path}"
        for route in iter_route_contexts(app.routes)
        for method in route.methods or {"ANY"}
    }


def declared_checks() -> list[str]:
    """The operations checked in this file, read from its source.

    The matrices need PostgreSQL. This list does not, so an operation without a check
    also fails in a run that skips them.
    """
    calls = [
        node
        for node in ast.walk(ast.parse(Path(__file__).read_text(encoding="utf-8")))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "check"
    ]
    return sorted(ast.literal_eval(call.args[0]) for call in calls)


def started_app(monkeypatch: pytest.MonkeyPatch, switches: dict[str, str]) -> FastAPI:
    """The app that `api_server.py` hands to Uvicorn, without a database."""
    source = {
        "TASKBOT_API_HOST": "127.0.0.1",
        "TASKBOT_API_PORT": "10902",
        "TASKBOT_API_TOKEN": "synthetic-operation-matrix-token",
        "DB_HOST": "127.0.0.1",
        "DB_PORT": "55432",
        "DB_NAME": "taskbot_matrix_test_cafe0000",
        **switches,
    }
    monkeypatch.setattr(api_server, "load_environment", lambda **_: source)
    monkeypatch.setattr(api_server.AppDatabase, "for_api", Mock())
    monkeypatch.setattr(api_server.PreviewDatabase, "for_api", Mock())
    run = Mock()
    monkeypatch.setattr(api_server.uvicorn, "run", run)
    api_server.main()
    app = run.call_args.args[0]
    assert isinstance(app, FastAPI)
    return app


@pytest.mark.parametrize(
    ("spec", "switches"), [(SPEC, {}), (SWITCHED_SPEC, all_switches_on())]
)
def test_the_api_serves_only_documented_operations(
    monkeypatch: pytest.MonkeyPatch, spec: Path, switches: dict[str, str]
) -> None:
    routes = served(started_app(monkeypatch, switches))
    require_coverage(documented(spec).keys() | UNDOCUMENTED, routes)


def test_every_documented_operation_has_one_check() -> None:
    expected, checked = documented(SWITCHED_SPEC).keys(), declared_checks()
    require_coverage(expected, set(checked))
    assert len(checked) == len(expected)


@pytest.mark.parametrize("kind", ["documented", "hidden", "websocket", "mounted"])
def test_a_new_route_of_any_kind_fails_coverage(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    app = started_app(monkeypatch, {})
    router = APIRouter(prefix="/v1")
    if kind == "mounted":
        app.mount("/v1/new", FastAPI())
    elif kind == "websocket":
        router.add_api_websocket_route("/new", Mock())
    else:
        hidden = kind == "hidden"
        router.add_api_route("/new", lambda: None, include_in_schema=not hidden)
    app.include_router(router)
    with pytest.raises(AssertionError, match="(GET|ANY) /v1/new"):
        require_coverage(documented(SPEC).keys() | UNDOCUMENTED, served(app))


def test_every_operation_needs_the_token(playwright: Playwright) -> None:
    # A server without a database: a request that passes the token check ends in 500.
    with (
        _Server(None, environ=all_switches_on()) as url,
        _client(playwright, url, None) as anonymous,
        _client(playwright, url, "wrong-token-" + "y" * 40) as stranger,
    ):
        for operation in documented(SWITCHED_SPEC).keys() - {HEALTH}:
            method, path = operation.split()
            for client in (anonymous, stranger):
                reply = client.fetch(re.sub(r"{\w+}", MISSING, path), method=method)
                assert reply.status == 401, (operation, reply.status)
                assert reply.headers["www-authenticate"] == "Bearer", operation
                assert reply.json()["error"]["code"] == "unauthorized", operation


def test_a_switched_operation_is_an_unknown_path_without_its_switch(
    playwright: Playwright,
) -> None:
    switched = documented(SWITCHED_SPEC).keys() - documented(SPEC).keys()
    with (
        _Server(None, environ={}) as url,
        _client(playwright, url) as client,
        _client(playwright, url, None) as anonymous,
    ):
        unknown = client.get("/v1/unknown")
        assert unknown.status == 404
        for operation in switched:
            method, path = operation.split()
            for sender in (client, anonymous):
                reply = sender.fetch(re.sub(r"{\w+}", MISSING, path), method=method)
                assert (reply.status, reply.json()) == (404, unknown.json()), operation


def test_new_method_without_checks_fails_coverage() -> None:
    spec = json.loads(SPEC.read_text(encoding="utf-8"))
    before = operations(spec)
    spec["paths"]["/v1/health"]["head"] = {"responses": {"200": {}}}
    with pytest.raises(AssertionError, match="HEAD /v1/health"):
        require_coverage(operations(spec).keys(), before.keys())


@dataclass(frozen=True)
class Failure:
    status: int
    code: str
    query: str = ""
    data: dict[str, Any] | None = None
    missing: str | None = None
    ids: Mapping[str, str] | None = None
    if_match: str | None = None  # an empty string sends no If-Match


AUTH = Failure(401, "unauthorized")
OFF = Failure(404, "not_found")
LIMIT = Failure(422, "invalid_request", "?limit=0")


@dataclass(frozen=True)
class Clients:
    """The API under test. `without` holds it once per switch, with only that one off."""

    main: APIRequestContext
    anonymous: APIRequestContext
    offline: APIRequestContext
    without: Mapping[str, APIRequestContext]


@dataclass(frozen=True)
class Call:
    operation: str
    headers: Mapping[str, str]
    data: dict[str, Any] | None
    query: str


class Matrix:
    def __init__(self, clients: Clients, spec: Path = SPEC) -> None:
        self.spec = documented(spec)
        self.default = documented(SPEC).keys()
        self.clients = clients
        self.ids = {"operator_id": OP}
        self.rows: dict[str, dict[str, Any]] = {}
        # Customer numbers no reply may show, except the one operation that reveals one.
        self.private = {number(index) for index in range(1, 10)}
        self.private |= {str(NUMBER_BASE + index) for index in range(1, 10)}
        self.headers: Mapping[str, str] = {}

    def check(
        self,
        operation: str,
        valid: Callable[[Any], bool],
        failure: Failure,
        *,
        data: dict[str, Any] | None = None,
        key: str = "",
        query: str = "",
        status: int = 200,
        if_match: str = "",
        switch: str = "",
        before: tuple[Failure, ...] = (),
        client: APIRequestContext | None = None,
    ) -> Any:
        """Refuse the request, let it succeed once, then refuse the `failure` variant.

        `before` holds refusals that a success would hide, for example a missing guard.
        """
        method, path = operation.split()
        assert operation not in self.rows
        assert str(status) in self.spec[operation]
        assert (operation not in self.default) == bool(switch), operation
        headers = {"Idempotency-Key": key} if key else {}
        if path == "/v1/settings" and method == "PATCH":
            headers["If-Match"] = '"1"'
        if if_match:
            headers["If-Match"] = f'"{if_match}"'
        call = Call(operation, headers, data, query)
        refused = []
        if operation != HEALTH:
            refused.append(self._refuse(call, AUTH))
        if switch:
            refused.append(self._refuse(call, OFF, self.clients.without[switch]))
        refused += [self._refuse(call, wrong) for wrong in before]

        response = self.send(client or self.clients.main, call)
        assert response.status == status, (operation, response.status)
        body = response.json() if status != 204 else response.body()
        assert valid(body), operation
        self.headers = response.headers
        if switch:
            assert response.headers["cache-control"] == "no-store", operation
        if not path.endswith("/customer-number"):
            assert not any(value in response.text() for value in self.private), (
                operation
            )
        refused.append(self._refuse(call, failure))
        self.rows[operation] = {
            "switch": switch or None,
            "success": response.status,
            "error": failure.status,
            "code": failure.code,
            "refused": refused,
        }
        return body

    def send(
        self,
        client: APIRequestContext,
        call: Call,
        ids: Mapping[str, str] | None = None,
    ) -> APIResponse:
        method, path = call.operation.split()
        return client.fetch(
            path.format_map({**self.ids, **(ids or {})}) + call.query,
            method=method,
            headers=dict(call.headers),
            data=call.data,
        )

    def _refuse(
        self, call: Call, failure: Failure, client: APIRequestContext | None = None
    ) -> str:
        if client is None:
            client = {401: self.clients.anonymous, 503: self.clients.offline}.get(
                failure.status, self.clients.main
            )
        ids = dict(failure.ids or {})
        if failure.missing:
            ids[failure.missing] = (
                "absent" if failure.missing == "operator_id" else MISSING
            )
        headers = dict(call.headers)
        if failure.if_match is not None:
            headers.pop("If-Match", None)
            if failure.if_match:
                headers["If-Match"] = f'"{failure.if_match}"'
        variant = replace(
            call,
            headers=headers,
            data=call.data if failure.data is None else failure.data,
            query=failure.query or call.query,
        )
        error = self.send(client, variant, ids)
        assert error.status == failure.status, (call.operation, error.status)
        code = error.json()["error"]["code"]
        assert code == failure.code, (call.operation, code)
        assert not any(value in error.text() for value in self.private), call.operation
        return f"{error.status} {code}"

    def report(self, output: Path) -> None:
        # Emit only templates, never request parameters, credentials or response bodies.
        rows = [
            {"operation": op, **self.rows.get(op, {"missing": True})}
            for op in self.spec
        ]
        output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def settings_and_operators(m: Matrix) -> None:
    m.check(
        "GET /v1/health",
        lambda b: b == {"status": "ok"},
        Failure(503, "database_unavailable"),
    )
    m.check("GET /v1/settings", lambda b: b["version"] == 1, AUTH)
    m.check(
        "PATCH /v1/settings",
        lambda b: b["version"] == 2 and not b["headless"],
        Failure(412, "version_mismatch"),
        data={"headless": False},
    )
    m.check("GET /v1/settings/history", lambda b: b[0]["version"] == 2, LIMIT)
    m.check(
        "GET /v1/operators",
        lambda b: {op["operator_id"] for op in b} == {OP, "operator_02"},
        AUTH,
    )
    extra = {"operator_id": "operator_03", "display_name": "Synthetic"}
    m.check(
        "POST /v1/operators",
        lambda b: b["operator_id"] == "operator_03",
        Failure(409, "operator_exists"),
        data=extra,
        status=201,
    )
    absent = Failure(404, "operator_not_found", missing="operator_id")
    m.ids["operator_id"] = "operator_03"
    m.check(
        "DELETE /v1/operators/{operator_id}", lambda b: b["result"] == "deleted", absent
    )
    m.ids["operator_id"] = OP
    m.check("GET /v1/operators/{operator_id}", lambda b: b["operator_id"] == OP, absent)
    m.check(
        "PATCH /v1/operators/{operator_id}",
        lambda b: b["display_name"] == "Example 1",
        absent,
        data={"display_name": "Example 1"},
    )
    m.check(
        "PUT /v1/operators/{operator_id}/credentials",
        lambda b: b == b"",
        Failure(422, "invalid_request", data={}),
        status=204,
        data={"email": "one@example.invalid", "pin": "123456"},
    )
    m.check(
        "GET /v1/operators/{operator_id}/queue-preview",
        lambda b: (
            (b["eligible_count"], [row["reason"] for row in b["rows"]]) == (0, [BOTH])
        ),
        LIMIT,
    )
    m.check(
        "GET /v1/operators/{operator_id}/daily",
        lambda b: (b["day"], b["total"]) == ("2026-12-01", 1),
        LIMIT,
        query="?day=2026-12-01",
    )
    m.check(
        "POST /v1/customers/search",
        lambda b: b["total"] == 2,
        Failure(422, "invalid_request", data={"operator_ids": []}),
        data={},
    )
    m.check("GET /v1/customers/status-counts", lambda b: bool(b["groups"]), AUTH)
    held = m.check(
        "GET /v1/operators/{operator_id}/anomalies",
        lambda b: b["recording"] == "active" and b["total"] == 1,
        LIMIT,
    )["rows"][0]
    m.ids["review_id"] = held["review_id"]
    m.check(
        "POST /v1/operators/{operator_id}/anomalies/{review_id}/return",
        lambda b: b["review_id"] == held["review_id"],
        Failure(404, "review_not_found", missing="review_id"),
        before=(
            Failure(428, "precondition_required", if_match=""),
            Failure(412, "stale_review", if_match="0" * 64),
        ),
        data={"decision": "return_to_queue"},
        if_match=held["fingerprint"],
    )


def deduplication(m: Matrix) -> None:
    preview = m.check(
        "GET /v1/deduplication/preview",
        lambda b: b["total"] == 1 and b["rows"][0]["safe"],
        LIMIT,
    )
    selection = {"pair_id": preview["rows"][0]["pair_id"], "operator_approved": True}
    body = {"snapshot_id": preview["snapshot_id"], "selections": [selection]}
    plan = m.check(
        "POST /v1/deduplication/plans",
        lambda b: b["selected_count"] == 1,
        Failure(
            422,
            "invalid_request",
            data={**body, "selections": [{**selection, "operator_approved": False}]},
        ),
        key="matrix-plan",
        data=body,
        status=201,
    )
    m.ids["plan_id"] = plan["plan_id"]
    job = m.check(
        "POST /v1/deduplication/plans/{plan_id}/confirm",
        lambda b: b["status"] == "queued",
        Failure(
            422,
            "invalid_request",
            data={"owner_confirmed": True, "no_cli_active": False},
        ),
        data={"owner_confirmed": True, "no_cli_active": True},
        key="matrix-confirm",
        status=202,
    )
    m.ids["job_id"] = job["job_id"]
    absent = Failure(404, "dedupe_job_not_found", missing="job_id")
    m.check(
        "GET /v1/deduplication/jobs/{job_id}",
        lambda b: b["job_id"] == job["job_id"],
        absent,
    )
    m.check(
        "POST /v1/deduplication/jobs/{job_id}/cancel",
        lambda b: b["status"] == "cancelled",
        absent,
    )


def batches_and_runs(m: Matrix) -> None:
    batch = m.check(
        "POST /v1/operators/{operator_id}/batches",
        lambda b: b["pending_count"] == 1,
        Failure(409, "idempotency_key_reused", data={"customer_numbers": number(2)}),
        key="matrix-batch",
        data={"customer_numbers": number(1)},
        status=201,
    )
    m.ids["batch_id"] = batch["batch_id"]
    absent = Failure(404, "batch_not_found", missing="batch_id")
    m.check("GET /v1/batches", lambda b: b[0]["batch_id"] == batch["batch_id"], LIMIT)
    m.check("GET /v1/batches/{batch_id}", lambda b: b["operator_id"] == OP, absent)
    m.check(
        "GET /v1/batches/{batch_id}/items", lambda b: b[0]["state"] == "pending", absent
    )
    run = m.check(
        "POST /v1/operators/{operator_id}/runs",
        lambda b: b["status"] == "queued",
        Failure(
            409,
            "idempotency_key_reused",
            data={"batch_id": batch["batch_id"], "max_items": 2},
        ),
        key="matrix-single",
        data={"batch_id": batch["batch_id"], "max_items": 1},
        status=202,
    )
    m.ids["run_id"] = run["run_id"]
    missing = Failure(404, "run_not_found", missing="run_id")
    m.check("GET /v1/runs", lambda b: b[0]["run_id"] == run["run_id"], LIMIT)
    m.check("GET /v1/runs/{run_id}", lambda b: b["status"] == "queued", missing)
    m.check("GET /v1/worker", lambda b: b["queued_runs"] == 1, AUTH)
    m.check(
        "POST /v1/runs/{run_id}/cancel", lambda b: b["status"] == "cancelled", missing
    )
    m.check("DELETE /v1/batches/{batch_id}", lambda b: b == b"", absent, status=204)
    queued = m.check(
        "POST /v1/runs",
        lambda b: b["mode"] == "input" and len(b["runs"]) == 1,
        Failure(
            409, "idempotency_key_reused", data={"customer_numbers": {OP: number(4)}}
        ),
        key="matrix-all",
        data={"customer_numbers": {OP: number(3)}},
        status=202,
    )
    m.ids["run_id"] = queued["runs"][0]["run_id"]


def write_report(root: Path, report: str) -> None:
    path = items_path(root, report, OP)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "run_id": report,
                "operator_id": OP,
                "nik": "999900****000003",
                "status": "completed",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    meta = {
        "run_id": report,
        "started_at": START,
        "ended_at": "2026-11-28T09:10:00+07:00",
        "status": "completed",
        "operators": [OP],
        "operator_summaries": {},
        "account_outcomes": {
            OP: {"status": "completed", "counts": {"completed": 1, "total": 1}}
        },
    }
    (path.parents[2] / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (path.parent / "summary.json").write_text(
        json.dumps(
            {
                "run_id": report,
                "operator_id": OP,
                "counts": {"total": 1, "completed": 1},
                "total_niks": 1,
                "nik_lists": {"successful": ["999900****000003"]},
            }
        ),
        encoding="utf-8",
    )
    write_run_policy(
        path.parent, run_id=report, operator_id=OP, status="on", limits=LIMITS
    )


def reports(m: Matrix, db: Fixture, root: Path) -> None:
    write_report(root, REPORT)
    with db.admin.transaction() as cur:
        cur.execute(
            "UPDATE taskbot_app.run SET status='completed', report_run_id=%s WHERE run_id=%s",
            (REPORT, m.ids["run_id"]),
        )
    missing = Failure(404, "run_not_found", missing="run_id")
    m.check(
        "GET /v1/runs/{run_id}/items", lambda b: b[0]["status"] == "completed", missing
    )
    m.check("GET /v1/runs/{run_id}/totals", lambda b: b["completed"] == 1, missing)
    m.check(
        "GET /v1/runs/{run_id}/summary",
        lambda b: (
            b["run_id"] == m.ids["run_id"]
            and b["rekap_policy"]
            == {"status": "on", "limits": LIMITS, "limits_used": None}
        ),
        missing,
    )
    m.check(
        "GET /v1/runs/{run_id}/summary/customers",
        lambda b: b["group"] == "successful" and b["total"] == 1,
        Failure(404, "summary_group_not_found", query="?group=unknown"),
        query="?group=successful",
    )
    m.check(
        "GET /v1/run-evidence",
        lambda b: b["statuses"] == {"cancelled": 1, "completed": 1},
        Failure(422, "invalid_request", query="?day=bad"),
    )
    m.check(
        "GET /v1/rekap-holds",
        lambda b: (b["enabled"], b["operators"]) == (False, []),
        LIMIT,
    )


def recovery(m: Matrix, db: Fixture, root: Path) -> None:
    switched = m.spec.keys() != m.default
    config = db.config
    destination = (config.host, config.port, config.name, "OPERATOR_1", OP)
    with closing(QuotaJournal(db.journal, destination, OP)) as journal:
        journal.begin(number(5), START, str(items_path(root, REPORT, OP)))
        assert journal.active_id
        m.ids["event_id"] = journal.active_id
    m.check(
        "GET /v1/recovery/events",
        lambda b: b["has_outstanding"] is True and b["correction_enabled"] is switched,
        AUTH,
    )
    absent = Failure(404, "recovery_event_not_found", missing="event_id")
    m.check(
        "GET /v1/recovery/events/{event_id}",
        lambda b: b["operator_id"] == OP and b["actions_enabled"] is switched,
        absent,
    )
    m.check(
        "GET /v1/recovery/events/{event_id}/customer-number",
        lambda b: b["customer_number"] == number(5),
        absent,
    )


def db2_preview(m: Matrix, db: Fixture) -> None:
    def new_customer(index: int) -> None:
        with db.admin.transaction() as cur:
            cur.execute(
                'INSERT INTO public."OPERATOR_1" ("NIK", "OPERATOR", "UPDATED_TIME") '
                "VALUES (%s, 'Example 1', '2026-12-01')",
                (NUMBER_BASE + index,),
            )

    new_customer(2)
    m.check(
        "GET /v1/operators/{operator_id}/db2-preview",
        lambda b: (
            [(row["nik"][-4:], row["position"], row["reason"]) for row in b["rows"]]
            == [("0002", 1, "New customer"), ("0001", None, BOTH)]
        ),
        Failure(422, "outside_inputs_required", "?area=outside"),
        switch=DB2,
    )
    m.check(
        "POST /v1/operators/{operator_id}/db2-preview/manual-comparison",
        lambda b: (
            (b["manual_entries"], b["shared"], b["exact_match"]) == (2, 1, False)
            and b["manual_only_reasons"] == [{"reason": BOTH, "count": 1}]
        ),
        Failure(
            422,
            "invalid_customer_number",
            data={"customer_numbers": f"{NUMBER_BASE + 2},x{NUMBER_BASE + 1}"},
        ),
        data={"customer_numbers": f"{NUMBER_BASE + 2},{NUMBER_BASE + 1}"},
        switch=DB2,
    )
    opened = m.check(
        "POST /v1/operators/{operator_id}/db2-preview/day-comparisons",
        lambda b: b["eligible_count"] == 1,
        Failure(409, "comparison_open"),
        data={},
        switch=DB2,
        status=201,
    )
    m.ids["comparison_id"] = opened["comparison_id"]
    new_customer(3)
    absent = Failure(404, "comparison_not_found")
    m.check(
        "POST /v1/db2-preview/day-comparisons/{comparison_id}/close",
        lambda b: (
            (b["eligible_before"], b["eligible_after"], b["added"], b["removed"])
            == (1, 2, 1, 0)
        ),
        absent,  # the same comparison again
        switch=DB2,
    )
    reopen = Call(
        "POST /v1/operators/{operator_id}/db2-preview/day-comparisons", {}, {}, ""
    )
    m.ids["comparison_id"] = m.send(m.clients.main, reopen).json()["comparison_id"]
    m.check(
        "DELETE /v1/db2-preview/day-comparisons/{comparison_id}",
        lambda b: b == b"",
        absent,
        switch=DB2,
        status=204,
    )


def diagnostics(m: Matrix) -> None:
    fixed = {"level": "INFO", "origin": "fixed"}
    m.check(
        "GET /v1/diagnostics/logging",
        lambda b: (
            b
            == {
                "source": "api_process_configuration",
                "run_logs": {
                    "console": {"level": "WARNING", "origin": "configured"},
                    "files": {"level": None, "origin": "unrecognized"},
                },
                "api_server": fixed,
                "launcher_output": fixed,
            }
        ),
        AUTH,  # it takes no input and reads no database
        switch=DIAGNOSTICS,
    )


def standalone_runs(m: Matrix, db: Fixture, root: Path) -> None:
    # The list counts back from today, so these folders cannot have a fixed date.
    own, linked = (f"{date.today():%Y%m%d}_0{hour}0000_beef" for hour in (8, 9))
    write_report(root, own)
    write_report(root, linked)
    with db.admin.transaction() as cur:
        cur.execute(
            "UPDATE taskbot_app.run SET report_run_id=%s WHERE status='cancelled'",
            (linked,),
        )
        assert cur.rowcount == 1
    m.check(
        "GET /v1/standalone-runs",
        lambda b: (
            b["folders_examined"] == 2
            and [(row["report_run_id"], row["completed"]) for row in b["rows"]]
            == [(own, 1)]
        ),
        Failure(422, "invalid_request", "?days=93"),
        switch=STANDALONE,
    )
    m.ids["report_run_id"] = own
    m.check(
        "GET /v1/standalone-runs/{report_run_id}",
        lambda b: (b["run_id"], b["completed"]) == (own, 1),
        Failure(404, "run_not_found", ids={"report_run_id": linked}),
        switch=STANDALONE,
    )


def held_sales(db: Fixture, root: Path) -> list[str]:
    """Four sales of the second operator: one recorded, then three without an answer."""
    destination = (db.config.host, db.config.port, db.config.name, "OPERATOR_2", SECOND)
    source = str(items_path(root, REPORT, SECOND))
    events = []
    with closing(
        QuotaJournal(db.journal, destination, SECOND, allow_deferrals=True)
    ) as journal:
        for index in range(6, 10):
            journal.begin(number(index), START, source)
            assert journal.active_id
            events.append(journal.active_id)
            if index > 6:
                journal.defer(journal.active_id)
                continue
            row = {"nik": number(index), "operator_id": SECOND, "status": "completed"}
            journal.stage({**row, "finished_at": RECEIPT}, source)
    return events


def recovery_actions(m: Matrix, db: Fixture, root: Path) -> None:
    first = m.ids["event_id"]  # the default group's sale, of the other operator
    recorded, sold, not_sold, corrected = held_sales(db, root)
    keys = [str(UUID(int=index)) for index in range(1, 5)]
    sale = {"operator_id": SECOND, "expected_state": "needs_receipt_check"}
    m.ids["event_id"] = sold
    m.check(
        "POST /v1/recovery/events/{event_id}/confirmed",
        lambda b: b == {"job_id": keys[0], "status": "queued"},
        Failure(409, "conflict", data={**sale, "receipt_time": START}),
        # A receipt from before the attempt, and another operator's sale.
        before=(
            Failure(
                409,
                "conflict",
                data={**sale, "receipt_time": "2026-11-28T08:59:59+07:00"},
            ),
            Failure(
                409,
                "conflict",
                data={**sale, "receipt_time": RECEIPT, "operator_id": OP},
            ),
        ),
        data={**sale, "receipt_time": RECEIPT},
        key=keys[0],
        switch=RECOVERY,
        status=202,
    )
    m.ids["job_id"] = keys[0]
    m.check(
        "GET /v1/recovery/jobs/{job_id}",
        lambda b: b == {"job_id": keys[0], "status": "queued"},
        Failure(404, "not_found", missing="job_id"),
        switch=RECOVERY,
    )
    m.ids["event_id"] = not_sold
    m.check(
        "POST /v1/recovery/events/{event_id}/no-sale",
        lambda b: b == {"job_id": keys[1], "status": "queued"},
        # The manual correction switch replaces this route by its reviewed one.
        Failure(409, "correction_required"),
        client=m.clients.without[MANUAL],
        data={**sale, "decision": "no_sale"},
        key=keys[1],
        switch=RECOVERY,
        status=202,
    )
    m.ids["event_id"] = recorded
    delivery = {"operator_id": SECOND, "expected_state": "pending_delivery"}
    m.check(
        "POST /v1/recovery/events/{event_id}/drain",
        lambda b: b == {"job_id": keys[2], "status": "queued"},
        Failure(409, "conflict", data={**delivery, "operator_id": OP}),
        before=(
            Failure(409, "conflict", data={**delivery, "expected_state": "confirmed"}),
        ),
        data=delivery,
        key=keys[2],
        switch=RECOVERY,
        status=202,
    )
    refusals = {
        first: None,
        recorded: "pending_delivery",
        sold: "correction_in_progress",
        not_sold: "correction_in_progress",
        corrected: None,
    }
    manual_correction(m, corrected, keys[3], refusals)
    # The worker reads its orders from these two tables, so they are what a request does.
    with db.admin.transaction() as cur:
        cur.execute(
            "SELECT job_id::text, event_id::text, operator_id, action, expected_state, "
            "receipt_time, status FROM taskbot_app.recovery_job ORDER BY job_id"
        )
        asked, delivered = "needs_receipt_check", "pending_delivery"
        receipt = datetime.fromisoformat(RECEIPT)
        assert cur.fetchall() == [
            (keys[0], sold, SECOND, "confirmed", asked, receipt, "queued"),
            (keys[1], not_sold, SECOND, "no-sale", asked, None, "queued"),
            (keys[2], recorded, SECOND, "drain", delivered, None, "queued"),
            (keys[3], corrected, SECOND, "no-sale", asked, None, "cancelled"),
        ]
        cur.execute(
            "SELECT job_id::text, event_id::text, operator_id, decision, checks, source, "
            "result_code FROM taskbot_app.recovery_correction"
        )
        assert cur.fetchall() == [
            (keys[3], corrected, SECOND, "no_sale", CHECKS, "api", "cancelled")
        ]


def manual_correction(
    m: Matrix, event: str, key: str, refusals: dict[str, str | None]
) -> None:
    m.ids["event_id"] = event
    m.check(
        "GET /v1/recovery/corrections",
        lambda b: (
            {i["event_id"]: i["actions"]["no_sale"]["refusal"] for i in b["items"]}
            == refusals
        ),
        LIMIT,
        switch=MANUAL,
    )
    preview = m.check(
        "GET /v1/recovery/events/{event_id}/correction-preview",
        lambda b: (
            b["candidate"]["event_id"] == event
            and sorted(b["required_checks"]) == CHECKS
        ),
        Failure(404, "recovery_event_not_found", missing="event_id"),
        switch=MANUAL,
    )
    assert m.headers["etag"] == f'"{preview["fingerprint"]}"'
    body = {"decision": "no_sale", "checks": CHECKS}
    m.check(
        "POST /v1/recovery/events/{event_id}/corrections",
        lambda b: (b["job_id"], b["event_id"], b["status"]) == (key, event, "queued"),
        Failure(409, "idempotency_key_reused", data={**body, "source": "gui"}),
        before=(
            Failure(428, "precondition_required", if_match=""),
            Failure(412, "evidence_changed", if_match="0" * 64),
            Failure(422, "checks_incomplete", data={**body, "checks": CHECKS[1:]}),
        ),
        data=body,
        if_match=preview["fingerprint"],
        key=key,
        switch=MANUAL,
        status=202,
    )
    m.check(
        "GET /v1/recovery/corrections/jobs",
        lambda b: [(job["job_id"], job["status"]) for job in b] == [(key, "queued")],
        Failure(422, "invalid_request", "?event_id=bad"),
        query=f"?event_id={event}",
        switch=MANUAL,
    )
    m.ids["job_id"] = key
    m.check(
        "GET /v1/recovery/corrections/jobs/{job_id}",
        lambda b: (b["event_id"], b["result_code"]) == (event, None),
        Failure(404, "not_found", missing="job_id"),
        switch=MANUAL,
    )
    m.check(
        "POST /v1/recovery/corrections/jobs/{job_id}/cancel",
        lambda b: (b["status"], b["result_code"]) == ("cancelled", "cancelled"),
        Failure(409, "not_cancellable"),  # the same job again
        switch=MANUAL,
    )


def database_maintenance(m: Matrix, db: Fixture, root: Path) -> None:
    masked, full = m.ids["run_id"], str(UUID(int=11))
    row = {
        "run_id": SYNCED,
        "operator_id": OP,
        "nik": number(9),
        "status": "completed",
        "started_at": START,
        "finished_at": RECEIPT,
    }
    path = items_path(root, SYNCED, OP)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    summary = json.dumps({"run_id": SYNCED, "operator_id": OP, "counts": {}})
    path.with_name("summary.json").write_text(summary, encoding="utf-8")
    with db.admin.transaction() as cur:
        cur.execute(
            "INSERT INTO taskbot_app.run (run_id, operator_id, source, idempotency_key, "
            "request_digest, status, report_run_id, area) VALUES (%s, %s, "
            "'database_queue', 'matrix-synced', %s, 'completed', %s, 'inside')",
            (full, OP, bytes(32), SYNCED),
        )
    confirmed = {"owner_confirmed": True}
    elsewhere = Failure(
        422, "invalid_request", data={**confirmed, "table": "OPERATOR_2"}
    )
    initialized = m.check(
        "POST /v1/database/init",
        lambda b: (b["kind"], b["status"]) == ("database_init", "queued"),
        elsewhere,
        before=(Failure(422, "invalid_request", data={"owner_confirmed": False}),),
        data=confirmed,
        key="matrix-init",
        switch=MAINTENANCE,
        status=202,
    )
    m.ids["run_id"] = full
    synced = m.check(
        "POST /v1/runs/{run_id}/sync-report",
        lambda b: (
            (b["run_id"], b["report_run_id"], b["operator_table"], b["status"])
            == (full, SYNCED, "OPERATOR_1", "queued")
        ),
        Failure(409, "idempotency_key_reused", ids={"run_id": masked}),
        before=(
            elsewhere,
            Failure(404, "run_not_found", missing="run_id"),
            Failure(409, "report_masked", ids={"run_id": masked}),
        ),
        data=confirmed,
        key="matrix-sync",
        switch=MAINTENANCE,
        status=202,
    )
    m.ids["job_id"] = initialized["job_id"]
    absent = Failure(404, "maintenance_job_not_found", missing="job_id")
    m.check(
        "GET /v1/maintenance/jobs/{job_id}",
        lambda b: b == initialized,
        absent,
        switch=MAINTENANCE,
    )
    m.ids["job_id"] = synced["job_id"]
    m.check(
        "POST /v1/maintenance/jobs/{job_id}/cancel",
        lambda b: (b["job_id"], b["status"]) == (synced["job_id"], "cancelled"),
        absent,
        switch=MAINTENANCE,
    )
    with db.admin.transaction() as cur:
        cur.execute(
            "SELECT kind, operator_id, run_id::text, state "
            "FROM taskbot_app.maintenance_job ORDER BY kind"
        )
        assert cur.fetchall() == [
            ("database_init", None, None, "queued"),
            ("report_sync", OP, full, "cancelled"),
        ]


def owner_actions(m: Matrix, db: Fixture) -> None:
    capture = {"action": "rekap_capture", "operator_id": OP, "day": "2026-12-06"}
    opened = m.check(
        "POST /v1/owner-actions/challenges",
        lambda b: b["confirmation_text"] == f"capture {OP} 2026-12-06",
        Failure(404, "operator_not_found", data={**capture, "operator_id": "absent"}),
        before=(Failure(422, "invalid_day", data={**capture, "day": None}),),
        data=capture,
        switch=OWNER,
        status=201,
    )
    m.ids["challenge_id"] = opened["challenge_id"]
    m.check(
        "POST /v1/owner-actions/challenges/{challenge_id}/close",
        lambda b: b == {"job_id": None},
        Failure(422, "invalid_request", data={"action": "report_sync"}),
        data={"action": "rekap_capture"},
        key="matrix-capture",
        switch=OWNER,
    )
    with db.admin.transaction() as cur:  # Both alone start and store nothing.
        cur.execute(
            "SELECT (SELECT count(*) FROM taskbot_app.owner_action_attempt), "
            "(SELECT count(*) FROM taskbot_app.maintenance_job "
            "WHERE kind IN ('session_export', 'rekap_capture'))"
        )
        assert cur.fetchone() == (0, 0)


def session_exports(m: Matrix) -> None:
    asked = m.send(
        m.clients.main,
        Call(
            "POST /v1/owner-actions/challenges",
            {},
            {"action": "session_export", "operator_id": OP},
            "",
        ),
    ).json()
    answer = {
        "challenge_id": asked["challenge_id"],
        "confirmation_text": asked["confirmation_text"],
        "owner_passphrase": PASSPHRASE,
    }
    # The refusals before the success must not use up the challenge.
    queued = m.check(
        "POST /v1/operators/{operator_id}/session-exports",
        lambda b: (
            (b["operator_id"], b["state"], b["export_name"]) == (OP, "queued", None)
        ),
        Failure(
            409, "idempotency_key_reused", data={**answer, "challenge_id": MISSING}
        ),
        before=(
            Failure(422, "invalid_request", data={**answer, "folder": "C:/"}),
            Failure(404, "operator_not_found", missing="operator_id"),
        ),
        data=answer,
        key="matrix-export",
        switch=EXPORT,
        status=202,
    )
    m.ids["job_id"] = queued["job_id"]
    m.check(
        "GET /v1/session-exports/jobs/{job_id}",
        lambda b: b == queued,
        Failure(404, "maintenance_job_not_found", missing="job_id"),
        switch=EXPORT,
    )
    exports, made = SessionExports.local(), datetime.now().astimezone()
    with exports.draft(OP, made) as draft:
        (draft.folder / "operator-01").mkdir()
        for name in FILES:
            (draft.folder / "operator-01" / name).write_text("synthetic")
        exports.record(OP, made, dict.fromkeys(COUNTS, 1))
        draft.publish()
    (listed,) = m.check(
        "GET /v1/session-exports",
        lambda b: b["exports"][0]["files"] == list(FILES),
        AUTH,
        switch=EXPORT,
    )["exports"]
    m.ids["export_name"] = listed["export_name"]
    m.check(
        "DELETE /v1/session-exports/{export_name}",
        lambda b: b == b"" and not draft.folder.exists(),
        Failure(404, "session_export_not_found"),
        before=(
            Failure(
                404,
                "session_export_not_found",
                ids={"export_name": f"{OP}.20200101-000000"},
            ),
            Failure(422, "invalid_request", ids={"export_name": "..%5C.."}),
        ),
        switch=EXPORT,
        status=204,
    )


def rekap_captures(m: Matrix, db: Fixture) -> None:
    day = (datetime.now(WIB) - timedelta(days=1)).date().isoformat()
    asked = m.send(
        m.clients.main,
        Call(
            "POST /v1/owner-actions/challenges",
            {},
            {"action": "rekap_capture", "operator_id": OP, "day": day},
            "",
        ),
    ).json()
    answer = {
        "day": day,
        "challenge_id": asked["challenge_id"],
        "confirmation_text": asked["confirmation_text"],
        "owner_passphrase": PASSPHRASE,
    }
    call = Call(
        "POST /v1/operators/{operator_id}/rekap-captures",
        {"Idempotency-Key": "matrix-rekap"},
        answer,
        "",
    )
    # The export of `session_exports` still waits, and only one login may.
    busy = m.send(m.clients.main, call)
    assert (busy.status, busy.json()["error"]["code"]) == (409, "shop_login_busy")
    with db.admin.transaction() as cur:
        cur.execute(
            "UPDATE taskbot_app.maintenance_job SET state = 'cancelled', "
            "result_code = 'cancelled', finished_at = clock_timestamp() WHERE kind = 'session_export'"
        )
    # The refusals before the success must not use up the challenge. No worker runs here,
    # so nobody takes a searched number, and no refusal may say it.
    searched = {**answer, "search": str(NUMBER_BASE + 1)}
    alone = m.send(m.clients.main, replace(call, data=searched))
    assert (alone.status, alone.json()["error"]["code"]) == (
        503,
        "rekap_search_unavailable",
    )
    assert searched["search"] not in alone.text()
    queued = m.check(
        "POST /v1/operators/{operator_id}/rekap-captures",
        lambda b: (
            (b["operator_id"], b["day"], b["search"], b["state"], b["capture_name"])
            == (OP, day, False, "queued", None)
        ),
        Failure(409, "idempotency_key_reused", data=searched),
        before=(
            Failure(422, "invalid_request", data={**answer, "folder": "C:/"}),
            Failure(422, "invalid_request", data={**answer, "search": "9900"}),
            Failure(422, "invalid_day", data={**answer, "day": "2020-01-01"}),
            Failure(404, "operator_not_found", missing="operator_id"),
        ),
        data=answer,
        key="matrix-rekap",
        switch=CAPTURE,
        status=202,
    )
    m.ids["job_id"] = queued["job_id"]
    m.check(
        "GET /v1/rekap-captures/jobs/{job_id}",
        lambda b: b == queued,
        Failure(404, "maintenance_job_not_found", missing="job_id"),
        switch=CAPTURE,
    )


def prepare(db: Fixture, root: Path, *, switched: bool = False) -> ControllerContext:
    config = db.config
    with db.api.transaction() as cur:
        cur.execute("SELECT current_user")
        api_role = cur.fetchone()[0]
    with closing(db.admin.connect()) as connection, connection.cursor() as cur:
        connection.autocommit = True
        for name in ("007-rekap-settlement.sql", "008-recovery-actions.sql"):
            cur.execute((MIGRATIONS / name).read_text(encoding="utf-8"))
        roles = (api_role, config.user)
        if switched:
            cur.execute(
                (MIGRATIONS / "009-recovery-correction.sql").read_text(encoding="utf-8")
            )
            cur.execute("SELECT taskbot_app.grant_correction_access(%s,%s)", roles)
            cur.execute(
                (MIGRATIONS / "011-maintenance-jobs.sql").read_text(encoding="utf-8")
            )
            cur.execute("SELECT taskbot_app.grant_maintenance_access(%s,%s)", roles)
            cur.execute(
                (MIGRATIONS / "012-owner-action.sql").read_text(encoding="utf-8")
            )
            cur.execute("SELECT taskbot_app.grant_owner_action_access(%s)", (api_role,))
        cur.execute("SELECT taskbot_app.grant_rekap_settlement_access(%s,%s)", roles)
        cur.execute("SELECT taskbot_app.grant_recovery_access(%s,%s)", roles)
        cur.execute(
            (MIGRATIONS / "010-customer-month-history.sql").read_text(encoding="utf-8")
        )
        assert db.api.preview_database is not None
        cur.execute(
            "SELECT public.taskbot_grant_month_history(%s,%s,%s)",
            (db.api.preview_database.user, *roles),
        )
        cur.execute(
            "UPDATE public.taskbot_month_recording SET started_at = %s", (month(8),)
        )
        for back in (3, 2, 1):
            cur.execute(
                "INSERT INTO public.taskbot_customer_months "
                "(customer_number, month_start, operator_table, limit_reached) "
                "VALUES (%s, %s, 'OPERATOR_1', true)",
                (NUMBER_BASE + 1, month(back, 1).date()),
            )
    seed(db.admin, 1)
    return replace(
        db.api,
        cipher=CredentialCipher(generate_key()),
        reports_root=root,
        recovery_journals=JournalLocation(
            db.journal, config.host, config.port, config.name
        ),
    )


@contextmanager
def clients(
    playwright: Playwright, context: ControllerContext, environ: dict[str, str]
) -> Iterator[Clients]:
    # Simulate a lost connection without stopping the shared server.
    closed = context.database.connect()
    closed.close()
    unavailable = replace(context, database=AppDatabase(lambda: closed))
    with ExitStack() as stack:

        def serve(
            switches: dict[str, str], served_by: ControllerContext = context
        ) -> str:
            return stack.enter_context(_Server(served_by, environ=switches))

        def client(url: str, **token: None) -> APIRequestContext:
            return stack.enter_context(_client(playwright, url, **token))

        main = serve(environ)
        yield Clients(
            client(main),
            client(main, token=None),
            client(serve(environ, unavailable)),
            {
                switch: client(
                    serve(
                        {
                            name: value
                            for name, value in environ.items()
                            if name != switch and switch not in NEEDS.get(name, {})
                        }
                    )
                )
                for switch in OPTIONAL_SWITCHES
                if switch in environ
            },
        )


def default_operations(m: Matrix, db: Fixture, root: Path) -> None:
    settings_and_operators(m)
    deduplication(m)
    batches_and_runs(m)
    reports(m, db, root)
    recovery(m, db, root)


# Both matrices read today's runs, and a day comparison ends with its WIB day.
@pytest.mark.usefixtures("away_from_midnight")
def test_default_operation_matrix(
    database: Fixture,  # noqa: F811 - pytest fixture
    playwright: Playwright,
    tmp_path: Path,
) -> None:
    root = tmp_path / "reports"
    with clients(playwright, prepare(database, root), {}) as api:
        matrix = Matrix(api)
        try:
            default_operations(matrix, database, root)
        finally:
            matrix.report(tmp_path / "operation-matrix.json")
        require_coverage(matrix.spec.keys(), matrix.rows.keys())


@pytest.mark.usefixtures("away_from_midnight")
def test_switched_operation_matrix(
    database: Fixture,  # noqa: F811 - pytest fixture
    playwright: Playwright,
    tmp_path: Path,
) -> None:
    """All switches on: the default operations answer the same, and 30 more exist."""
    root = tmp_path / "reports"
    levels = {"LOG_LEVEL": "warning", "LOG_FILE_LEVEL": "synthetic-value"}
    context = prepare(database, root, switched=True)
    switches = {**all_switches_on(), **levels, OWNER: create(PASSPHRASE)}
    with clients(playwright, context, switches) as api:
        matrix = Matrix(api, SWITCHED_SPEC)
        try:
            default_operations(matrix, database, root)
            db2_preview(matrix, database)
            diagnostics(matrix)
            standalone_runs(matrix, database, root)
            database_maintenance(matrix, database, root)
            owner_actions(matrix, database)
            session_exports(matrix)
            rekap_captures(matrix, database)
            recovery_actions(matrix, database, root)
        finally:
            matrix.report(tmp_path / "operation-matrix.json")
        require_coverage(matrix.spec.keys(), matrix.rows.keys())
