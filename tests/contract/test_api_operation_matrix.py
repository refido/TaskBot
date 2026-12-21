"""Default OpenAPI matrix over loopback HTTP and disposable PostgreSQL (#19)."""

import json
from collections.abc import Callable
from collections.abc import Set as AbstractSet
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from playwright.sync_api import APIRequestContext, Playwright
from test_api_http import _client, _Server, number
from test_deduplication_postgres import (
    MIGRATIONS,
    ROOT,
    Fixture,
    database,  # noqa: F401 - pytest fixture
    seed,
)

from src.controllers import ControllerContext
from src.controllers.runs import items_path
from src.database.app_store.connection import AppDatabase
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.shared.credential_cipher import CredentialCipher, generate_key

SPEC = ROOT / "docs/api/openapi.json"
METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
MISSING = str(UUID(int=0))
OP = "operator_01"
REPORT = "20261128_090000_beef"
START = "2026-11-28T09:00:00+07:00"


def operations(spec: dict[str, Any]) -> dict[str, set[str]]:
    return {
        f"{method.upper()} {path}": set(operation["responses"])
        for path, item in spec["paths"].items()
        for method, operation in item.items()
        if method in METHODS
    }


def require_coverage(expected: AbstractSet[str], checked: AbstractSet[str]) -> None:
    assert expected == checked, expected ^ checked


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


AUTH = Failure(401, "unauthorized")
LIMIT = Failure(422, "invalid_request", "?limit=0")


class Matrix:
    def __init__(
        self,
        client: APIRequestContext,
        anonymous: APIRequestContext,
        offline: APIRequestContext,
    ) -> None:
        self.spec = operations(json.loads(SPEC.read_text(encoding="utf-8")))
        self.client = client
        self.anonymous = anonymous
        self.offline = offline
        self.ids = {"operator_id": OP}
        self.rows: dict[str, dict[str, Any]] = {}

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
    ) -> Any:
        method, path = operation.split()
        assert operation not in self.rows
        assert str(status) in self.spec[operation]
        headers = {"Idempotency-Key": key} if key else {}
        if path == "/v1/settings" and method == "PATCH":
            headers["If-Match"] = '"1"'
        url = path.format_map(self.ids)
        response = self.client.fetch(
            url + query, method=method, headers=headers, data=data
        )
        assert response.status == status, (operation, response.status)
        body = response.json() if status != 204 else response.body()
        assert valid(body), operation

        client = self.client
        if failure.status == 401:
            client = self.anonymous
        elif failure.status == 503:
            client = self.offline
        if failure.missing:
            value = "absent" if failure.missing == "operator_id" else MISSING
            url = path.format_map({**self.ids, failure.missing: value})
        error = client.fetch(
            url + (failure.query or query),
            method=method,
            headers=headers,
            data=data if failure.data is None else failure.data,
        )
        assert error.status == failure.status, (operation, error.status)
        code = error.json()["error"]["code"]
        assert code == failure.code, (operation, code)
        self.rows[operation] = {
            "success": response.status,
            "error": error.status,
            "code": code,
        }
        return body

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
        lambda b: "eligible_count" in b,
        LIMIT,
    )
    m.check("GET /v1/operators/{operator_id}/daily", lambda b: "rows" in b, LIMIT)
    m.check(
        "POST /v1/customers/search",
        lambda b: b["total"] == 2,
        Failure(422, "invalid_request", data={"operator_ids": []}),
        data={},
    )
    m.check("GET /v1/customers/status-counts", lambda b: bool(b["groups"]), AUTH)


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


def reports(m: Matrix, db: Fixture, root: Path) -> None:
    path = items_path(root, REPORT, OP)
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {"nik": "999900****000003", "operator_id": OP, "status": "completed"}
        )
        + "\n",
        encoding="utf-8",
    )
    meta = {
        "run_id": REPORT,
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
                "counts": {"total": 1, "completed": 1},
                "total_niks": 1,
                "nik_lists": {"successful": ["999900****000003"]},
            }
        ),
        encoding="utf-8",
    )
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
        lambda b: b["run_id"] == m.ids["run_id"],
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
        lambda b: "runs" in b,
        Failure(422, "invalid_request", query="?day=bad"),
    )
    m.check("GET /v1/rekap-holds", lambda b: "operators" in b, LIMIT)


def recovery(m: Matrix, db: Fixture, root: Path) -> None:
    config = db.config
    destination = (config.host, config.port, config.name, "OPERATOR_1", OP)
    with closing(QuotaJournal(db.journal, destination, OP)) as journal:
        journal.begin(number(5), START, str(items_path(root, REPORT, OP)))
        assert journal.active_id
        m.ids["event_id"] = journal.active_id
    m.check("GET /v1/recovery/events", lambda b: b["has_outstanding"] is True, AUTH)
    absent = Failure(404, "recovery_event_not_found", missing="event_id")
    m.check(
        "GET /v1/recovery/events/{event_id}", lambda b: b["operator_id"] == OP, absent
    )
    m.check(
        "GET /v1/recovery/events/{event_id}/customer-number",
        lambda b: b["customer_number"] == number(5),
        absent,
    )


def prepare(db: Fixture, root: Path) -> ControllerContext:
    config = db.config
    with db.api.transaction() as cur:
        cur.execute("SELECT current_user")
        api_role = cur.fetchone()[0]
    with closing(db.admin.connect()) as connection, connection.cursor() as cur:
        connection.autocommit = True
        for name in ("007-rekap-settlement.sql", "008-recovery-actions.sql"):
            cur.execute((MIGRATIONS / name).read_text(encoding="utf-8"))
        roles = (api_role, config.user)
        cur.execute("SELECT taskbot_app.grant_rekap_settlement_access(%s,%s)", roles)
        cur.execute("SELECT taskbot_app.grant_recovery_access(%s,%s)", roles)
    seed(db.admin, 1)
    return replace(
        db.api,
        cipher=CredentialCipher(generate_key()),
        reports_root=root,
        recovery_journals=JournalLocation(
            db.journal, config.host, config.port, config.name
        ),
    )


def test_default_operation_matrix(
    database: Fixture,  # noqa: F811 - pytest fixture
    playwright: Playwright,
    tmp_path: Path,
) -> None:
    root = tmp_path / "reports"
    context = prepare(database, root)
    # Simulate a lost connection without stopping the shared server.
    closed = context.database.connect()
    closed.close()
    unavailable = replace(context, database=AppDatabase(lambda: closed))
    with (
        _Server(context) as url,
        _Server(unavailable) as offline_url,
        _client(playwright, url) as client,
        _client(playwright, url, None) as anonymous,
        _client(playwright, offline_url) as offline,
    ):
        matrix = Matrix(client, anonymous, offline)
        try:
            settings_and_operators(matrix)
            deduplication(matrix)
            batches_and_runs(matrix)
            reports(matrix, database, root)
            recovery(matrix, database, root)
        finally:
            matrix.report(tmp_path / "operation-matrix.json")
        require_coverage(matrix.spec.keys(), matrix.rows.keys())
