"""The owner confirms an action that signs in to the shop (parity I2, Parity Q14).

`OwnerActions` is the shared part for the session export (P10) and the Rekap capture (P11).
A client asks for a challenge, the owner types its text and the passphrase, and `submit`
checks both and queues the job through `maintenance_jobs`.

- A challenge is for one action, operator and day. It lasts two minutes and allows one try:
  a failed check uses it up too. Challenges live in this process, so a restart ends them.
- Every try becomes a row of the audit in a transaction of its own, before the answer. A
  rollback of the request cannot undo it. When it cannot be stored, a right and a wrong
  passphrase get the same answer.
- Five wrong passphrases within 15 minutes lock all owner actions for 15 minutes. That is
  computed from the audit, so a restart does not end it.
- The passphrase is only compared. It is not stored, logged, digested or put in an error.
- The job is for the operator and the day that the owner confirmed. The action's own code
  cannot name others, and the worker reads them with `Target.of`.
"""

from __future__ import annotations

import hmac
import math
import os
import sys
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from threading import Lock
from time import monotonic
from typing import Literal

import psycopg2

from src.controllers import maintenance_jobs
from src.controllers.context import ControllerContext
from src.controllers.errors import (
    ForbiddenError,
    InvalidInputError,
    LockedError,
    UnavailableError,
)
from src.controllers.maintenance_jobs import NewJob
from src.controllers.operators import require_operator
from src.database.app_store import owner_action_store
from src.database.app_store.connection import Cursor
from src.database.app_store.maintenance_store import Client, Confirmed, Job
from src.database.app_store.owner_action_store import Outcome, Refusal
from src.shared.owner_passphrase import Verifier

type Action = Literal["session_export", "rekap_capture"]

CHALLENGE_SECONDS = 120
MAX_FAILURES = 5
LOCK_PERIOD = timedelta(minutes=15)

_WORDS: dict[Action, str] = {"session_export": "export", "rekap_capture": "capture"}
_REFUSED: dict[Refusal, str] = {
    "wrong_passphrase": "The passphrase is wrong.",
    "wrong_text": "The typed text is not the confirmation text.",
    "challenge_expired": "The confirmation took longer than two minutes.",
    "challenge_reused": "This confirmation was already used.",
    "challenge_unknown": "This confirmation is no longer open.",
    "challenge_mismatch": "This confirmation is for another action, operator or day.",
}


@dataclass(frozen=True, slots=True)
class Target:
    """What the owner confirms. Only a Rekap capture has a day."""

    action: Action
    operator_id: str
    day: date | None = None

    def __post_init__(self) -> None:
        if (self.day is None) == (self.action == "rekap_capture"):
            raise InvalidInputError(
                "A Rekap capture needs a day, and a session export has none.",
                code="invalid_day",
                items=[{"field": "day", "reason": "invalid_day"}],
            )

    @classmethod
    def of(cls, job: Job) -> Target:
        """What the owner confirmed, for the worker that does the job.

        The day of a capture is this one, also when the job starts after midnight.
        """
        if job.operator_id is None or (
            job.kind != "session_export" and job.kind != "rekap_capture"
        ):
            raise ValueError("The owner did not confirm this job.")
        day = job.request.get("day")
        return cls(
            job.kind, job.operator_id, None if day is None else date.fromisoformat(day)
        )

    @property
    def text(self) -> str:
        words = [_WORDS[self.action], self.operator_id]
        return " ".join(words if self.day is None else [*words, self.day.isoformat()])


@dataclass(frozen=True, slots=True)
class Challenge:
    challenge_id: uuid.UUID
    text: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class Confirmation:
    """What the owner sent back for a challenge."""

    challenge_id: uuid.UUID
    text: str = field(repr=False)
    passphrase: str = field(repr=False)


@dataclass(slots=True)
class _Open:
    challenge_id: uuid.UUID
    target: Target
    ends: float
    used: bool = False


def _unavailable() -> UnavailableError:
    return UnavailableError(
        "Owner actions are unavailable; nothing was started. Check migration 012 and its "
        "grants.",
        code="owner_actions_unavailable",
    )


def _require_unlocked(locked: timedelta | None) -> None:
    if locked is not None:
        raise LockedError(
            "Too many wrong passphrases. Owner actions are locked for a while.",
            code="owner_actions_locked",
            retry_after=max(1, math.ceil(locked.total_seconds())),
        )


def _windows_account() -> str:
    if sys.platform == "win32":
        return os.getlogin()
    import pwd

    return pwd.getpwuid(os.getuid()).pw_name


class OwnerActions:
    """One per API process, because it holds the open challenges."""

    def __init__(self, verifier: Verifier) -> None:
        self._verifier = verifier
        self._account = _windows_account()
        self._guard = Lock()
        # The newest challenge of each action, also after it was used.
        self._newest: dict[Action, _Open] = {}

    def challenge(self, context: ControllerContext, target: Target) -> Challenge:
        """Ask the owner to confirm. It replaces an open challenge for the same action."""
        try:
            with context.transaction() as cursor:
                if not owner_action_store.is_installed(cursor):
                    raise _unavailable()
                locked = owner_action_store.locked_for(
                    cursor, MAX_FAILURES, LOCK_PERIOD
                )
                require_operator(cursor, target.operator_id)
        except psycopg2.Error as exc:
            raise _unavailable() from exc
        _require_unlocked(locked)
        made = _Open(uuid.uuid4(), target, monotonic() + CHALLENGE_SECONDS)
        with self._guard:
            self._newest[target.action] = made
        expires_at = datetime.now(UTC) + timedelta(seconds=CHALLENGE_SECONDS)
        return Challenge(made.challenge_id, target.text, expires_at)

    def submit(
        self,
        context: ControllerContext,
        target: Target,
        confirmation: Confirmation,
        *,
        key: str,
        client: Client,
        lifetime: timedelta,
        check: Callable[[Cursor], Mapping[str, object]],
        details: Mapping[str, object] | None = None,
        before_commit: Callable[[Job], None] = lambda _: None,
    ) -> tuple[Job, bool]:
        """Queue the confirmed action, or return the job that the same request made.

        `check` raises a `ControllerError` when the action cannot be done now, and returns
        what it saw, for the worker to check again. The job itself is always for `target`.
        `details` are the other choices of the request; a repeated request must have the
        same ones. What `check` returns and a digest of `details` are stored, so never pass
        a customer number or another private value: pass that there was one, and give the
        value itself to the worker in `before_commit`.

        A repeated request returns its job without a check of the passphrase, because it
        starts nothing.
        """
        day = None if target.day is None else target.day.isoformat()
        body = {
            "operator_id": target.operator_id,
            "day": day,
            "challenge_id": str(confirmation.challenge_id),
            "details": dict(details or {}),
        }

        def prepare(cursor: Cursor) -> NewJob:
            require_operator(cursor, target.operator_id)
            seen = {**check(cursor), "day": day}
            return NewJob(lifetime, target.operator_id, seen=seen)

        return maintenance_jobs.submit(
            context,
            target.action,
            key,
            body,
            prepare,
            lambda: self._confirm(context, target, confirmation, client),
            before_commit,
        )

    def close(
        self,
        context: ControllerContext,
        action: Action,
        challenge_id: uuid.UUID,
        key: str,
    ) -> Job | None:
        """The job of a request whose answer was lost, or None. This starts nothing.

        It also uses up the challenge. So None is final: when the request was only slow, it
        is refused as soon as it arrives.
        """
        return maintenance_jobs.find_job(
            context, action, key, lambda: self._use_up(challenge_id)
        )

    def _confirm(
        self,
        context: ControllerContext,
        target: Target,
        confirmation: Confirmation,
        client: Client,
    ) -> Confirmed:
        """Check one try and store how it ended.

        The queue holds its lock during this, so tries come one after another, also from
        another API process: the fifth failure is stored before a sixth is checked.
        """
        refused = self._use_up(confirmation.challenge_id, target)
        try:
            with context.transaction() as cursor:
                if not owner_action_store.is_installed(cursor):
                    raise _unavailable()
                locked = owner_action_store.locked_for(
                    cursor, MAX_FAILURES, LOCK_PERIOD
                )
                outcome: Outcome = (
                    "locked"
                    if locked is not None
                    else refused or self._judge(target, confirmation)
                )
                owner_action_store.record(
                    cursor,
                    action=target.action,
                    operator_id=target.operator_id,
                    outcome=outcome,
                    client=client,
                    windows_account=self._account,
                )
        except psycopg2.Error as exc:
            raise _unavailable() from exc
        _require_unlocked(locked)
        if outcome != "accepted" and outcome != "locked":
            raise ForbiddenError(
                f"{_REFUSED[outcome]} This request started nothing. Ask for a new "
                "confirmation.",
                code=outcome,
            )
        return Confirmed(client, self._account)

    def _use_up(
        self, challenge_id: uuid.UUID, target: Target | None = None
    ) -> Refusal | None:
        with self._guard:
            for found in self._newest.values():
                if found.challenge_id == challenge_id:
                    break
            else:
                return "challenge_unknown"
            if found.used:
                return "challenge_reused"
            found.used = True
        if monotonic() >= found.ends:
            return "challenge_expired"
        return "challenge_mismatch" if found.target != target else None

    def _judge(self, target: Target, confirmation: Confirmation) -> Outcome:
        if not hmac.compare_digest(
            confirmation.text.encode("utf-8", errors="surrogatepass"),
            target.text.encode("utf-8"),
        ):
            return "wrong_text"
        if not self._verifier.accepts(confirmation.passphrase):
            return "wrong_passphrase"
        return "accepted"
