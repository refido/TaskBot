"""What the worker needs for a job that signs in to the shop (parity P10 and P11).

Such a job runs a browser in a process of its own. `ShopLogins` makes sure that its login
never meets another one of the same operator, and that no login is ever repeated:

- `operator_alone` holds the operator's journal lease, which a run and `main.py` need too,
  and only then looks for a running run. A run that is claimed later stays queued.
- `run` starts the process once and waits for it. A stop or the time limit ends it with
  everything that it started. The lease is given back only when nothing of it is left.
- When that cannot be proven, the job fails whatever the process answered, the lease stays
  taken and no other login job starts. The other operators go on, and `settle` gives the
  lease back as soon as the rest has ended.
- `end_left_behind` ends the jobs of a worker that died. It first proves that their
  processes are gone too. Nobody starts them again.

It also knows whom the owner confirmed: the API (`check_ready`), the worker
(`require_confirmed`) and the login's own process (`read_login`) all look at the same facts.
The caller says how a process is started, so this module knows no program and no command.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, closing, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC
from typing import TYPE_CHECKING, Protocol

from src.controllers.errors import ConflictError, NotFoundError
from src.controllers.maintenance_jobs import Ended, Refused
from src.controllers.operators import require_operator
from src.controllers.owner_action import Target
from src.controllers.worker_ownership import RunReceipts, RunStillActiveError
from src.database.app_store import (
    maintenance_store,
    operator_registry,
    run_store,
    settings_store,
)
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.app_store.maintenance_store import SHOP_LOGIN_KINDS, Job, Kind
from src.database.app_store.operator_registry import OperatorRecord
from src.database.app_store.settings_store import RuntimeSettings
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.database.quota_delivery.quota_journal import QuotaJournal, recovery_directory
from src.database.quota_delivery.recovery_reader import (
    JournalLocation,
    needs_owner_check,
)

if TYPE_CHECKING:
    from src.shared.config import Config
    from src.shared.credential_cipher import CredentialCipher

# How a login's process says that it did not even begin. It answers with an exit code only.
NOTHING_STARTED = {
    11: "operator_changed",
    12: "operator_without_credentials",
    13: "credentials_unreadable",
}
# How long the end of a process and of everything it started may take.
END_SECONDS = 10.0
_POLL_SECONDS = 0.2


# --- Whom the owner confirmed ------------------------------------------------------------


def check_ready(operator_id: str, cursor: Cursor) -> Mapping[str, object]:
    """Whether the operator can sign in now, and what the owner confirms with that."""
    operator = require_operator(cursor, operator_id)
    if operator.operator_id != operator_id:
        # The registry ignores the case, but the job and its files have the exact ID.
        raise NotFoundError("No operator has this ID.", code="operator_not_found")
    if not operator.active:
        raise ConflictError("The operator is inactive.", code="operator_inactive")
    if not operator.has_credentials:
        raise ConflictError(
            "The operator has no stored credentials.",
            code="operator_without_credentials",
        )
    if operator_id in run_store.active_operator_ids(cursor):
        raise ConflictError(
            "The operator has a running run, which uses the same shop session.",
            code="operator_busy",
        )
    return {"identity": _identity(cursor, operator)}


def _identity(cursor: Cursor, operator: OperatorRecord) -> str:
    """A digest of whom the owner confirmed: any later change gives another one."""
    seen = [
        operator.operator_id,
        operator.display_name,
        operator.legacy_table,
        operator.active,
        *(
            None if moment is None else moment.astimezone(UTC).isoformat()
            for moment in (
                operator.created_at,
                operator.updated_at,
                operator.credentials_updated_at,
            )
        ),
        settings_store.read_settings(cursor).url_application,
    ]
    return hashlib.sha256(json.dumps(seen).encode()).hexdigest()


def require_confirmed(job: Job, cursor: Cursor, operator: OperatorRecord) -> None:
    if not operator.active or _identity(cursor, operator) != job.request["identity"]:
        raise Refused("operator_changed")


@dataclass(frozen=True, slots=True)
class Login:
    """What the process of a job needs to sign in, all from one look at the database."""

    job: Job
    operator_id: str
    settings: RuntimeSettings
    email: str = field(repr=False)
    pin: str = field(repr=False)

    def config(self) -> Config:
        from src.shared.config import Config
        from src.shared.settings import AccountSettings, AppSettings

        account = AccountSettings(self.email, self.pin, (), self.operator_id)
        return Config(
            AppSettings(
                url_application=self.settings.url_application,
                accounts=(account,),
                headless=self.settings.headless,
                mask_nik=self.settings.mask_nik,
            )
        )


def kind_of(database: AppDatabase, job_id: uuid.UUID) -> Kind | None:
    """What the job is for, or None when nobody asked for it."""
    with database.transaction(readonly=True) as cursor:
        job = maintenance_store.get_job(cursor, job_id)
    return None if job is None else job.kind


def read_login(
    database: AppDatabase, cipher: CredentialCipher, job_id: uuid.UUID, kind: Kind
) -> Login:
    """Check once more, in the login's own process, whom the owner confirmed."""
    with database.transaction() as cursor:
        # One snapshot: what is checked here is what the login uses, whatever changes
        # between two of these reads.
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        job = maintenance_store.get_job(cursor, job_id)
        if job is None or job.kind != kind or job.state != "running":
            raise ValueError("This job does not run.")
        operator_id = Target.of(job).operator_id
        operator = operator_registry.get_operator(cursor, operator_id)
        if operator is None:
            raise Refused("operator_changed")
        require_confirmed(job, cursor, operator)
        stored = operator_registry.read_credentials(cursor, operator_id)
        if stored is None:
            raise Refused("operator_without_credentials")
        try:
            email = cipher.decrypt(stored.email_ciphertext)
            pin = cipher.decrypt(stored.pin_ciphertext)
        except Exception:  # noqa: BLE001 - its text is not for anybody.
            raise Refused("credentials_unreadable") from None
        settings = settings_store.read_settings(cursor)
    return Login(job, operator_id, settings, email, pin)


# --- The worker --------------------------------------------------------------------------


class Program(Protocol):
    """A started process with everything that it starts itself."""

    @property
    def processes(self) -> Sequence[subprocess.Popen[bytes]]: ...

    def empty(self) -> bool: ...

    def kill(self) -> None: ...

    def close(self) -> None: ...


type Launch = Callable[[Job], Program]


def receipts() -> RunReceipts:
    """One file per job that started, like the runs have. A job without one never did."""
    return RunReceipts.local(allow_missing=True)


class ShopLogins:
    def __init__(
        self,
        database: AppDatabase,
        config: DatabaseConfig,
        launch: Launch,
        *,
        stopping: Callable[[], bool] = lambda: False,
    ) -> None:
        self._database = database
        self._config = config
        self._launch = launch
        self._stopping = stopping
        # A process that did not end, and the lease that it still needs.
        self._unended: Program | None = None
        self._kept = ExitStack()
        # An earlier worker may have left a login that this one could not look for.
        self._unknown = False

    def end_left_behind(self) -> list[Job]:
        """End the jobs that a dead worker left running.

        Raises `RunStillActiveError` while the process of one still runs. Nothing else
        stops the worker, because an export must never end the sales. It makes no login of
        its own then.
        """
        try:
            with ExitStack() as held, self._database.transaction() as cursor:
                if not maintenance_store.is_installed(cursor):
                    return []
                jobs = maintenance_store.running_jobs(cursor, SHOP_LOGIN_KINDS)
                held.enter_context(receipts().take_over([job.job_id for job in jobs]))
                maintenance_store.end_all(
                    cursor,
                    SHOP_LOGIN_KINDS,
                    before="running",
                    after="interrupted",
                    code="interrupted",
                )
        except RunStillActiveError:
            raise
        except Exception as exc:  # noqa: BLE001 - only its type is shown.
            self._unknown = True
            print(
                f"Earlier shop logins were not checked: {type(exc).__name__}.",
                file=sys.stderr,
                flush=True,
            )
            return []
        receipts().retire([job.job_id for job in jobs])
        return jobs

    def settle(self) -> bool:
        """Whether no process is left. Then the lease that it needed is given back."""
        if self._unknown:
            return False
        if self._unended is not None:
            if not _is_empty(self._unended):
                return False
            self._unended.close()
            self._unended = None
            self._kept.close()
        return True

    @contextmanager
    def operator_alone(
        self, job: Job, check: Callable[[Cursor, OperatorRecord], None]
    ) -> Iterator[None]:
        """Keep every other login of the job's operator away.

        `check` raises `Refused` when the operator is no longer what the owner confirmed.
        """
        if not self.settle():
            raise Refused("previous_login_not_ended")
        operator_id = Target.of(job).operator_id
        with self._database.transaction(readonly=True) as cursor:
            operator = operator_registry.get_operator(cursor, operator_id)
        if operator is None:
            raise Refused("operator_changed")
        with ExitStack() as held:
            held.enter_context(_lease(self._config, operator))
            # After the lease: a claim takes it before its run becomes running.
            with self._database.transaction() as cursor:
                if operator_id in run_store.active_operator_ids(cursor):
                    raise Refused("operator_busy")
                current = operator_registry.get_operator(cursor, operator_id)
                if current is None or current.legacy_table != operator.legacy_table:
                    raise Refused("operator_changed")
                check(cursor, current)
            try:
                yield
            finally:
                if self._unended is not None:
                    self._kept = held.pop_all()

    def run(self, job: Job, seconds: float, private: str | None = None) -> int:
        """Start the job's process, once, and wait for its exit code.

        An exit code means that nothing of the process is left. `private` goes to the
        process's standard input, because every program can see its command line, and what
        it starts gets its environment.
        """
        receipts().create([job.job_id])
        try:
            program = self._launch(job)
        except BaseException:
            receipts().retire([job.job_id])  # Nothing was started.
            raise
        try:
            if private is not None:
                _tell(program, private)
            code = self._watch(program, seconds)
        finally:
            if _end(program):
                program.close()
                receipts().retire([job.job_id])
            else:
                self._unended = program
                print(
                    "A shop login did not end. Its operator waits; the others go on.",
                    file=sys.stderr,
                    flush=True,
                )
        if self._unended is not None:
            raise Ended("failed", "login_not_ended")
        return code

    def _watch(self, program: Program, seconds: float) -> int:
        deadline = time.monotonic() + seconds
        (process,) = program.processes
        while (code := process.poll()) is None:
            if self._stopping():
                raise Ended("interrupted", "worker_stopped")
            if time.monotonic() >= deadline:
                raise Ended("failed", "took_too_long")
            time.sleep(_POLL_SECONDS)
        return code


@contextmanager
def _lease(config: DatabaseConfig, operator: OperatorRecord) -> Iterator[None]:
    """The operator's journal lease. A sale that is held for review does not matter here."""
    root, table = recovery_directory(), operator.legacy_table
    location = JournalLocation(root, config.host, config.port, config.name)
    if needs_owner_check(location, operator.operator_id, table):
        raise Refused("journal_needs_check")
    destination = (
        config.host.casefold(),
        config.port,
        config.name,
        table,
        operator.operator_id,
    )
    try:
        journal = QuotaJournal(root, destination, operator.operator_id)
    except RuntimeError:
        raise Refused("operator_busy") from None
    except sqlite3.Error, OSError:
        raise Refused("journal_needs_check") from None
    with closing(journal):
        yield


def _tell(program: Program, private: str) -> None:
    (process,) = program.processes
    if process.stdin is None:
        raise ValueError("The process has no standard input for a private value.")
    # A process that has already ended says why itself.
    with suppress(OSError), process.stdin as stream:
        stream.write(private.encode())


def _is_empty(program: Program) -> bool:
    try:
        return program.empty()
    except OSError:
        return False


def _end(program: Program) -> bool:
    """End what is left of a process, its browser too, and prove that it is gone."""
    deadline = time.monotonic() + END_SECONDS
    try:
        program.kill()
    except OSError:
        return False
    while not _is_empty(program):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.05)
    return True
