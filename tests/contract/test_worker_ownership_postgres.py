"""Two supervisors and late writers on the isolated PostgreSQL cluster (F743)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from test_api_app_store_postgres import _connect, add_operator, context, number
from test_worker_ownership import end, executor

from src.controllers import ControllerContext, batches, run_execution, runs
from src.controllers.worker_ownership import (
    MissingReceiptError,
    ReceiptAccessError,
    RunReceipts,
    RunStillActiveError,
    WorkerAlreadyRunningError,
    WorkerDatabase,
    WorkerGate,
    WorkerOwnershipError,
)
from src.database.app_store.run_store import RunNotRunningError
from src.database.operator_quota_store.operator_targets import DatabaseConfig

__all__ = ["context"]


class World:
    """One queued batch run with three synthetic customers."""

    def __init__(self, context: ControllerContext, root: Path) -> None:
        self.context = context
        self.root = root
        self.name = os.environ["TASKBOT_QUOTA_TEST_DB"]
        self.config = DatabaseConfig("127.0.0.1", 55432, self.name, "fixture", "")
        self.open: list[WorkerDatabase] = []
        add_operator(context)
        self.batch = batches.create_batch(
            context,
            "operator_01",
            ",".join(number(index) for index in (1, 2, 3)),
            idempotency_key="ownership-batch",
        ).batch
        self.run_id = runs.create_run(
            context,
            "operator_01",
            source="batch",
            batch_id=self.batch.batch_id,
            max_items=None,
            first_processing_day=False,
            idempotency_key="ownership-run",
        )[0].run_id

    def supervisor(self, *, allow_missing: bool = False) -> WorkerDatabase:
        database = WorkerDatabase(
            connect=lambda: _connect(self.name),
            gate=WorkerGate(lambda: _connect(self.name)),
            receipts=RunReceipts(self.root, allow_missing=allow_missing),
        )
        database.gate.ensure()
        self.open.append(database)
        return database

    def claim(self, database: WorkerDatabase) -> None:
        claimed = run_execution.claim_runs(database, self.config)
        assert [run.run_id for run in claimed] == [self.run_id]

    def prepare(self) -> run_execution.PreparedRun:
        _, (prepared,) = run_execution.prepare_runs(
            self.context.database, self.context.require_cipher(), [self.run_id]
        )
        return prepared

    def state(self) -> tuple[Any, ...]:
        with self.context.transaction(readonly=True) as cursor:
            cursor.execute(
                "SELECT status, status_reason, report_run_id, counts FROM taskbot_app.run "
                "WHERE run_id = %s",
                (str(self.run_id),),
            )
            run = cursor.fetchone()
            cursor.execute(
                "SELECT state, outcome, attempts FROM taskbot_app.batch_item "
                "WHERE batch_id = %s ORDER BY position",
                (str(self.batch.batch_id),),
            )
            return (*run, *cursor.fetchall())


@pytest.fixture
def world(
    context: ControllerContext, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[World]:
    monkeypatch.setattr(
        run_execution, "recovery_directory", lambda: tmp_path / "journal"
    )
    made = World(context, tmp_path / "runs")
    yield made
    for database in made.open:
        database.gate.close()


def _terminate(database: WorkerDatabase, name: str) -> None:
    with closing(_connect(name)) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_terminate_backend(%s, 5000)", (database.gate._backend,)
        )
        assert cursor.fetchone() == (True,)


def test_second_supervisor_is_refused_until_the_first_ends(world: World) -> None:
    first = world.supervisor()
    with pytest.raises(WorkerAlreadyRunningError):
        world.supervisor()
    first.gate.close()
    world.claim(world.supervisor())


def test_supervisor_without_its_gate_changes_nothing(world: World) -> None:
    first = world.supervisor()
    before = world.state()
    _terminate(first, world.name)
    with pytest.raises(WorkerOwnershipError):
        run_execution.claim_runs(first, world.config)
    assert world.state() == before
    assert not world.root.exists()
    second = world.supervisor()
    with pytest.raises(WorkerAlreadyRunningError):
        first.gate.ensure()
    second.gate.close()
    assert first.gate.ensure() is True
    assert first.gate.ensure() is False
    world.claim(first)


def test_new_supervisor_cannot_take_a_run_from_a_living_worker(world: World) -> None:
    first = world.supervisor()
    world.claim(first)
    with executor(world.root, world.run_id) as worker:
        prepared = world.prepare()
        during = world.state()
        assert during[0] == "running"
        # The first supervisor and its database session are gone; the worker is not.
        _terminate(first, world.name)
        second = world.supervisor()
        with pytest.raises(RunStillActiveError):
            run_execution.recover_interrupted_runs(second, quota_config=world.config)
        assert world.state() == during

        end(worker, second.receipts, world.run_id)
        assert run_execution.recover_interrupted_runs(
            second, quota_config=world.config
        ) == [world.run_id]
    after = world.state()
    assert after[:2] == ("needs_review", "worker_stopped_during_run")
    assert [item[0] for item in after[4:]] == ["pending"] * 3
    assert list(world.root.iterdir()) == []
    assert (
        run_execution.recover_interrupted_runs(second, quota_config=world.config) == []
    )

    # The killed worker's result arrives late: no part of it may be kept.
    with pytest.raises(RunNotRunningError):
        run_execution.finish_run(
            world.context.database,
            prepared,
            outcome={"status": "completed", "counts": {"completed": 3}},
            customer_outcomes=dict.fromkeys(prepared.customer_numbers, "completed"),
            report_run_id="20261214_120000_late",
        )
    assert world.state() == after
    with pytest.raises(RunNotRunningError):
        run_execution.finish_run(
            world.context.database,
            prepared,
            outcome={"status": "completed"},
            customer_outcomes=dict.fromkeys(prepared.customer_numbers, "completed"),
            report_run_id=None,
        )
    assert world.state() == after


def test_worker_that_starts_after_the_recovery_is_refused(world: World) -> None:
    first = world.supervisor()
    world.claim(first)
    first.gate.close()
    assert run_execution.recover_interrupted_runs(
        world.supervisor(), quota_config=world.config
    ) == [world.run_id]
    with (
        pytest.raises(MissingReceiptError),
        RunReceipts(world.root).execute_once([world.run_id]),
    ):
        pytest.fail("The run is already under review")
    with pytest.raises(RuntimeError, match="not claimed"):
        world.prepare()


def test_run_without_a_receipt_waits_for_the_owner(world: World) -> None:
    first = world.supervisor()
    world.claim(first)
    RunReceipts(world.root).retire([world.run_id])
    before = world.state()
    with pytest.raises(MissingReceiptError):
        run_execution.recover_interrupted_runs(first, quota_config=world.config)
    assert world.state() == before
    first.gate.close()
    owner = world.supervisor(allow_missing=True)
    assert run_execution.recover_interrupted_runs(owner, quota_config=world.config) == [
        world.run_id
    ]


def test_gate_lost_inside_a_transaction_blocks_the_next_supervisor(
    world: World,
) -> None:
    first = world.supervisor()
    with first.transaction() as cursor:
        # The check has passed and nothing is written yet. Now only the gate is lost.
        _terminate(first, world.name)
        with pytest.raises(WorkerAlreadyRunningError, match="still writing"):
            world.supervisor()
        cursor.execute(
            "UPDATE taskbot_app.run SET status = 'running', started_at = now() "
            "WHERE run_id = %s",
            (str(world.run_id),),
        )
    # The admitted write is committed, so the next supervisor sees it.
    second = world.supervisor()
    with pytest.raises(MissingReceiptError):
        run_execution.recover_interrupted_runs(second, quota_config=world.config)
    with pytest.raises(WorkerOwnershipError):
        run_execution.claim_runs(first, world.config)


def test_claim_that_never_committed_can_be_claimed_again(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = world.supervisor()
    create = RunReceipts.create

    def crash_after_create(receipts: RunReceipts, run_ids: list[uuid.UUID]) -> None:
        create(receipts, run_ids)
        raise RuntimeError("synthetic crash before commit")

    with monkeypatch.context() as patch:
        patch.setattr(RunReceipts, "create", crash_after_create)
        with pytest.raises(RuntimeError, match="before commit"):
            run_execution.claim_runs(first, world.config)
    assert world.state()[0] == "queued"
    assert len(list(world.root.iterdir())) == 1
    first.gate.close()
    world.claim(world.supervisor())


def test_refused_receipt_rolls_the_claim_back(world: World) -> None:
    first = world.supervisor()
    receipts = RunReceipts(world.root)
    receipts.create([world.run_id])
    with receipts.execute_once([world.run_id]):
        pass
    with pytest.raises(WorkerOwnershipError, match="already started"):
        run_execution.claim_runs(first, world.config)
    assert world.state()[0] == "queued"


def test_read_only_receipt_rolls_the_claim_back(world: World) -> None:
    first = world.supervisor()
    RunReceipts(world.root).create([world.run_id])
    (receipt,) = world.root.iterdir()
    receipt.chmod(0o444)
    try:
        with pytest.raises(ReceiptAccessError, match=str(world.run_id)):
            run_execution.claim_runs(first, world.config)
        assert world.state()[0] == "queued"
    finally:
        receipt.chmod(0o666)
    world.claim(first)


def test_normal_end_removes_the_receipt(world: World) -> None:
    first = world.supervisor()
    world.claim(first)
    with RunReceipts(world.root).execute_once([world.run_id]):
        prepared = world.prepare()
        run_execution.finish_run(
            world.context.database,
            prepared,
            outcome={"status": "completed"},
            customer_outcomes=dict.fromkeys(prepared.customer_numbers, "completed"),
            report_run_id=f"20261214_120000_{uuid.uuid4().hex[:4]}",
        )
    assert (
        run_execution.recover_interrupted_runs(
            first, [world.run_id], quota_config=world.config
        )
        == []
    )
    assert world.state()[0] == "completed"
    assert list(world.root.iterdir()) == []
