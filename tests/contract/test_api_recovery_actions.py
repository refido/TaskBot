"""Loopback HTTP, disposable PostgreSQL and real recovery journals."""

import os
from contextlib import closing
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from test_api_app_store_postgres import _run_script, number
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_api_http import _client, _Server
from test_rekap_batch_fence_postgres import context  # noqa: F401 - fixture
from test_rekap_settlement_run_postgres import (
    OPERATOR,
    World,
    world,  # noqa: F401 - fixture
    write_run,
)

from scripts import rekap_reconcile as command
from src.api.http.recovery_action_routes import install
from src.controllers.context import PROJECT_ROOT
from src.controllers.recovery_actions import SWITCH, process_next_recovery
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer


@pytest.mark.parametrize(
    ("confirmed", "failure"),
    [(False, None), (True, None), (True, "delivery"), (False, "busy")],
)
def test_owner_decision_replay_and_delivery(
    world: World,  # noqa: F811 - fixture
    playwright,
    confirmed,
    failure,
    monkeypatch,
):
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    folder = PROJECT_ROOT / "db_query" / "migrations"
    _run_script(database, folder / "008-recovery-actions.sql")
    world.start(1)
    with closing(world.open()) as syncer:
        event = world.attempt(syncer, 1, sold=confirmed, deferred=False)
    write_run(world.report)
    world.finish({number(1): "unverified"}, {number(1): "unverified_hold"})
    config = world.manager().config
    ctx = replace(
        world.context,
        recovery_journals=JournalLocation(
            world.root / "journal", config.host, config.port, database
        ),
    )
    server = _Server(ctx)
    app = server.server.config.app
    assert isinstance(app, FastAPI)
    assert install(app, {SWITCH: "1"})
    key = str(uuid4())
    headers = {"Idempotency-Key": key}
    url = f"/v1/recovery/events/{event}"
    action = url + ("/confirmed" if confirmed else "/no-sale")
    body = {"operator_id": OPERATOR, "expected_state": "needs_receipt_check"}
    if confirmed:
        body["receipt_time"] = world.report.sales[0].sold_at.isoformat()
    else:
        body["decision"] = "no_sale"
    with server as origin, _client(playwright, origin) as client:
        assert client.get(url).json()["actions_enabled"]
        assert (
            client.post(
                action, headers=headers, data={**body, "operator_id": "wrong"}
            ).status
            == 409
        )
        if confirmed:
            for bad, status in [
                (world.report.sales[0].sold_at.timestamp(), 422),
                ("2020-01-01T00:00Z", 422),
                ("2020-01-01T00:00:00", 422),
                ("2020-01-01T00:00:00Z", 409),
                ("2099-01-01T00:00:00Z", 409),
            ]:
                assert (
                    client.post(
                        action, headers=headers, data={**body, "receipt_time": bad}
                    ).status
                    == status
                )
        reply = client.post(action, headers=headers, data=body)
        assert reply.status == 202
        assert reply.headers["cache-control"] == "no-store"
        assert reply.json() == {"job_id": key, "status": "queued"}
        assert (
            client.post(
                action, headers=headers, data={**body, "operator_id": "wrong"}
            ).status
            == 409
        )
        assert (
            client.post(
                action, headers={"Idempotency-Key": str(uuid4())}, data=body
            ).status
            == 409
        )
        if failure == "busy":
            with closing(world.open()):
                process_next_recovery(ctx.database, config)
            assert client.get(f"/v1/recovery/jobs/{key}").json()["status"] == "refused"
            assert client.get(url).json()["event"]["state"] == "needs_receipt_check"
            assert world.holds()[number(1)] == ("unverified_hold", False)
            key = str(uuid4())
            headers = {"Idempotency-Key": key}
            assert client.post(action, headers=headers, data=body).status == 202
        if failure == "delivery":

            def interrupt(*args, **kwargs):
                raise OSError("synthetic delivery interruption")

            with monkeypatch.context() as patch:
                patch.setattr(DatabaseReportSyncer, "_sync", interrupt)
                process_next_recovery(ctx.database, config)
            assert (
                client.get(f"/v1/recovery/jobs/{key}").json()["status"]
                == "check_required"
            )
            assert world.quota() == []
            assert client.get(url).json()["event"]["state"] == "pending_delivery"
            assert (
                client.post(
                    url + "/no-sale",
                    headers={"Idempotency-Key": str(uuid4())},
                    data={
                        "operator_id": OPERATOR,
                        "expected_state": "needs_receipt_check",
                        "decision": "no_sale",
                    },
                ).status
                == 409
            )
            headers = {"Idempotency-Key": str(uuid4())}
            action = url + "/drain"
            body = {"operator_id": OPERATOR, "expected_state": "pending_delivery"}
            assert client.post(action, headers=headers, data=body).status == 202
        process_next_recovery(ctx.database, config)
        job_id = headers["Idempotency-Key"]
        job = client.get(f"/v1/recovery/jobs/{job_id}").json()
        assert job == {"job_id": job_id, "status": "succeeded"}
        assert client.post(action, headers=headers, data=body).json() == job
        assert client.get(url).status == 404
    with closing(world.open()) as syncer:
        journal = syncer._require_journal()
        assert journal.event_state(event) is None
        assert (
            journal._db.execute(
                "SELECT job_id FROM recovery_audit WHERE event_id=?", (event,)
            ).fetchone()[0]
            == key
        )
    assert world.holds() == {number(1): ("sold" if confirmed else "not_sold", True)}
    assert len(world.quota()) == int(confirmed)
    _run_script(database, folder / "008-recovery-actions.undo.sql")


def test_two_held_sales_of_one_run_are_decided_one_by_one(
    world: World,  # noqa: F811 - fixture
    capsys: pytest.CaptureFixture[str],
) -> None:
    """F805: the settlement read both sales, matched neither and published two holds.

    Each hold stays open for the owner's own decision. One decision never touches the
    other event, and a decided event is not decided again.
    """
    from uuid import UUID

    from src.controllers.recovery_actions import Decision, apply_decision

    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    folder = PROJECT_ROOT / "db_query" / "migrations"
    _run_script(database, folder / "008-recovery-actions.sql")
    world.start(2)
    with closing(world.open()) as syncer:
        sold = world.attempt(syncer, 1, sold=False)
        not_sold = world.attempt(syncer, 2, sold=False, deferred=False)
    write_run(world.report)
    held = dict.fromkeys((number(1), number(2)), "unverified")
    world.finish(held, dict.fromkeys(held, "unverified_hold"))
    assert world.reconcile() == command.EXIT_HELD, capsys.readouterr()
    assert world.holds() == dict.fromkeys(held, ("unverified_hold", False))
    assert world.quota() == []

    manager = world.manager()
    confirmed = Decision(
        UUID(sold),
        OPERATOR,
        "confirmed",
        "needs_receipt_check",
        world.report.sales[0].sold_at,
    )
    absent = Decision(UUID(not_sold), OPERATOR, "no-sale", "needs_receipt_check", None)
    assert apply_decision(manager, confirmed, uuid4()) == "succeeded"
    assert world.quota() == [(int(number(1)), 1)]
    with closing(world.open()) as syncer:
        journal = syncer._require_journal()
        assert journal.event_state(sold) is None
        assert journal.event_state(not_sold) == 0
    assert world.holds()[number(2)] == ("unverified_hold", False)
    assert apply_decision(manager, confirmed, uuid4()) == "refused"
    assert apply_decision(manager, absent, uuid4()) == "succeeded"
    assert apply_decision(manager, absent, uuid4()) == "refused"
    assert world.quota() == [(int(number(1)), 1)]
    with closing(world.open()) as syncer:
        syncer._require_journal().require_resolved()
    _run_script(database, folder / "008-recovery-actions.undo.sql")


def test_legacy_no_sale_does_not_migrate_or_repeat(world: World):  # noqa: F811 - fixture
    from uuid import UUID

    from src.controllers.recovery_actions import Decision, apply_decision

    world.start(1)
    manager = world.manager()
    with closing(DatabaseReportSyncer()) as syncer:
        journal = syncer.open_journal(OPERATOR, manager)
        journal.begin(number(1), world.report.started.isoformat(), "legacy")
        event = journal.active_id
        assert event
    decision = Decision(UUID(event), OPERATOR, "no-sale", "needs_receipt_check", None)
    assert apply_decision(manager, decision, uuid4()) == "succeeded"
    assert apply_decision(manager, decision, uuid4()) == "refused"
    with closing(DatabaseReportSyncer()) as syncer:
        journal = syncer.open_journal(OPERATOR, manager)
        assert not journal._has_deferral_column
        assert journal.event_state(event) is None
        assert (
            journal._db.execute("SELECT COUNT(*) FROM recovery_audit").fetchone()[0]
            == 1
        )
    assert world.quota() == []
