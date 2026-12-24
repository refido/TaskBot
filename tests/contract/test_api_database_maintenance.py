"""Database maintenance over loopback HTTP: what a client may send and what it sees (P6).

Opt-in like `test_database_maintenance_postgres.py`, which covers the work itself. The
operation matrix covers the token and the switch. All customer numbers are synthetic.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid4

import pytest
from playwright.sync_api import APIRequestContext, APIResponse, Playwright
from test_api_http import _client, _Server, number
from test_database_maintenance_postgres import (
    REPORT,
    SKIP,
    Desk,
    counts,
    database,  # noqa: F401 - fixture
    desk,  # noqa: F401 - fixture
)

from src.controllers.database_maintenance import SWITCH

YES = {"owner_confirmed": True}
INIT = "/v1/database/init"


@dataclass(frozen=True)
class Office:
    desk: Desk
    client: APIRequestContext

    def post(
        self, path: str, data: object = YES, key: str | None = "request-1"
    ) -> APIResponse:
        headers = {"Content-Type": "application/json"}
        if key is not None:
            headers["Idempotency-Key"] = key
        return self.client.post(path, data=json.dumps(data), headers=headers)

    def sync(self, run_id: UUID, **sent: Any) -> APIResponse:
        return self.post(f"/v1/runs/{run_id}/sync-report", **sent)

    def job(self, job_id: str) -> dict[str, Any]:
        response = self.client.get(f"/v1/maintenance/jobs/{job_id}")
        assert response.status == 200, response.text()
        shown: dict[str, Any] = response.json()
        return shown

    def jobs(self) -> int:
        found = self.desk.sql("SELECT count(*) FROM taskbot_app.maintenance_job")
        return int(found[0][0])


@pytest.fixture
def office(
    desk: Desk,  # noqa: F811 - fixture
    playwright: Playwright,
) -> Iterator[Office]:
    with (
        _Server(desk.context, environ={SWITCH: "1"}) as url,
        _client(playwright, url) as client,
    ):
        yield Office(desk, client)


def code(response: APIResponse) -> tuple[int, str]:
    return response.status, response.json()["error"]["code"]


def test_a_synchronization_from_request_to_result(office: Office) -> None:
    run_id = office.desk.run()
    office.desk.write(office.desk.row(1), office.desk.row(2, SKIP))
    asked = office.sync(run_id)
    assert (asked.status, asked.headers["cache-control"]) == (202, "no-store")
    job = asked.json()
    assert (job["status"], job["kind"], job["report"]) == (
        "queued",
        "report_sync",
        None,
    )
    assert (job["operator_id"], job["operator_table"]) == ("operator_01", "OPERATOR_1")
    assert (job["run_id"], job["report_run_id"]) == (str(run_id), REPORT)
    repeated = office.sync(run_id)
    assert (repeated.status, repeated.json()) == (200, job)
    # A second window has its own key. It must not queue the same work twice.
    assert code(office.sync(run_id, key="request-2")) == (
        409,
        "maintenance_in_progress",
    )
    office.desk.work()
    done = office.job(job["job_id"])
    assert (done["status"], done["result_code"]) == ("succeeded", "report_synced")
    assert done["report"] == counts(rows=2, updated=1, sales_added=1)
    assert done["tables"] is None
    # The same key still returns the first result, and never works again.
    assert office.sync(run_id).json() == done
    assert (office.jobs(), office.desk.quota(1)) == (1, 1)
    path = f"/v1/maintenance/jobs/{job['job_id']}/cancel"
    assert code(office.client.post(path)) == (409, "maintenance_job_not_queued")


def test_an_initialization_from_request_to_result(office: Office) -> None:
    office.desk.sql('DROP TABLE public."OPERATOR_2"')
    asked = office.post(INIT)
    assert asked.status == 202
    job = asked.json()
    assert [job[name] for name in ("operator_id", "run_id", "operator_table")] == [
        None,
        None,
        None,
    ]
    office.desk.work()
    done = office.job(job["job_id"])
    assert (done["status"], done["result_code"]) == ("succeeded", "tables_ready")
    assert (done["tables"], done["report"]) == ({"created": 1, "existing": 1}, None)


def test_a_cancelled_request_changes_nothing(office: Office) -> None:
    office.desk.write(office.desk.row(1))
    job = office.sync(office.desk.run()).json()
    path = f"/v1/maintenance/jobs/{job['job_id']}/cancel"
    for _ in range(2):
        cancelled = office.client.post(path)
        assert (cancelled.status, cancelled.json()["status"]) == (200, "cancelled")
        assert cancelled.headers["cache-control"] == "no-store"
    office.desk.work()
    assert office.desk.customer(1) is None


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"owner_confirmed": False},
        {"owner_confirmed": 1},
        {"owner_confirmed": "true"},
        {**YES, "table": "OPERATOR_2"},
        {**YES, "path": "C:/private/items.jsonl"},
        {**YES, "database": "private_name"},
        {**YES, "private_field_9999000000000001": 1},
        [],
        None,
    ],
)
def test_only_the_confirmation_is_accepted(office: Office, body: object) -> None:
    office.desk.write(office.desk.row(1))
    run_id = office.desk.run()
    for refused in (office.post(INIT, body), office.sync(run_id, data=body)):
        assert code(refused) == (422, "invalid_request")
        for private in ("private", "OPERATOR_2", "9999", "table", "database"):
            assert private not in refused.text()
    assert office.jobs() == 0


@pytest.mark.parametrize("key", [None, "short", "k" * 129])
def test_a_request_needs_its_own_key(office: Office, key: str | None) -> None:
    office.desk.write(office.desk.row(1))
    assert code(office.post(INIT, key=key)) == (422, "invalid_request")
    assert code(office.sync(office.desk.run(), key=key)) == (422, "invalid_request")
    assert office.jobs() == 0


def test_a_refusal_says_why_without_private_details(office: Office) -> None:
    one = office.desk
    masked = {**one.row(1), "nik": number(1)[:6] + "****" + number(1)[10:]}
    one.write(masked)
    refused = office.sync(one.run())
    assert code(refused) == (409, "report_masked")
    message = refused.json()["error"]["message"]
    assert "complete" in message
    assert "mask_nik" not in message and "turn" not in message.lower()
    one.path.unlink()
    missing = office.sync(one.run())
    assert code(missing) == (409, "report_missing")
    for shown in (refused.text(), missing.text()):
        assert str(one.root) not in shown and "items.jsonl" not in shown
        assert number(1)[-6:] not in shown
    assert code(office.sync(uuid4())) == (404, "run_not_found")
    one.write(one.row(1))
    run_id = one.run()
    one.run("running", report=None)
    assert code(office.sync(run_id)) == (409, "operator_busy")
    assert office.jobs() == 0


def test_without_the_migration_the_queue_is_unavailable(office: Office) -> None:
    office.desk.sql("DROP TABLE taskbot_app.maintenance_job CASCADE")
    office.desk.write(office.desk.row(1))
    job = f"/v1/maintenance/jobs/{uuid4()}"
    for refused in (
        office.post(INIT),
        office.sync(office.desk.run()),
        office.client.get(job),
        office.client.post(f"{job}/cancel"),
    ):
        assert code(refused) == (503, "maintenance_unavailable")
        assert "011" in refused.json()["error"]["message"]
