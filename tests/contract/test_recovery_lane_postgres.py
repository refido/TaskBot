"""Recovery without a login, beside and between runs, on a disposable PostgreSQL database.

Opt-in like `test_rekap_settlement_run_postgres.py`. The supervisor loop, claim, journal,
lease, settlement store, holds, batch and quota tables are real. Only the run's own process
is a stand-in, so no browser opens. All customer numbers are synthetic (9999...).
"""

from __future__ import annotations

import _winapi
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from test_api_app_store_postgres import _run_script, add_operator, number
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_rekap_batch_fence_postgres import context  # noqa: F401 - fixture
from test_rekap_settlement_run_postgres import (
    OPERATOR,
    World,
    world,  # noqa: F401 - fixture
    write_run,
)

from rekap_fixture import DETAIL  # isort: skip - the import above adds its folder

import api_worker
from scripts.rekap_reconcile import EXIT_BUSY, EXIT_HELD
from src.controllers import (
    batches,
    recovery_actions,
    recovery_lane,
    recovery_review,
    run_execution,
    stored_outcomes,
)
from src.controllers import runs as run_cases
from src.controllers.context import PROJECT_ROOT
from src.database.app_store import operator_registry, run_store
from src.database.quota_delivery import quota_journal, recovery_reader, report_syncer
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.database.quota_delivery.rekap_settlement_store import (
    STORE_FILE,
    SettlementStore,
)
from src.shared import environment

OTHER = "operator_02"
MIGRATIONS = PROJECT_ROOT / "db_query" / "migrations"
type Child = Callable[[list[UUID]], None]


@dataclass
class Desk:
    """The owner's side: decisions and queued runs, and a supervisor to serve them."""

    world: World
    stop: Path
    monkeypatch: pytest.MonkeyPatch
    children: list[list[UUID]] = field(default_factory=list)

    @property
    def database(self) -> Any:
        return self.world.context.database

    def hold(self, *, sold: bool = False) -> str:
        """Run 1 stops with customer 1 uncertain and customer 2 not reached."""
        self.world.start(2)
        with closing(self.world.open()) as syncer:
            event = self.world.attempt(syncer, 1, sold=sold)
        write_run(self.world.report)
        self.world.finish({number(1): "unverified"}, {number(1): "unverified_hold"})
        return event

    def crash(self) -> None:
        """The run's process dies: only the journal knows about its last sale."""
        write_run(self.world.report)
        run_execution.link_running_reports(
            self.database, [self.world.run_id], self.world.report.run_id
        )
        assert run_execution.recover_interrupted_runs(self.database) == [
            self.world.run_id
        ]

    def known_sale(self) -> Path:
        """The run dies after the shop confirmed its sale. Returns the journal's file."""
        self.world.start(2)
        with closing(self.world.open()) as syncer:
            self.world.attempt(syncer, 1, sold=True, deferred=False)
            sale = self.world.report.sales[0]
            journal = syncer._require_journal()
            journal.confirm(
                sale.number, sale.sold_at.isoformat(), "SYNTHETIC", "Rumah Tangga"
            )
        self.crash()
        return journal.folder / "pending.sqlite3"

    def folder(self, operator: str) -> Path:
        with self.database.transaction(readonly=True) as cursor:
            record = operator_registry.get_operator(cursor, operator)
        journals = self.world.context.recovery_journals
        assert record is not None
        assert journals is not None
        return journals.folder(operator, record.legacy_table)

    def waits_for(self, run_id: UUID) -> recovery_review.QueuedWait | None:
        run = run_cases.get_run(self.world.context, run_id)
        assert run.status == "queued"
        return recovery_review.queued_wait(self.world.context, run)

    def decisions(self) -> Path:
        """The file with the stored Rekap decisions, beside the journal."""
        with closing(self.world.open()) as syncer:
            return syncer.open_settlement_store().path

    def queue(self, key: str, operator: str = OPERATOR, *indexes: int) -> UUID:
        """Queue a run, on the operator's first batch or on a new one."""
        if not indexes:
            batch_id = self.world.batch_id
        else:
            batch_id = batches.create_batch(
                self.world.context,
                operator,
                ",".join(number(index) for index in indexes),
                idempotency_key=f"batch-for-{key}",
            ).batch.batch_id
        run, _ = run_cases.create_run(
            self.world.context,
            operator,
            source="batch",
            batch_id=batch_id,
            max_items=None,
            first_processing_day=False,
            idempotency_key=f"run-for-{key}",
        )
        return run.run_id

    def decide(self, event: str, *, sold: bool = False) -> UUID:
        """What `POST /v1/recovery/events/{event}/...` stores for the worker."""
        key = uuid4()
        request = recovery_actions.Decision(
            UUID(event),
            OPERATOR,
            "confirmed" if sold else "no-sale",
            "needs_receipt_check",
            self.world.report.sales[0].sold_at if sold else None,
        )
        recovery_actions.enqueue(self.world.context, key, request)
        return key

    def job(self, key: UUID) -> str:
        return recovery_actions.read_job(self.world.context, key).status

    def status(self, run_id: UUID) -> str:
        return run_cases.get_run(self.world.context, run_id).status

    def take(self, run_ids: list[UUID]) -> dict[UUID, tuple[str, ...]]:
        """What the run's process does first: load its customers. No login."""
        cipher = self.world.context.cipher
        assert cipher is not None
        _, prepared = run_execution.prepare_runs(self.database, cipher, run_ids)
        for run in prepared:
            run_execution.finish_run(
                self.database,
                run,
                outcome={"status": "completed", "execution_status": "completed"},
                customer_outcomes=dict.fromkeys(run.customer_numbers, "completed"),
                report_run_id=None,
                holds={},
            )
        return {run.run.run_id: run.customer_numbers for run in prepared}

    def supervise(self, child: Child, *, turns: int | None = None) -> None:
        """Run the real supervisor until `child` stops it, or after so many turns.

        A turn is recovery's turn and the claim after it. A limit in seconds would let a
        busy PC end the test before the first turn. The timer only ends a hung test.
        """
        before_claim = recovery_lane.RecoveryLane.before_claim
        taken: list[None] = []

        def counted(lane: recovery_lane.RecoveryLane) -> bool:
            if len(taken) == turns:
                self.stop.touch()
            taken.append(None)
            return before_claim(lane)

        def launch(command: list[str], **_: Any) -> int:
            run_ids = [UUID(value) for value in command[5:]]
            self.children.append(run_ids)
            child(run_ids)
            return 0

        limit = threading.Timer(90, self.stop.touch)
        limit.start()
        try:
            with self.monkeypatch.context() as patch:
                patch.setattr(api_worker.subprocess, "call", launch)
                patch.setattr(recovery_lane.RecoveryLane, "before_claim", counted)
                api_worker.supervise(self.stop)
        finally:
            limit.cancel()
            self.stop.unlink(missing_ok=True)


def wait_until(ready: Callable[[], bool], seconds: float = 10) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ready():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def desk(
    world: World,  # noqa: F811 - fixture
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Desk]:
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    _run_script(database, MIGRATIONS / "008-recovery-actions.sql")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(
        report_syncer, "recovery_directory", quota_journal.recovery_directory
    )
    source = {
        "DB_HOST": "127.0.0.1",
        "DB_PORT": "55432",
        "DB_NAME": database,
        "DB_USER": os.environ["PGUSER"],
        "DB_PASSWORD": os.environ["PGPASSWORD"],
        "TASKBOT_API_RECOVERY_ACTIONS": "1",
        "TASKBOT_WORKER_POLL_SECONDS": "0.2",
    }
    for name, value in source.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(environment, "load_environment", lambda *_, **__: source)
    world.context = replace(
        world.context,
        recovery_journals=JournalLocation(
            quota_journal.recovery_directory(), "127.0.0.1", 55432, database
        ),
    )
    yield Desk(world, tmp_path / "stop", monkeypatch)
    _run_script(database, MIGRATIONS / "008-recovery-actions.undo.sql")


def test_a_decision_is_applied_while_the_operator_has_a_queued_run(desk: Desk) -> None:
    """A1: the run waited for the decision, and the decision waited for the run."""
    event = desk.hold()
    waiting = desk.queue("waiting")
    key = desk.decide(event)
    taken: dict[UUID, tuple[str, ...]] = {}

    def child(run_ids: list[UUID]) -> None:
        taken.update(desk.take(run_ids))
        desk.stop.touch()

    desk.supervise(child)
    assert desk.job(key) == "succeeded"
    assert desk.children == [[waiting]]
    # The owner said that customer 1 was not sold, so the same run may offer it again.
    assert taken == {waiting: (number(1), number(2))}
    assert desk.status(waiting) == "completed"


def test_a_decision_for_a_running_operator_is_refused(desk: Desk) -> None:
    """A2: only a running run blocks its operator."""
    event = desk.hold()
    key = desk.decide(event)
    desk.queue("running")
    with desk.world.context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.run SET status = 'running', started_at = now() "
            "WHERE status = 'queued'"
        )
    recovery_actions.process_next_recovery(desk.database, desk.world.manager().config)
    assert desk.job(key) == "refused"
    assert desk.world.holds() == {number(1): ("unverified_hold", False)}


def test_the_reconcile_command_refuses_a_running_operator(
    desk: Desk, capsys: pytest.CaptureFixture[str]
) -> None:
    """The run's own process may hold no lease yet, between its claim and its journal."""
    desk.hold(sold=True)
    desk.queue("running")
    with desk.world.context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.run SET status = 'running', started_at = now() "
            "WHERE status = 'queued'"
        )
    assert desk.world.reconcile() == EXIT_BUSY
    assert "has a running run" in "".join(capsys.readouterr())
    assert desk.world.holds() == {number(1): ("unverified_hold", False)}
    assert desk.world.quota() == []


def test_an_idle_operator_is_served_while_another_one_sells(desk: Desk) -> None:
    """The owner's question of 22 December: does recovery wait for the running group?"""
    event = desk.hold(sold=True)
    add_operator(desk.world.context, OTHER)
    selling = desk.queue("selling", OTHER, 7)
    served: list[bool] = []

    def child(run_ids: list[UUID]) -> None:
        key = desk.decide(event, sold=True)
        served.append(wait_until(lambda: desk.job(key) == "succeeded"))
        assert desk.status(selling) == "running"
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert served == [True]
    assert desk.world.quota() == [(int(number(1)), 1)]
    assert desk.world.holds() == {number(1): ("sold", True)}


def test_without_settlement_a_decision_waits_for_the_running_group(desk: Desk) -> None:
    """The selling process then asks nothing before a sale, so nothing may change."""
    event = desk.hold(sold=True)
    add_operator(desk.world.context, OTHER)
    desk.queue("selling", OTHER, 7)
    desk.monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT")
    keys: list[UUID] = []

    def child(run_ids: list[UUID]) -> None:
        keys.append(desk.decide(event, sold=True))
        assert not wait_until(lambda: desk.job(keys[0]) != "queued", 3)
        desk.take(run_ids)

    desk.supervise(child, turns=2)
    assert len(desk.children) == 1
    assert desk.job(keys[0]) == "succeeded"
    assert desk.world.quota() == [(int(number(1)), 1)]


def test_a_queue_that_never_empties_does_not_starve_recovery(desk: Desk) -> None:
    """A3: recovery used to run only when no run could be claimed."""
    event = desk.hold()
    desk.monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")  # no lane beside a run
    add_operator(desk.world.context, OTHER)
    desk.queue("busy-0", OTHER, 10)
    keys: list[UUID] = []
    seen: list[str] = []

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        turn = len(desk.children)
        if turn == 1:
            keys.append(desk.decide(event))
        seen.append(desk.job(keys[0]))
        if turn == 3:
            desk.stop.touch()
        else:
            desk.queue(f"busy-{turn}", OTHER, 10 + turn)

    desk.supervise(child)
    assert seen == ["queued", "succeeded", "succeeded"]


def test_a_failed_recovery_step_does_not_end_recovery(
    desk: Desk, capsys: pytest.CaptureFixture[str]
) -> None:
    """A4: one unexpected error used to switch recovery off until a restart."""
    event = desk.hold()
    key = desk.decide(event)
    desk.monkeypatch.setattr(recovery_lane, "RETRY_SECONDS", (0.1, 0.1))
    real = recovery_actions.process_next_recovery
    calls: list[None] = []

    def flaky(*args: Any) -> bool:
        calls.append(None)
        if len(calls) == 1:
            raise OSError("private detail")
        return real(*args)

    desk.monkeypatch.setattr(recovery_lane, "process_next_recovery", flaky)

    def served() -> None:
        wait_until(lambda: desk.job(key) != "queued")
        desk.stop.touch()

    watcher = threading.Thread(target=served)
    watcher.start()
    desk.supervise(lambda _: None)
    watcher.join()
    assert desk.job(key) == "succeeded"
    err = capsys.readouterr().err
    assert "OSError" in err and "private detail" not in err


def test_a_claim_keeps_the_lease_until_the_run_is_stored(desk: Desk) -> None:
    """G1: a lease that is only looked at can be taken before the claim commits."""
    desk.world.start(1)
    desk.world.finish({}, {})
    run_id = desk.queue("raced")
    manager = desk.world.manager()
    destination = ("127.0.0.1", 55432, manager.config.name, "OPERATOR_1", OPERATOR)

    def lease() -> quota_journal.QuotaJournal:
        return quota_journal.QuotaJournal(
            quota_journal.recovery_directory(), destination, OPERATOR
        )

    def before_commit(_: object) -> None:
        with pytest.raises(RuntimeError, match=quota_journal.JOURNAL_UNAVAILABLE):
            lease()

    desk.monkeypatch.setattr(run_execution, "run_receipts", before_commit)
    claimed = run_execution.claim_runs(desk.database, manager.config)
    assert [run.run_id for run in claimed] == [run_id]
    with closing(lease()), desk.world.context.transaction() as cursor:
        assert run_store.active_operator_ids(cursor) == {OPERATOR}


@pytest.mark.parametrize("ending", ["next_claim", "stop"])
def test_a_stalled_recovery_holds_up_only_its_own_operator(
    desk: Desk, ending: str
) -> None:
    """The end of a group, the next claim and a stop never wait for a dead disk."""
    desk.hold()
    add_operator(desk.world.context, OTHER)
    desk.queue("own")
    desk.queue("first", OTHER, 7)
    desk.monkeypatch.setattr(recovery_lane, "TURN_SECONDS", 0.3)
    desk.monkeypatch.setattr(recovery_lane, "LEAVE_SECONDS", 0.3)
    release = threading.Event()
    entered = threading.Event()

    def stalled(*_: object) -> bool:
        entered.set()
        release.wait(30)
        return False

    desk.monkeypatch.setattr(recovery_lane, "finish_stored_outcomes", stalled)
    left: list[float] = []

    def child(run_ids: list[UUID]) -> None:
        assert entered.wait(10)
        desk.take(run_ids)
        left.append(time.monotonic())
        if ending == "stop" or len(desk.children) == 2:
            desk.stop.touch()
        else:
            desk.queue("second", OTHER, 8)

    try:
        desk.supervise(child)
        ended = time.monotonic()
    finally:
        release.set()
    assert len(desk.children) == (1 if ending == "stop" else 2)
    assert ended - left[-1] < 3


@dataclass
class Stall:
    """A recovery step that hangs once, like one on a dead disk, until `release`."""

    entered: threading.Event = field(default_factory=threading.Event)
    release: threading.Event = field(default_factory=threading.Event)

    def __call__(self, *_: object) -> bool:
        if not self.entered.is_set():
            self.entered.set()
            self.release.wait(30)
        return False


@pytest.fixture
def stall(desk: Desk) -> Iterator[Stall]:
    """The lane hangs in its first turn, which is long enough to get there."""
    step = Stall()
    desk.monkeypatch.setattr(recovery_lane, "finish_stored_outcomes", step)
    desk.monkeypatch.setattr(recovery_lane, "TURN_SECONDS", 2.0)
    yield step
    step.release.set()


def test_without_settlement_no_run_starts_while_recovery_still_writes(
    desk: Desk, stall: Stall
) -> None:
    """That run would not ask again before a sale, so it must not overlap the step."""
    desk.hold()
    add_operator(desk.world.context, OTHER)
    desk.queue("selling", OTHER, 7)
    desk.monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    before: list[int] = []

    def later() -> None:
        assert stall.entered.wait(10)
        time.sleep(3)
        before.append(len(desk.children))
        stall.release.set()

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    waiting = threading.Thread(target=later)
    waiting.start()
    desk.supervise(child)
    waiting.join()
    assert before == [0]
    assert len(desk.children) == 1


@pytest.mark.parametrize("between", [0.0, 0.5])
def test_without_settlement_steps_longer_than_a_turn_do_not_starve_a_run(
    desk: Desk, between: float
) -> None:
    """A turn that is over gets no new one before the next run was claimed.

    Also when the late step ends between two turns, while the supervisor does its other
    work. A slow database makes that work slow too.
    """
    desk.hold()
    add_operator(desk.world.context, OTHER)
    selling = desk.queue("selling", OTHER, 7)
    desk.monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    desk.monkeypatch.setattr(recovery_lane, "TURN_SECONDS", 0.3)
    served: list[str] = []

    def slow(_database: Any, _config: Any, operator: Any) -> bool:
        served.append(operator.operator_id)
        if len(served) == 12:
            desk.stop.touch()
        time.sleep(0.5)
        return True

    desk.monkeypatch.setattr(recovery_lane, "finish_stored_outcomes", slow)
    retention = run_execution.apply_retention

    def slow_retention(database: Any) -> Any:
        time.sleep(between)
        return retention(database)

    desk.monkeypatch.setattr(run_execution, "apply_retention", slow_retention)

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.children == [[selling]]
    assert len(served) <= 1


def test_a_stall_that_ends_during_a_group_gives_the_lane_back(
    desk: Desk, stall: Stall
) -> None:
    """Otherwise a decision would expire while the group sells for hours."""
    event = desk.hold(sold=True)
    add_operator(desk.world.context, OTHER)
    desk.queue("selling", OTHER, 7)
    served: list[bool] = []

    def child(run_ids: list[UUID]) -> None:
        assert stall.entered.is_set()
        stall.release.set()
        time.sleep(0.5)
        key = desk.decide(event, sold=True)
        served.append(wait_until(lambda: desk.job(key) == "succeeded"))
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert served == [True]


def test_a_stop_during_a_group_leaves_the_rest_for_the_next_start(desk: Desk) -> None:
    """Only the owner's Stop: no process dies. Nothing new begins, and nothing is lost."""
    event = desk.hold(sold=True)
    add_operator(desk.world.context, OTHER)
    selling = desk.queue("selling", OTHER, 7)
    waiting = desk.queue("waiting")
    keys: list[UUID] = []

    def stopped(run_ids: list[UUID]) -> None:
        desk.stop.touch()
        keys.append(desk.decide(event, sold=True))
        time.sleep(1.5)
        desk.take(run_ids)

    desk.supervise(stopped)
    assert desk.children == [[selling]]
    assert (desk.job(keys[0]), desk.status(waiting)) == ("queued", "queued")
    assert desk.world.quota() == []

    def child(run_ids: list[UUID]) -> None:
        assert desk.world.quota() == [(int(number(1)), 1)]
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.children == [[selling], [waiting]]
    assert desk.job(keys[0]) == "succeeded"
    assert desk.world.quota() == [(int(number(1)), 1)]


def test_a_stop_does_not_wait_for_the_turn_of_a_stalled_recovery(
    desk: Desk, stall: Stall
) -> None:
    desk.hold()
    desk.monkeypatch.setattr(recovery_lane, "TURN_SECONDS", 15.0)
    desk.monkeypatch.setattr(recovery_lane, "LEAVE_SECONDS", 0.3)
    asked: list[float] = []

    def owner() -> None:
        assert stall.entered.wait(10)
        asked.append(time.monotonic())
        desk.stop.touch()

    stopping = threading.Thread(target=owner)
    stopping.start()
    desk.supervise(lambda _: None)
    ended = time.monotonic()
    stopping.join()
    assert ended - asked[0] < 3


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_recovery_thread_that_dies_is_replaced(desk: Desk) -> None:
    """Nothing in the lane may keep every operator from selling until a restart."""
    desk.hold()
    add_operator(desk.world.context, OTHER)
    selling = desk.queue("selling", OTHER, 7)
    desk.monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    desk.monkeypatch.setattr(recovery_lane, "TURN_SECONDS", 1.0)
    calls: list[None] = []

    def dies(*_: object) -> bool:
        calls.append(None)
        if len(calls) == 1:
            raise SystemExit(1)  # Ends a thread without a word.
        return False

    desk.monkeypatch.setattr(recovery_lane, "finish_stored_outcomes", dies)

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.queue("next", OTHER, 8)
        if len(desk.children) == 2:
            desk.stop.touch()

    desk.supervise(child)
    assert desk.children[0] == [selling]
    assert len(desk.children) == 2
    assert len(calls) > 1


@pytest.mark.parametrize("settlement", ["1", "0"])
def test_endless_decisions_do_not_starve_a_known_sale(
    desk: Desk, settlement: str
) -> None:
    """Each kind of recovery gets its turn, however much of the other waits.

    Without settlement no run starts before the turn has ended, so it has to end.
    """
    desk.known_sale()
    desk.monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", settlement)
    following = desk.queue("following")

    def one_more(*_: object) -> bool:
        time.sleep(0.2)
        return True

    desk.monkeypatch.setattr(recovery_lane, "process_next_recovery", one_more)
    desk.monkeypatch.setattr(recovery_lane, "TURN_SECONDS", 0.5)

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.children == [[following]]
    assert desk.world.quota() == [(int(number(1)), 1)]


def test_a_slow_operator_does_not_take_every_turn(desk: Desk) -> None:
    """Also when a slow database spends a whole turn on finding the operators."""
    desk.hold()
    add_operator(desk.world.context, OTHER)
    served: list[str] = []
    find = stored_outcomes.stopped_operators

    def slow_find(database: Any) -> list[Any]:
        time.sleep(0.4)
        return find(database)

    def slow(_database: Any, _config: Any, operator: Any) -> bool:
        served.append(operator.operator_id)
        time.sleep(0.4)
        if len(served) == 4:
            desk.stop.touch()
        return True

    desk.monkeypatch.setattr(recovery_lane, "stopped_operators", slow_find)
    desk.monkeypatch.setattr(recovery_lane, "finish_stored_outcomes", slow)
    desk.monkeypatch.setattr(recovery_lane, "TURN_SECONDS", 0.3)
    desk.supervise(lambda _: None)
    assert served == [OPERATOR, OTHER, OPERATOR, OTHER]


def test_an_old_sale_recorded_during_a_run_is_not_sold_again(desk: Desk) -> None:
    """Another operator chose the customer before the old sale reached the database.

    The sale is older than the run, so the database alone does not fence it: the hold is
    final, and no sale is newer than the start of the run.
    """
    desk.world.start(1)
    with closing(desk.world.open()) as syncer:
        event = desk.world.attempt(syncer, 1, sold=True, deferred=False)
    desk.crash()
    add_operator(desk.world.context, OTHER)
    with desk.world.context.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.runtime_setting SET database_queue_enabled = true"
        )
        selling = run_store.insert_run(
            cursor,
            operator_id=OTHER,
            source="database_queue",
            batch_id=None,
            max_items=None,
            first_processing_day=False,
            idempotency_key="run-for-queue",
            request_digest=b"synthetic",
        )
    answers: dict[str, set[str]] = {}

    def child(run_ids: list[UUID]) -> None:
        assert run_ids == [selling]
        run = run_cases.get_run(desk.world.context, selling)
        journals = run_execution.watch_journals(
            desk.database, desk.world.manager().config
        )
        both = run_execution.sale_fence(desk.database, run, journals)
        stored = run_execution.sale_fence(desk.database, run, None)
        customers = [number(1), number(5)]
        answers["chosen"] = both(customers)
        key = desk.decide(event, sold=True)
        assert wait_until(lambda: desk.job(key) == "succeeded")
        answers["before the sale, database only"] = stored(customers)
        answers["before the sale"] = both(customers)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.world.quota() == [(int(number(1)), 1)]
    assert answers == {
        "chosen": {number(1)},
        "before the sale, database only": set(),
        "before the sale": {number(1)},
    }


def test_a_sale_that_a_crash_left_undelivered_is_recorded_without_the_owner(
    desk: Desk,
) -> None:
    """The shop confirmed the sale; only the quota write is missing.

    The next run used to stop before its login to write it (`previous_quota_recovered`),
    and the owner had to queue another one.
    """
    desk.known_sale()
    following = desk.queue("following")
    taken: dict[UUID, tuple[str, ...]] = {}

    def child(run_ids: list[UUID]) -> None:
        assert desk.world.quota() == [(int(number(1)), 1)]
        taken.update(desk.take(run_ids))
        desk.stop.touch()

    desk.supervise(child)
    assert taken == {following: (number(2),)}
    assert desk.world.quota() == [(int(number(1)), 1)]


def test_a_run_waits_while_a_known_sale_cannot_be_recorded(desk: Desk) -> None:
    """Started anyway, the run would record the sale itself and end without selling."""
    desk.known_sale()
    following = desk.queue("following")

    def unavailable(*_: object) -> bool:
        raise ConnectionError("synthetic")

    with desk.monkeypatch.context() as patch:
        patch.setattr(recovery_lane, "finish_stored_outcomes", unavailable)
        desk.supervise(lambda _: None, turns=2)
    assert desk.children == []
    assert desk.status(following) == "queued"

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.children == [[following]]
    assert desk.world.quota() == [(int(number(1)), 1)]


def test_a_crash_before_the_hold_was_published_is_repaired(desk: Desk) -> None:
    """Without the hold the batch shows the customer as free, and no fence names them."""
    desk.world.start(2)
    with closing(desk.world.open()) as syncer:
        desk.world.attempt(syncer, 1, sold=True, deferred=False)
    desk.crash()
    assert desk.world.items()[number(1)][0] == "pending"
    waiting = desk.queue("waiting")
    for _ in range(2):
        desk.supervise(lambda _: None, turns=2)
        assert desk.world.holds() == {number(1): ("unverified_hold", False)}
        assert desk.world.items() == {
            number(1): ("held", "unverified", 1),
            number(2): ("pending", None, 0),
        }
    # Nobody has decided about the sale, so the operator still waits.
    assert desk.children == []
    assert desk.status(waiting) == "queued"


CHECK = recovery_review.QueuedWait("waiting_for_journal_check", None)


def contents(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def change_journal(folder: Path, statement: str) -> None:
    with closing(sqlite3.connect(folder / "pending.sqlite3")) as db, db:
        db.execute(statement)


def unverified(patch: pytest.MonkeyPatch, problem: str, folder: Path) -> None:
    """Take away what proves that the journal is TaskBot's own."""
    if problem == "link":
        moved = folder.parent.parent / "moved"
        folder.rename(moved)
        _winapi.CreateJunction(str(moved), str(folder))
        return
    if problem == "damaged row":
        change_journal(
            folder,
            "INSERT INTO events(id, ready, source, payload) VALUES ('x', 1, '', 'x')",
        )
        return

    root = quota_journal.recovery_directory()
    real = recovery_reader._expected_owner

    def owner(path: Path, info: os.stat_result) -> bool:
        if problem == "owner unknown":
            raise PermissionError("synthetic")
        foreign = {
            "decisions of another account": path.name == STORE_FILE,
            "lease of another account": path.name == quota_journal.LEASE_FILE,
            "root of another account": path == root,
        }
        return not foreign.get(problem, path != root) and real(path, info)

    patch.setattr(recovery_reader, "_expected_owner", owner)
    patch.setattr(
        recovery_reader, "_administrators_own", lambda _: problem == "administrators"
    )


@pytest.mark.parametrize(
    "problem",
    [
        "administrators",
        "another account",
        "owner unknown",
        "link",
        "decisions of another account",
        "root of another account",
        "damaged row",
    ],
)
def test_recovery_never_writes_to_a_journal_it_cannot_verify(
    desk: Desk, problem: str
) -> None:
    """The run waits, says so, and starts once the owner has repaired the journal."""
    file = desk.known_sale()
    if problem == "decisions of another account":
        desk.decisions()
    folder = file.parent
    following = desk.queue("following")
    with desk.monkeypatch.context() as patch:
        unverified(patch, problem, folder)
        before = contents(folder)
        desk.supervise(lambda _: None, turns=2)
        assert contents(folder) == before
        assert desk.waits_for(following) == CHECK
    assert desk.children == []
    assert desk.world.quota() == []
    if problem == "link":
        folder.rmdir()
        (folder.parent.parent / "moved").rename(folder)
    if problem == "damaged row":
        change_journal(folder, "DELETE FROM events WHERE id='x'")

    def child(run_ids: list[UUID]) -> None:
        assert desk.world.quota() == [(int(number(1)), 1)]
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.children == [[following]]


def empty_journal(desk: Desk, *, decisions: bool = False) -> Path:
    """The journal of an operator that sold before and has nothing open."""
    add_operator(desk.world.context, OTHER)
    config = desk.world.manager().config
    with desk.database.transaction(readonly=True) as cursor:
        record = operator_registry.get_operator(cursor, OTHER)
    assert record is not None
    destination = (
        config.host.casefold(),
        config.port,
        config.name,
        record.legacy_table,
        OTHER,
    )
    root = quota_journal.recovery_directory()
    journal = quota_journal.QuotaJournal(root, destination, OTHER, allow_deferrals=True)
    with closing(journal):
        if decisions:
            SettlementStore(journal).close()
    assert journal.folder == desk.folder(OTHER)
    return journal.folder


@pytest.mark.parametrize(
    "problem",
    [
        "another account",
        "owner unknown",
        "link",
        "root of another account",
        "lease of another account",
        "journal is gone",
    ],
)
def test_a_claim_leaves_an_empty_journal_that_it_cannot_verify(
    desk: Desk, problem: str
) -> None:
    """Opening it would already write: a lease, a table or the end of a cut write."""
    folder = empty_journal(desk, decisions=problem == "journal is gone")
    waiting = desk.queue("waiting", OTHER, 7)
    if problem == "journal is gone":
        (folder / "pending.sqlite3").unlink()
    else:
        unverified(desk.monkeypatch, problem, folder)
    before = contents(folder)
    desk.supervise(lambda _: None, turns=2)
    assert desk.children == []
    assert contents(folder) == before
    assert desk.waits_for(waiting) == CHECK


def test_an_empty_journal_of_an_elevated_start_blocks_no_run(desk: Desk) -> None:
    folder = empty_journal(desk)
    starting = desk.queue("starting", OTHER, 7)
    unverified(desk.monkeypatch, "administrators", folder)
    assert desk.waits_for(starting) is None

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.children == [[starting]]


@pytest.mark.parametrize(
    "left",
    [
        None,
        (),
        ("owner.sqlite3",),
        ("owner.sqlite3", "pending.sqlite3"),
        ("owner.sqlite3", "pending.sqlite3", "pending.sqlite3-journal"),
    ],
    ids=["nothing", "folder", "lease", "empty file", "cut first write"],
)
def test_a_new_operator_starts_after_a_crash_at_its_first_opening(
    desk: Desk, left: tuple[str, ...] | None
) -> None:
    """Nothing was ever stored there, so it stops neither its own run nor the others."""
    add_operator(desk.world.context, OTHER)
    starting = desk.queue("starting", OTHER, 7)
    folder = desk.folder(OTHER)
    if left is not None:
        folder.mkdir(parents=True)
        for name in left:
            (folder / name).touch()
    assert desk.waits_for(starting) is None
    run_execution.watch_journals(desk.database, desk.world.manager().config)

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child)
    assert desk.children == [[starting]]


@pytest.mark.parametrize("problem", ["damaged", "access denied"])
def test_a_damaged_journal_keeps_only_its_own_operator_waiting(
    desk: Desk, problem: str
) -> None:
    """The worker used to end with an error, so no operator could start."""
    file = desk.known_sale()
    if problem == "damaged":
        file.write_bytes(b"not a database")
    else:
        real = quota_journal._make_private_directory

        def denied(folder: Path) -> None:
            if folder == file.parent:
                raise PermissionError("synthetic")
            real(folder)

        desk.monkeypatch.setattr(quota_journal, "_make_private_directory", denied)
    before = file.read_bytes()
    add_operator(desk.world.context, OTHER)
    following = desk.queue("following")
    selling = desk.queue("selling", OTHER, 7)

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    desk.supervise(child)
    assert desk.children == [[selling]]
    assert desk.status(following) == "queued"
    assert file.read_bytes() == before


def make_legacy(folder: Path) -> None:
    """The journal as TaskBot wrote it before it could defer an event."""
    change_journal(folder, "DROP INDEX one_active_checkpoint")
    change_journal(folder, "ALTER TABLE events DROP COLUMN deferred")
    change_journal(
        folder, "CREATE UNIQUE INDEX one_open_item ON events(ready) WHERE ready=0"
    )


@pytest.mark.parametrize("problem", [None, "another account", "administrators", "link"])
@pytest.mark.parametrize("legacy", [False, True], ids=["deferred", "legacy"])
@pytest.mark.parametrize("action", ["confirmed", "no-sale", "drain"])
def test_a_queued_decision_is_refused_when_its_journal_changed_hands(
    desk: Desk, action: str, legacy: bool, problem: str | None
) -> None:
    """The journal was verified when the owner queued it, up to 10 minutes earlier."""
    if action == "drain":
        file = desk.known_sale()
        with closing(sqlite3.connect(file)) as db:
            ((event,),) = db.execute("SELECT id FROM events").fetchall()
        key = uuid4()
        request = recovery_actions.Decision(
            UUID(event), OPERATOR, "drain", "confirmed", None
        )
        recovery_actions.enqueue(desk.world.context, key, request)
        folder = file.parent
    else:
        key = desk.decide(desk.hold(sold=True), sold=action == "confirmed")
        folder = desk.folder(OPERATOR)
    if legacy:
        make_legacy(folder)
    config = desk.world.manager().config
    held = desk.world.holds()
    with desk.monkeypatch.context() as patch:
        if problem is not None:
            unverified(patch, problem, folder)
        before = contents(folder)
        assert recovery_actions.process_next_recovery(desk.database, config)
        if problem is None:
            assert desk.job(key) == "succeeded"
            assert len(desk.world.quota()) == (action != "no-sale")
            return
        assert desk.job(key) == "refused"
        assert contents(folder) == before
        assert (desk.world.quota(), desk.world.holds()) == ([], held)
    if problem == "link":
        folder.rmdir()
        (folder.parent.parent / "moved").rename(folder)
    # Verified again, the owner decides anew. Nothing repeats the refused decision.
    assert not recovery_actions.process_next_recovery(desk.database, config)
    assert (desk.job(key), desk.world.quota()) == ("refused", [])


def test_a_queued_decision_that_meets_a_cut_write_is_applied(desk: Desk) -> None:
    key = desk.decide(desk.hold(sold=True), sold=True)
    file = desk.folder(OPERATOR) / "pending.sqlite3"
    subprocess.run([sys.executable, "-I", "-c", CUT_SHORT, str(file)], check=True)
    config = desk.world.manager().config
    assert recovery_actions.process_next_recovery(desk.database, config)
    assert desk.job(key) == "succeeded"
    assert desk.world.quota() == [(int(number(1)), 1)]


def test_no_hold_is_published_from_a_journal_of_another_account(desk: Desk) -> None:
    desk.world.start(2)
    with closing(desk.world.open()) as syncer:
        desk.world.attempt(syncer, 1, sold=True, deferred=False)
        folder = syncer._require_journal().folder
    desk.crash()
    unverified(desk.monkeypatch, "another account", folder)
    desk.supervise(lambda _: None, turns=2)
    assert desk.world.holds() == {}


CUT_SHORT = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1], isolation_level=None)
db.execute("PRAGMA cache_size=1")
db.execute("BEGIN")
db.execute("CREATE TABLE lost (value TEXT)")
db.executemany("INSERT INTO lost VALUES (?)", (("x" * 3000,) for _ in range(400)))
os._exit(0)
"""


@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize("decisions", [True, False], ids=["decisions", "journal"])
def test_a_write_that_a_crash_cut_short_is_undone(
    desk: Desk, decisions: bool, own: bool
) -> None:
    """Until then the file is unreadable, and with a cut journal nobody else may sell."""
    file = desk.known_sale()
    if decisions:
        file = desk.decisions()
    leftover = Path(f"{file}-journal")
    subprocess.run([sys.executable, "-I", "-c", CUT_SHORT, str(file)], check=True)
    before = contents(file.parent)
    assert leftover.exists()
    following = desk.queue("following")
    if not own:
        real = recovery_reader._expected_owner
        desk.monkeypatch.setattr(
            recovery_reader,
            "_expected_owner",
            lambda path, info: path != leftover and real(path, info),
        )

    def child(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(child, turns=None if own else 2)
    if own:
        assert not leftover.exists()
        assert desk.world.quota() == [(int(number(1)), 1)]
        assert desk.children == [[following]]
    else:
        assert contents(file.parent) == before
        assert desk.world.quota() == []
        assert desk.waits_for(following) == CHECK


@pytest.mark.parametrize("shape", ["next page", "two sales"])
def test_a_detail_with_more_than_one_page_ends_with_the_owner(
    desk: Desk, shape: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rekap pilot Q11: nobody has seen such a detail, so TaskBot never reads on.

    The sale stays held with a reason of its own, no quota changes, and the owner's
    answer lets the queued run go on.
    """
    event = desk.hold(sold=True)
    ledger = desk.world.ledger
    if shape == "next page":
        ledger.paginated = True
    else:
        one = ledger.payload

        def payload(operator: str, path: str, params: Any) -> dict[str, Any]:
            answer: dict[str, Any] = one(operator, path, params)
            if path == DETAIL:
                answer["data"]["data"] *= 2
            return answer

        desk.monkeypatch.setattr(ledger, "payload", payload)
    waiting = desk.queue("waiting")
    assert desk.world.reconcile() == EXIT_HELD
    assert "detail_pagination_unverified" in capsys.readouterr().out
    desk.supervise(lambda _: None, turns=2)
    assert desk.children == [] and desk.world.quota() == []
    (listed,) = [
        found
        for operator in recovery_review.list_events(desk.world.context).operators
        for found in operator.events
    ]
    assert str(listed.event_id) == event
    assert listed.hold_reason == "detail_pagination_unverified"

    key = desk.decide(event, sold=True)
    taken: dict[UUID, tuple[str, ...]] = {}

    def child(run_ids: list[UUID]) -> None:
        taken.update(desk.take(run_ids))
        desk.stop.touch()

    desk.supervise(child)
    assert desk.job(key) == "succeeded"
    assert taken == {waiting: (number(2),)}
    assert desk.world.quota() == [(int(number(1)), 1)]
