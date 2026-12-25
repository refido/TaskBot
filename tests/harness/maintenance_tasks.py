"""TaskBot's maintenance tasks, each through its own entry point, with its smallest rights.

`TASKS` is the list that `maintenance_acceptance.py` accepts. A task prepares its synthetic
work, runs the program that the owner or the worker runs, and says whether the work was done.
"""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg2
from disposable_cluster import HOST
from hold_cases import HOLD_SWITCHES
from limited_logins import (
    CONNECT,
    CREATE_PUBLIC,
    OPERATORS,
    TEMPORARY,
    USE_APP,
    USE_PUBLIC,
    Answer,
    Login,
    Right,
    Trial,
    execute,
    table,
)

from src.controllers import (
    batches,
    database_maintenance,
    deduplication,
    recovery_actions,
    rekap_correction,
    run_execution,
    runs,
)
from src.controllers.context import ControllerContext
from src.controllers.errors import ControllerError
from src.database.app_store import run_store
from src.database.app_store.connection import AppDatabase
from src.database.operator_customer_views import PreviewDatabase
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.shared.credential_cipher import CredentialCipher
from src.shared.status_rules import NIK_PARSING_RELEASED

FIRST, SECOND = OPERATORS
RECOVER = "src.database.quota_delivery.recover_quota"
RELEASE = "src.database.operator_quota_store.nik_parsing_release"
WORKER_START = "Worker: start, batch retention and plan purge"
# The two answers that ask first want a terminal. This one says yes, as the owner would.
SAY_YES = (
    "import io, runpy, sys; "
    "sys.stdin = type('Terminal', (io.StringIO,), {'isatty': lambda self: True})('y\\n'); "
    "sys.argv = sys.argv[1:]; "
    "runpy.run_module(sys.argv[0], run_name='__main__', alter_sys=True)"
)
# The switches of the owner's worker. The two that sign in to the shop stay off.
WORKER = {
    **HOLD_SWITCHES,
    "TASKBOT_REKAP_MANUAL_CORRECTION": "1",
    "TASKBOT_API_DB_MAINTENANCE": "1",
}


FIRST_TABLE, SECOND_TABLE = (f'public."{name}"' for name in OPERATORS.values())


def on(name: str, *privileges: str) -> tuple[Right, ...]:
    return tuple(table(privilege, name) for privilege in privileges)


# What the guides' grants do not give the worker login, although its tasks need it. This is
# the rehearsed proposal for a worker login that is no superuser.
WORKER_ADDITIONS = (
    USE_PUBLIC,
    CREATE_PUBLIC,
    *on(FIRST_TABLE, "SELECT", "INSERT", "UPDATE", "DELETE"),
    *on(SECOND_TABLE, "SELECT", "INSERT", "UPDATE", "DELETE"),
)


def customer(index: int) -> int:
    """A number in the Lowokwaru area whose birth day is 00, so it belongs to nobody."""
    return 3_573_050_000_000_000 + index


# What the prepared database holds (`maintenance_acceptance.fill`).
PAIR_KEPT_FIRST, PAIR_KEPT_SECOND = customer(1), customer(2)
LAST_MONTH = {"OPERATOR_1": customer(20), "OPERATOR_2": customer(21)}
SOLD = customer(30)
SOLD_EVENT = UUID("00000000-0000-4000-8000-000000000030")
# These two parse with today's region file, so the owner's check can release them.
HELD = {"OPERATOR_1": 3_573_050_101_000_001, "OPERATOR_2": 3_573_050_101_000_002}


@dataclass(frozen=True)
class Task:
    """`rights` is the whole smallest list, or what a started worker needs besides."""

    name: str
    program: str
    login: str
    rights: tuple[Right, ...]
    act: Callable[[Trial, Login], Answer]
    reached: Callable[[Trial], bool]
    prepare: Callable[[Trial], object] = lambda _trial: None
    by_worker: bool = False
    writes: bool = True
    # What the worker login needs only while the owner runs this, besides the proposal.
    once: tuple[Right, ...] = ()


def rights_of(task: Task) -> tuple[Right, ...]:
    """Everything that the login of this task needs."""
    if not task.by_worker:
        return task.rights
    start = next(one for one in TASKS if one.name == WORKER_START)
    return tuple(dict.fromkeys(start.rights + task.rights))


# --- Requests, as the API stores them -------------------------------------------------------


def context(
    trial: Trial, api: Login | None = None, preview: Login | None = None
) -> ControllerContext:
    """The API's use cases on this trial, with the documented logins unless named."""
    login = api or trial.login("api")
    reader = preview or trial.login("preview")
    port = trial.bench.cluster.port
    return ControllerContext(
        database=AppDatabase(lambda: trial.bench.connect(login, trial.database)),
        cipher=CredentialCipher(trial.bench.secret_key),
        reports_root=trial.bench.application / "reports",
        preview_database=PreviewDatabase(HOST, port, trial.database, reader.name),
        recovery_journals=JournalLocation(trial.journals, HOST, port, trial.database),
    )


def setup(trial: Trial) -> ControllerContext:
    """The same use cases for the superuser, only to prepare a trial."""
    connect = lambda: trial.bench.cluster.connect(trial.database)
    return ControllerContext(
        database=AppDatabase(connect), cipher=CredentialCipher(trial.bench.secret_key)
    )


def plan_every_pair(ctx: ControllerContext) -> UUID:
    shown = deduplication.preview_pairs(ctx, 100, 0, None)
    pairs = [row["pair_id"] for row in shown["rows"] if row["safe"]]
    plan, _ = deduplication.create_plan(ctx, shown["snapshot_id"], pairs, str(uuid4()))
    return UUID(str(plan["plan_id"]))


def queue_deduplication(ctx: ControllerContext) -> UUID:
    job, _ = deduplication.confirm_plan(ctx, plan_every_pair(ctx), str(uuid4()))
    return job.job_id


def recent() -> datetime:
    """Two hours ago: a no-sale has to wait one hour after its attempt."""
    now = datetime.now().astimezone().replace(microsecond=0)
    moment = now - timedelta(hours=2)
    if moment.month != now.month:
        raise RuntimeError("Run this after 02:00 on the first day of a month")
    return moment


def write_report(trial: Trial) -> tuple[str, Path]:
    """A finished run's report with an unknown sale, a known customer and a month's limit."""
    started = recent()
    reference = f"{started:%Y%m%d_%H%M%S}_{uuid4().hex[:4]}"
    path = runs.items_path(trial.bench.application / "reports", reference, FIRST)
    path.parent.mkdir(parents=True)
    rows = [
        {
            "run_id": reference,
            "operator_id": FIRST,
            "operator": FIRST,
            "nik": str(number),
            "nama_pengguna": "Synthetic Customer",
            "jenis_pengguna": "Rumah Tangga",
            "status": status,
            "started_at": (started + timedelta(minutes=index)).isoformat(),
            "finished_at": (started + timedelta(minutes=index, seconds=20)).isoformat(),
            "error": "",
            "error_label": "",
            "reason": "",
        }
        for index, (number, status) in enumerate(REPORTED.items())
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    summary = {"run_id": reference, "operator_id": FIRST, "counts": {}}
    path.with_name("summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return reference, path


# An unknown sale, a month at the limit, and a known customer with a newer status.
REPORTED = {
    customer(40): "completed",
    customer(41): "skipped_max_kuota",
    LAST_MONTH["OPERATOR_1"]: "skipped_not_registered",
}


def report_stored(trial: Trial) -> bool:
    rows = trial.sql(
        'SELECT "NIK", "KUOTA" FROM public."OPERATOR_1" WHERE "NIK" = ANY(%s)',
        list(REPORTED),
    )
    months = trial.value("SELECT count(*) FROM public.taskbot_customer_months")
    return (
        dict(rows) == {customer(40): 1, customer(41): 0, LAST_MONTH["OPERATOR_1"]: 0}
        and months == 2
    )


def finished_run(trial: Trial, reference: str) -> UUID:
    run = uuid4()
    trial.sql(
        "INSERT INTO taskbot_app.run (run_id, operator_id, source, idempotency_key, "
        "request_digest, status, report_run_id, area) "
        "VALUES (%s, %s, 'database_queue', %s, %s, 'completed', %s, 'inside')",
        str(run),
        FIRST,
        str(run),
        bytes(32),
        reference,
    )
    return run


# --- Uncertain and undelivered sales ------------------------------------------------------


def open_sale(trial: Trial, *, confirmed: bool = False, number: int = 0) -> UUID:
    """One attempt in the quota journal: without an answer, or sold and not delivered."""
    nik, started = str(number or customer(50)), recent()
    with closing(
        QuotaJournal(trial.journals, trial.destination(FIRST), FIRST)
    ) as journal:
        journal.begin(nik, started.isoformat(), "fixture")
        event = UUID(str(journal.active_id))
        if confirmed:
            sold = (started + timedelta(seconds=20)).isoformat()
            journal.confirm(nik, sold, "Synthetic Customer", "Rumah Tangga")
    trial.notes["event"] = event
    return event


def settled_journals(trial: Trial) -> None:
    """Both operators have sold on this PC, and nothing is open."""
    for operator in OPERATORS:
        QuotaJournal(trial.journals, trial.destination(operator), operator).close()


def held_sale(trial: Trial) -> UUID:
    """An uncertain sale of a stopped API run, with its hold and its batch."""
    ctx, number, other = setup(trial), str(customer(50)), str(customer(51))
    batch = batches.create_batch(
        ctx, FIRST, f"{number},{other}", idempotency_key="held-batch"
    ).batch.batch_id
    run, _ = runs.create_run(
        ctx,
        FIRST,
        source="batch",
        batch_id=batch,
        max_items=None,
        first_processing_day=False,
        idempotency_key="held-run",
    )
    started = recent()
    with ctx.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.customer_batch SET submitted_at = %s - interval '1 minute'",
            (started,),
        )
        run_store.claim_next(cursor, settings_version=1)
    assert ctx.cipher is not None
    _, (prepared,) = run_execution.prepare_runs(ctx.database, ctx.cipher, [run.run_id])
    with closing(
        QuotaJournal(
            trial.journals, trial.destination(FIRST), FIRST, allow_deferrals=True
        )
    ) as journal:
        journal.begin(
            number, started.isoformat(), "fixture", api_run_id=str(run.run_id)
        )
        event = UUID(str(journal.active_id))
        journal.defer(str(event))
    run_execution.finish_run(
        ctx.database,
        prepared,
        outcome={"status": "needs_review", "execution_status": "completed"},
        customer_outcomes={number: "unverified"},
        report_run_id=f"{started:%Y%m%d_%H%M%S}_{uuid4().hex[:4]}",
        holds={number: "unverified_hold"},
    )
    trial.notes["event"] = event
    return event


def sale_time() -> str:
    return (recent() + timedelta(seconds=30)).isoformat()


def decide(
    ctx: ControllerContext, event: UUID, action: str, state: str, *, sold: bool = False
) -> None:
    recovery_actions.enqueue(
        ctx,
        uuid4(),
        recovery_actions.Decision(
            event,
            FIRST,
            action,
            state,
            datetime.fromisoformat(sale_time()) if sold else None,
        ),
    )


def correct(ctx: ControllerContext, event: UUID) -> UUID:
    shown = rekap_correction.preview(ctx, event)
    request = rekap_correction.CorrectionRequest(
        event, dict.fromkeys(shown.required_checks, True), "api", shown.fingerprint
    )
    job, _ = rekap_correction.enqueue(ctx, uuid4(), request)
    return job.job_id


def delivered(trial: Trial) -> bool:
    """The sale of the journal has its receipt and its quota."""
    found = trial.sql(
        "SELECT operator_table, nik FROM public.taskbot_quota_receipts "
        "WHERE event_id = %s",
        str(trial.notes["event"]),
    )
    quota = trial.sql(
        'SELECT "KUOTA" FROM public."OPERATOR_1" WHERE "NIK" = %s', customer(50)
    )
    return found == [("OPERATOR_1", customer(50))] and quota == [(1,)]


def open_sales(trial: Trial) -> list[Any]:
    """Every entry of the quota journals on this trial's PC. Looking creates no journal."""
    found = []
    for path in sorted(trial.journals.rglob("*.sqlite3")):
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as conn:
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            ).fetchall()
            for (name,) in tables:
                rows = conn.execute(f'SELECT * FROM "{name}"').fetchall()
                found += [(path.name, name, row) for row in sorted(rows, key=repr)]
    return found


def journal_is_empty(trial: Trial) -> bool:
    with closing(
        QuotaJournal(trial.journals, trial.destination(FIRST), FIRST)
    ) as journal:
        return not journal.entries().fetchall()


def answered(trial: Trial, status: str = "succeeded") -> bool:
    jobs = trial.sql("SELECT status FROM taskbot_app.recovery_job")
    return jobs == [(status,)]


# --- Deduplication --------------------------------------------------------------------------


def pairs(trial: Trial) -> int:
    return int(
        trial.value(
            'SELECT count(*) FROM public."OPERATOR_1" JOIN public."OPERATOR_2" '
            'USING ("NIK")'
        )
    )


def deduplicated(trial: Trial) -> bool:
    """Only the older row of each pair is gone."""
    kept = trial.sql(
        'SELECT \'OPERATOR_1\', "NIK" FROM public."OPERATOR_1" WHERE "NIK" = ANY(%s) '
        "UNION ALL "
        'SELECT \'OPERATOR_2\', "NIK" FROM public."OPERATOR_2" WHERE "NIK" = ANY(%s)',
        *([[PAIR_KEPT_FIRST, PAIR_KEPT_SECOND]] * 2),
    )
    return sorted(kept) == [
        ("OPERATOR_1", PAIR_KEPT_FIRST),
        ("OPERATOR_2", PAIR_KEPT_SECOND),
    ]


def applied(trial: Trial) -> bool:
    archived = trial.value("SELECT count(*) FROM taskbot_app.dedupe_archive")
    status = trial.value("SELECT status FROM taskbot_app.dedupe_job")
    return deduplicated(trial) and (status, archived) == ("succeeded", 2)


def archive_pairs(trial: Trial) -> None:
    """Both removals of a finished job, as the worker stores them."""
    job = queue_deduplication(context(trial))
    trial.sql(
        """
        INSERT INTO taskbot_app.dedupe_archive
            (job_id, plan_id, source_table, customer_number, approval, row_data)
        SELECT j.job_id, j.plan_id, 'OPERATOR_' || (1 + (item->>'remove_slot')::int),
               (item->>'number')::bigint, item,
               CASE (item->>'remove_slot')::int WHEN 0 THEN to_jsonb(a) ELSE to_jsonb(b) END
        FROM taskbot_app.dedupe_job AS j
        JOIN taskbot_app.dedupe_plan AS p USING (plan_id)
        CROSS JOIN jsonb_array_elements(p.selected) AS item
        JOIN public."OPERATOR_1" AS a ON a."NIK" = (item->>'number')::bigint
        JOIN public."OPERATOR_2" AS b ON b."NIK" = a."NIK"
        """
    )
    trial.sql(
        "UPDATE taskbot_app.dedupe_job SET status = 'succeeded', result = '{}', "
        "finished_at = clock_timestamp()"
    )
    trial.sql('DELETE FROM public."OPERATOR_1" WHERE "NIK" = %s', PAIR_KEPT_SECOND)
    trial.sql('DELETE FROM public."OPERATOR_2" WHERE "NIK" = %s', PAIR_KEPT_FIRST)
    trial.notes["job"] = job


def restore(trial: Trial, login: Login) -> Answer:
    """The call of the guide, once for each table."""
    found = trial.sql(
        "SELECT source_table, approval->>'pair_id' FROM taskbot_app.dedupe_archive"
    )
    calls = [
        f"SELECT taskbot_app.restore_dedupe_row('{trial.notes['job']}', '{name}', '{pair}');"
        for name, pair in found
    ]
    done = trial.psql(login, *(f"--command={call}" for call in calls))
    return Answer(done.returncode, done.stdout + done.stderr)


def restored(trial: Trial) -> bool:
    open_rows = trial.value(
        "SELECT count(*) FROM taskbot_app.dedupe_archive WHERE restored_at IS NULL"
    )
    return pairs(trial) == 2 and open_rows == 0


# --- Programs -------------------------------------------------------------------------------


def command(
    *arguments: str, script: str = "", yes: bool = False, dotenv: bool = False
) -> Any:
    """One of the owner's commands: a script of `scripts/`, or a module.

    `dotenv` lets it read the synthetic settings file that it is given. The copied
    application has no dotenv file of its own.
    """

    def act(trial: Trial, login: Login) -> Answer:
        filled = [
            argument.format(**trial.notes) if "{" in argument else argument
            for argument in arguments
        ]
        start: tuple[object, ...]
        if script:
            start = (trial.bench.application / "scripts" / script,)
        else:
            start = ("-c", SAY_YES) if yes else ("-m",)
        reads = {"PYTHON_DOTENV_DISABLED": "0"} if dotenv else {}
        return trial.run(login, *start, *filled, **WORKER, **reads)

    return act


def worker(finished: Callable[[Trial], bool], gives_up: str = "") -> Any:
    def act(trial: Trial, login: Login) -> Answer:
        done = trial.work(login, lambda: finished(trial), WORKER, gives_up=gives_up)
        # The worker reports a refused request in its row, not in its output.
        codes = trial.sql("SELECT result_code FROM taskbot_app.maintenance_job")
        return replace(done, text=f"{done.text}{[code for (code,) in codes if code]}")

    return act


def _start_worker(trial: Trial, login: Login) -> Answer:
    """The worker purges old plans at its start, for at most 250 ms, and then once an hour.

    On a busy PC that can be too short, so the owner's answer is to start it again.
    """
    for _ in range(3):
        done = trial.work(login, lambda: _retention_done(trial), WORKER, seconds=20)
        if done.ended != "timeout":
            break
    return done


def script(path: str, *arguments: str) -> Any:
    """A tracked SQL file through psql."""

    def act(trial: Trial, login: Login) -> Answer:
        file = trial.bench.application / "db_query" / path
        done = trial.psql(login, *arguments, f"--file={file}")
        return Answer(done.returncode, done.stdout + done.stderr)

    return act


def statement(text: str) -> Any:
    def act(trial: Trial, login: Login) -> Answer:
        done = trial.psql(login, f"--command={text}")
        return Answer(done.returncode, done.stdout + done.stderr)

    return act


def ended(name: str, column: str, *still: str) -> Callable[[Trial], bool]:
    """Whether the queue has no job left that waits or runs."""
    waiting = ", ".join(f"'{state}'" for state in still)
    return lambda trial: (
        not trial.value(
            f"SELECT count(*) FROM taskbot_app.{name} WHERE {column} IN ({waiting})"
        )
    )


DEDUPE_ENDED = ended("dedupe_job", "status", "queued")
MAINTENANCE_ENDED = ended("maintenance_job", "state", "queued", "running")
RECOVERY_ENDED = ended("recovery_job", "status", "queued", "running")


def through_the_api(
    request: Callable[[Trial, ControllerContext], object], *, preview: bool = False
) -> Any:
    """The API's own use case, with this login as `DB_API_USER` or `DB_PREVIEW_USER`."""

    def act(trial: Trial, login: Login) -> Answer:
        ctx = context(trial, preview=login) if preview else context(trial, api=login)
        try:
            shown = request(trial, ctx)
        except ControllerError as error:
            return Answer(1, error.code)
        except psycopg2.Error as error:
            return Answer(1, error.pgcode or "connection")
        trial.notes["shown"] = shown
        return Answer(0)

    return act


def _ask_maintenance(trial: Trial, ctx: ControllerContext) -> None:
    """Both requests, and the end of one of them."""
    database_maintenance.request_sync(ctx, trial.notes["run"], "sync-request")
    job, _ = database_maintenance.request_init(ctx, "init-request")
    database_maintenance.cancel_job(ctx, job.job_id)


def _ask_recovery(trial: Trial, ctx: ControllerContext) -> None:
    decide(ctx, trial.notes["event"], "confirmed", "needs_receipt_check", sold=True)


def _ask_correction(trial: Trial, ctx: ControllerContext) -> None:
    rekap_correction.cancel(ctx, correct(ctx, trial.notes["event"]))


def _states(trial: Trial, statement: str) -> list[Any]:
    return sorted(tuple(row) for row in trial.sql(statement))


def _prepare_report(trial: Trial) -> None:
    reference, path = write_report(trial)
    trial.notes |= {"report": path, "run": finished_run(trial, reference)}


def _prepare_deduplication(trial: Trial) -> None:
    settled_journals(trial)
    trial.notes["job"] = queue_deduplication(context(trial))


def _prepare_sync_job(trial: Trial) -> None:
    settled_journals(trial)
    _prepare_report(trial)
    database_maintenance.request_sync(context(trial), trial.notes["run"], "sync-job")


def _prepare_missing_table(trial: Trial) -> None:
    trial.sql('DROP TABLE public."OPERATOR_2"')
    database_maintenance.request_init(context(trial), "init-job")


def _prepare_retention(trial: Trial) -> None:
    """An abandoned batch, an old finished one, and a plan that nobody confirmed."""
    ctx = context(trial)
    plan_every_pair(ctx)
    trial.sql(
        "UPDATE taskbot_app.dedupe_plan SET expires_at = now() - interval '1 hour'"
    )
    for index, name in enumerate(("abandoned", "finished")):
        batches.create_batch(
            ctx, FIRST, str(customer(60 + index)), idempotency_key=f"{name}-batch"
        )
    trial.sql(
        "UPDATE taskbot_app.customer_batch SET last_activity_at = now() - interval '1 year'"
    )
    trial.sql(
        "UPDATE taskbot_app.customer_batch SET status = 'finished', pending_count = 0, "
        "finished_at = now() - interval '1 year' WHERE idempotency_key = 'finished-batch'"
    )


def _retention_done(trial: Trial) -> bool:
    left = _states(
        trial, "SELECT status, pending_count FROM taskbot_app.customer_batch"
    )
    plans = trial.value("SELECT count(*) FROM taskbot_app.dedupe_plan")
    return left == [("expired", 0)] and plans == 0


def _prepare_unowned_run(trial: Trial) -> None:
    run = finished_run(trial, "20261201_090000_beef")
    trial.sql(
        "UPDATE taskbot_app.run SET status = 'running', started_at = now() "
        "WHERE run_id = %s",
        str(run),
    )


def _prepare_settings(trial: Trial) -> None:
    trial.sql("DELETE FROM taskbot_app.operator WHERE operator_id = %s", SECOND)
    path = trial.folder / "settings-to-import.txt"
    path.write_text(
        "URL_APPLICATION=https://shop.example.invalid\n"
        "EMAIL_1=operator1@example.invalid\nPIN_1=111111\n"
        f"NIK_1={customer(70)}\n"
        "EMAIL_2=operator2@example.invalid\nPIN_2=222222\n",
        encoding="utf-8",
    )
    trial.notes["settings"] = path


def _settings_imported(trial: Trial) -> bool:
    url = trial.value("SELECT url_application FROM taskbot_app.runtime_setting")
    names = _states(
        trial,
        "SELECT operator_id, display_name FROM taskbot_app.operator "
        "JOIN taskbot_app.operator_credential USING (operator_id)",
    )
    queued = trial.value("SELECT count(*) FROM taskbot_app.batch_item")
    return (
        url == "https://shop.example.invalid"
        and names == [(FIRST, "Fixture 1"), (SECOND, "Fixture 2")]
        and queued == 1
    )


def _prepare_release(trial: Trial) -> None:
    shown = trial.run(trial.login("owner"), "-m", RELEASE)
    trial.notes["token"] = shown.text.split("Review token: ")[1].split()[0]


def _descriptions(trial: Trial) -> set[str]:
    found = {
        row[0]
        for name, number in HELD.items()
        for row in trial.sql(
            f'SELECT "STATUS_CODE_DESCRIPTION" FROM public."{name}" WHERE "NIK" = %s',
            number,
        )
    }
    return found


def _quota(trial: Trial, name: str, number: int) -> int:
    return int(
        trial.value(f'SELECT "KUOTA" FROM public."{name}" WHERE "NIK" = %s', number)
    )


def _backup(trial: Trial, login: Login) -> Answer:
    target = trial.folder / "backup.dump"
    done = trial.psql(login, "-Fc", f"--file={target}", program="pg_dump")
    trial.notes["backup"] = target
    return Answer(done.returncode, done.stderr)


def _backup_is_whole(trial: Trial) -> bool:
    target = trial.notes["backup"]
    if not target.is_file():
        return False
    listed = trial.bench.cluster.read_archive("--list", str(target))
    data = {
        line.split(" TABLE DATA ")[1]
        for line in listed.stdout.splitlines()
        if " TABLE DATA " in line
    }
    tables = trial.value(
        "SELECT count(*) FROM pg_tables WHERE schemaname IN ('public', 'taskbot_app')"
    )
    return listed.returncode == 0 and len(data) == tables


def _said(trial: Trial, *words: str) -> bool:
    return all(word in trial.notes["answer"].text for word in words)


def _ended_well(trial: Trial) -> bool:
    return bool(trial.notes["answer"].code == 0)


# Programs and SQL files that are no task here, and why. A new file must join one list.
NOT_REHEARSED = {
    "scripts/rekap_capture.py": "Signs in to the shop. It does not use the database",
    "scripts/rekap_capture_browser.py": "A part of rekap_capture.py",
    "scripts/rekap_capture_privacy.py": "A part of rekap_capture.py",
    "scripts/rekap_reconcile.py": "Signs in to the shop. Its settlement has its own tests",
    "scripts/rekap_shadow_evidence.py": "Reads reports only",
    "scripts/taskbot_api.py": "Calls the API, whose requests are tasks here",
    "scripts/export_openapi.py": "Writes documents without a database",
    "scripts/compare_junit.py": "Compares test reports",
    "scripts/checkpoint_privacy_guard.py": "Changes Git's exclude file only",
    "session_export": "The worker's job signs in to the shop",
    "rekap_capture": "The worker's job signs in to the shop",
}


# --- The list -------------------------------------------------------------------------------

TASKS: tuple[Task, ...] = (
    Task(
        "Deduplication: preview",
        "GET /v1/deduplication/preview",
        "DB_PREVIEW_USER",
        (
            CONNECT,
            USE_PUBLIC,
            *on(FIRST_TABLE, "SELECT"),
            *on(SECOND_TABLE, "SELECT"),
        ),
        through_the_api(
            lambda _, ctx: deduplication.preview_pairs(ctx, 100, 0, None), preview=True
        ),
        lambda trial: "shown" in trial.notes and trial.notes["shown"]["total"] == 2,
        writes=False,
    ),
    Task(
        "Deduplication: plan and confirm",
        "POST /v1/deduplication/plans, .../confirm",
        "DB_API_USER",
        (
            CONNECT,
            USE_APP,
            *on("taskbot_app.batch_item", "SELECT"),
            *on("taskbot_app.dedupe_job", "SELECT", "INSERT"),
            *on("taskbot_app.dedupe_plan", "SELECT", "INSERT"),
            *on("taskbot_app.operator", "SELECT"),
            *on("taskbot_app.operator_credential", "SELECT"),
            *on("taskbot_app.rekap_hold", "SELECT"),
            *on("taskbot_app.run", "SELECT"),
            *on("taskbot_app.runtime_setting", "SELECT"),
        ),
        through_the_api(lambda _, ctx: queue_deduplication(ctx)),
        lambda trial: (
            _states(trial, "SELECT status FROM taskbot_app.dedupe_job") == [("queued",)]
        ),
    ),
    Task(
        "Deduplication: cancel",
        "POST /v1/deduplication/jobs/{id}/cancel",
        "DB_API_USER",
        (
            CONNECT,
            USE_APP,
            execute("taskbot_app.cancel_dedupe_job(uuid)"),
            *on("taskbot_app.dedupe_job", "SELECT"),
        ),
        through_the_api(
            lambda trial, ctx: deduplication.cancel_job(ctx, trial.notes["job"])
        ),
        lambda trial: (
            _states(trial, "SELECT status FROM taskbot_app.dedupe_job")
            == [("cancelled",)]
        ),
        lambda trial: trial.notes.update(job=queue_deduplication(context(trial))),
    ),
    Task(
        WORKER_START,
        "api_worker.py",
        "DB_USER",
        (
            CONNECT,
            USE_APP,
            execute("taskbot_app.expire_maintenance_jobs()"),
            execute("taskbot_app.purge_deduplication_plans()"),
            *on("taskbot_app.batch_item", "SELECT", "DELETE"),
            *on("taskbot_app.customer_batch", "SELECT", "UPDATE", "DELETE"),
            *on("taskbot_app.dedupe_job", "SELECT"),
            *on("taskbot_app.maintenance_job", "SELECT", "UPDATE"),
            *on("taskbot_app.operator", "SELECT"),
            *on("taskbot_app.operator_credential", "SELECT"),
            *on("taskbot_app.recovery_job", "SELECT", "UPDATE"),
            *on("taskbot_app.run", "SELECT", "UPDATE"),
            *on("taskbot_app.runtime_setting", "SELECT", "UPDATE"),
        ),
        _start_worker,
        _retention_done,
        _prepare_retention,
    ),
    Task(
        "Deduplication: apply",
        "api_worker.py",
        "DB_USER",
        (
            USE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "DELETE"),
            *on(SECOND_TABLE, "SELECT", "DELETE"),
            *on("taskbot_app.dedupe_archive", "INSERT"),
            *on("taskbot_app.dedupe_job", "UPDATE"),
            *on("taskbot_app.dedupe_plan", "SELECT"),
            *on("taskbot_app.operator", "UPDATE"),
            *on("taskbot_app.rekap_hold", "SELECT"),
        ),
        worker(DEDUPE_ENDED, gives_up="Deduplication paused for this worker"),
        applied,
        _prepare_deduplication,
        by_worker=True,
    ),
    Task(
        "Deduplication: restore",
        "taskbot_app.restore_dedupe_row(...)",
        "maintenance login",
        (
            CONNECT,
            USE_APP,
            USE_PUBLIC,
            execute("taskbot_app.restore_dedupe_row(uuid,text,text)"),
            *on(FIRST_TABLE, "SELECT", "INSERT", "UPDATE"),
            *on(SECOND_TABLE, "SELECT", "INSERT", "UPDATE"),
            *on("taskbot_app.dedupe_archive", "SELECT", "UPDATE"),
        ),
        restore,
        restored,
        archive_pairs,
    ),
    Task(
        "Deduplication by hand: preview and apply",
        "db_query/maintenance/deduplicate.sql",
        "maintenance login",
        (
            CONNECT,
            TEMPORARY,
            USE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "DELETE"),
            *on(SECOND_TABLE, "SELECT", "DELETE"),
        ),
        script("maintenance/deduplicate.sql"),
        deduplicated,
    ),
    Task(
        "Create a missing operator table",
        "api_worker.py (POST /v1/database/init)",
        "DB_USER",
        (
            USE_PUBLIC,
            CREATE_PUBLIC,
        ),
        worker(MAINTENANCE_ENDED),
        lambda trial: (
            _states(trial, "SELECT state, result_code FROM taskbot_app.maintenance_job")
            == [("succeeded", "tables_ready")]
            and trial.value("SELECT to_regclass('public.\"OPERATOR_2\"') IS NOT NULL")
        ),
        _prepare_missing_table,
        by_worker=True,
    ),
    Task(
        "Synchronize a run's report again",
        "api_worker.py (POST /v1/runs/{id}/sync-report)",
        "DB_USER",
        (
            USE_PUBLIC,
            execute("taskbot_app.deduplicated_customers(text,bigint[])"),
            *on(FIRST_TABLE, "SELECT", "INSERT", "UPDATE"),
            *on(SECOND_TABLE, "SELECT"),
            *on("public.taskbot_customer_months", "SELECT", "INSERT", "UPDATE"),
            *on("public.taskbot_month_recording", "INSERT"),
            *on("public.taskbot_quota_receipts", "SELECT"),
        ),
        worker(MAINTENANCE_ENDED),
        report_stored,
        _prepare_sync_job,
        by_worker=True,
    ),
    Task(
        "Recovery: deliver a recorded sale",
        "api_worker.py (POST /v1/recovery/events/{id}/drain)",
        "DB_USER",
        (
            USE_PUBLIC,
            CREATE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "INSERT", "UPDATE"),
            *on("public.taskbot_quota_receipts", "SELECT", "INSERT"),
            *on("taskbot_app.recovery_correction", "SELECT", "UPDATE"),
        ),
        worker(delivered, gives_up="Recovery failed and will be tried again"),
        delivered,
        lambda trial: decide(
            context(trial), open_sale(trial, confirmed=True), "drain", "confirmed"
        ),
        by_worker=True,
    ),
    Task(
        "Recovery: record a held sale as sold",
        "api_worker.py (POST /v1/recovery/events/{id}/confirmed)",
        "DB_USER",
        (
            USE_PUBLIC,
            CREATE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "INSERT", "UPDATE"),
            *on("public.taskbot_quota_receipts", "SELECT", "INSERT"),
            *on("taskbot_app.batch_item", "UPDATE"),
            *on("taskbot_app.recovery_correction", "SELECT", "UPDATE"),
            *on("taskbot_app.rekap_hold", "SELECT", "UPDATE"),
        ),
        worker(RECOVERY_ENDED),
        lambda trial: answered(trial) and delivered(trial) and journal_is_empty(trial),
        lambda trial: decide(
            context(trial),
            held_sale(trial),
            "confirmed",
            "needs_receipt_check",
            sold=True,
        ),
        by_worker=True,
    ),
    Task(
        "Recovery: record a held sale as not sold",
        "api_worker.py (POST /v1/recovery/events/{id}/corrections)",
        "DB_USER",
        (
            USE_PUBLIC,
            CREATE_PUBLIC,
            *on(FIRST_TABLE, "SELECT"),
            *on(SECOND_TABLE, "SELECT"),
            *on("public.taskbot_quota_receipts", "SELECT"),
            *on("taskbot_app.batch_item", "UPDATE"),
            *on("taskbot_app.recovery_correction", "SELECT", "UPDATE"),
            *on("taskbot_app.rekap_hold", "SELECT", "UPDATE"),
        ),
        worker(RECOVERY_ENDED),
        lambda trial: (
            answered(trial)
            and _states(
                trial, "SELECT result_code FROM taskbot_app.recovery_correction"
            )
            == [("applied",)]
            and journal_is_empty(trial)
        ),
        lambda trial: trial.notes.update(job=correct(context(trial), held_sale(trial))),
        by_worker=True,
    ),
    Task(
        "Ask for maintenance, and cancel a request",
        "POST /v1/database/init, /v1/runs/{id}/sync-report, .../cancel",
        "DB_API_USER",
        (
            CONNECT,
            USE_APP,
            execute("taskbot_app.cancel_maintenance_job(uuid)"),
            execute("taskbot_app.expire_maintenance_jobs()"),
            *on("taskbot_app.maintenance_job", "SELECT", "INSERT"),
            *on("taskbot_app.operator", "SELECT"),
            *on("taskbot_app.operator_credential", "SELECT"),
            *on("taskbot_app.run", "SELECT"),
        ),
        through_the_api(_ask_maintenance),
        lambda trial: (
            _states(trial, "SELECT kind, state FROM taskbot_app.maintenance_job")
            == [("database_init", "cancelled"), ("report_sync", "queued")]
        ),
        _prepare_report,
    ),
    Task(
        "Ask for a recovery decision",
        "POST /v1/recovery/events/{id}/confirmed",
        "DB_API_USER",
        (
            CONNECT,
            USE_APP,
            *on("taskbot_app.operator", "SELECT"),
            *on("taskbot_app.operator_credential", "SELECT"),
            *on("taskbot_app.recovery_job", "SELECT", "INSERT"),
            *on("taskbot_app.run", "SELECT"),
        ),
        through_the_api(_ask_recovery),
        lambda trial: answered(trial, "queued"),
        held_sale,
    ),
    Task(
        "Ask for a manual correction, and cancel it",
        "POST /v1/recovery/events/{id}/corrections, .../cancel",
        "DB_API_USER",
        (
            CONNECT,
            USE_APP,
            execute("taskbot_app.cancel_recovery_correction(uuid)"),
            *on("taskbot_app.batch_item", "SELECT"),
            *on("taskbot_app.operator", "SELECT"),
            *on("taskbot_app.operator_credential", "SELECT"),
            *on("taskbot_app.recovery_correction", "SELECT", "INSERT"),
            *on("taskbot_app.recovery_job", "SELECT", "INSERT"),
            *on("taskbot_app.rekap_hold", "SELECT"),
            *on("taskbot_app.run", "SELECT"),
        ),
        through_the_api(_ask_correction),
        lambda trial: answered(trial, "cancelled"),
        held_sale,
    ),
    Task(
        "Check the tables and reset last month's quotas",
        "scripts/db_management.py init",
        "DB_USER",
        (
            CONNECT,
            USE_PUBLIC,
            CREATE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "UPDATE"),
            *on(SECOND_TABLE, "SELECT", "UPDATE"),
        ),
        command("init", script="db_management.py"),
        lambda trial: (
            _ended_well(trial)
            and not any(_quota(trial, *item) for item in LAST_MONTH.items())
        ),
    ),
    Task(
        "Synchronize a report file",
        "scripts/db_management.py sync-report",
        "DB_USER",
        (
            CONNECT,
            USE_APP,
            USE_PUBLIC,
            CREATE_PUBLIC,
            execute("taskbot_app.deduplicated_customers(text,bigint[])"),
            *on(FIRST_TABLE, "SELECT", "INSERT", "UPDATE"),
            *on(SECOND_TABLE, "SELECT", "UPDATE"),
            *on("public.taskbot_customer_months", "SELECT", "INSERT", "UPDATE"),
            *on("public.taskbot_month_recording", "INSERT"),
            *on("public.taskbot_quota_receipts", "SELECT"),
            *on("taskbot_app.maintenance_job", "SELECT"),
            *on("taskbot_app.run", "SELECT"),
        ),
        command("sync-report", "{report}", script="db_management.py"),
        report_stored,
        _prepare_report,
    ),
    Task(
        "Quota recovery: list",
        "recover_quota <operator> list",
        "DB_USER",
        (
            CONNECT,
            USE_PUBLIC,
            *on(FIRST_TABLE, "SELECT"),
        ),
        command(RECOVER, FIRST, "list"),
        lambda trial: _said(trial, str(LAST_MONTH["OPERATOR_1"]), "Name: Example 20"),
        lambda trial: open_sale(trial, number=LAST_MONTH["OPERATOR_1"]),
        writes=False,
    ),
    Task(
        "Quota recovery: a customer's sales",
        "recover_quota <operator> sales",
        "DB_USER",
        (
            CONNECT,
            USE_PUBLIC,
            *on("public.taskbot_quota_receipts", "SELECT"),
            *on("public.taskbot_quota_voids", "SELECT"),
        ),
        command(RECOVER, FIRST, "sales", str(SOLD)),
        lambda trial: _said(trial, str(SOLD_EVENT)),
        writes=False,
    ),
    Task(
        "Quota recovery: deliver",
        "recover_quota <operator> drain",
        "DB_USER",
        (
            CONNECT,
            USE_PUBLIC,
            CREATE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "INSERT", "UPDATE"),
            *on(SECOND_TABLE, "SELECT", "UPDATE"),
            *on("public.taskbot_quota_receipts", "SELECT", "INSERT"),
        ),
        command(RECOVER, FIRST, "drain"),
        delivered,
        lambda trial: open_sale(trial, confirmed=True),
    ),
    Task(
        "Quota recovery: record a sale",
        "recover_quota <operator> confirmed",
        "DB_USER",
        (
            CONNECT,
            USE_APP,
            USE_PUBLIC,
            CREATE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "INSERT", "UPDATE"),
            *on(SECOND_TABLE, "SELECT", "UPDATE"),
            *on("public.taskbot_quota_receipts", "SELECT", "INSERT"),
            *on("taskbot_app.batch_item", "SELECT", "UPDATE"),
            *on("taskbot_app.customer_batch", "SELECT", "UPDATE"),
            *on("taskbot_app.rekap_hold", "SELECT", "UPDATE"),
            *on("taskbot_app.run", "SELECT", "UPDATE"),
        ),
        command(RECOVER, FIRST, "confirmed", "{event}", "{time}", yes=True),
        lambda trial: delivered(trial) and journal_is_empty(trial),
        lambda trial: trial.notes.update(time=sale_time(), event=held_sale(trial)),
    ),
    Task(
        "Quota recovery: record no sale",
        "recover_quota <operator> no-sale",
        "DB_USER",
        (
            CONNECT,
            USE_APP,
            USE_PUBLIC,
            *on(FIRST_TABLE, "SELECT"),
            *on(SECOND_TABLE, "SELECT"),
            *on("taskbot_app.batch_item", "SELECT", "UPDATE"),
            *on("taskbot_app.customer_batch", "SELECT", "UPDATE"),
            *on("taskbot_app.rekap_hold", "SELECT", "UPDATE"),
            *on("taskbot_app.run", "SELECT", "UPDATE"),
        ),
        command(RECOVER, FIRST, "no-sale", "{event}"),
        lambda trial: _ended_well(trial) and journal_is_empty(trial),
        held_sale,
    ),
    Task(
        "Quota recovery: void a sale",
        "recover_quota <operator> void-sale",
        "DB_USER",
        (
            CONNECT,
            USE_PUBLIC,
            CREATE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "UPDATE"),
            *on("public.taskbot_quota_receipts", "SELECT"),
            *on("public.taskbot_quota_voids", "SELECT", "INSERT"),
        ),
        command(RECOVER, FIRST, "void-sale", str(SOLD_EVENT), yes=True),
        lambda trial: (
            trial.value("SELECT count(*) FROM public.taskbot_quota_voids") == 1
            and _quota(trial, "OPERATOR_1", SOLD) == 0
        ),
    ),
    Task(
        "Release customers held for their number: dry run",
        "nik_parsing_release",
        "DB_USER",
        (
            CONNECT,
            USE_PUBLIC,
            *on(FIRST_TABLE, "SELECT"),
            *on(SECOND_TABLE, "SELECT"),
        ),
        command(RELEASE),
        lambda trial: _said(trial, "Parse now: 2", "Review token: "),
        writes=False,
    ),
    Task(
        "Release customers held for their number",
        "nik_parsing_release --apply",
        "DB_USER",
        (
            CONNECT,
            USE_PUBLIC,
            *on(FIRST_TABLE, "SELECT", "UPDATE"),
            *on(SECOND_TABLE, "SELECT", "UPDATE"),
        ),
        command(RELEASE, "--apply", "{token}"),
        lambda trial: _descriptions(trial) == {NIK_PARSING_RELEASED.description},
        _prepare_release,
    ),
    Task(
        "Import the settings file",
        "scripts/import_env_settings.py --include-customer-lists",
        "DB_USER",
        (
            CONNECT,
            USE_APP,
            USE_PUBLIC,
            *on(FIRST_TABLE, "SELECT"),
            *on(SECOND_TABLE, "SELECT"),
            *on("taskbot_app.batch_item", "SELECT", "INSERT"),
            *on("taskbot_app.customer_batch", "SELECT", "INSERT", "UPDATE"),
            *on("taskbot_app.operator", "SELECT", "INSERT", "UPDATE"),
            *on("taskbot_app.operator_credential", "SELECT", "INSERT", "UPDATE"),
            *on("taskbot_app.rekap_hold", "SELECT"),
            *on("taskbot_app.runtime_setting", "SELECT", "UPDATE"),
            *on("taskbot_app.runtime_setting_history", "INSERT"),
        ),
        command(
            "{settings}",
            "--include-customer-lists",
            script="import_env_settings.py",
            dotenv=True,
        ),
        _settings_imported,
        _prepare_settings,
        once=on("taskbot_app.operator_credential", "INSERT", "UPDATE"),
    ),
    Task(
        "Send runs without an owner to review",
        "api_worker.py --release-unowned",
        "DB_USER",
        (
            CONNECT,
            USE_APP,
            *on("taskbot_app.batch_item", "SELECT", "UPDATE"),
            *on("taskbot_app.operator", "SELECT"),
            *on("taskbot_app.operator_credential", "SELECT"),
            *on("taskbot_app.run", "SELECT", "UPDATE"),
        ),
        lambda trial, login: trial.run(
            login, trial.bench.application / "api_worker.py", "--release-unowned"
        ),
        lambda trial: (
            _states(trial, "SELECT status FROM taskbot_app.run") == [("needs_review",)]
        ),
        _prepare_unowned_run,
    ),
    Task(
        "Stop the three-month rule",
        "UPDATE public.taskbot_month_recording",
        "maintenance login",
        (
            CONNECT,
            USE_PUBLIC,
            *on("public.taskbot_month_recording", "UPDATE"),
        ),
        statement("UPDATE public.taskbot_month_recording SET started_at = 'infinity'"),
        lambda trial: (
            _states(
                trial,
                "SELECT DISTINCT started_at::text FROM public.taskbot_month_recording",
            )
            == [("infinity",)]
        ),
    ),
    Task(
        "Back up",
        "pg_dump",
        "backup login",
        (
            CONNECT,
            USE_APP,
            USE_PUBLIC,
            Right("SELECT", "ALL TABLES IN SCHEMA", "public"),
            Right("SELECT", "ALL TABLES IN SCHEMA", "taskbot_app"),
            Right("SELECT", "ALL SEQUENCES IN SCHEMA", "taskbot_app"),
        ),
        _backup,
        _backup_is_whole,
        writes=False,
    ),
)
