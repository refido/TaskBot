"""One queue for the owner's maintenance requests (parity step I1, migration 011).

The API side (`submit`, `read_job`, `cancel_job`) stores a request once per Idempotency-Key.
The worker side is `MaintenanceTurn`: the supervisor calls `take` before each claim, so a
full queue of runs cannot starve a request, and one request at a time cannot starve the runs.

A feature gives the worker a handler for its kind. A handler does its work and calls
`finish` in the same transaction as its last write, so the result and the work are stored
together or not at all. It raises `Refused` when the request cannot be done and `Wait` when
something else is busy; both mean that it changed nothing. A job that signs in to the shop
raises `Ended` once its login may have happened, and it never waits for a later turn.
A result has known words and counts only, never what a customer or a page said.

A job runs at most once. A job that a dead worker left running becomes `interrupted`, and
only the owner can ask again. A kind without a handler here is left alone; a kind whose
switch is off is refused.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
import uuid
from collections.abc import Callable, Collection, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Literal

import psycopg2

from src.controllers.context import ControllerContext
from src.controllers.errors import ConflictError, NotFoundError, UnavailableError
from src.database.app_store import maintenance_lock, maintenance_store
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.app_store.maintenance_store import (
    SHOP_LOGIN_KINDS,
    Confirmed,
    Job,
    Kind,
    State,
)

# How often a job may find something busy before it is refused, as for deduplication.
MAX_WAITS = 10
# How long the queue rests after an error of its own, and while migration 011 is missing.
REST_SECONDS = 60.0

type Finish = Callable[[Cursor, str, Mapping[str, object]], None]
type Handler = Callable[[Job, Finish], None]


class Refused(Exception):
    """The request cannot be done. Nothing was changed."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Wait(Refused):
    """Something else is busy. Nothing was changed, and a later turn may succeed."""


class Ended(Exception):
    """The work began and did not succeed. It is not repeated."""

    def __init__(
        self,
        state: Literal["failed", "interrupted"],
        code: str,
        result: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(code)
        self.state = state
        self.code = code
        self.result = result or {}


@dataclass(frozen=True, slots=True)
class NewJob:
    """An accepted request, with what the API saw for the worker to check again."""

    lifetime: timedelta
    operator_id: str | None = None
    run_id: uuid.UUID | None = None
    seen: Mapping[str, object] = field(default_factory=dict)


# --- API side ----------------------------------------------------------------------------


def _digest(value: object) -> bytes:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).digest()


@contextmanager
def _transaction(context: ControllerContext) -> Iterator[Cursor]:
    unavailable = UnavailableError(
        "The maintenance queue is unavailable. Check migration 011 and its grants.",
        code="maintenance_unavailable",
    )
    try:
        with context.transaction() as cursor:
            if not maintenance_store.is_installed(cursor):
                raise unavailable
            yield cursor
    except psycopg2.Error as exc:
        if exc.pgcode != "42501":
            raise
        raise unavailable from exc


def submit(
    context: ControllerContext,
    kind: Kind,
    key: str,
    body: Mapping[str, object],
    prepare: Callable[[Cursor], NewJob],
    confirm: Callable[[], Confirmed] | None = None,
    before_commit: Callable[[Job], None] = lambda _: None,
) -> tuple[Job, bool]:
    """Queue a request, or return the job that the same key already made.

    `prepare` checks the request and raises a `ControllerError` to refuse it. It does not
    run for a repeated request, because the first one may have changed its answer.
    `confirm` is the owner's confirmation: every kind that signs in to the shop needs it,
    and it comes last, so a request that cannot be done costs no try. Only
    `owner_action.OwnerActions` provides it.
    `before_commit` may do what must have happened before a worker can see the job. When it
    raises, there is no job.
    """
    if (confirm is not None) != (kind in SHOP_LOGIN_KINDS):
        raise ValueError(f"{kind} was asked without its own kind of confirmation.")
    digest = _digest(body)
    with _transaction(context) as cursor:
        # One request at a time: an equal one then finds the first, not a conflict.
        maintenance_lock.lock_ledger(cursor)
        found = maintenance_store.find_by_key(cursor, kind, _digest(key))
        if found is not None:
            if found[1] != digest:
                raise ConflictError(
                    "This Idempotency-Key was used with a different request.",
                    code="idempotency_key_reused",
                )
            return found[0], False
        new = prepare(cursor)
        confirmed = None
        if confirm is not None:
            if maintenance_store.shop_login_busy(cursor):
                raise ConflictError(
                    "Another job that signs in to the shop is queued or running.",
                    code="shop_login_busy",
                )
            confirmed = confirm()
        maintenance_store.expire(cursor)
        job = maintenance_store.insert_job(
            cursor,
            kind=kind,
            key=_digest(key),
            digest=digest,
            lifetime=new.lifetime,
            operator_id=new.operator_id,
            run_id=new.run_id,
            request=new.seen,
            confirmed=confirmed,
        )
        if job is None:
            raise ConflictError(
                "The same maintenance is already queued or running.",
                code="maintenance_in_progress",
            )
        before_commit(job)
        return job, True


def find_job(
    context: ControllerContext, kind: Kind, key: str, close: Callable[[], object]
) -> Job | None:
    """The job of a request whose answer was lost, or None. This queues nothing.

    `close` must make sure that a later request with this key is refused, so None stays
    true. A request that is being stored comes first: this waits for it and finds its job.
    """
    with _transaction(context) as cursor:
        maintenance_lock.lock_ledger(cursor)
        close()
        found = maintenance_store.find_by_key(cursor, kind, _digest(key))
    return None if found is None else found[0]


def _require(cursor: Cursor, job_id: uuid.UUID, kinds: Collection[Kind]) -> Job:
    job = maintenance_store.get_job(cursor, job_id)
    if job is None or job.kind not in kinds:
        raise NotFoundError(
            "No maintenance job has this ID.", code="maintenance_job_not_found"
        )
    return job


def read_job(
    context: ControllerContext, job_id: uuid.UUID, kinds: Collection[Kind]
) -> Job:
    with _transaction(context) as cursor:
        return _require(cursor, job_id, kinds)


def cancel_job(
    context: ControllerContext, job_id: uuid.UUID, kinds: Collection[Kind]
) -> Job:
    with _transaction(context) as cursor:
        _require(cursor, job_id, kinds)
        cancelled = maintenance_store.cancel(cursor, job_id)
        job = _require(cursor, job_id, kinds)
        if not cancelled and job.state != "cancelled":
            raise ConflictError(
                "Only a queued maintenance job can be cancelled.",
                code="maintenance_job_not_queued",
            )
        return job


# --- Worker side -------------------------------------------------------------------------


class _JobEnded(RuntimeError):
    """The job ended before its result came. The transaction must roll back."""


def _failure(exc: Exception) -> tuple[State, str]:
    """A fixed code for an error of a handler, whose text may hold customer data."""
    if not isinstance(exc, psycopg2.Error):
        return "failed", "internal_error"
    if exc.pgcode is None or exc.pgcode.startswith("08"):
        # An error without a code is a lost connection when it is one of these two.
        lost = isinstance(exc, psycopg2.OperationalError | psycopg2.InterfaceError)
        return "failed", "database_connection_lost" if lost else "database_error"
    if exc.pgcode == "42501":
        return "refused", "writer_permissions"
    if exc.pgcode in {"57014", "25P04"}:
        return "failed", "database_timeout"
    return "failed", "database_error"


# Another session holds a lock, or won a deadlock.
_BUSY = frozenset({"55P03", "40P01"})


class MaintenanceTurn:
    """The worker's turn at the queue: at most one job, and never an error for the caller."""

    def __init__(
        self, database: AppDatabase, handlers: Mapping[Kind, Handler | None]
    ) -> None:
        self._database = database
        self._handlers = {kind: run for kind, run in handlers.items() if run}
        self._off = tuple(kind for kind, run in handlers.items() if run is None)
        self._rests_until = 0.0

    def take(self) -> bool:
        """Run the next job; False when there is none, or when the queue has to rest."""
        if time.monotonic() < self._rests_until:
            return False
        try:
            job = self._claim()
            if job is not None:
                self._run(job, self._handlers[job.kind])
            return job is not None
        except Exception as exc:  # noqa: BLE001 - maintenance must never end the sales.
            self._rests_until = time.monotonic() + REST_SECONDS
            print(
                f"The maintenance queue rests after {type(exc).__name__}.",
                file=sys.stderr,
                flush=True,
            )
            return False

    def _claim(self) -> Job | None:
        with self._database.transaction() as cursor:
            cursor.execute("SELECT set_config('statement_timeout', '2s', true)")
            if not maintenance_store.is_installed(cursor):
                self._rests_until = time.monotonic() + REST_SECONDS
                return None
            # Only one worker runs, and it is here. So nobody works on these any more.
            maintenance_store.end_all(
                cursor,
                [*self._handlers, *self._off],
                before="running",
                after="interrupted",
                code="interrupted",
            )
            maintenance_store.expire(cursor)
            maintenance_store.end_all(
                cursor,
                self._off,
                before="queued",
                after="refused",
                code="capability_disabled",
            )
            return maintenance_store.claim(cursor, tuple(self._handlers))

    def _run(self, job: Job, handler: Handler) -> None:
        def finish(cursor: Cursor, code: str, result: Mapping[str, object]) -> None:
            if not maintenance_store.finish(
                cursor, job.job_id, "succeeded", code, result
            ):
                raise _JobEnded

        try:
            handler(job, finish)
        except Wait as exc:
            self._wait(job, exc.code)
        except Refused as exc:
            self._end(job, "refused", exc.code)
        except Ended as exc:
            self._end(job, exc.state, exc.code, exc.result)
        except Exception as exc:  # noqa: BLE001 - only its fixed code is kept.
            if (
                isinstance(exc, psycopg2.Error)
                and exc.pgcode in _BUSY
                and job.kind not in SHOP_LOGIN_KINDS
            ):
                self._wait(job, "database_busy")
            else:
                # After a lost connection the work may have been stored all the same.
                # Then the job has already ended, and this changes nothing.
                self._end(job, *_failure(exc))

    def _wait(self, job: Job, code: str) -> None:
        # The owner confirmed a login for now, not for a later turn.
        if job.kind in SHOP_LOGIN_KINDS or job.waits + 1 >= MAX_WAITS:
            self._end(job, "refused", code)
            return
        with self._database.transaction() as cursor:
            maintenance_store.put_back(cursor, job.job_id)

    def _end(
        self,
        job: Job,
        state: State,
        code: str,
        result: Mapping[str, object] | None = None,
    ) -> None:
        with self._database.transaction() as cursor:
            maintenance_store.finish(cursor, job.job_id, state, code, result or {})
