"""The shared queue for maintenance requests (parity step I1) on PostgreSQL.

The API login adds and cancels, the worker login runs. Handlers here are stand-ins, so
these tests are about the queue only. Synthetic data on the verified test cluster.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from datetime import timedelta
from threading import Barrier
from typing import Any
from uuid import UUID, uuid4

import psycopg2
import psycopg2.errors
import pytest
from test_deduplication_postgres import (
    MIGRATIONS,
    Fixture,
    database,  # noqa: F401 - pytest fixture
)

from src.controllers import maintenance_jobs
from src.controllers.errors import ConflictError, NotFoundError, UnavailableError
from src.controllers.maintenance_jobs import (
    Finish,
    Handler,
    MaintenanceTurn,
    NewJob,
    Refused,
    Wait,
)
from src.database.app_store.maintenance_store import Confirmed, Job, Kind

HOUR = timedelta(hours=1)
RUN = UUID(int=7)
INIT: tuple[Kind, ...] = ("database_init",)
SYNC: tuple[Kind, ...] = ("report_sync",)
EXPORT: tuple[Kind, ...] = ("session_export",)
type Kinds = Mapping[Kind, Handler | None]


def apply(db: Fixture, *names: str) -> None:
    with closing(db.admin.connect()) as connection, connection.cursor() as cursor:
        connection.autocommit = True
        for name in names:
            cursor.execute((MIGRATIONS / name).read_text(encoding="utf-8"))


def install(db: Fixture) -> None:
    """Migration 011 and its rights, as the owner runs them."""
    apply(db, "011-maintenance-jobs.sql")
    with db.api.transaction() as cursor:
        cursor.execute("SELECT current_user")
        api_role = cursor.fetchone()[0]
    with db.admin.transaction() as cursor:
        cursor.execute(
            "SELECT taskbot_app.grant_maintenance_access(%s, %s)",
            (api_role, db.config.user),
        )


@dataclass
class Queue:
    db: Fixture
    ran: list[UUID] = field(default_factory=list)

    def ask(
        self, key: str = "request-1", run: UUID = RUN, body: object = None
    ) -> tuple[Job, bool]:
        return maintenance_jobs.submit(
            self.db.api,
            "report_sync",
            key,
            {"run": str(run), "body": body},
            lambda _: NewJob(HOUR, "operator_01", run, {"sha256": "ab"}),
        )

    def read(self, job: Job) -> Job:
        return maintenance_jobs.read_job(self.db.api, job.job_id, SYNC)

    def cancel(self, job: Job) -> Job:
        return maintenance_jobs.cancel_job(self.db.api, job.job_id, SYNC)

    def store(self, job: Job, finish: Finish) -> None:
        """A handler that writes one customer row and its result together."""
        with self.db.worker.transaction() as cursor:
            cursor.execute(
                'INSERT INTO public."OPERATOR_1" ("NIK", "OPERATOR") '
                "VALUES (%s, 'Example')",
                (len(self.ran),),
            )
            self.ran.append(job.job_id)
            finish(cursor, "stored", {"rows": 1})

    def turn(self, handlers: Kinds | None = None) -> bool:
        own: Kinds = {"report_sync": self.store}
        return MaintenanceTurn(self.db.worker, handlers or own).take()

    def rows(self) -> int:
        with self.db.admin.transaction() as cursor:
            cursor.execute('SELECT count(*) FROM public."OPERATOR_1"')
            return int(cursor.fetchone()[0])

    def sql(self, statement: str, *values: object) -> None:
        with self.db.admin.transaction() as cursor:
            cursor.execute(statement, values)

    def expire(self, job: Job) -> None:
        self.sql(
            "UPDATE taskbot_app.maintenance_job SET queued_at = now() - interval '2 hours', "
            "expires_at = now() - interval '1 hour' WHERE job_id = %s",
            str(job.job_id),
        )


@pytest.fixture
def queue(database: Fixture) -> Iterator[Queue]:  # noqa: F811 - fixture
    install(database)
    yield Queue(database)


def test_the_worker_runs_a_job_once_and_stores_its_result(queue: Queue) -> None:
    job, created = queue.ask()
    assert (created, job.state, job.operator_id, job.run_id) == (
        True,
        "queued",
        "operator_01",
        RUN,
    )
    assert queue.turn()
    done = queue.read(job)
    assert (done.state, done.result_code, done.result) == (
        "succeeded",
        "stored",
        {"rows": 1},
    )
    assert done.started_at is not None
    assert done.finished_at is not None
    assert not queue.turn()
    assert queue.ran == [job.job_id]
    assert queue.rows() == 1


def test_the_handler_gets_what_the_api_saw(queue: Queue) -> None:
    seen: list[Job] = []

    def handler(job: Job, _finish: Finish) -> None:
        seen.append(job)
        raise Refused("example")

    queue.ask()
    queue.turn({"report_sync": handler})
    assert [(job.state, job.request) for job in seen] == [("running", {"sha256": "ab"})]


def test_the_same_request_again_returns_the_first_job(queue: Queue) -> None:
    job, _ = queue.ask()
    queue.turn()
    again, created = queue.ask()
    assert (again.job_id, again.state, created) == (job.job_id, "succeeded", False)
    assert not queue.turn()
    with pytest.raises(ConflictError) as refused:
        queue.ask(body="other")
    assert refused.value.code == "idempotency_key_reused"
    assert queue.ran == [job.job_id]


def test_a_repeated_request_is_not_checked_again(queue: Queue) -> None:
    """The first request changed the answer to the check, for example 'run is free'."""
    job, _ = queue.ask()

    def refuse(_cursor: Any) -> NewJob:
        raise ConflictError("Busy.", code="operator_busy")

    again, created = maintenance_jobs.submit(
        queue.db.api,
        "report_sync",
        "request-1",
        {"run": str(RUN), "body": None},
        refuse,
    )
    assert (again.job_id, created) == (job.job_id, False)


def test_two_equal_requests_at_once_make_one_job(queue: Queue) -> None:
    together = Barrier(2)

    def ask(_: int) -> tuple[Job, bool]:
        together.wait(10)
        return queue.ask()

    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(ask, range(2)))
    assert len({job.job_id for job, _ in answers}) == 1
    assert sorted(created for _, created in answers) == [False, True]


def test_one_open_job_per_run(queue: Queue) -> None:
    first, _ = queue.ask()
    with pytest.raises(ConflictError) as refused:
        queue.ask("request-2")
    assert refused.value.code == "maintenance_in_progress"
    other, created = queue.ask("request-3", UUID(int=8))
    assert created
    assert other.job_id != first.job_id
    queue.cancel(first)
    assert queue.ask("request-2")[1]


def test_a_cancelled_job_never_runs(queue: Queue) -> None:
    job, _ = queue.ask()
    assert queue.cancel(job).state == "cancelled"
    assert queue.cancel(job).state == "cancelled"
    assert not queue.turn()
    assert queue.ran == []


def test_only_a_queued_job_can_be_cancelled(queue: Queue) -> None:
    job, _ = queue.ask()
    refusals: list[str] = []

    def handler(running: Job, finish: Finish) -> None:
        with pytest.raises(ConflictError) as refused:
            queue.cancel(running)
        refusals.append(refused.value.code)
        queue.store(running, finish)

    assert queue.turn({"report_sync": handler})
    with pytest.raises(ConflictError):
        queue.cancel(job)
    assert refusals == ["maintenance_job_not_queued"]
    assert queue.read(job).state == "succeeded"


def test_a_job_of_a_dead_worker_is_interrupted_and_never_repeated(queue: Queue) -> None:
    class PowerCut(BaseException):
        pass

    job, _ = queue.ask()

    def handler(running: Job, _finish: Finish) -> None:
        with queue.db.worker.transaction() as cursor:
            cursor.execute(
                'INSERT INTO public."OPERATOR_1" ("NIK", "OPERATOR") '
                "VALUES (1, 'Example')"
            )
            queue.ran.append(running.job_id)
            raise PowerCut

    with pytest.raises(PowerCut):
        queue.turn({"report_sync": handler})
    assert queue.read(job).state == "running"
    assert not queue.turn()  # The restarted worker.
    stopped = queue.read(job)
    assert (stopped.state, stopped.result_code) == ("interrupted", "interrupted")
    assert not queue.turn()
    assert (queue.ran, queue.rows()) == ([job.job_id], 0)
    assert queue.ask("request-2")[1]  # The owner may ask again.


def test_a_late_result_does_not_replace_an_ended_job(queue: Queue) -> None:
    job, _ = queue.ask()

    def handler(running: Job, finish: Finish) -> None:
        queue.sql(
            "UPDATE taskbot_app.maintenance_job SET state = 'interrupted', "
            "result_code = 'interrupted', finished_at = now() WHERE job_id = %s",
            str(running.job_id),
        )
        queue.store(running, finish)

    queue.turn({"report_sync": handler})
    assert queue.read(job).state == "interrupted"
    assert queue.rows() == 0


def test_a_job_nobody_started_in_time_expires(queue: Queue) -> None:
    job, _ = queue.ask()
    queue.expire(job)
    shown = queue.read(job)  # The worker is off: the API says so by itself.
    assert (shown.state, shown.result_code) == ("expired", "expired")
    assert not queue.turn()
    assert queue.ran == []
    second, created = queue.ask("request-2")
    assert created
    queue.expire(second)
    # Also without a worker the old request does not block a new one.
    assert queue.ask("request-3")[1]


def test_a_switched_off_worker_does_not_rename_an_expired_job(queue: Queue) -> None:
    job, _ = queue.ask()
    queue.expire(job)
    assert queue.read(job).state == "expired"
    assert not queue.turn({"report_sync": None})
    shown = queue.read(job)
    assert (shown.state, shown.result_code) == ("expired", "expired")


def test_a_switched_off_kind_is_refused_and_another_kind_is_left_alone(
    queue: Queue,
) -> None:
    off, _ = queue.ask()
    init, _ = maintenance_jobs.submit(
        queue.db.api, "database_init", "request-1", {}, lambda _: NewJob(HOUR)
    )
    export, _ = maintenance_jobs.submit(
        queue.db.api,
        "session_export",
        "request-1",
        {},
        lambda _: NewJob(HOUR, "operator_01"),
        lambda: Confirmed("gui", "EXAMPLE\\owner"),
    )
    assert not queue.turn({"report_sync": None})
    refused = queue.read(off)
    assert (refused.state, refused.result_code) == ("refused", "capability_disabled")
    for job in (init, export):
        shown = maintenance_jobs.read_job(queue.db.api, job.job_id, (job.kind,))
        assert (shown.state, shown.started_at) == ("queued", None)
    # A worker that has no handler for a kind also leaves its running job alone.
    queue.sql(
        "UPDATE taskbot_app.maintenance_job SET state = 'running', started_at = now() "
        "WHERE job_id = %s",
        str(export.job_id),
    )
    assert not queue.turn()
    shown = maintenance_jobs.read_job(queue.db.api, export.job_id, EXPORT)
    assert shown.state == "running"


def test_a_waiting_job_lets_the_others_pass_and_then_gives_up(queue: Queue) -> None:
    waiting, _ = queue.ask()
    order: list[UUID] = []

    def handler(job: Job, finish: Finish) -> None:
        order.append(job.job_id)
        if job.run_id == RUN:
            raise Wait("journal_busy")
        queue.store(job, finish)

    handlers: Kinds = {"report_sync": handler}
    assert queue.turn(handlers)
    shown = queue.read(waiting)
    assert (shown.state, shown.waits, shown.started_at) == ("queued", 1, None)
    other, _ = queue.ask("request-2", UUID(int=8))
    assert queue.turn(handlers)
    assert order == [waiting.job_id, other.job_id]
    for _ in range(maintenance_jobs.MAX_WAITS - 1):
        assert queue.read(waiting).state == "queued"
        assert queue.turn(handlers)
    shown = queue.read(waiting)
    assert (shown.state, shown.result_code) == ("refused", "journal_busy")
    assert not queue.turn(handlers)


@pytest.mark.parametrize(
    ("error", "state", "code"),
    [
        (Refused("report_changed"), "refused", "report_changed"),
        ("42501", "refused", "writer_permissions"),
        ("55P03", "queued", None),
        ("57014", "failed", "database_timeout"),
        ("22012", "failed", "database_error"),
        (psycopg2.OperationalError("SECRET"), "failed", "database_connection_lost"),
        (ValueError("SECRET"), "failed", "internal_error"),
    ],
)
def test_a_failure_ends_as_a_fixed_code(
    queue: Queue,
    capsys: pytest.CaptureFixture[str],
    error: Exception | str,
    state: str,
    code: str | None,
) -> None:
    job, _ = queue.ask()

    def handler(_job: Job, _finish: Finish) -> None:
        if isinstance(error, Exception):
            raise error
        with queue.db.worker.transaction() as cursor:
            cursor.execute(
                f"DO $$ BEGIN RAISE 'SECRET' USING ERRCODE = '{error}'; END $$"
            )

    assert queue.turn({"report_sync": handler})
    shown = queue.read(job)
    assert (shown.state, shown.result_code, shown.result) == (state, code, {})
    printed = capsys.readouterr()
    assert "SECRET" not in printed.out + printed.err


def test_a_broken_queue_never_stops_the_worker(
    queue: Queue, capsys: pytest.CaptureFixture[str]
) -> None:
    queue.ask()
    queue.sql(
        "REVOKE UPDATE (state) ON taskbot_app.maintenance_job FROM "
        + queue.db.config.user
    )
    turn = MaintenanceTurn(queue.db.worker, {"report_sync": queue.store})
    assert not turn.take()
    assert capsys.readouterr().err.count("InsufficientPrivilege") == 1
    assert not turn.take()  # It rests first, so the log does not fill up.
    assert capsys.readouterr().err == ""
    assert queue.ran == []


def test_a_job_of_another_kind_is_not_shown_or_cancelled(queue: Queue) -> None:
    job, _ = queue.ask()
    for use in (maintenance_jobs.read_job, maintenance_jobs.cancel_job):
        with pytest.raises(NotFoundError) as missing:
            use(queue.db.api, job.job_id, INIT)
        assert missing.value.code == "maintenance_job_not_found"
    assert queue.read(job).state == "queued"


@pytest.mark.usefixtures("queue")
def test_one_shop_login_job_at_a_time(database: Fixture) -> None:  # noqa: F811
    """The rules that P10 and P11 rely on are in the table itself."""

    def add(kind: str) -> UUID:
        job_id = uuid4()
        with database.api.transaction() as cursor:
            cursor.execute(
                "INSERT INTO taskbot_app.maintenance_job (job_id, kind, operator_id, "
                "request_key, request_digest, client_label, confirmation, windows_account, "
                "expires_at) VALUES (%s, %s, 'operator_01', %s, %s, 'gui', "
                "'owner_passphrase', 'EXAMPLE\\owner', now() + interval '5 minutes')",
                (str(job_id), kind, job_id.bytes * 2, bytes(32)),
            )
        return job_id

    first = add("session_export")
    with pytest.raises(psycopg2.errors.lookup("23505")):
        add("rekap_capture")
    with (
        pytest.raises(psycopg2.errors.lookup("23514")),
        database.worker.transaction() as cursor,
    ):
        cursor.execute(
            "UPDATE taskbot_app.maintenance_job SET waits = 1 WHERE job_id = %s",
            (str(first),),
        )
    maintenance_jobs.cancel_job(database.api, first, EXPORT)
    add("rekap_capture")


@pytest.mark.parametrize(
    ("login", "statement"),
    [
        ("api", "UPDATE taskbot_app.maintenance_job SET state = 'succeeded'"),
        ("api", "DELETE FROM taskbot_app.maintenance_job"),
        ("api", "SELECT * FROM taskbot_app.deduplicated_customers('OPERATOR_1', '{}')"),
        ("worker", "UPDATE taskbot_app.maintenance_job SET request = '{}'"),
        ("worker", "DELETE FROM taskbot_app.maintenance_job"),
        ("worker", "SELECT taskbot_app.cancel_maintenance_job(gen_random_uuid())"),
        ("worker", "SELECT * FROM taskbot_app.dedupe_archive"),
    ],
)
def test_each_login_has_only_its_own_rights(
    queue: Queue, login: str, statement: str
) -> None:
    source: Any = queue.db.api if login == "api" else queue.db.worker
    with (
        pytest.raises(psycopg2.errors.lookup("42501")),
        source.transaction() as cursor,
    ):
        cursor.execute(statement)


def test_the_api_login_cannot_choose_a_result(queue: Queue) -> None:
    with (
        pytest.raises(psycopg2.errors.lookup("42501")),
        queue.db.api.transaction() as cursor,
    ):
        cursor.execute(
            "INSERT INTO taskbot_app.maintenance_job (job_id, kind, request_key, "
            "request_digest, expires_at, state) VALUES (gen_random_uuid(), "
            "'database_init', %s, %s, now() + interval '1 hour', 'running')",
            (bytes(32), bytes(32)),
        )


def test_without_the_migration_nothing_is_accepted_and_the_worker_goes_on(
    database: Fixture,  # noqa: F811 - fixture
    capsys: pytest.CaptureFixture[str],
) -> None:
    queue = Queue(database)
    calls: list[Callable[[], object]] = [
        queue.ask,
        lambda: maintenance_jobs.read_job(database.api, RUN, SYNC),
        lambda: maintenance_jobs.cancel_job(database.api, RUN, SYNC),
    ]
    for call in calls:
        with pytest.raises(UnavailableError) as refused:
            call()
        assert refused.value.code == "maintenance_unavailable"
    assert not queue.turn()
    assert capsys.readouterr().err == ""


def test_undo_waits_for_a_running_job_and_the_schema_can_come_back(
    queue: Queue,
) -> None:
    job, _ = queue.ask()
    attempts: list[bool] = []

    def handler(running: Job, finish: Finish) -> None:
        with pytest.raises(psycopg2.errors.lookup("P0001")):
            apply(queue.db, "011-maintenance-jobs.undo.sql")
        attempts.append(True)
        queue.store(running, finish)

    queue.turn({"report_sync": handler})
    assert attempts
    assert queue.read(job).state == "succeeded"
    apply(queue.db, "011-maintenance-jobs.undo.sql")
    with queue.db.admin.transaction() as cursor:
        cursor.execute(
            "SELECT count(*) FROM pg_proc WHERE pronamespace = 'taskbot_app'::regnamespace "
            "AND proname ~ 'maintenance|deduplicated'"
        )
        assert cursor.fetchone()[0] == 0
    assert queue.rows() == 1
    install(queue.db)
    assert queue.ask()[1]
