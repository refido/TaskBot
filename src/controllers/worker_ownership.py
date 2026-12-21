"""Prove who may claim, recover and execute API runs on this PC (F743).

Two fences, because each covers what the other cannot see:

- `WorkerGate` is one PostgreSQL session advisory lock per database, held for the
  supervisor's lifetime. A second supervisor is refused before it changes anything. Every
  supervisor transaction (`WorkerDatabase`) confirms that the lock is still held, and a new
  supervisor waits for the transactions that were already admitted.
- `RunReceipts` is one small local file per claimed run, created before the claim commits.
  The worker process keeps it locked until its last write. Windows releases the lock when
  that process ends, however it ends, so a free lock proves that the execution is over even
  when the supervisor or its database session died first.

A run is taken over only under both. A locked receipt means the worker is still selling;
a missing one means this PC cannot know, and only the owner can decide
(`api_worker.py --release-unowned`). This assumes one PC and one Windows account, as the
quota journal already does (F278). A receipt holds no operator or customer data.
"""

from __future__ import annotations

import os
import sys
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

import psycopg2

from src.database.app_store.connection import AppDatabase, Cursor
from src.database.quota_delivery.quota_journal import recovery_directory

# PostgreSQL's two-integer advisory-lock space, like `maintenance_lock` (keys 1 and 2).
_GATE_KEY = ("taskbot_app.worker_supervisor", 1)
# Shared by every supervisor transaction until it ends; a new supervisor takes it once.
_WRITES_KEY = ("taskbot_app.worker_supervisor", 2)
_CLAIMED = b"claimed\n"
_STARTED = b"started\n"
# Locked past the content, so that the owner of the lock can still read and write it.
_LOCK_OFFSET = 1024


class WorkerOwnershipError(RuntimeError):
    """This process cannot prove that it may change these runs; it must not."""


class WorkerAlreadyRunningError(WorkerOwnershipError):
    """Another supervisor holds the gate of this database."""


class RunStillActiveError(WorkerOwnershipError):
    """A worker process still holds the receipt of a run."""


class MissingReceiptError(WorkerOwnershipError):
    """A running run has no receipt on this PC."""


class ReceiptAccessError(WorkerOwnershipError):
    """This Windows account cannot read or write a receipt."""


class WorkerGate:
    """The supervisor's advisory lock on its own connection."""

    def __init__(self, connect: Callable[[], Any]) -> None:
        self._connect = connect
        self._connection: Any = None
        self._backend: int | None = None

    def ensure(self) -> bool:
        """Hold the gate; True when it had to be taken (again).

        A long sale can outlive an idle connection. Taking the lock again is safe: while
        it was lost another supervisor could not take over a run whose receipt is locked.
        A new holder first waits for the transactions that the previous one had open, and
        every later transaction of the previous one is refused by `admit`.
        """
        if self._connection is not None:
            try:
                with self._connection.cursor() as cursor:
                    cursor.execute("SELECT 1")
                return False
            except psycopg2.Error:
                self.close()
        connection = self._connect()
        try:
            connection.autocommit = True
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_backend_pid() WHERE pg_try_advisory_lock(hashtext(%s), %s)",
                    _GATE_KEY,
                )
                row = cursor.fetchone()
                if row is None:
                    raise WorkerAlreadyRunningError(
                        "Another TaskBot worker is already running for this database."
                    )
                cursor.execute("SET lock_timeout = '5s'")
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(%s), %s)", _WRITES_KEY
                )
        except BaseException as exc:
            connection.close()
            if isinstance(exc, psycopg2.Error) and exc.pgcode == "55P03":
                raise WorkerAlreadyRunningError(
                    "Another TaskBot worker is still writing to this database."
                ) from None
            raise
        self._connection, self._backend = connection, row[0]
        return True

    def admit(self, cursor: Cursor) -> None:
        """Admit a transaction only while the gate is held.

        The order matters: the shared lock comes first and stays until the transaction
        ends. If the gate is lost after the check, a new supervisor still waits for it.
        """
        cursor.execute(
            "SELECT pg_advisory_xact_lock_shared(hashtext(%s), %s)", _WRITES_KEY
        )
        cursor.execute(
            "SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted "
            "AND pid = %s AND classid = hashtext(%s)::oid AND objid = %s AND objsubid = 2",
            (self._backend, *_GATE_KEY),
        )
        if cursor.fetchone() is None:
            raise WorkerOwnershipError("The worker lost its database lock.")

    def close(self) -> None:
        if self._connection is not None:
            with suppress(psycopg2.Error):
                self._connection.close()
        self._connection = self._backend = None


def _lock(stream: BinaryIO) -> bool:
    """Lock without waiting. The system releases the lock when the process ends."""
    try:
        if sys.platform == "win32":
            import msvcrt

            stream.seek(_LOCK_OFFSET)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


@contextmanager
def _access(run_id: uuid.UUID, path: Path) -> Iterator[None]:
    """Name the run and the repair when its receipt cannot be read or written."""
    try:
        yield
    except OSError as exc:
        repair = (
            "Give your Windows account write access to that file and its folder, and "
            "clear its read-only setting"
            if isinstance(exc, PermissionError)
            else "Check that the disk works and has free space"
        )
        raise ReceiptAccessError(
            f"The receipt of run {run_id} cannot be used ({type(exc).__name__}): {path}. "
            f"{repair}, then start the worker again."
        ) from exc


class RunReceipts:
    """The claimed runs' receipt files."""

    def __init__(self, root: Path, *, allow_missing: bool = False) -> None:
        self._root = root
        self._allow_missing = allow_missing

    @classmethod
    def local(cls, *, allow_missing: bool = False) -> RunReceipts:
        return cls(recovery_directory() / "runs", allow_missing=allow_missing)

    def _path(self, run_id: uuid.UUID) -> Path:
        return self._root / f"{run_id}.receipt"

    def create(self, run_ids: Sequence[uuid.UUID]) -> None:
        """Write each run's receipt before the claim commits, while its row is locked.

        A receipt can already exist when an earlier claim of this queued run never
        committed. It is used again only if nothing ever started from it. Receipts stay
        after an error, because the outcome of a failed commit is unknown.
        """
        for run_id in run_ids:
            path = self._path(run_id)
            with _access(run_id, path):
                self._root.mkdir(parents=True, exist_ok=True)
                descriptor = os.open(
                    path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
                )
            with _access(run_id, path), os.fdopen(descriptor, "r+b") as stream:
                if not _lock(stream):
                    raise RunStillActiveError(
                        f"Queued run {run_id} is held by a worker process."
                    )
                stream.seek(0)
                # A crash can also cut the first write short.
                if not _CLAIMED.startswith(stream.read()):
                    raise WorkerOwnershipError(
                        f"Queued run {run_id} was already started once."
                    )
                stream.seek(0)
                stream.write(_CLAIMED)
                stream.flush()
                os.fsync(stream.fileno())

    @contextmanager
    def _held(self, run_ids: Sequence[uuid.UUID]) -> Iterator[dict[uuid.UUID, Any]]:
        if len(set(run_ids)) != len(run_ids):
            raise WorkerOwnershipError("A run was given twice.")
        streams: dict[uuid.UUID, Any] = {}
        with ExitStack() as files:
            for run_id in sorted(run_ids):
                path = self._path(run_id)
                try:
                    with _access(run_id, path):
                        stream = files.enter_context(path.open("r+b"))
                except ReceiptAccessError as exc:
                    if not isinstance(exc.__cause__, FileNotFoundError):
                        raise
                    if self._allow_missing:
                        continue
                    raise MissingReceiptError(
                        f"Run {run_id} has no receipt on this PC."
                    ) from None
                if not _lock(stream):
                    raise RunStillActiveError(
                        f"Run {run_id} is still held by a worker process."
                    )
                streams[run_id] = stream
            yield streams

    @contextmanager
    def execute_once(self, run_ids: Sequence[uuid.UUID]) -> Iterator[None]:
        """Keep the runs' receipts locked while executing them. Each run starts once."""
        with self._held(run_ids) as streams:
            for run_id, stream in streams.items():
                with _access(run_id, self._path(run_id)):
                    stream.seek(0)
                    content = stream.read()
                if content != _CLAIMED:
                    raise WorkerOwnershipError(f"Run {run_id} was already started.")
            for run_id, stream in streams.items():
                with _access(run_id, self._path(run_id)):
                    stream.seek(0)
                    stream.write(_STARTED)
                    stream.flush()
                    os.fsync(stream.fileno())
            yield

    @contextmanager
    def take_over(self, run_ids: Sequence[uuid.UUID]) -> Iterator[None]:
        """Prove that no process executes these runs, and keep it so until the end."""
        with self._held(run_ids):
            yield

    def retire(self, run_ids: Sequence[uuid.UUID]) -> None:
        """Delete receipts of finished runs. A leftover file only takes up space."""
        for run_id in run_ids:
            with suppress(OSError):
                self._path(run_id).unlink(missing_ok=True)


@dataclass(frozen=True)
class WorkerDatabase(AppDatabase):
    """The supervisor's database: each transaction first confirms the gate."""

    gate: WorkerGate
    receipts: RunReceipts

    @contextmanager
    def transaction(self, *, readonly: bool = False) -> Iterator[Cursor]:
        with AppDatabase.transaction(self, readonly=readonly) as cursor:
            self.gate.admit(cursor)
            yield cursor


def run_receipts(database: AppDatabase) -> RunReceipts | None:
    """The receipts of a supervisor's database; None for any other caller."""
    return database.receipts if isinstance(database, WorkerDatabase) else None


def supervisor_database(
    database: AppDatabase, *, allow_missing: bool = False
) -> WorkerDatabase:
    return WorkerDatabase(
        connect=database.connect,
        gate=WorkerGate(database.connect),
        receipts=RunReceipts.local(allow_missing=allow_missing),
    )
