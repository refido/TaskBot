"""Who may execute or take over a run, proved by receipts and real processes (F743)."""

from __future__ import annotations

import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import api_worker
from src.controllers import run_execution, worker_ownership
from src.controllers.worker_ownership import (
    MissingReceiptError,
    ReceiptAccessError,
    RunReceipts,
    RunStillActiveError,
    WorkerOwnershipError,
)
from src.database.app_store.connection import AppDatabase
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.shared.credential_cipher import CredentialCipher

ROOT = Path(__file__).resolve().parents[2]
_EXECUTOR = """
import sys, uuid
from pathlib import Path
from src.controllers.worker_ownership import RunReceipts
with RunReceipts(Path(sys.argv[1])).execute_once([uuid.UUID(sys.argv[2])]):
    print("executing", flush=True)
    sys.stdin.read()
"""


@contextmanager
def executor(root: Path, run_id: uuid.UUID) -> Iterator[subprocess.Popen[str]]:
    """Another process that executes the run until it is killed or its input closes."""
    with subprocess.Popen(
        [sys.executable, "-c", _EXECUTOR, str(root), str(run_id)],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            assert process.stdout is not None
            assert process.stdout.readline().strip() == "executing"
            yield process
        finally:
            process.kill()
            process.wait(timeout=10)


def end(
    process: subprocess.Popen[str], receipts: RunReceipts, run_id: uuid.UUID
) -> None:
    """Kill the executor and wait until Windows has released its lock.

    The virtual environment's `python.exe` starts the real interpreter, which ends a
    moment after it.
    """
    process.kill()
    process.wait(timeout=10)
    deadline = time.monotonic() + 10
    while True:
        try:
            with receipts.take_over([run_id]):
                return
        except RunStillActiveError:
            assert time.monotonic() < deadline, "The lock outlived its process"
            time.sleep(0.05)


def _enter(
    hold: Callable[[list[uuid.UUID]], AbstractContextManager[None]],
) -> Callable[[list[uuid.UUID]], None]:
    def use(run_ids: list[uuid.UUID]) -> None:
        with hold(run_ids):
            pytest.fail("The receipt must not be used")

    return use


@pytest.fixture
def receipts(tmp_path: Path) -> RunReceipts:
    return RunReceipts(tmp_path / "runs")


def test_receipt_says_nothing_about_the_operator_or_customers(
    receipts: RunReceipts, tmp_path: Path
) -> None:
    run_id = uuid.uuid4()
    receipts.create([run_id])
    (path,) = (tmp_path / "runs").iterdir()
    assert (path.name, path.read_bytes()) == (f"{run_id}.receipt", b"claimed\n")


def test_run_starts_only_once(receipts: RunReceipts) -> None:
    run_id = uuid.uuid4()
    receipts.create([run_id])
    with receipts.execute_once([run_id]):
        pass
    with (
        pytest.raises(WorkerOwnershipError, match="already started"),
        receipts.execute_once([run_id]),
    ):
        pytest.fail("A repeated --execute must not run")


def test_refused_group_starts_none_of_its_runs(receipts: RunReceipts) -> None:
    started, waiting = uuid.uuid4(), uuid.uuid4()
    receipts.create([started, waiting])
    with receipts.execute_once([started]):
        pass
    with (
        pytest.raises(WorkerOwnershipError),
        receipts.execute_once([waiting, started]),
    ):
        pytest.fail("A group with a started run must not run")
    with receipts.execute_once([waiting]):
        pass


def test_same_run_twice_is_refused(receipts: RunReceipts) -> None:
    run_id = uuid.uuid4()
    receipts.create([run_id])
    with (
        pytest.raises(WorkerOwnershipError, match="twice"),
        receipts.execute_once([run_id, run_id]),
    ):
        pytest.fail("A duplicate must not run")


@pytest.mark.parametrize("left", [b"", b"cla", b"claimed\n"])
def test_receipt_of_a_claim_that_never_committed_is_used_again(
    receipts: RunReceipts, tmp_path: Path, left: bytes
) -> None:
    run_id = uuid.uuid4()
    receipts.create([run_id])
    (tmp_path / "runs" / f"{run_id}.receipt").write_bytes(left)
    receipts.create([run_id])
    with receipts.execute_once([run_id]):
        pass


def test_claim_refuses_a_receipt_that_was_started_or_is_unreadable(
    receipts: RunReceipts, tmp_path: Path
) -> None:
    run_id = uuid.uuid4()
    receipts.create([run_id])
    with executor(tmp_path / "runs", run_id) as process:
        with pytest.raises(RunStillActiveError):
            receipts.create([run_id])
        end(process, receipts, run_id)
    path = tmp_path / "runs" / f"{run_id}.receipt"
    for content in (path.read_bytes(), bytes(8)):
        path.write_bytes(content)
        with pytest.raises(WorkerOwnershipError, match="already started"):
            receipts.create([run_id])
        assert path.read_bytes() == content


def test_receipt_windows_refuses_to_open_names_the_run_and_the_repair(
    receipts: RunReceipts, tmp_path: Path
) -> None:
    run_id = uuid.uuid4()
    receipts.create([run_id])
    path = tmp_path / "runs" / f"{run_id}.receipt"
    path.chmod(0o444)
    try:
        for use in (receipts.create, _enter(receipts.take_over)):
            with pytest.raises(ReceiptAccessError, match=str(run_id)) as caught:
                use([run_id])
            assert "read-only" in str(caught.value)
            assert str(path) in str(caught.value)
        assert path.read_bytes() == b"claimed\n"
    finally:
        path.chmod(0o666)
    receipts.create([run_id])


def test_receipt_folder_that_cannot_be_made_names_the_run(tmp_path: Path) -> None:
    (tmp_path / "runs").write_text("a file, not a folder")
    run_id = uuid.uuid4()
    with pytest.raises(ReceiptAccessError, match=str(run_id)):
        RunReceipts(tmp_path / "runs").create([run_id])


def test_missing_receipt_is_refused_unless_the_owner_released_it(
    receipts: RunReceipts, tmp_path: Path
) -> None:
    run_id = uuid.uuid4()
    for use in (receipts.execute_once, receipts.take_over):
        with pytest.raises(MissingReceiptError), use([run_id]):
            pytest.fail("Nothing proves that this run is over")
    with RunReceipts(tmp_path / "runs", allow_missing=True).take_over([run_id]):
        pass


def test_executing_process_keeps_its_run_until_it_ends(
    receipts: RunReceipts, tmp_path: Path
) -> None:
    run_id = uuid.uuid4()
    receipts.create([run_id])
    released = RunReceipts(tmp_path / "runs", allow_missing=True)
    with executor(tmp_path / "runs", run_id) as process:
        for use in (receipts.take_over, receipts.execute_once, released.take_over):
            with pytest.raises(RunStillActiveError), use([run_id]):
                pytest.fail("The other process is still selling")
        end(process, receipts, run_id)


def test_execute_without_a_receipt_never_reads_the_database(
    receipts: RunReceipts,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(RunReceipts, "local", lambda: receipts)
    owned = Mock()
    monkeypatch.setattr(api_worker, "_execute_owned", owned)
    assert api_worker.execute([uuid.uuid4()]) == 1
    owned.assert_not_called()
    assert "has no receipt" in capsys.readouterr().err


def test_child_that_cannot_prepare_leaves_the_review_to_the_supervisor(
    receipts: RunReceipts,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(RunReceipts, "local", lambda: receipts)
    monkeypatch.setattr(api_worker, "os", SimpleNamespace(environ={}))
    monkeypatch.setattr(DatabaseConfig, "from_env", Mock())
    monkeypatch.setattr(AppDatabase, "for_writer", Mock())
    monkeypatch.setattr(CredentialCipher, "from_env", Mock())
    monkeypatch.setattr(run_execution, "prepare_runs", Mock(side_effect=RuntimeError))
    recover = Mock()
    monkeypatch.setattr(run_execution, "recover_interrupted_runs", recover)
    record = Mock(side_effect=OSError)
    monkeypatch.setattr(run_execution, "record_preparation_failure", record)
    run_id = uuid.uuid4()
    receipts.create([run_id])
    assert api_worker.execute([run_id]) == 1
    recover.assert_not_called()
    # P0: the error's name is kept on the runs; a failed write leaves them to recovery.
    assert record.call_args.args[1:] == ([run_id], "RuntimeError")
    err = capsys.readouterr().err
    assert "Could not prepare the runs: RuntimeError" in err
    assert "Could not record the preparation failure: OSError" in err


def _database() -> worker_ownership.WorkerDatabase:
    gate = Mock(ensure=Mock(return_value=False))
    return worker_ownership.WorkerDatabase(Mock(), gate=gate, receipts=Mock())


def test_recovery_waits_for_the_executing_process(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    run_id = uuid.uuid4()
    active = RunStillActiveError("Run is still held.")
    recover = Mock(side_effect=[active, active, [run_id]])
    monkeypatch.setattr(run_execution, "recover_interrupted_runs", recover)
    monkeypatch.setattr(api_worker.time, "sleep", lambda _: None)
    assert api_worker._recover(_database(), lambda: False) == [run_id]
    assert capsys.readouterr().out.count("Waiting for it to finish") == 1


def test_stop_ends_the_wait_without_recovery(monkeypatch: pytest.MonkeyPatch) -> None:
    recover = Mock(side_effect=RunStillActiveError("Run is still held."))
    monkeypatch.setattr(run_execution, "recover_interrupted_runs", recover)
    assert api_worker._recover(_database(), lambda: True) is None
    recover.assert_called_once()


def test_unusable_receipt_stops_the_worker_without_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recover = Mock(side_effect=ReceiptAccessError("The receipt cannot be used."))
    monkeypatch.setattr(run_execution, "recover_interrupted_runs", recover)
    with pytest.raises(SystemExit, match="cannot be used. Nothing was changed"):
        api_worker._recover(_database(), lambda: False)
    recover.assert_called_once()


def test_missing_receipt_stops_the_worker_with_the_next_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recover = Mock(side_effect=MissingReceiptError("Run has no receipt."))
    monkeypatch.setattr(run_execution, "recover_interrupted_runs", recover)
    with pytest.raises(SystemExit, match="--release-unowned"):
        api_worker._recover(_database(), lambda: False)
