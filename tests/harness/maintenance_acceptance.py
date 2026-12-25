"""Accept TaskBot's maintenance tasks with the smallest database rights (issue #23).

    uv run --locked python tests/harness/maintenance_acceptance.py <new folder>

It makes its own PostgreSQL 18 server with synthetic customers, runs every maintenance task
through its real entry point, and deletes the server again. No dotenv file is read and
nothing outside the new folder is changed. `maintenance_tasks.TASKS` holds the tasks and
their rights. For each task it shows that

- the listed rights are enough, and the server refused nothing on the way;
- when any one of them is taken away, the server or TaskBot refuses something;
- the preview login, and a login that may read everything, change nothing.
"""

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from contextlib import AbstractContextManager, closing, contextmanager
from dataclasses import dataclass
from functools import partial
from http.client import HTTPConnection
from pathlib import Path
from secrets import token_hex
from shutil import copytree, rmtree
from socket import create_server
from typing import Any

import psycopg2
from adoption_rehearsal import Evidence, RehearsalFailed, differences, revision
from disposable_cluster import HOST, disposable_cluster
from hold_cases import HOLD_SWITCHES
from isolation import PROJECT
from limited_logins import (
    CONNECT,
    DENIED,
    LOG_PREFIX,
    OPERATORS,
    TEMPORARY,
    USE_APP,
    USE_PUBLIC,
    Answer,
    Bench,
    Login,
    Right,
    ServerLog,
    Trial,
    copy_application,
    refused_code,
)

sys.path.insert(0, str(PROJECT))

import maintenance_tasks as tasks

from src.controllers import operators
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.shared.credential_cipher import generate_key
from src.shared.logging_utils import logger
from src.shared.status_rules import NIK_PARSING_FAILED

LABEL = "taskbot_phase1"  # Migration 003 refuses every other name and port.
PORT = 55432
MIGRATIONS = (
    "004-taskbot-app.sql",
    "004-taskbot-app-grants.sql",
    "006-deduplication.sql",
    "007-rekap-settlement.sql",
    "008-recovery-actions.sql",
    "009-recovery-correction.sql",
    "010-customer-month-history.sql",
    "011-maintenance-jobs.sql",
    "012-owner-action.sql",
    "013-wait-times.sql",
)
# The preview login of the guide, and one that PostgreSQL lets read every table.
READ_ONLY = ("preview", "reader")
# How a missing right shows when PostgreSQL logs no refusal. TaskBot looked it up first, or
# PostgreSQL skipped a schema that the login may not use.
MISSING_RIGHT = (
    "preview_unavailable",
    "Deduplication paused for this worker: MissingDedupeWriteAccess",
    "no schema has been selected to create in",
    "month_history_unavailable",
    "Give this login its rights with public.taskbot_grant_month_history",
    "user may lack SELECT privilege on the sequence",
    "Name: unavailable",
)
# An owner's step can refuse without a logged refusal: PostgreSQL only warns when a login
# may read a table but not pass that on, and the activation script asks who owns the tables.
NOT_THE_OWNER = ("no privileges were granted", "Stop. Check target, ownership")
# PostgreSQL gives these to everyone on a new database; the bench gives them by name.
STANDING = (CONNECT, TEMPORARY, USE_PUBLIC)


def require(done: Answer) -> Answer:
    if done.code:
        raise RehearsalFailed(done.text[-1500:])
    return done


def documented_grants(bench: Bench) -> tuple[str, ...]:
    """Every grant that the guides name, for the three documented logins."""
    api, preview, writer = (
        bench.logins[purpose].name for purpose in ("api", "preview", "writer")
    )
    both = f"('{api}', '{writer}')"
    return (
        f"SELECT taskbot_app.grant_access{both}",
        f"SELECT taskbot_app.grant_deduplication_access{both}",
        f"SELECT taskbot_app.grant_rekap_settlement_access{both}",
        f"SELECT taskbot_app.grant_recovery_access{both}",
        f"SELECT taskbot_app.grant_correction_access{both}",
        f"SELECT public.taskbot_grant_month_history('{preview}', '{api}', '{writer}')",
        f"SELECT taskbot_app.grant_maintenance_access{both}",
        f"SELECT taskbot_app.grant_owner_action_access('{api}')",
        f'GRANT SELECT ON public."OPERATOR_1", public."OPERATOR_2" TO "{preview}"',
    )


def fill(trial: Trial) -> None:
    """Two registered operators, two overlaps, and one row for each kind of maintenance."""
    ctx = tasks.context(trial)
    for index, (operator, name) in enumerate(OPERATORS.items(), 1):
        operators.create_operator(
            ctx,
            operator_id=operator,
            display_name=f"Before {index}",
            legacy_table=name,
            email=f"operator{index}@example.invalid",
            pin="000000",
        )
    newer, older = "2026-11-20 09:00", "2026-11-10 09:00"
    failed = NIK_PARSING_FAILED.description
    rows = [
        ("OPERATOR_1", tasks.PAIR_KEPT_FIRST, newer, ""),
        ("OPERATOR_2", tasks.PAIR_KEPT_FIRST, older, ""),
        ("OPERATOR_1", tasks.PAIR_KEPT_SECOND, older, ""),
        ("OPERATOR_2", tasks.PAIR_KEPT_SECOND, newer, ""),
        *((name, number, older, "") for name, number in tasks.LAST_MONTH.items()),
        *((name, number, older, failed) for name, number in tasks.HELD.items()),
    ]
    for name, number, moment, status in rows:
        trial.sql(
            f'INSERT INTO public."{name}" ("NIK", "NAMA_KONSUMER", "KUOTA", "MAX_KUOTA", '
            '"STATUS_CODE_DESCRIPTION", "UPDATED_TIME", "CREATED_TIME", '
            '"LAST_TRANSACTION_TIME") VALUES (%s, %s, 2, 4, %s, %s, %s, %s)',
            number,
            f"Example {number % 100}",
            status,
            moment,
            moment,
            moment,
        )
    # A month at the limit counts only from the day that the recording began.
    trial.sql(
        "UPDATE public.taskbot_month_recording SET started_at = '2026-08-01 00:00+07'"
    )
    owner = trial.login("owner")
    manager = OperatorDatabaseManager(
        DatabaseConfig(
            HOST,
            trial.bench.cluster.port,
            trial.database,
            owner.name,
            owner.password,
        ),
        OperatorTargets(
            tuple(
                OperatorTarget(name, f"Fixture {index}", operator_id=operator)
                for index, (operator, name) in enumerate(OPERATORS.items(), 1)
            )
        ),
    )
    moment = tasks.recent().isoformat()
    sale = {
        "run_id": "fixture",
        "operator_id": tasks.FIRST,
        "operator": tasks.FIRST,
        "nik": str(tasks.SOLD),
        "nama_pengguna": "Synthetic Customer",
        "jenis_pengguna": "Rumah Tangga",
        "status": "completed",
        "started_at": moment,
        "finished_at": moment,
    }
    with closing(trial.bench.connect(owner, trial.database)) as conn:
        manager.sync_report_payloads(
            [sale],
            source="fixture",
            table_name="OPERATOR_1",
            connection=conn,
            delivery_id=str(tasks.SOLD_EVENT),
        )


def prepare(bench: Bench) -> tuple[str, str]:
    """Two templates: only the operator tables, and everything installed and filled.

    Only the owner, no superuser, installs them.
    """
    owner = bench.logins["owner"]
    template = bench.new_database()
    trial = Trial(bench, template, bench.folder / "trials" / template)
    for folder in (trial.profile, trial.temporary):
        folder.mkdir(parents=True)
    require(tasks.command("init", script="db_management.py")(trial, owner))
    # From here on no login has a right on the schema that nobody gave it.
    trial.sql("REVOKE ALL ON SCHEMA public FROM PUBLIC")
    bare = bench.new_database(template)
    folder = bench.application / "db_query" / "migrations"
    files = [f"--file={folder / name}" for name in MIGRATIONS]
    grants = [f"--command={grant}" for grant in documented_grants(bench)]
    done = trial.psql(owner, *files, *grants)
    require(Answer(done.returncode, done.stderr))
    for purpose in ("api", "preview", "writer"):
        bench.allow(template, bench.logins[purpose], STANDING)
    fill(trial)
    return bare, template


@contextmanager
def served(folder: Path, programs: Path) -> Iterator[Bench]:
    """The private server with its logins and one copy of the application."""
    run = token_hex(4)
    names = [f"taskbot_quota_test_db3_{run}_{index:04}" for index in range(2000)]
    log = folder / "server.log"
    server = disposable_cluster(
        folder / "postgres",
        programs,
        port=PORT,
        label=LABEL,
        databases=frozenset(names),
        password=token_hex(24),
        log=log,
        extra={
            "log_line_prefix": LOG_PREFIX,
            "autovacuum": "off",  # A copy waits for every other session of its template.
            "max_connections": "300",
        },
    )
    with ThreadPoolExecutor(1) as beside:
        copied = beside.submit(copy_application, folder / "application")
        with server as cluster:
            copied.result()
            bench = Bench(cluster, folder, ServerLog(log), generate_key())
            bench.names = iter(names)
            add_logins(bench)
            passwords = folder / "pgpass"
            passwords.write_text(
                "".join(
                    f"{HOST}:{PORT}:*:{login.name}:{login.password}\n"
                    for login in bench.logins.values()
                ),
                encoding="ascii",
            )
            os.environ["PGPASSFILE"] = str(passwords)
            try:
                yield bench
            finally:
                passwords.unlink()


@dataclass(frozen=True)
class Attempt:
    """One run of a task: whether its work was done, and what the server refused."""

    reached: bool
    denied: tuple[str, ...]
    changed: dict[str, int]
    journals_changed: bool
    answer: Answer

    @property
    def accepted(self) -> bool:
        return self.reached and not self.denied

    @property
    def refusal(self) -> str:
        """What names a missing right: the server's log, or TaskBot's own look at it."""
        if self.denied:
            return self.denied[0]
        said = [text for text in MISSING_RIGHT if text in self.answer.text]
        return "" if self.reached or not said else said[0]


@dataclass
class Stage:
    """A prepared copy of the template. It serves again while attempts leave it unchanged."""

    trial: Trial
    task: tasks.Task

    def __post_init__(self) -> None:
        self.task.prepare(self.trial)
        self._notes = dict(self.trial.notes)
        self._journals = self.trial.folder / "journals-before"
        self.trial.journals.mkdir(parents=True, exist_ok=True)
        copytree(self.trial.journals, self._journals)

    def attempt(self, purpose: str = "task") -> Attempt:
        trial = self.trial
        rmtree(trial.journals)
        copytree(self._journals, trial.journals)
        trial.notes = dict(self._notes)
        before, earlier = trial.contents(), len(trial.denied())
        sales = tasks.open_sales(trial)
        answer = self.task.act(trial, trial.login(purpose))
        trial.notes["answer"] = answer
        return Attempt(
            self.task.reached(trial),
            tuple(trial.denied()[earlier:]),
            differences(before, trial.contents()),
            tasks.open_sales(trial) != sales,
            answer,
        )


@contextmanager
def staged(
    bench: Bench,
    template: str,
    task: tasks.Task,
    rights: Iterable[Right],
    purpose: str = "task",
) -> Iterator[Stage]:
    """`task` prepared, with these rights for one login and its guide's for the others."""
    given: dict[str, list[Right]] = {
        name: list(STANDING) for name in ("api", "preview", "writer")
    }
    given.setdefault(purpose, []).extend(rights)
    with bench.trial(template, given) as trial:
        yield Stage(trial, task)


def add_logins(bench: Bench) -> None:
    """None is a superuser. `task` has no right until a trial gives it one."""
    for purpose in ("owner", "api", "preview", "writer", "task"):
        bench.add_login(purpose)
    bench.add_login("creator", "CREATEDB")
    reader = bench.add_login("reader")
    with closing(bench.cluster.admin()) as conn, conn.cursor() as cur:
        cur.execute(f'GRANT pg_read_all_data TO "{reader.name}"')


# --- Each task ------------------------------------------------------------------------------


@dataclass
class Here:
    """What every check of the acceptance needs."""

    bench: Bench
    bare: str
    template: str
    seen: Evidence

    def staged(
        self, task: tasks.Task, rights: Iterable[Right], purpose: str = "task"
    ) -> AbstractContextManager[Stage]:
        return staged(self.bench, self.template, task, rights, purpose)


def shown(attempt: Attempt) -> dict[str, object]:
    """What a reader needs when a claim fails. Every value is synthetic."""
    answer = attempt.answer
    return {
        "refused": attempt.denied[:3],
        "ended": answer.ended,
        "changed": attempt.changed,
        "said": answer.text[-400:],
    }


def refused_then_done(here: Here, task: tasks.Task) -> None:
    """The same prepared work: both read-only logins try it first, then the task's login."""
    rights = tasks.rights_of(task)
    with here.staged(task, rights) as stage:
        here.bench.allow(stage.trial.database, here.bench.logins["reader"], [CONNECT])
        for purpose in READ_ONLY:
            tried = stage.attempt(purpose)
            refused = bool(tried.denied) and not tried.reached
            holds = not tried.changed and (refused or not task.writes)
            claim = (
                "is refused and changes nothing" if task.writes else "changes nothing"
            )
            here.seen.check(
                f"{task.name}: the {purpose} login {claim}",
                holds,
                journal_on_the_pc_changed=tried.journals_changed,
                **({} if holds else shown(tried)),
            )
        done = stage.attempt()
    here.seen.check(
        f"{task.name}: its smallest rights are enough",
        done.accepted,
        rights=len(rights),
        **({} if done.accepted else shown(done)),
    )


def every_one_needed(here: Here, task: tasks.Task, part: Iterable[Right]) -> None:
    """Take away one right at a time. The server or TaskBot must name what is missing.

    An attempt that only ran out of time, or failed for another reason, proves nothing.
    """
    waiting = list(part)
    while waiting:
        with here.staged(task, tasks.rights_of(task)) as stage:
            database, login = stage.trial.database, here.bench.logins["task"]
            while waiting:
                right = waiting.pop()
                here.bench.forbid(database, login, right)
                done = stage.attempt()
                here.seen.check(
                    f"{task.name}: needs {right}",
                    bool(done.refusal),
                    **({"refused": done.refusal} if done.refusal else shown(done)),
                )
                if done.changed:
                    break  # The next right needs a copy that nobody has used.
                here.bench.allow(database, login, [right])


def limited_worker(here: Here, task: tasks.Task) -> None:
    """The guide's grants alone, and with the rights that this rehearsal proposes to add."""
    added = (*tasks.WORKER_ADDITIONS, *task.once)
    with here.staged(task, [], "writer") as stage:
        done = stage.attempt("writer")
        documented = here.seen.facts.setdefault("documented_worker_grants", {})
        assert isinstance(documented, dict)
        documented[task.name] = (
            "enough"
            if done.accepted
            else {"refused": done.denied[:1], "changed": done.changed}
        )
        spent = done.accepted or bool(done.changed)
        if not spent:
            login = here.bench.logins["writer"]
            here.bench.allow(stage.trial.database, login, added)
            done = stage.attempt("writer")
    if spent and not done.accepted:
        with here.staged(task, added, "writer") as stage:
            done = stage.attempt("writer")
    here.seen.check(
        f"{task.name}: the proposed worker login does it",
        done.accepted,
        **({} if done.accepted else shown(done)),
    )


def direct_writes_refused(here: Here) -> None:
    """Straight from SQL: every change to every table, and what else the tasks may do."""
    bench = here.bench
    given = {"preview": STANDING, "reader": [CONNECT]}
    with bench.trial(here.template, given) as trial:
        names = trial.sql(
            "SELECT format('%I.%I', schemaname, tablename) FROM pg_tables "
            "WHERE schemaname IN ('public', 'taskbot_app')"
        )
        every_change = {
            right
            for (name,) in names
            for right in tasks.on(name, "INSERT", "UPDATE", "DELETE")
        }
        used = {right for task in tasks.TASKS for right in tasks.rights_of(task)}
        writes = sorted(every_change | {right for right in used if right.trespass("x")})
        bench.allow(
            trial.database,
            bench.logins["task"],
            [CONNECT, USE_APP, USE_PUBLIC, *writes],
        )
        columns = dict(
            trial.sql(
                "SELECT format('%I.%I', n.nspname, c.relname), min(quote_ident(attname)) "
                "FROM pg_attribute AS a JOIN pg_class AS c ON c.oid = a.attrelid "
                "JOIN pg_namespace AS n ON n.oid = c.relnamespace "
                "WHERE a.attnum > 0 AND a.attidentity = '' AND a.attgenerated = '' "
                "AND c.relkind = 'r' GROUP BY 1"
            )
        )
        before = trial.contents()
        found: dict[str, dict[str, str | None]] = {}
        for purpose in ("task", *READ_ONLY):
            with closing(bench.connect(trial.login(purpose), trial.database)) as conn:
                for right in writes:
                    statement = right.trespass(columns.get(right.name, "x"))
                    assert statement
                    code = refused_code(conn, statement)
                    found.setdefault(str(right), {})[purpose] = code
        # PostgreSQL gives everyone temporary tables. They are private to one session.
        expected = {
            right: {"task": False, "reader": True, "preview": right != str(TEMPORARY)}
            for right in found
        }
        refused = {
            right: {purpose: code == DENIED for purpose, code in codes.items()}
            for right, codes in found.items()
        }
        here.seen.check(
            "Straight from SQL, both read-only logins are refused for every write right",
            refused == expected,
            tables=len(names),
            rights=len(writes),
            **{r: found[r] for r in found if refused[r] != expected[r]},
        )
        here.seen.check(
            "Those statements changed no row and no object",
            not differences(before, trial.contents()),
        )


# --- The owner's own steps --------------------------------------------------------------------


@dataclass
class OwnerSteps:
    """Steps that need the owner of the tables. Each read-only login tries every step first."""

    here: Here
    trial: Trial

    def step(
        self, name: str, act: Callable[[Login], Answer], purpose: str = "owner"
    ) -> None:
        trial, seen = self.trial, self.here.seen
        before = trial.contents()
        for reader in READ_ONLY:
            earlier = len(trial.denied())
            answer = act(trial.login(reader))
            changed = differences(before, trial.contents())
            refused = (answer.code != 0 and len(trial.denied()) > earlier) or any(
                text in answer.text for text in NOT_THE_OWNER
            )
            seen.check(
                f"{name}: the {reader} login is refused and changes nothing",
                refused and not changed,
                **(
                    {}
                    if refused and not changed
                    else {"said": answer.text[-400:], "changed": changed}
                ),
            )
        earlier = len(trial.denied())
        answer = act(trial.login(purpose))
        done = answer.code == 0 and len(trial.denied()) == earlier
        seen.check(
            f"{name}: the {purpose} login does it without superuser rights",
            done and trial.contents() != before,
            **({} if done else {"said": answer.text[-600:]}),
        )

    def file(self, name: str, *arguments: str) -> None:
        run = tasks.script(name, *arguments)
        self.step(name, lambda login: run(self.trial, login))

    def grant(self, statement: str) -> None:
        run = tasks.statement(statement)
        self.step(
            statement.removeprefix("SELECT ").split("(")[0],
            lambda login: run(self.trial, login),
        )


@contextmanager
def owner_steps(here: Here, template: str) -> Iterator[OwnerSteps]:
    with here.bench.trial(
        template, {"api": STANDING, "preview": STANDING, "reader": [CONNECT]}
    ) as trial:
        yield OwnerSteps(here, trial)


def install_undo_and_install_again(here: Here) -> None:
    grants = documented_grants(here.bench)
    owner = here.bench.logins["owner"]
    area = ("005-run-area.undo.sql", "005-run-area.sql")
    first = (MIGRATIONS[0], *area, *MIGRATIONS[1:3])
    with owner_steps(here, here.bare) as steps:
        empty = steps.trial.contents()
        for name in (*first, *MIGRATIONS[3:]):
            steps.file(f"migrations/{name}")
        for grant in grants:
            steps.grant(grant)
        whole = steps.trial.contents()
        for name in reversed(MIGRATIONS):
            if "grants" not in name:
                steps.file(f"migrations/{name.replace('.sql', '.undo.sql')}")
        left = differences(empty, steps.trial.contents())
        # The grants on the operator tables and receipts stay, as the undo files say.
        here.seen.facts["left_after_every_undo"] = left

        for name in first:
            require(tasks.script(f"migrations/{name}")(steps.trial, owner))
        api, writer = (here.bench.logins[name].name for name in ("api", "writer"))
        for grant in grants[:2]:
            require(tasks.statement(grant)(steps.trial, owner))
        steps.file(
            "maintenance/activate-recovery.sql",
            f"--set=expected_db={steps.trial.database}",
            f"--set=expected_address={HOST}",
            f"--set=expected_port={PORT}",
            f"--set=api_role={api}",
            f"--set=writer_role={writer}",
            "--set=apply_after_backup=yes",
        )
        for name in MIGRATIONS[5:]:
            require(tasks.script(f"migrations/{name}")(steps.trial, owner))
        for grant in grants[4:]:
            require(tasks.statement(grant)(steps.trial, owner))
        # The rows with the time of the installation differ. A missing table counts as -1.
        left = {
            name: number
            for name, number in differences(whole, steps.trial.contents()).items()
            if name == "objects" or number == -1
        }
        here.seen.check(
            "After every undo, a new installation has the same tables, functions and rights",
            not left,
            **left,
        )


def shadow_copy(here: Here) -> None:
    """003 is only for a rehearsal, and refuses every other server by its own guard."""
    with owner_steps(here, here.template) as steps:
        steps.file("migrations/003-customer-selection-copy.sql")
        steps.file("migrations/003-customer-selection-copy.undo.sql")


def restore_a_backup(here: Here) -> None:
    """The owner restores the whole backup into an empty database."""
    bench = here.bench
    backup = next(task for task in tasks.TASKS if task.name == "Back up")
    with here.staged(backup, tasks.rights_of(backup)) as stage:
        require(backup.act(stage.trial, bench.logins["task"]))
        archive = stage.trial.notes["backup"]
        whole = stage.trial.contents()
        with owner_steps(here, "template0") as steps:
            steps.step(
                "pg_restore into an empty database",
                lambda login: _restore(steps.trial, login, archive),
            )
            left = differences(whole, steps.trial.contents())
            here.seen.check(
                "The restored database has every row, table, function and right",
                not left,
                **left,
            )


def _restore(trial: Trial, login: Login, archive: Path) -> Answer:
    done = trial.psql(
        login,
        "--exit-on-error",
        "--single-transaction",
        str(archive),
        program="pg_restore",
    )
    return Answer(done.returncode, done.stderr)


def create_a_missing_database(here: Here) -> None:
    """`init` makes the database itself. Only then does its login need CREATEDB."""
    bench = here.bench
    name = bench.unused_name()
    trial = Trial(bench, name, bench.folder / "trials" / name)
    for folder in (trial.profile, trial.temporary):
        folder.mkdir(parents=True)
    init = tasks.command("init", script="db_management.py")
    for purpose in (*READ_ONLY, "writer", "owner"):
        earlier = len(bench.log.denied("postgres"))
        answer = init(trial, bench.logins[purpose])
        refused = answer.code != 0 and len(bench.log.denied("postgres")) > earlier
        here.seen.check(
            f"init, database missing: the {purpose} login may not create it",
            refused and not _exists(bench, name),
        )
    answer = init(trial, bench.logins["creator"])
    here.seen.check(
        "init, database missing: a login with CREATEDB makes it with both tables",
        answer.code == 0
        and trial.value(
            "SELECT count(*) FROM pg_tables WHERE tablename ~ '^OPERATOR_[12]$' "
            "AND tableowner = %s",
            bench.logins["creator"].name,
        )
        == 2,
    )
    bench.cluster.drop(name)


def _exists(bench: Bench, name: str) -> bool:
    with closing(bench.cluster.admin()) as conn, conn.cursor() as cur:
        cur.execute("SELECT FROM pg_database WHERE datname = %s", (name,))
        return cur.fetchone() is not None


# --- One flow through the real programs -------------------------------------------------------


def deduplicate_over_http(here: Here) -> None:
    """Preview, plan, confirm, apply and restore, with the API and the worker as processes.

    One dedicated maintenance login carries out and restores. It is neither the owner nor
    the login that sells. The API and its preview keep the logins of the guide.
    """
    seen = here.seen
    names = ("Deduplication: apply", "Deduplication: restore")
    chosen = [task for task in tasks.TASKS if task.name in names]
    rights = {right for task in chosen for right in tasks.rights_of(task)}
    with here.staged(chosen[0], sorted(rights)) as stage:
        trial = stage.trial
        trial.sql("DELETE FROM taskbot_app.dedupe_job")
        trial.sql("DELETE FROM taskbot_app.dedupe_plan")
        before = trial.contents()
        with api_process(trial, trial.login("preview")) as call:
            shown = call("GET", "/v1/deduplication/preview")
            pairs = [
                {"pair_id": row["pair_id"], "operator_approved": True}
                for row in shown["rows"]
                if row["safe"]
            ]
            seen.check("HTTP: the preview shows both overlaps", len(pairs) == 2)
            plan = call(
                "POST",
                "/v1/deduplication/plans",
                {"snapshot_id": shown["snapshot_id"], "selections": pairs},
                201,
            )
            job = call(
                "POST",
                f"/v1/deduplication/plans/{plan['plan_id']}/confirm",
                {"owner_confirmed": True, "no_cli_active": True},
                202,
            )["job_id"]
            where = f"/v1/deduplication/jobs/{job}"
            worker = trial.work(
                trial.login("task"),
                lambda: call("GET", where)["status"] != "queued",
                tasks.WORKER,
            )
            seen.check(
                "HTTP: the worker with the maintenance login removes the older rows",
                call("GET", where)["status"] == "succeeded"
                and tasks.applied(trial)
                and not trial.denied(),
                ended=worker.ended,
            )
            trial.notes["job"] = job
            applied = trial.contents()
            for purpose in READ_ONLY:
                answer = tasks.restore(trial, trial.login(purpose))
                seen.check(
                    f"HTTP: the {purpose} login may not restore them",
                    answer.code != 0 and not differences(applied, trial.contents()),
                )
            answer = tasks.restore(trial, trial.login("task"))
            after = trial.contents()
            both = [f"public.{name}" for name in OPERATORS.values()]
            seen.check(
                "HTTP: the maintenance login restores both rows exactly",
                answer.code == 0 and all(after[name] == before[name] for name in both),
            )
        with api_process(trial, trial.login("task")) as call:
            refusal = call("GET", "/v1/deduplication/preview", None, 503)
            seen.check(
                "HTTP: TaskBot refuses the maintenance login as its preview login",
                refusal["error"]["code"] == "preview_unavailable",
            )


@contextmanager
def api_process(trial: Trial, preview: Login) -> Iterator[Callable[..., Any]]:
    """`api_server.py` on a free loopback port, with the guide's API login."""
    with closing(create_server((HOST, 0))) as probe:
        port = probe.getsockname()[1]
    token, stop = token_hex(24), trial.folder / f"stop-api-{port}"
    environment = trial.environment(
        trial.login("writer"),
        **tasks.WORKER,
        DB_API_USER=trial.login("api").name,
        DB_PREVIEW_USER=preview.name,
        PGPASSFILE=os.environ["PGPASSFILE"],
        TASKBOT_API_HOST=HOST,
        TASKBOT_API_PORT=str(port),
        TASKBOT_API_TOKEN=token,
    )

    def call(method: str, path: str, body: object = None, status: int = 200) -> Any:
        conn = HTTPConnection(HOST, port, timeout=20)
        with closing(conn):
            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Idempotency-Key": token_hex(8),
            }
            sent = None if body is None else json.dumps(body)
            conn.request(method, path, sent, headers)
            reply = conn.getresponse()
            found = json.loads(reply.read())
        if reply.status != status:
            raise RehearsalFailed(f"{method} {path}: {reply.status} {found}")
        return found

    server = trial.bench.application / "api_server.py"
    with trial.program((server, "--stop-file", stop), environment) as (process, log):
        limit = time.monotonic() + 60
        while True:
            try:
                call("GET", "/v1/health")
                break
            except OSError:
                if process.poll() is not None or time.monotonic() > limit:
                    raise RehearsalFailed(log.read_text("utf-8")[-900:]) from None
                time.sleep(0.2)
        try:
            yield call
        finally:
            stop.touch()
            process.wait(60)


# --- The whole acceptance ---------------------------------------------------------------------


def proposal_is_needed(here: Here) -> None:
    """The trials work on the first operator's table. The second one needs the same."""
    first, second = tasks.FIRST_TABLE, tasks.SECOND_TABLE
    needed = {
        str(right)
        for task in tasks.TASKS
        if task.login == "DB_USER"
        for right in tasks.rights_of(task)
    }
    adds = [str(right) for right in tasks.WORKER_ADDITIONS]
    here.seen.check(
        "The proposal gives the worker login no right that no task needs",
        {right.replace(second, first) for right in adds} <= needed,
        adds=adds,
    )


def checks(here: Here) -> Iterator[tuple[str, Callable[[], None]]]:
    """Independent parts, so that they can run beside each other."""
    for step in (
        proposal_is_needed,
        install_undo_and_install_again,
        deduplicate_over_http,
        shadow_copy,
        restore_a_backup,
        create_a_missing_database,
        direct_writes_refused,
    ):
        yield step.__name__, partial(step, here)
    for task in tasks.TASKS:
        yield from task_checks(here, task)


def task_checks(
    here: Here, task: tasks.Task
) -> Iterator[tuple[str, Callable[[], None]]]:
    yield task.name, partial(refused_then_done, here, task)
    if task.login == "DB_USER":
        yield task.name, partial(limited_worker, here, task)
    for first in range(0, len(task.rights), 4):
        part = task.rights[first : first + 4]
        yield task.name, partial(every_one_needed, here, task, part)


def accept(here: Here, at_once: int, only: list[str]) -> None:
    """Run everything, also after a failed claim, so that one run shows all of them."""
    seen = here.seen
    seen.facts["tasks"] = {
        task.name: {
            "program": task.program,
            "login": task.login,
            "rights": [str(right) for right in tasks.rights_of(task)],
        }
        for task in tasks.TASKS
    }
    with ThreadPoolExecutor(at_once) as pool:
        running: dict[Future[None], str] = {
            pool.submit(check): name
            for name, check in checks(here)
            if any(text.casefold() in name.casefold() for text in only)
        }
        for done in as_completed(running):
            error = done.exception()
            if error is None or any(c["claim"] == str(error) for c in seen.claims):
                continue  # A failed claim is on record already.
            claim, text = f"{running[done]}: the check itself ended", repr(error)[-900:]
            seen.claims.append({"claim": claim, "holds": False, "seen": text})
            print(f"FAIL {claim} {text}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="A new folder for the evidence")
    parser.add_argument(
        "--postgres",
        type=Path,
        default=Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
        / "PostgreSQL/18/bin",
        help="The folder with PostgreSQL 18's programs",
    )
    parser.add_argument("--at-once", type=int, default=16, help="Checks side by side")
    parser.add_argument(
        "--only",
        nargs="+",
        default=[""],
        help="Only checks whose name has one of these texts; no acceptance",
    )
    parser.add_argument("--keep", action="store_true", help="Keep the programs' logs")
    args = parser.parse_args()
    folder: Path = args.folder.resolve()
    folder.mkdir(parents=True)
    for name in [name for name in os.environ if name.upper().startswith("PG")]:
        del os.environ[name]
    profile = folder / "profile"  # Where this process, as the API, finds the journals.
    (profile / "TaskBot" / "quota-recovery").mkdir(parents=True)
    os.environ.update(
        HOLD_SWITCHES,
        TASKBOT_REKAP_MANUAL_CORRECTION="1",
        PYTHON_DOTENV_DISABLED="1",
        LOCALAPPDATA=str(profile),
    )
    logger.remove()
    seen = Evidence()
    seen.facts |= {
        **revision(),
        "only": args.only if any(args.only) else "everything",
        "python": sys.version.split()[0],
        "psycopg2": re.split(r"\s", psycopg2.__version__)[0],
    }
    try:
        with served(folder, args.postgres.resolve()) as bench:
            seen.facts["databases"] = "only names that start with " + bench.prefix
            accept(Here(bench, *prepare(bench), seen), args.at_once, args.only)
    finally:
        if not args.keep:
            for name in ("application", "trials", "profile"):
                rmtree(folder / name, ignore_errors=True)
            (folder / "server.log").unlink(missing_ok=True)
        summary = json.dumps(seen.summary(), indent=2, default=str)
        (folder / "summary.json").write_text(summary + "\n", encoding="utf-8")
    failed = [claim["claim"] for claim in seen.claims if not claim["holds"]]
    held = len(seen.claims) - len(failed)
    print(f"{held} claims hold, {len(failed)} do not. {folder / 'summary.json'}")
    for claim in sorted(map(str, failed)):
        print(f"  {claim}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
