"""The session export in the real worker loop and in its own login process (parity P10).

Opt-in like `test_maintenance_jobs_postgres.py`, whose logins and rights this uses. The
supervisor, the queue, the lease, the `--login` process, its exit code and the files are
real. Only the exporter in that process is a stand-in (`fake_session_exporter`), so no
browser opens. `tests/integration/test_session_export_job.py` has the real one. The
passphrase, the account and every record are synthetic.
"""

from __future__ import annotations

import _winapi
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg2
import pytest
from test_api_owner_action import PASSPHRASE, VERIFIER, install_owner_actions
from test_deduplication_postgres import (
    Fixture,
    database,  # noqa: F401 - pytest fixture
)

import api_worker
from src.controllers import (
    operators,
    session_export_job,
    shop_login_jobs,
)
from src.controllers.context import PROJECT_ROOT, ControllerContext
from src.controllers.maintenance_jobs import MaintenanceTurn
from src.controllers.owner_action import Confirmation, OwnerActions, Target
from src.controllers.session_export_files import (
    COUNTS,
    FILES,
    Draft,
    SessionExports,
    export_name,
)
from src.controllers.settings import update_settings
from src.controllers.worker_ownership import ReceiptAccessError, RunReceipts
from src.database.app_store import maintenance_store
from src.database.app_store.maintenance_store import Job, State
from src.database.quota_delivery.quota_journal import QuotaJournal, recovery_directory
from src.shared.credential_cipher import CredentialCipher, generate_key
from src.shared.owner_passphrase import VARIABLE, Verifier

HARNESS = PROJECT_ROOT / "tests" / "harness"
SECRET = "sentinel-session-secret"
EMAIL, PIN = "first.operator@example.invalid", "fixture-pin-1"
SHOP = "http://127.0.0.1:9/merchant"
OPERATOR = "operator_01"


@dataclass
class Desk:
    """The owner who asks for an export, and the worker that makes it."""

    db: Fixture
    owner: OwnerActions
    monkeypatch: pytest.MonkeyPatch
    folder: Path
    source: dict[str, str]
    api: ControllerContext

    @property
    def stop(self) -> Path:
        return self.folder / "stop"

    def ask(self, key: str = "request-1", operator_id: str = OPERATOR) -> UUID:
        challenge = self.owner.challenge(
            self.api, Target("session_export", operator_id)
        )
        job, created = session_export_job.request_export(
            self.api,
            self.owner,
            operator_id,
            Confirmation(challenge.challenge_id, challenge.text, PASSPHRASE),
            key=key,
            client="gui",
        )
        assert created
        return job.job_id

    def job(self, job_id: UUID) -> Job:
        return session_export_job.read_job(self.api, job_id)

    def ended(self, job_id: UUID) -> tuple[str, str | None]:
        job = self.job(job_id)
        return job.state, job.result_code

    def login(self, mode: str) -> None:
        self.monkeypatch.setenv("TASKBOT_TEST_EXPORT", mode)

    def logins(self) -> list[dict[str, Any]]:
        path = self.folder / "logins.txt"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text().splitlines()]

    def supervise(self, *, turns: int = 2) -> None:
        """Run the real supervisor for so many turns. The timer only ends a hung test."""
        take = MaintenanceTurn.take
        taken: list[bool] = []

        def counted(turn: MaintenanceTurn) -> bool:
            taken.append(take(turn))
            if len(taken) >= turns:
                self.stop.touch()
            return taken[-1]

        limit = threading.Timer(60, self.stop.touch)
        limit.start()
        try:
            with self.monkeypatch.context() as patch:
                patch.setattr(MaintenanceTurn, "take", counted)
                api_worker.supervise(self.stop)
        finally:
            limit.cancel()
            self.stop.unlink(missing_ok=True)

    def sql(self, statement: str, *values: object) -> None:
        with self.db.admin.transaction() as cursor:
            cursor.execute(statement, values)

    def stored(self) -> str:
        """Everything that the database keeps about jobs and owner actions."""
        with self.db.admin.transaction() as cursor:
            cursor.execute(
                "SELECT (SELECT coalesce(string_agg(to_jsonb(j)::text, ' '), '') "
                "FROM taskbot_app.maintenance_job AS j) || "
                "(SELECT coalesce(string_agg(to_jsonb(a)::text, ' '), '') "
                "FROM taskbot_app.owner_action_attempt AS a)"
            )
            return str(cursor.fetchone()[0])

    def destination(self, table: str = "OPERATOR_1") -> tuple[object, ...]:
        config = self.db.config
        return (config.host, config.port, config.name, table, OPERATOR)

    def lease_is_free(self) -> bool:
        try:
            QuotaJournal(recovery_directory(), self.destination(), OPERATOR).close()
        except RuntimeError:
            return False
        return True

    def start_run(self) -> None:
        self.sql(
            "INSERT INTO taskbot_app.run (run_id, operator_id, source, status, "
            "idempotency_key, request_digest, started_at) VALUES (gen_random_uuid(), "
            "%s, 'database_queue', 'running', 'other-run', '\\x00', now())",
            OPERATOR,
        )


def exports() -> list[str]:
    return [export.name for export in session_export_job.list_exports()]


def files() -> list[str]:
    """What is left in the place of the exports, except the lock of the module."""
    root = SessionExports.local().folder(OPERATOR, datetime.now(UTC)).parent.parent
    return [
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name != "in-use.lock"
    ]


@pytest.fixture
def desk(
    database: Fixture,  # noqa: F811 - fixture
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Desk]:
    install_owner_actions(database)
    key = generate_key()
    config = database.config
    source = {
        "DB_HOST": config.host,
        "DB_PORT": str(config.port),
        "DB_NAME": config.name,
        "DB_USER": config.user,
        "DB_PASSWORD": config.password,
        "TASKBOT_SECRET_KEY": key,
        "TASKBOT_WORKER_POLL_SECONDS": "0.2",
        session_export_job.SWITCH: "1",
        VARIABLE: VERIFIER,
    }
    for name, value in source.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    startup = tmp_path / "startup"
    startup.mkdir()
    (startup / "sitecustomize.py").write_text("import fake_session_exporter\n")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(startup), str(HARNESS)]))
    monkeypatch.setenv("TASKBOT_TEST_EXPORT", "good")
    monkeypatch.setenv("TASKBOT_TEST_LOGINS", str(tmp_path / "logins.txt"))
    monkeypatch.setenv("TASKBOT_API_TOKEN", SECRET)
    monkeypatch.setenv("DEBUG", "pw:*")
    api = replace(database.api, cipher=CredentialCipher(key))
    operators.set_credentials(api, OPERATOR, email=EMAIL, pin=PIN)
    update_settings(api, {"url_application": SHOP}, expected_version=1)
    yield Desk(
        database,
        OwnerActions(Verifier.parse(VERIFIER)),
        monkeypatch,
        tmp_path,
        source,
        api,
    )


def test_the_owner_gets_one_private_export_and_nothing_else_tells_its_content(
    desk: Desk, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    job_id = desk.ask()

    desk.supervise(turns=3)

    job = desk.job(job_id)
    assert (job.state, job.result_code, job.result) == ("succeeded", "exported", {})
    (export,) = session_export_job.list_exports()
    assert export.name == session_export_job.job_export_name(job)
    assert export.operator_id == OPERATOR
    assert export.counts == {
        "cookie_count": 3,
        "xhr_count": 4,
        "local_storage_items": 2,
        "session_storage_items": 1,
        "storage_origins": 1,
    }
    assert len(export.files) == 8
    assert desk.logins() == [
        {
            "operator": OPERATOR,
            "account": [EMAIL, PIN, SHOP],
            "headless": True,
            "lease_free": False,
            "temporary": True,
            "environment": [],
        }
    ]
    assert desk.lease_is_free()
    assert list((recovery_directory() / "runs").iterdir()) == []
    # The files have the secret. Nothing else does, and nothing names their place.
    shown = capfd.readouterr()
    said = desk.stored() + shown.out + shown.err + caplog.text + repr(export)
    for private in (SECRET, EMAIL, PIN, SHOP, PASSPHRASE, "session-exports"):
        assert private not in said


# --- What fails ends once, leaves nothing and is never repeated --------------------------


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("fail", "export_failed"),
        ("crash", "export_failed"),
        ("no browser", "browser_missing"),
    ],
)
def test_a_login_that_fails_leaves_the_older_export_and_is_not_repeated(
    desk: Desk, capfd: pytest.CaptureFixture[str], mode: str, code: str
) -> None:
    desk.ask("first")
    desk.supervise()
    older = exports()
    kept = files()
    desk.login(mode)
    job_id = desk.ask("second")

    desk.supervise(turns=4)
    desk.supervise(turns=2)  # A new worker does not try again either.

    assert desk.ended(job_id) == ("failed", code)
    assert len(desk.logins()) == 2
    assert exports() == older
    assert files() == kept
    assert desk.lease_is_free()
    shown = capfd.readouterr()
    assert SECRET not in desk.stored() + shown.out + shown.err


def test_a_login_without_an_end_is_ended_with_its_browser(desk: Desk) -> None:
    desk.login("hang")
    desk.monkeypatch.setattr(session_export_job, "LONGEST_SECONDS", 6.0)
    job_id = desk.ask()

    desk.supervise()

    assert desk.ended(job_id) == ("failed", "took_too_long")
    assert len(desk.logins()) == 1
    # Windows deletes no open file, so the browser that held one is gone too.
    assert files() == []
    assert desk.lease_is_free()


def test_a_browser_that_outlives_its_login_is_ended_before_the_export_counts(
    desk: Desk,
) -> None:
    desk.login("browser stays")
    job_id = desk.ask()

    desk.supervise()

    assert desk.ended(job_id) == ("succeeded", "exported")
    (name,) = exports()
    session_export_job.delete_export(name)
    assert files() == []


def test_a_stop_ends_the_login_and_the_next_worker_does_not_repeat_it(
    desk: Desk,
) -> None:
    desk.login("hang")
    job_id = desk.ask()

    def stop() -> None:
        while not desk.logins():
            time.sleep(0.05)
        desk.stop.touch()

    threading.Thread(target=stop, daemon=True).start()
    started = time.monotonic()
    desk.supervise(turns=9)

    assert time.monotonic() - started < 30
    assert desk.ended(job_id) == ("interrupted", "worker_stopped")
    assert files() == []
    assert desk.lease_is_free()
    desk.login("good")
    desk.supervise()
    assert desk.ended(job_id) == ("interrupted", "worker_stopped")
    assert len(desk.logins()) == 1


def test_a_killed_worker_takes_its_login_along_and_the_next_one_cleans_up(
    desk: Desk,
) -> None:
    """The real program from its command line, ended like in the Task Manager."""
    desk.login("hang")
    job_id = desk.ask()
    worker = subprocess.Popen(
        [
            sys.executable,
            str(PROJECT_ROOT / "api_worker.py"),
            "--stop-file",
            str(desk.stop),
        ],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 60
        while not desk.logins() and worker.poll() is None:
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert desk.ended(job_id) == ("running", None)
        assert not desk.lease_is_free()
    finally:
        worker.kill()
        worker.wait(10)

    desk.login("good")
    desk.supervise()

    assert desk.ended(job_id) == ("interrupted", "interrupted")
    assert len(desk.logins()) == 1
    assert exports() == files() == []
    assert desk.lease_is_free()


def test_a_new_worker_waits_for_a_login_that_still_runs(desk: Desk) -> None:
    job_id = desk.ask()
    folder = claim(desk, job_id)
    receipts = RunReceipts.local()
    receipts.create([job_id])
    seen: list[tuple[str, str | None]] = []
    held = receipts.execute_once([job_id])
    held.__enter__()

    def end() -> None:
        time.sleep(2)
        seen.append(desk.ended(job_id))
        held.__exit__(None, None, None)

    thread = threading.Thread(target=end)
    thread.start()
    desk.supervise()
    thread.join()

    assert seen == [("running", None)]
    assert desk.ended(job_id) == ("interrupted", "interrupted")
    assert not folder.exists()
    assert desk.logins() == []


@pytest.mark.parametrize(
    "problem", [psycopg2.OperationalError, ReceiptAccessError, TypeError]
)
def test_a_worker_that_cannot_look_for_an_earlier_login_makes_no_new_one(
    desk: Desk, capfd: pytest.CaptureFixture[str], problem: type[Exception]
) -> None:
    """The worker goes on all the same: an export must never end the sales."""
    job_id = desk.ask()

    def failing(*_: object) -> list[Job]:
        raise problem(SECRET)

    desk.monkeypatch.setattr(maintenance_store, "running_jobs", failing)
    desk.supervise()

    assert desk.ended(job_id) == ("refused", "previous_login_not_ended")
    assert desk.logins() == []
    shown = capfd.readouterr().err
    assert "not checked" in shown and SECRET not in shown


def fill(draft: Draft, started_at: datetime) -> None:
    """All that the login's process writes when it works."""
    (draft.folder / "operator-01").mkdir()
    for name in FILES:
        (draft.folder / "operator-01" / name).write_text(SECRET)
    SessionExports.local().record(OPERATOR, started_at, dict.fromkeys(COUNTS, 1))


def claim(desk: Desk, job_id: UUID) -> Path:
    """What a worker leaves that dies right after the export was made."""
    job: Job | None = None
    with desk.db.worker.transaction() as cursor:
        job = maintenance_store.claim(cursor, maintenance_store.SHOP_LOGIN_KINDS)
    assert job is not None and job.job_id == job_id and job.started_at is not None
    store = SessionExports.local()
    with store.draft(OPERATOR, job.started_at) as draft:
        fill(draft, job.started_at)
        draft.publish()
    return draft.folder


def test_an_export_whose_job_never_succeeded_does_not_stay(desk: Desk) -> None:
    job_id = desk.ask()
    claim(desk, job_id)
    assert len(exports()) == 1

    desk.supervise()

    assert desk.ended(job_id) == ("interrupted", "interrupted")
    assert exports() == files() == []


@pytest.mark.parametrize("problem", ["lock", "job ended"])
def test_an_export_that_cannot_be_recorded_is_deleted(desk: Desk, problem: str) -> None:
    job_id = desk.ask()
    finish = maintenance_store.finish

    def failing(cursor: Any, job: UUID, state: State, *rest: Any) -> bool:
        if state != "succeeded":
            return finish(cursor, job, state, *rest)
        if problem == "lock":
            cursor.execute("DO $$ BEGIN RAISE SQLSTATE '55P03'; END $$")
        return False

    desk.monkeypatch.setattr(maintenance_store, "finish", failing)
    desk.supervise(turns=4)

    code = "database_error" if problem == "lock" else "internal_error"
    assert desk.ended(job_id) == ("failed", code)
    assert len(desk.logins()) == 1
    assert exports() == files() == []


# --- What the owner confirmed ------------------------------------------------------------


def new_credentials(desk: Desk) -> None:
    operators.set_credentials(desk.api, OPERATOR, email="b@example.invalid", pin="2")


def new_shop(desk: Desk) -> None:
    update_settings(
        desk.api, {"url_application": "http://127.0.0.1:9/b"}, expected_version=2
    )


def new_name(desk: Desk) -> None:
    operators.update_operator(desk.api, OPERATOR, display_name="Somebody else")


def inactive(desk: Desk) -> None:
    operators.update_operator(desk.api, OPERATOR, active=False)


def another_operator_with_the_same_id(desk: Desk) -> None:
    operators.delete_operator(desk.api, OPERATOR)
    operators.create_operator(
        desk.api,
        operator_id=OPERATOR,
        display_name="Example one",
        legacy_table="OPERATOR_1",
        email=EMAIL,
        pin=PIN,
    )


def deleted(desk: Desk) -> None:
    operators.delete_operator(desk.api, OPERATOR)


CHANGES = [
    new_credentials,
    new_shop,
    new_name,
    inactive,
    another_operator_with_the_same_id,
    deleted,
]


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("when", ["before the worker", "before the login"])
def test_an_operator_that_changed_after_the_confirmation_is_not_signed_in(
    desk: Desk, change: Callable[[Desk], None], when: str
) -> None:
    job_id = desk.ask()
    if when == "before the worker":
        change(desk)
    else:
        start = shop_login_jobs.ShopLogins.run

        def run(logins: shop_login_jobs.ShopLogins, job: Job, seconds: float) -> int:
            change(desk)
            return start(logins, job, seconds)

        desk.monkeypatch.setattr(shop_login_jobs.ShopLogins, "run", run)

    desk.supervise()

    assert desk.ended(job_id) == ("refused", "operator_changed")
    assert desk.logins() == []
    assert exports() == files() == []


@pytest.mark.parametrize("change", [new_credentials, new_shop])
def test_the_login_uses_only_what_it_has_checked(
    desk: Desk, change: Callable[[Desk], None]
) -> None:
    """The change comes between two reads of the login's own process."""
    desk.monkeypatch.setenv("TASKBOT_TEST_PAUSE", str(desk.folder))
    job_id = desk.ask()

    def meanwhile() -> None:
        while not (desk.folder / "looked").exists():
            time.sleep(0.02)
        change(desk)
        (desk.folder / "go").touch()

    thread = threading.Thread(target=meanwhile, daemon=True)
    thread.start()
    desk.supervise()
    thread.join(30)

    assert desk.ended(job_id) == ("succeeded", "exported")
    (login,) = desk.logins()
    assert login["account"] == [EMAIL, PIN, SHOP]


def test_credentials_that_cannot_be_read_start_no_login(desk: Desk) -> None:
    job_id = desk.ask()
    desk.source["TASKBOT_SECRET_KEY"] = generate_key()
    desk.monkeypatch.setenv("TASKBOT_SECRET_KEY", desk.source["TASKBOT_SECRET_KEY"])

    desk.supervise()

    assert desk.ended(job_id) == ("refused", "credentials_unreadable")
    assert desk.logins() == []


def test_a_job_without_the_owners_confirmation_is_never_done(desk: Desk) -> None:
    """The `--login` process alone, with a job that nobody claimed."""
    job_id = desk.ask()
    RunReceipts.local().create([job_id])

    assert api_worker.main(["--login", str(job_id)]) != 0
    assert api_worker.main(["--login", str(UUID(int=5))]) != 0

    assert desk.ended(job_id) == ("queued", None)
    assert desk.logins() == []


# --- One login per operator --------------------------------------------------------------


def test_a_program_that_uses_the_operator_keeps_the_export_out(desk: Desk) -> None:
    job_id = desk.ask()

    with closing(QuotaJournal(recovery_directory(), desk.destination(), OPERATOR)):
        desk.supervise()

    assert desk.ended(job_id) == ("refused", "operator_busy")
    assert desk.logins() == []


def test_a_run_that_starts_just_before_the_lease_is_seen(desk: Desk) -> None:
    """The order counts: looking for a run first would miss this one."""
    job_id = desk.ask()
    lease = shop_login_jobs._lease

    def late(*arguments: Any) -> Any:
        desk.start_run()
        return lease(*arguments)

    desk.monkeypatch.setattr(shop_login_jobs, "_lease", late)
    with desk.monkeypatch.context() as patch:
        # That run belongs to another worker, so this one must not recover it.
        patch.setattr(api_worker, "_recover", lambda *_: [])
        desk.supervise()

    assert desk.ended(job_id) == ("refused", "operator_busy")
    assert desk.logins() == []


def test_a_sale_that_waits_for_review_does_not_stop_an_export(desk: Desk) -> None:
    with closing(
        QuotaJournal(recovery_directory(), desk.destination(), OPERATOR)
    ) as journal:
        journal.begin("9999000000000001", "2026-12-23T10:00:00+07:00", "synthetic")
    job_id = desk.ask()

    desk.supervise()

    assert desk.ended(job_id) == ("succeeded", "exported")


def test_a_journal_that_cannot_be_opened_stops_an_export(desk: Desk) -> None:
    QuotaJournal(recovery_directory(), desk.destination(), OPERATOR).close()
    (journal,) = recovery_directory().glob("*/pending.sqlite3")
    journal.write_bytes(b"no database")
    job_id = desk.ask()

    desk.supervise()

    assert desk.ended(job_id) == ("refused", "journal_needs_check")
    assert desk.logins() == []


@dataclass
class Stuck:
    """A login that worked, with a browser that cannot be ended."""

    left: bool = True
    closed: bool = False

    @property
    def processes(self) -> list[Any]:
        return [self]

    def poll(self) -> int:
        return 0

    def empty(self) -> bool:
        return not self.left

    def kill(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


def claim_and_publish(desk: Desk) -> str:
    """An export from yesterday evening."""
    started_at = datetime.now(UTC) - timedelta(hours=2)
    with SessionExports.local().draft(OPERATOR, started_at) as draft:
        fill(draft, started_at)
        draft.publish()
    return export_name(OPERATOR, started_at)


def test_the_lease_stays_taken_until_the_browser_is_really_gone(
    desk: Desk, capfd: pytest.CaptureFixture[str]
) -> None:
    desk.monkeypatch.setattr(shop_login_jobs, "END_SECONDS", 0.2)
    older = claim_and_publish(desk)
    stuck = Stuck()

    def launch(job: Job) -> Stuck:
        assert job.started_at is not None
        folder = SessionExports.local().folder(OPERATOR, job.started_at)
        fill(Draft(folder), job.started_at)
        return stuck

    logins = shop_login_jobs.ShopLogins(desk.db.worker, desk.db.config, launch)
    turn = MaintenanceTurn(
        desk.db.worker,
        session_export_job.handlers(desk.db.worker, logins, enabled=True),
    )
    first = desk.ask("first")

    assert turn.take()
    # The export is complete, but its browser could still write to it and use the session.
    assert desk.ended(first) == ("failed", "login_not_ended")
    assert exports() == [older]
    assert not desk.lease_is_free()
    assert "did not end" in capfd.readouterr().err

    second = desk.ask("second")
    assert turn.take()
    assert desk.ended(second) == ("refused", "previous_login_not_ended")
    assert not logins.settle()
    assert not desk.lease_is_free() and not stuck.closed

    stuck.left = False
    assert logins.settle()
    assert desk.lease_is_free() and stuck.closed


# --- Switches, time and retention --------------------------------------------------------


@pytest.mark.parametrize(
    "changed",
    [{session_export_job.SWITCH: "0"}, {session_export_job.SWITCH: ""}, {VARIABLE: ""}],
)
def test_a_worker_with_a_switch_off_makes_no_export_but_still_deletes(
    desk: Desk, changed: Mapping[str, str]
) -> None:
    store = SessionExports.local()
    old = datetime.now(UTC) - timedelta(hours=25)
    with store.draft("operator_02", old) as draft:
        (draft.folder / "x").mkdir()
        for name in FILES:
            (draft.folder / "x" / name).write_text(SECRET)
        store.record("operator_02", old, dict.fromkeys(COUNTS, 1))
        draft.publish()
    job_id = desk.ask()
    for name, value in changed.items():
        desk.monkeypatch.setenv(name, value)

    desk.supervise()

    assert desk.ended(job_id) == ("refused", "capability_disabled")
    assert desk.logins() == []
    assert files() == []


@pytest.mark.parametrize("switch", ["0", "1"])
def test_a_taskbot_folder_that_is_a_link_gets_no_export_and_loses_none(
    desk: Desk, capfd: pytest.CaptureFixture[str], switch: str
) -> None:
    """Runs and journals go on as before. Only the exports refuse the place."""
    started_at = datetime.now(UTC) - timedelta(days=3)
    with SessionExports.local().draft(OPERATOR, started_at) as draft:
        fill(draft, started_at)
        draft.publish()
    place = recovery_directory().parent
    behind = desk.folder / "behind"
    kept = behind / draft.folder.relative_to(place) / "operator-01" / FILES[0]
    place.rename(behind)
    _winapi.CreateJunction(str(behind), str(place))
    desk.source[session_export_job.SWITCH] = switch
    desk.monkeypatch.setenv(session_export_job.SWITCH, switch)
    job_id = desk.ask()

    desk.supervise()

    ends = {
        "0": ("refused", "capability_disabled"),
        "1": ("failed", "files_unavailable"),
    }
    assert desk.ended(job_id) == ends[switch]
    assert desk.logins() == []
    assert kept.read_text() == SECRET
    shown = capfd.readouterr().err
    assert shown.count("Old session exports were not deleted") == 1
    assert str(desk.folder) not in shown


def test_a_worker_that_starts_too_late_does_not_sign_in(desk: Desk) -> None:
    job_id = desk.ask()
    job = desk.job(job_id)
    assert job.expires_at - job.queued_at < timedelta(minutes=5, seconds=5)
    desk.sql(
        "UPDATE taskbot_app.maintenance_job SET queued_at = now() - interval '6 minutes', "
        "expires_at = now() - interval '1 minute'"
    )

    desk.supervise()

    assert desk.ended(job_id) == ("expired", "expired")
    assert desk.logins() == []


def test_old_exports_go_while_the_worker_is_busy_with_a_run(desk: Desk) -> None:
    """A run can take hours, so the purge does not wait for the supervisor's loop."""
    desk.ask()
    desk.supervise()
    assert len(exports()) == 1
    desk.monkeypatch.setattr(session_export_job, "PURGE_SECONDS", 0.05)
    now = datetime.now(UTC) + timedelta(hours=24)

    with session_export_job.purging():
        time.sleep(0.2)
        assert len(files()) > 0
        clock = type("clock", (), {"now": staticmethod(lambda _: now)})
        desk.monkeypatch.setattr(session_export_job, "datetime", clock)
        deadline = time.monotonic() + 10
        while files() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert files() == []


def test_a_purge_that_fails_says_so_once_and_never_ends_the_worker(
    desk: Desk, capfd: pytest.CaptureFixture[str]
) -> None:
    root = SessionExports.local().folder(OPERATOR, datetime.now(UTC)).parent.parent
    root.parent.mkdir(parents=True, exist_ok=True)
    root.write_text("not a folder")

    problem = session_export_job.purge(session_export_job.purge())

    said = capfd.readouterr().err
    assert "ExportFilesError" in problem
    assert said.count("were not deleted") == 1
    assert str(root) not in said
    job_id = desk.ask()
    desk.supervise()
    assert desk.ended(job_id) == ("failed", "files_unavailable")
    assert desk.logins() == []
