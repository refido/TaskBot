"""The owner's manual no-sale correction end to end (manual correction plan, W16).

Loopback HTTP, a disposable PostgreSQL database (`TASKBOT_QUOTA_TEST_DB`), real quota
journals and a synthetic report. Every value is synthetic.
"""

from __future__ import annotations

import json
import os
import uuid
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from test_api_app_store_postgres import _connect, _run_script, number
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_api_http import _client, _Server
from test_rekap_batch_fence_postgres import context  # noqa: F401 - fixture
from test_rekap_settlement_run_postgres import (
    OPERATOR,
    World,
    world,  # noqa: F401 - fixture
    write_run,
)

from src.api.http import recovery_action_routes, recovery_correction_routes
from src.controllers import run_execution
from src.controllers import runs as run_cases
from src.controllers.context import PROJECT_ROOT
from src.controllers.recovery_actions import SWITCH as RECOVERY
from src.controllers.recovery_actions import process_next_recovery
from src.database.app_store import run_store
from src.database.quota_delivery import manual_correction, recovery_reader
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.shared.rekap_settlement_projection import ARTIFACT, MANUAL_SWITCH

MIGRATIONS = PROJECT_ROOT / "db_query" / "migrations"
CHECKS = ["rekap_day_checked", "full_number_searched", "no_row_in_window"]


class Setup:
    """One unverified deferred sale, its report row, batch item and Rekap hold."""

    def __init__(self, world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
        self.database = os.environ["TASKBOT_QUOTA_TEST_DB"]
        _run_script(self.database, MIGRATIONS / "008-recovery-actions.sql")
        _run_script(self.database, MIGRATIONS / "009-recovery-correction.sql")
        monkeypatch.setenv(MANUAL_SWITCH, "1")
        self.world = world
        world.start(1)
        with closing(world.open()) as syncer:
            self.event = world.attempt(syncer, 1, sold=False, deferred=True)
        write_run(world.report)
        world.finish({number(1): "unverified"}, {number(1): "unverified_hold"})
        self.config = world.manager().config
        self.reports = world.root / "reports"
        self.context = replace(
            world.context,
            recovery_journals=JournalLocation(
                world.root / "journal",
                self.config.host,
                self.config.port,
                self.database,
            ),
        )
        self.server = _Server(self.context)
        app = self.server.server.config.app
        assert isinstance(app, FastAPI)
        environ = {RECOVERY: "1", MANUAL_SWITCH: "1"}
        assert recovery_action_routes.install(app, environ)
        assert recovery_correction_routes.install(app, environ)
        self.url = f"/v1/recovery/events/{self.event}"

    def work(self) -> None:
        process_next_recovery(
            self.context.database, self.config, reports_root=self.reports
        )

    def audit(self, job: str) -> dict[str, Any]:
        with self.context.transaction() as cursor:
            cursor.execute(
                "SELECT row_to_json(c)::text FROM taskbot_app.recovery_correction c "
                "WHERE job_id = %s",
                (job,),
            )
            row = cursor.fetchone()
        assert row is not None
        assert number(1) not in row[0]
        return json.loads(row[0])

    def open_event(self) -> bool:
        with closing(self.world.open()) as syncer:
            return syncer._require_journal().event_state(self.event) is not None

    def report_effect(self) -> dict[str, Any] | None:
        path = self.world.report.folder / ARTIFACT
        if not path.exists():
            return None
        effects = json.loads(path.read_text(encoding="utf-8"))
        text = json.dumps(effects)
        assert number(1) not in text
        return effects


def _post(client: Any, url: str, key: str, etag: str | None, checks: list[str]) -> Any:
    headers = {"Idempotency-Key": key}
    if etag is not None:
        headers["If-Match"] = etag
    return client.post(
        url + "/corrections",
        headers=headers,
        data={"decision": "no_sale", "checks": checks, "source": "api"},
    )


@pytest.fixture
def setup(world: World, monkeypatch: pytest.MonkeyPatch) -> Any:  # noqa: F811
    built = Setup(world, monkeypatch)
    yield built
    _run_script(built.database, MIGRATIONS / "009-recovery-correction.undo.sql")
    _run_script(built.database, MIGRATIONS / "008-recovery-actions.undo.sql")


def test_review_confirm_and_apply_a_no_sale(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = str(uuid.uuid4())
    with setup.server as origin, _client(playwright, origin) as client:
        listed = client.get("/v1/recovery/corrections")
        assert listed.status == 200
        assert listed.headers["cache-control"] == "no-store"
        assert number(1) not in listed.text()
        (item,) = listed.json()["items"]
        assert item["event_id"] == setup.event
        assert item["last_four_digits"] == number(1)[-4:]
        assert item["actions"]["no_sale"]["refusal"] == "too_recent"
        assert client.get("/v1/recovery/events").json()["correction_enabled"]
        assert client.get(setup.url).json()["correction_enabled"]

        preview = client.get(setup.url + "/correction-preview")
        assert preview.status == 200
        etag = preview.headers["etag"]
        body = preview.json()
        assert etag == f'"{body["fingerprint"]}"'
        assert number(1) not in preview.text()
        assert body["required_checks"] == CHECKS
        assert [change["target"] for change in body["changes"]][:2] == [
            "journal",
            "report",
        ]
        assert body["changes"][1]["after"] == "no_sale/owner_no_sale"

        # 428 without If-Match, 412 with a stale one, 422 for a missing check,
        # 409 while the 60 minutes are not over. Nothing is queued.
        assert _post(client, setup.url, key, None, CHECKS).status == 428
        stale = _post(client, setup.url, key, '"' + "0" * 64 + '"', CHECKS)
        assert stale.status == 412
        assert stale.json()["preview"]["fingerprint"] == body["fingerprint"]
        assert stale.headers["etag"] == etag
        assert _post(client, setup.url, key, etag, CHECKS[:2]).status == 422
        early = _post(client, setup.url, key, etag, CHECKS)
        assert (early.status, early.json()["error"]["code"]) == (409, "too_recent")
        extra = client.post(
            setup.url + "/corrections",
            headers={"Idempotency-Key": key, "If-Match": etag},
            data={"decision": "no_sale", "checks": CHECKS, number(1): True},
        )
        assert extra.status == 422
        assert number(1) not in extra.text()

        monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
        assert client.get(setup.url + "/correction-preview").headers["etag"] == etag
        created = _post(client, setup.url, key, etag, CHECKS)
        assert created.status == 202
        job = created.json()
        assert (job["job_id"], job["status"]) == (key, "queued")
        replay = _post(client, setup.url, key, etag, CHECKS)
        assert (replay.status, replay.json()) == (200, job)
        reused = _post(
            client, setup.url, key, etag, [*CHECKS, "matching_row_explained"]
        )
        assert reused.json()["error"]["code"] == "idempotency_key_reused"
        other = _post(client, setup.url, str(uuid.uuid4()), etag, CHECKS)
        assert other.json()["error"]["code"] == "correction_in_progress"
        legacy = client.post(
            setup.url + "/no-sale",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            data={
                "operator_id": OPERATOR,
                "expected_state": "needs_receipt_check",
                "decision": "no_sale",
            },
        )
        assert legacy.json()["error"]["code"] == "correction_required"

        setup.work()
        done = client.get(f"/v1/recovery/corrections/jobs/{key}").json()
        assert done["status"] == "succeeded"
        assert done["result_code"] == "applied"
        assert done["changes"] == [
            "batch_settled",
            "hold_settled",
            "journal_removed",
            "report_corrected",
        ]
        history = client.get(
            "/v1/recovery/corrections/jobs", params={"event_id": setup.event}
        ).json()
        assert [entry["job_id"] for entry in history] == [key]
        assert client.get(setup.url + "/correction-preview").status == 404
        assert client.get("/v1/recovery/corrections").json()["items"] == []
    audit = setup.audit(key)
    assert audit["preview_fingerprint"] == audit["applied_fingerprint"]
    assert audit["checks"] == sorted(CHECKS)
    assert audit["source"] == "api"
    assert audit["report_run_reference"] == setup.world.report.run_id
    assert not setup.open_event()
    effects = setup.report_effect()
    assert effects is not None and setup.event in json.dumps(effects)
    assert "owner_no_sale" in json.dumps(effects)
    assert setup.world.holds()[number(1)] == ("not_sold", True)
    assert setup.world.quota() == []
    # RB9 (DEC-083): the customer returns to its own batch; the next run submits it.
    assert setup.world.items()[number(1)][0] == "pending"
    queued, _ = run_cases.create_run(
        setup.context,
        OPERATOR,
        source="batch",
        batch_id=setup.world.batch_id,
        max_items=None,
        first_processing_day=False,
        idempotency_key="run-after-correction",
    )
    with setup.context.transaction() as cursor:
        claimed = run_store.claim_next(cursor, settings_version=1)
    assert claimed is not None and claimed.run_id == queued.run_id
    assert setup.context.cipher is not None
    _, prepared = run_execution.prepare_runs(
        setup.context.database, setup.context.cipher, [queued.run_id]
    )
    assert prepared[0].customer_numbers == (number(1),)


def test_changed_evidence_stops_the_worker_before_any_write(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
    key = str(uuid.uuid4())
    with setup.server as origin, _client(playwright, origin) as client:
        etag = client.get(setup.url + "/correction-preview").headers["etag"]
        assert _post(client, setup.url, key, etag, CHECKS).status == 202
    with setup.context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.batch_item SET attempts = attempts + 1 "
            "WHERE customer_number = %s",
            (number(1),),
        )
    setup.work()
    audit = setup.audit(key)
    assert audit["result_code"] == "evidence_changed"
    assert audit["applied_fingerprint"] != audit["preview_fingerprint"]
    assert audit["changes"] == []
    assert setup.open_event()
    assert setup.report_effect() is None


def test_a_journal_that_changed_hands_refuses_the_correction_by_name(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
    key = str(uuid.uuid4())
    with setup.server as origin, _client(playwright, origin) as client:
        etag = client.get(setup.url + "/correction-preview").headers["etag"]
        assert _post(client, setup.url, key, etag, CHECKS).status == 202
    with monkeypatch.context() as patch:
        patch.setattr(recovery_reader, "_expected_owner", lambda *_: False)
        setup.work()
    audit = setup.audit(key)
    assert (audit["result_code"], audit["changes"]) == ("journal_unavailable", [])
    assert setup.open_event()
    assert setup.report_effect() is None


def test_cancel_a_queued_correction_and_the_worker_switch(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    with setup.server as origin, _client(playwright, origin) as client:
        etag = client.get(setup.url + "/correction-preview").headers["etag"]
        assert _post(client, setup.url, first, etag, CHECKS).status == 202
        cancel = client.post(f"/v1/recovery/corrections/jobs/{first}/cancel")
        assert cancel.json()["status"] == "cancelled"
        again = client.post(f"/v1/recovery/corrections/jobs/{first}/cancel")
        assert again.json()["error"]["code"] == "not_cancellable"
        assert (
            client.post(f"/v1/recovery/corrections/jobs/{uuid.uuid4()}/cancel").status
            == 404
        )
        setup.work()
        assert setup.open_event()
        assert _post(client, setup.url, second, etag, CHECKS).status == 202
    # Turned off for the worker after queueing: refused, nothing changed.
    monkeypatch.setenv(MANUAL_SWITCH, "0")
    setup.work()
    assert setup.audit(second)["result_code"] == "switch_off"
    assert setup.audit(first)["result_code"] == "cancelled"
    assert setup.open_event()
    assert setup.report_effect() is None


def test_a_job_running_at_restart_needs_a_check(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
    key = str(uuid.uuid4())
    with setup.server as origin, _client(playwright, origin) as client:
        etag = client.get(setup.url + "/correction-preview").headers["etag"]
        assert _post(client, setup.url, key, etag, CHECKS).status == 202
    with setup.context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.recovery_job SET status = 'running' WHERE job_id = %s",
            (key,),
        )
    setup.work()
    assert setup.audit(key)["result_code"] == "check_required"
    assert setup.open_event()


def test_grants_and_undo(setup: Setup) -> None:
    suffix = uuid.uuid4().hex[:8]
    api, writer = f"w16_api_{suffix}", f"w16_writer_{suffix}"
    with closing(_connect(setup.database)) as connection:
        connection.autocommit = True
        with connection.cursor() as cursor:
            try:
                cursor.execute(f"CREATE ROLE {api} NOLOGIN")
                cursor.execute(f"CREATE ROLE {writer} NOLOGIN")
                cursor.execute(
                    "SELECT taskbot_app.grant_correction_access(%s, %s)", (api, writer)
                )

                def can(role: str, check: str, *args: str) -> bool:
                    cursor.execute(
                        f"SELECT {check}(%s, {', '.join(['%s'] * len(args))})",
                        (role, *args),
                    )
                    row = cursor.fetchone()
                    return bool(row and row[0])

                table = "taskbot_app.recovery_correction"
                assert can(api, "has_column_privilege", table, "checks", "INSERT")
                assert not can(
                    api, "has_column_privilege", table, "result_code", "UPDATE"
                )
                assert not can(
                    api, "has_column_privilege", table, "result_code", "INSERT"
                )
                assert can(
                    writer, "has_column_privilege", table, "result_code", "UPDATE"
                )
                assert not can(
                    writer, "has_column_privilege", table, "checks", "INSERT"
                )
                assert not can(
                    writer, "has_column_privilege", table, "checks", "UPDATE"
                )
                for role in (api, writer):
                    assert not can(role, "has_table_privilege", table, "DELETE")
                    for held in ("taskbot_app.rekap_hold", "taskbot_app.batch_item"):
                        assert not can(role, "has_table_privilege", held, "UPDATE")
                cancel = "taskbot_app.cancel_recovery_correction(uuid)"
                assert can(api, "has_function_privilege", cancel, "EXECUTE")
                assert not can(writer, "has_function_privilege", cancel, "EXECUTE")
            finally:
                for role in (api, writer):
                    cursor.execute(f"DROP OWNED BY {role}")
                    cursor.execute(f"DROP ROLE {role}")
    job = str(uuid.uuid4())
    with setup.context.transaction() as cursor:
        cursor.execute(
            "INSERT INTO taskbot_app.recovery_job (job_id, event_id, operator_id, action, "
            "expected_state, status) VALUES (%s, %s, %s, 'no-sale', "
            "'needs_receipt_check', 'cancelled')",
            (job, setup.event, OPERATOR),
        )
    _run_script(setup.database, MIGRATIONS / "009-recovery-correction.undo.sql")
    with setup.context.transaction() as cursor:
        cursor.execute("SELECT to_regclass('taskbot_app.recovery_correction')")
        assert cursor.fetchone() == (None,)
        cursor.execute(
            "SELECT status FROM taskbot_app.recovery_job WHERE job_id = %s", (job,)
        )
        assert cursor.fetchone() == ("refused",)
    with (
        pytest.raises(Exception, match="recovery_job_status_check"),
        setup.context.transaction() as cursor,
    ):
        cursor.execute(
            "UPDATE taskbot_app.recovery_job SET status = 'cancelled' WHERE job_id = %s",
            (job,),
        )
    # The fixture undoes 009 again; reapply so its teardown finds it.
    _run_script(setup.database, MIGRATIONS / "009-recovery-correction.sql")


# --- Review follow-up: decision-relevant evidence, undo and mixed switches --------------

MATCHED = [*CHECKS, "matching_row_explained"]


def _shadow_match(setup: Setup) -> None:
    """The run's shadow now reports a Rekap row that looks like this sale."""
    (setup.world.report.folder / "rekap-shadow.json").write_text(
        json.dumps(
            {
                "attempts": [
                    {"event_id": setup.event, "verdict": "match", "reason": None}
                ]
            }
        ),
        encoding="utf-8",
    )


def _state(setup: Setup) -> tuple[Any, ...]:
    """Everything a correction may write: batch, hold, quota, report and journal."""
    return (
        setup.world.items(),
        setup.world.holds(),
        setup.world.quota(),
        setup.report_effect(),
        setup.open_event(),
    )


def test_a_new_rekap_match_before_confirmation_returns_a_fresh_preview(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
    key = str(uuid.uuid4())
    with setup.server as origin, _client(playwright, origin) as client:
        preview = client.get(setup.url + "/correction-preview")
        etag = preview.headers["etag"]
        assert preview.json()["required_checks"] == CHECKS
        _shadow_match(setup)
        stale = _post(client, setup.url, key, etag, CHECKS)
        assert stale.status == 412
        fresh = stale.json()["preview"]
        assert fresh["required_checks"] == MATCHED
        assert "rekap_found_match" in fresh["warnings"]
        assert stale.headers["etag"] != etag
        history = client.get(
            "/v1/recovery/corrections/jobs", params={"event_id": setup.event}
        )
        assert history.json() == []
        etag = stale.headers["etag"]
        assert _post(client, setup.url, key, etag, CHECKS).status == 422
        assert _post(client, setup.url, key, etag, MATCHED).status == 202


def test_a_new_rekap_match_after_confirmation_stops_the_worker_before_any_write(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
    key = str(uuid.uuid4())
    with setup.server as origin, _client(playwright, origin) as client:
        etag = client.get(setup.url + "/correction-preview").headers["etag"]
        assert _post(client, setup.url, key, etag, CHECKS).status == 202
    before = _state(setup)
    _shadow_match(setup)
    setup.work()
    audit = setup.audit(key)
    assert audit["result_code"] == "evidence_changed"
    assert audit["changes"] == []
    assert _state(setup) == before
    assert before[-1] is True  # the journal event is still open


def test_the_worker_checks_the_ticked_checks_again(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
    _shadow_match(setup)
    key = str(uuid.uuid4())
    with setup.server as origin, _client(playwright, origin) as client:
        preview = client.get(setup.url + "/correction-preview")
        assert preview.json()["required_checks"] == MATCHED
        etag = preview.headers["etag"]
        assert _post(client, setup.url, key, etag, MATCHED).status == 202
    # A row changed outside the API: the explanation of the match is gone.
    with setup.context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.recovery_correction SET checks = %s WHERE job_id = %s",
            (CHECKS, key),
        )
    before = _state(setup)
    setup.work()
    assert setup.audit(key)["result_code"] == "checks_incomplete"
    assert _state(setup) == before


def _job_status(setup: Setup, job: str) -> str:
    with setup.context.transaction() as cursor:
        cursor.execute(
            "SELECT status FROM taskbot_app.recovery_job WHERE job_id = %s", (job,)
        )
        row = cursor.fetchone()
    assert row is not None
    return str(row[0])


def test_undoing_009_fails_closed_for_open_corrections(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
    queued, running = str(uuid.uuid4()), str(uuid.uuid4())
    other_event, other_job = str(uuid.uuid4()), str(uuid.uuid4())
    undo = MIGRATIONS / "009-recovery-correction.undo.sql"
    with setup.server as origin, _client(playwright, origin) as client:

        def confirm(key: str) -> None:
            etag = client.get(setup.url + "/correction-preview").headers["etag"]
            assert _post(client, setup.url, key, etag, CHECKS).status == 202

        def nothing_runs(before: tuple[Any, ...]) -> None:
            # With the switch off or on, the worker never applies the correction.
            for value in ("0", "1"):
                monkeypatch.setenv(MANUAL_SWITCH, value)
                setup.work()
                assert _state(setup) == before

        confirm(queued)
        with setup.context.transaction() as cursor:
            # A legacy job of another event is not a correction and stays queued.
            cursor.execute(
                "INSERT INTO taskbot_app.recovery_job (job_id, event_id, operator_id, "
                "action, expected_state) VALUES (%s, %s, %s, 'no-sale', "
                "'needs_receipt_check')",
                (other_job, other_event, OPERATOR),
            )
        before = _state(setup)
        _run_script(setup.database, undo)
        assert _job_status(setup, queued) == "refused"
        assert _job_status(setup, other_job) == "queued"
        with setup.context.transaction() as cursor:
            cursor.execute(
                "DELETE FROM taskbot_app.recovery_job WHERE job_id = %s", (other_job,)
            )
        nothing_runs(before)

        # A correction that was running when the worker stopped needs a check.
        _run_script(setup.database, MIGRATIONS / "009-recovery-correction.sql")
        monkeypatch.setenv(MANUAL_SWITCH, "1")
        confirm(running)
        with setup.context.transaction() as cursor:
            cursor.execute(
                "UPDATE taskbot_app.recovery_job SET status = 'running' "
                "WHERE job_id = %s",
                (running,),
            )
        _run_script(setup.database, undo)
        assert _job_status(setup, running) == "check_required"
        nothing_runs(before)
    # The undo leaves the 008 schema: no audit, no functions, no cancelled status.
    with setup.context.transaction() as cursor:
        cursor.execute(
            "SELECT to_regclass('taskbot_app.recovery_correction'), "
            "to_regprocedure('taskbot_app.cancel_recovery_correction(uuid)'), "
            "to_regprocedure('taskbot_app.grant_correction_access(name,name)'), "
            "pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'recovery_job_status_check'"
        )
        row = cursor.fetchone()
    assert row is not None and row[:3] == (None, None, None)
    assert "cancelled" not in row[3] and "check_required" in row[3]
    # The fixture undoes 009 again; reapply so its teardown finds it.
    _run_script(setup.database, MIGRATIONS / "009-recovery-correction.sql")


def test_a_legacy_no_sale_follows_the_worker_switch(
    setup: Setup, playwright: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mixed switches: the API was started with the switch off, the worker with it on."""
    app = setup.server.server.config.app
    assert isinstance(app, FastAPI)
    app.state.manual_correction = False

    def legacy(client: Any) -> str:
        reply = client.post(
            setup.url + "/no-sale",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            data={
                "operator_id": OPERATOR,
                "expected_state": "needs_receipt_check",
                "decision": "no_sale",
            },
        )
        assert reply.status == 202
        return str(reply.json()["job_id"])

    with setup.server as origin, _client(playwright, origin) as client:
        early = legacy(client)
        before = _state(setup)
        setup.work()
        # The worker applies the 60-minute rule to the old route's job too.
        assert client.get(f"/v1/recovery/jobs/{early}").json()["status"] == "refused"
        assert _state(setup) == before
        monkeypatch.setattr(manual_correction, "MIN_WAIT", timedelta(0))
        late = legacy(client)
        setup.work()
        assert client.get(f"/v1/recovery/jobs/{late}").json()["status"] == "succeeded"
    assert not setup.open_event()
    effects = setup.report_effect()
    assert effects is not None and "owner_no_sale" in json.dumps(effects)
