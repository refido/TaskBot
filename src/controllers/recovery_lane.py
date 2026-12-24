"""Give recovery that needs no shop login its turn, between runs and beside them.

The supervisor sells with one group of runs at a time and waits for it. `RecoveryLane`
is the one place where recovery runs meanwhile:

- `before_claim` gives recovery a turn before every claim, so a full queue cannot starve it.
- `beside_runs` serves the operators that do not sell while a group of runs is active.

Both do the same work: the owner's queued decisions (`recovery_actions`), and the outcomes
that are already recorded and only wait for their last steps (`stored_outcomes`). The two
kinds take turns, and so do the operators, so neither a backlog of decisions nor one slow
operator starves the rest. Nothing here opens the shop, so it cannot end a selling session.

One recovery thread exists at a time. The supervisor waits for it only for a bounded time,
because a stalled disk or database must not hold up the end of a run, a stop or another
operator. A step that outlives the wait still holds its operator's journal lease, so that
operator cannot be claimed; every other operator goes on. The thread works under the
newest shift, so a step that stalled before a group serves that group once it ends.

Without Rekap settlement a run does not ask again before a sale. Then no run may start
while a step still writes, and `before_claim` says so.
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from threading import Condition, Thread

from src.controllers.recovery_actions import process_next_recovery
from src.controllers.stored_outcomes import (
    OutcomeWaitsError,
    finish_stored_outcomes,
    stopped_operators,
)
from src.database.app_store.connection import AppDatabase
from src.database.app_store.operator_registry import OperatorRecord
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.shared.rekap_settlement_projection import settlement_enabled

# How long a claim waits for recovery, and how long the end of a group or a stop does.
TURN_SECONDS = 15.0
LEAVE_SECONDS = 5.0
IDLE_SECONDS = 1.0
# A failed step is tried again after this long, doubling up to the last value. The owner's
# decisions expire after ten minutes, so the last value stays well below that.
RETRY_SECONDS = (5.0, 60.0)

_DECISIONS = "decisions"


class _Retries:
    """When each step may run again after it failed."""

    def __init__(self) -> None:
        self._next: dict[str, tuple[float, float]] = {}

    def due(self, step: str) -> bool:
        return time.monotonic() >= self._next.get(step, (0.0, 0.0))[0]

    def failed(self, step: str) -> None:
        first, last = RETRY_SECONDS
        wait = min(self._next.get(step, (0.0, first / 2))[1] * 2, last)
        self._next[step] = (time.monotonic() + wait, wait)

    def passed(self, step: str) -> None:
        self._next.pop(step, None)


@dataclass(frozen=True, eq=False)
class _Shift:
    """One permission to begin steps: until `deadline`, once or again and again."""

    deadline: float
    repeats: bool


class RecoveryLane:
    def __init__(
        self,
        database: AppDatabase,
        config: DatabaseConfig,
        *,
        decisions: bool,
        stopping: Callable[[], bool],
    ) -> None:
        self._database = database
        self._config = config
        self._decisions = decisions
        self._stopping = stopping
        self._retries = _Retries()
        # Whose turn it is. Kept between shifts, because a short one may end after one step.
        self._decision_next = True
        self._last_operator = ""
        # Whether the last turn before a claim was too long for that claim.
        self._late = False
        # Guards the two below. The thread ends itself under this lock when no shift is
        # left, so a new shift either reaches it or starts another thread.
        self._changed = Condition()
        self._shift: _Shift | None = None
        self._thread: Thread | None = None

    def before_claim(self) -> bool:
        """Serve the waiting recovery, for at most `TURN_SECONDS`; may a run start now?"""
        # After a turn that kept a run waiting, that run comes first, also when the late
        # step has ended meanwhile. Otherwise slow steps would keep every run waiting.
        if not self._late:
            self._open(_Shift(time.monotonic() + TURN_SECONDS, repeats=False))
        self._late = not (self._close(TURN_SECONDS) or settlement_enabled())
        return not self._late

    @contextmanager
    def beside_runs(self) -> Iterator[None]:
        """Serve the operators without a running run until this context ends.

        Only with Rekap settlement on. Its fence makes the selling process ask about each
        customer before the sale; without it a sale recorded here could be sold again.
        """
        if settlement_enabled():
            self._open(_Shift(float("inf"), repeats=True))
        try:
            yield
        finally:
            with self._changed:
                self._shift = None
                self._changed.notify_all()
            self._close(LEAVE_SECONDS)

    def _open(self, shift: _Shift) -> None:
        with self._changed:
            self._shift = shift
            self._changed.notify_all()
            if not self._working():
                self._thread = Thread(
                    target=self._work, name="recovery-lane", daemon=True
                )
                self._thread.start()

    def _close(self, seconds: float) -> bool:
        """Wait for the thread to end; False when a step still runs after `seconds`."""
        deadline = time.monotonic() + seconds
        with self._changed:
            while self._working():
                if self._stopping():
                    deadline = min(deadline, time.monotonic() + LEAVE_SECONDS)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    print(
                        "Recovery is taking long. The other operators go on without it."
                        if settlement_enabled()
                        else "Recovery is taking long. No run starts until it ends.",
                        file=sys.stderr,
                        flush=True,
                    )
                    return False
                self._changed.wait(min(remaining, 0.2))
        return True

    def _working(self) -> bool:
        # A thread that died on an error it could not report left itself here.
        return self._thread is not None and self._thread.is_alive()

    def _work(self) -> None:
        while True:
            with self._changed:
                shift = self._shift
                if (
                    shift is None
                    or time.monotonic() >= shift.deadline
                    or self._closed(shift)
                ):
                    self._shift = self._thread = None
                    self._changed.notify_all()
                    return
            self._serve(shift)
            with self._changed:
                if self._shift is shift and not shift.repeats:
                    self._shift = None
                elif self._shift is shift:
                    self._changed.wait(IDLE_SECONDS)

    def _closed(self, shift: _Shift) -> bool:
        return self._shift is not shift or self._stopping()

    def _serve(self, shift: _Shift) -> None:
        """One round: each waiting decision and each operator's recorded outcomes.

        It does at least one step, or a slow database could use up every turn before one.
        """
        operators: list[OperatorRecord] = []

        def find() -> bool:
            operators.extend(stopped_operators(self._database))
            return True

        self._step("operators", find)
        # The one after the last served operator comes first.
        operators.sort(
            key=lambda operator: (
                operator.operator_id <= self._last_operator,
                operator.operator_id,
            )
        )
        decisions = self._decisions
        begun = False
        while (decisions or operators) and not self._closed(shift):
            if begun and time.monotonic() >= shift.deadline:
                return
            begun = True
            if decisions and (self._decision_next or not operators):
                self._decision_next = False
                decisions = self._step(
                    _DECISIONS,
                    partial(process_next_recovery, self._database, self._config),
                )
            else:
                self._decision_next = True
                operator = operators.pop(0)
                self._last_operator = operator.operator_id
                self._step(
                    operator.operator_id,
                    partial(
                        finish_stored_outcomes, self._database, self._config, operator
                    ),
                )

    def _step(self, name: str, step: Callable[[], bool]) -> bool:
        """Run one step; a failure waits for its own retry and stops nothing else."""
        if not self._retries.due(name):
            return False
        try:
            served = step()
        except OutcomeWaitsError:
            self._retries.failed(name)
            return False
        except Exception as exc:  # noqa: BLE001 - recovery must never end supervision.
            self._retries.failed(name)
            print(
                f"Recovery failed and will be tried again: {type(exc).__name__}",
                file=sys.stderr,
                flush=True,
            )
            return False
        self._retries.passed(name)
        return served
