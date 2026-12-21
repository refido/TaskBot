"""Rekap settlement for database-queue runs, on a disposable PostgreSQL database (DEC-091).

Opt-in like `test_rekap_settlement_run_postgres.py`, whose world this reuses. The run,
holds, operator table, journal, settlement store, report files, recovery command and the
owner's manual answer are real; only the shop is the synthetic ledger. All customer
numbers are synthetic (9999...).
"""

from __future__ import annotations

import uuid
from contextlib import closing
from datetime import timedelta
from types import SimpleNamespace

import pytest
from test_api_app_store_postgres import add_operator, number
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_rekap_batch_fence_postgres import context  # noqa: F401 - fixture
from test_rekap_settlement_run_postgres import (  # the harness path is set there
    OPERATOR,
    LedgerReader,
    Run,
    World,
    recent_start,
    world,  # noqa: F401 - fixture
    write_run,
)

from scripts import rekap_reconcile as command
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.controllers import ControllerContext, rekap_recovery, run_execution, settings
from src.controllers import runs as run_cases
from src.database.app_store import batch_store, run_store
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import recover_quota


def _start_queue_run(scene: World) -> None:
    """One claimed database-queue run, as the worker prepares it. It has no batch."""
    add_operator(scene.context)
    settings.update_settings(
        scene.context, {"database_queue_enabled": True}, expected_version=1
    )
    queued, _ = run_cases.create_run(
        scene.context,
        OPERATOR,
        source="database_queue",
        batch_id=None,
        max_items=None,
        first_processing_day=False,
        idempotency_key="queue-settled",
    )
    scene.run_id = queued.run_id
    scene.report = Run(scene.root / "reports", recent_start())
    with scene.context.transaction() as cursor:
        claimed = run_store.claim_next(cursor, settings_version=2)
    assert claimed is not None and claimed.run_id == scene.run_id
    assert scene.context.cipher is not None
    # With the switch on the worker prepares it; before DEC-091 it refused here.
    _, prepared = run_execution.prepare_runs(
        scene.context.database, scene.context.cipher, [scene.run_id]
    )
    (scene.prepared,) = prepared
    assert scene.prepared.run.source == "database_queue"
    assert scene.prepared.customer_numbers == ()


def _fenced(scene: World, *indexes: int, queue_rules: bool) -> set[int]:
    numbers = [number(index) for index in indexes]
    fenced = run_execution.held_customer_numbers(
        scene.context.database, numbers, queue_rules=queue_rules
    )
    return {index for index in indexes if number(index) in fenced}


def test_a_queue_run_settles_its_held_sales_in_the_run(
    world: World,  # noqa: F811
) -> None:
    """The hold is rebuilt from the run row, before the run publishes its holds."""
    _start_queue_run(world)
    with closing(world.open()) as syncer:
        world.attempt(syncer, 1, sold=True)
        world.attempt(syncer, 2, sold=False)
        write_run(world.report)
        report = rekap_recovery.StoppedRunReport(world.report.folder)
        settlement = rekap_recovery.run_settlement(
            world.context.database,
            world.prepared.run,
            world.prepared.legacy_table,
            reporter=SimpleNamespace(
                run_dir=str(world.report.folder),
                apply_settlement=report.apply_settlement,
            ),
            syncer=syncer,
        )
        result = settlement.settle(
            LedgerReader(world.ledger), Settings(rereads=0), None
        )
        assert result.state == "settled"
        assert result.verdicts == {"sold": 1, "unverified_hold": 1}
    assert world.holds() == {
        number(1): ("sold", True),
        number(2): ("unverified_hold", False),
    }
    assert world.quota() == [(int(number(1)), 1)]
    status = world.finish(
        {number(1): "completed", number(2): "unverified"},
        {number(1): "sold", number(2): "unverified_hold"},
    )
    assert status == "needs_review"
    # Publishing at the end keeps both decisions; the run has no batch item.
    assert world.holds() == {
        number(1): ("sold", True),
        number(2): ("unverified_hold", False),
    }
    assert world.items() == {}
    with world.context.transaction() as cursor:
        cursor.execute("SELECT DISTINCT batch_id FROM taskbot_app.rekap_hold")
        assert cursor.fetchall() == [(None,)]
    # The queue sells the sold customer again under its own rules; the held one waits.
    assert _fenced(world, 1, 2, queue_rules=True) == {2}
    assert _fenced(world, 1, 2, queue_rules=False) == {1, 2}


@pytest.mark.parametrize("published", [True, False])
def test_the_command_settles_a_stopped_queue_run_once(
    world: World,  # noqa: F811
    published: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Whether the queue run ended and published its holds, or its worker was killed."""
    _start_queue_run(world)
    with closing(world.open()) as syncer:
        world.attempt(syncer, 1, sold=False)
        world.attempt(syncer, 2, sold=True, deferred=False)
    write_run(world.report)
    held = {number(1): "unverified", number(2): "unverified"}
    if published:
        world.finish(held, dict.fromkeys(held, "unverified_hold"))
    else:
        run_execution.link_running_reports(
            world.context.database, [world.run_id], world.report.run_id
        )
        assert run_execution.recover_interrupted_runs(world.context.database) == [
            world.run_id
        ]
    for _ in range(2):
        assert world.reconcile() == command.EXIT_HELD, capsys.readouterr()
        assert world.quota() == [(int(number(2)), 1)]
        # A killed run published nothing: the command records both decisions.
        assert world.holds() == {
            number(1): ("unverified_hold", False),
            number(2): ("sold", True),
        }
    assert number(2) not in capsys.readouterr().out
    assert _fenced(world, 1, 2, queue_rules=True) == {1}


@pytest.mark.parametrize("confirmed", [True, False])
def test_the_owners_answer_settles_a_queue_run_hold(
    world: World,  # noqa: F811
    confirmed: bool,
) -> None:
    """`recover_quota confirmed` or `no-sale` ends the hold of a run without a batch."""
    _start_queue_run(world)
    world.finish({number(1): "unverified"}, {number(1): "unverified_hold"})
    assert _fenced(world, 1, queue_rules=True) == {1}
    with closing(world.open()) as syncer:
        payload = {"api_run_id": str(world.run_id), "nik": number(1)}
        for _ in range(2):  # a replay changes nothing
            syncer.settle_review_batch(payload, source="", confirmed=confirmed)
    outcome = "sold" if confirmed else "not_sold"
    assert world.holds() == {number(1): (outcome, True)}
    assert _fenced(world, 1, queue_rules=True) == set()
    assert _fenced(world, 1, queue_rules=False) == ({1} if confirmed else set())


def test_the_owners_answer_never_overrides_a_settlement(
    world: World,  # noqa: F811
) -> None:
    _start_queue_run(world)
    world.finish({number(1): "unverified"}, {number(1): "unverified_hold"})
    event_id = str(uuid.uuid4())
    run_execution.apply_settlement_effect(
        world.context.database,
        run_id=world.run_id,
        customer_number=number(1),
        event_id=event_id,
        outcome="sold",
    )
    with closing(world.open()) as syncer:
        payload = {"api_run_id": str(world.run_id), "nik": number(1)}
        with pytest.raises(ValueError, match="different settlement"):
            syncer.settle_review_batch(payload, source="", confirmed=False)
        # The same answer waits for the settlement's own acknowledge step.
        syncer.settle_review_batch(payload, source="", confirmed=True)
    assert world.holds() == {number(1): ("sold", False)}
    assert run_execution.acknowledge_settlement_effect(
        world.context.database, event_id=event_id
    )
    assert world.holds() == {number(1): ("sold", True)}


def test_only_a_queue_run_rebuilds_a_hold_without_an_item(
    world: World,  # noqa: F811
    context: ControllerContext,  # noqa: F811
) -> None:
    world.start(1)  # a batch run: its item, not its run row, rebuilds a hold
    with context.transaction() as cursor:
        cursor.execute("DELETE FROM taskbot_app.batch_item")
        for run_id in (world.run_id, uuid.uuid4()):
            with pytest.raises(LookupError):
                batch_store.apply_settlement(
                    cursor,
                    run_id=run_id,
                    customer_number=number(1),
                    event_id=str(uuid.uuid4()),
                    outcome="unverified_hold",
                )


def test_the_queue_fence_sees_only_sales_still_being_decided(
    context: ControllerContext,  # noqa: F811
) -> None:
    add_operator(context)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        batch_store.publish_holds(
            cursor,
            operator_id=OPERATOR,
            run_id=run_id,
            batch_id=None,
            holds={
                number(1): "unverified_hold",
                number(2): "sold",
                number(3): "sold",
                number(4): "not_sold",
                number(5): "not_sold",
            },
        )
        cursor.execute(
            "UPDATE taskbot_app.rekap_hold SET acknowledged_at = now() "
            "WHERE customer_number IN (%s, %s)",
            (number(3), number(5)),
        )
        # An acknowledged no-sale whose status blocks the re-queue (DEC-082).
        cursor.execute(
            'INSERT INTO public."OPERATOR_1" ("NIK", "OPERATOR", '
            '"STATUS_CODE_DESCRIPTION") VALUES (%s, %s, %s)',
            (int(number(5)), "First Operator", "Consumer not registered"),
        )
        numbers = [number(index) for index in range(1, 7)]
        queue = batch_store.held_customer_numbers(cursor, numbers, queue_rules=True)
        default = batch_store.held_customer_numbers(cursor, numbers)
    assert queue == {number(1), number(2), number(4)}
    assert default == {number(1), number(2), number(3), number(4), number(5)}


def test_a_sale_written_after_the_run_started_fences_the_customer(
    world: World,  # noqa: F811
) -> None:
    """A customer chosen before another run sold it is not sold again (DEC-091)."""
    _start_queue_run(world)
    started = world.prepared.run.started_at
    assert started is not None
    with world.context.transaction() as cursor:
        cursor.execute(
            'INSERT INTO public."OPERATOR_1" ("NIK", "OPERATOR", '
            '"LAST_TRANSACTION_TIME") VALUES '
            "(%s, 'First Operator', (%s::timestamptz + interval '1 minute') "
            "AT TIME ZONE 'Asia/Jakarta'), "
            "(%s, 'First Operator', (%s::timestamptz - interval '1 day') "
            "AT TIME ZONE 'Asia/Jakarta')",
            (int(number(1)), started, int(number(2)), started),
        )
    numbers = [number(1), number(2), number(3)]
    database = world.context.database
    fenced = run_execution.held_customer_numbers(
        database, numbers, queue_rules=True, sold_since=started
    )
    assert fenced == {number(1)}
    # Without the run's start only holds count; a later start sees no sale.
    assert run_execution.held_customer_numbers(database, numbers, queue_rules=True) == (
        set()
    )
    later = started + timedelta(minutes=2)
    assert (
        run_execution.held_customer_numbers(
            database, numbers, queue_rules=True, sold_since=later
        )
        == set()
    )
    # Nothing was written: the customers stay in the queue for later days.
    with world.context.transaction() as cursor:
        cursor.execute('SELECT count(*) FROM public."OPERATOR_1"')
        assert cursor.fetchone() == (2,)
    assert world.holds() == {}


@pytest.mark.parametrize(
    ("decided", "answer"), [("sold", "no-sale"), ("not_sold", "confirmed")]
)
def test_an_answer_against_a_decided_settlement_is_refused(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    decided: str,
    answer: str,
) -> None:
    """F775: a specific refusal with exit 1, no traceback and nothing changed."""
    _start_queue_run(world)
    with closing(world.open()) as syncer:
        event_id = world.attempt(syncer, 1, sold=decided == "sold")
        started_at = syncer._require_journal().open_item(event_id)["started_at"]
    world.finish({number(1): "unverified"}, {number(1): "unverified_hold"})
    run_execution.apply_settlement_effect(
        world.context.database,
        run_id=world.run_id,
        customer_number=number(1),
        event_id=event_id,
        outcome=decided,
    )
    monkeypatch.setattr(OperatorDatabaseManager, "from_env", world.manager)
    monkeypatch.setattr(recover_quota, "_prompt_confirmation", lambda _: True)
    argv = [OPERATOR, answer, event_id]
    if answer == "confirmed":
        argv.append(started_at)
    capsys.readouterr()
    with pytest.raises(SystemExit) as stopped:
        recover_quota.main(argv)
    assert stopped.value.code == 1
    output = capsys.readouterr()
    assert recover_quota.SETTLED_REVIEW_REFUSAL in output.err
    assert "Traceback" not in output.err + output.out
    # Nothing changed: the event is still open for review and the hold as decided.
    with closing(world.open()) as syncer:
        journal = syncer._require_journal()
        assert journal.review_event_ids() == (event_id,)
        assert journal.open_item(event_id)["nik"] == number(1)
    assert world.holds() == {number(1): (decided, False)}
    with world.context.transaction() as cursor:
        cursor.execute('SELECT count(*) FROM public."OPERATOR_1"')
        assert cursor.fetchone() == (0,)


def test_an_unchecked_settlement_refuses_the_answer(
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _start_queue_run(world)
    with closing(world.open()) as syncer:
        event_id = world.attempt(syncer, 1, sold=False)
    world.finish({number(1): "unverified"}, {number(1): "unverified_hold"})
    monkeypatch.setattr(OperatorDatabaseManager, "from_env", world.manager)
    monkeypatch.setattr(
        recover_quota.report_syncer.DatabaseReportSyncer,
        "review_settlement_conflict",
        lambda *_, **__: (_ for _ in ()).throw(OSError("synthetic network failure")),
    )
    with pytest.raises(SystemExit) as stopped:
        recover_quota.main([OPERATOR, "no-sale", event_id])
    assert stopped.value.code == 1
    assert "could not be checked" in capsys.readouterr().err
    assert world.holds() == {number(1): ("unverified_hold", False)}


def test_settlement_needs_the_migration_for_a_queue_run_too(
    world: World,  # noqa: F811
) -> None:
    _start_queue_run(world)
    with world.context.transaction() as cursor:
        cursor.execute("DROP TABLE taskbot_app.rekap_hold CASCADE")
    with pytest.raises(RuntimeError, match="007"):
        run_execution.held_customer_numbers(world.context.database, [number(1)])
    # The owner's answer still works without the migration: nothing to settle.
    with closing(world.open()) as syncer:
        syncer.settle_review_batch(
            {"api_run_id": str(world.run_id), "nik": number(1)},
            source="",
            confirmed=True,
        )


def test_a_queue_run_without_holds_records_nothing(
    world: World,  # noqa: F811
) -> None:
    _start_queue_run(world)
    status = world.finish({number(1): "completed"}, {})
    assert status == "needs_review"
    assert world.holds() == {}
    with world.context.transaction() as cursor:
        run = run_store.get_run(cursor, world.run_id)
    assert run is not None and run.batch_id is None
