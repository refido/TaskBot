"""Exercise the owner, worker and archive paths on the verified disposable test cluster."""

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, closing, contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from threading import Event
from time import perf_counter, sleep
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import psycopg2
import pytest
from psycopg2 import sql

from src.controllers import (
    ControllerContext,
    batches,
    dedupe_execution,
    deduplication,
    run_execution,
    runs,
)
from src.controllers.errors import ConflictError
from src.database.app_store import (
    batch_store,
    dedupe_store,
    maintenance_lock,
    settings_store,
)
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.app_store.dedupe_store import Job
from src.database.deduplication_rows import (
    archive_and_delete,
    check_schema,
    lock_tables,
)
from src.database.operator_customer_views import PreviewDatabase
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.database.quota_delivery.quota_journal import QuotaJournal, recovery_directory

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db_query" / "migrations"
NUMBER_BASE = 3573050000000000
PLAN_KEY = "example-plan"
JOB_KEY = "example-job"


@dataclass(frozen=True)
class Fixture:
    admin: AppDatabase
    worker: AppDatabase
    api: ControllerContext
    config: DatabaseConfig = field(repr=False)
    journal: Path
    reference: Callable[[], AbstractContextManager[AppDatabase]]

    def preview(
        self, limit: int = 100, offset: int = 0, snapshot: str | None = None
    ) -> dict[str, Any]:
        return deduplication.preview_pairs(self.api, limit, offset, snapshot)

    def submit(self, count: int = 1) -> tuple[dict[str, Any], Job]:
        view = self.preview()
        ids = [row["pair_id"] for row in view["rows"] if row["safe"]][:count]
        assert len(ids) == count
        plan, created = deduplication.create_plan(
            self.api, view["snapshot_id"], ids, PLAN_KEY
        )
        assert created
        job, created = deduplication.confirm_plan(self.api, plan["plan_id"], JOB_KEY)
        assert created
        return plan, job

    def execute(self, job: Job) -> dict[str, Any]:
        assert dedupe_execution.process_next_job(self.worker, self.config)
        return deduplication.job_status(self.api, job.job_id)


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Fixture]:
    password = os.getenv("PILOT_DB_PASSWORD")
    if not password:
        pytest.skip("Set PILOT_DB_PASSWORD for the isolated PostgreSQL cases")
    if any(
        os.getenv(key)
        for key in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS")
    ):
        pytest.fail("An inherited PostgreSQL setting could override this fixture")
    monkeypatch.syspath_prepend(str(ROOT / "tests" / "harness"))
    from api_roles import grant_preview, test_role
    from isolation import (
        HOST,
        PG_CONNECT,
        PORT,
        check_dotenv,
        connect,
        disposable_database,
        verify_role_cluster,
    )

    check_dotenv(ROOT)
    cluster = (Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "phase1-pg18").resolve()
    scratch = tmp_path / "local"
    monkeypatch.setenv("LOCALAPPDATA", str(scratch))
    monkeypatch.setenv("XDG_STATE_HOME", str(scratch))
    journal = recovery_directory()
    assert journal.is_relative_to(tmp_path)
    journal.mkdir(parents=True)
    monkeypatch.delenv("PGPASSWORD", raising=False)

    @contextmanager
    def reference() -> Iterator[AppDatabase]:
        with disposable_database(
            cluster, password, "direct", accounts=((),), clear_operator_tables=True
        ) as name:
            yield AppDatabase(lambda: connect(cluster, name, password))

    with (
        test_role(cluster, password, "api") as (api_user, api_password),
        test_role(cluster, password, "api") as (writer, writer_password),
        test_role(cluster, password, "preview") as (preview, preview_password),
        disposable_database(
            cluster, password, "direct", accounts=((),), clear_operator_tables=True
        ) as name,
    ):
        admin = AppDatabase(lambda: connect(cluster, name, password))
        with (
            closing(connect(cluster, name, password)) as connection,
            connection.cursor() as cursor,
        ):
            connection.autocommit = True
            for migration in (
                "004-taskbot-app.sql",
                "004-taskbot-app-grants.sql",
                "006-deduplication.sql",
            ):
                cursor.execute((MIGRATIONS / migration).read_text(encoding="utf-8"))
            cursor.execute(
                "SELECT taskbot_app.grant_access(%s, %s)", (api_user, writer)
            )
            cursor.execute(
                "SELECT taskbot_app.grant_deduplication_access(%s, %s)",
                (api_user, writer),
            )
            for slot in (1, 2):
                table = sql.Identifier("public", f"OPERATOR_{slot}")
                cursor.execute(
                    sql.SQL("ALTER TABLE {} OWNER TO {}").format(
                        table, sql.Identifier(writer)
                    )
                )
            cursor.execute(
                """
                INSERT INTO taskbot_app.operator (operator_id, display_name, legacy_table)
                VALUES ('operator_01','Example one','OPERATOR_1'), ('operator_02','Example two','OPERATOR_2')
                """
            )
        grant_preview(cluster, name, password, preview, writable=False)
        passfile = tmp_path / "pgpass"
        passfile.write_text(
            f"{HOST}:{PORT}:{name}:{preview}:{preview_password}\n", encoding="ascii"
        )
        monkeypatch.setenv("PGPASSFILE", str(passfile))

        def connect_login(user: str, secret: str) -> Any:
            connection = PG_CONNECT(
                host=HOST,
                port=PORT,
                dbname=name,
                user=user,
                password=secret,
                connect_timeout=5,
            )
            try:
                verify_role_cluster(connection, name)
            except BaseException:
                connection.close()
                raise
            return connection

        with closing(connect_login(preview, preview_password)):
            yield Fixture(
                admin,
                AppDatabase(lambda: connect_login(writer, writer_password)),
                ControllerContext(
                    AppDatabase(lambda: connect_login(api_user, api_password)),
                    preview_database=PreviewDatabase(HOST, PORT, name, preview),
                ),
                DatabaseConfig(HOST, PORT, name, writer, writer_password),
                journal,
                reference,
            )


def seed(db: AppDatabase, pairs: int, *, unpaired: int = 0) -> None:
    with db.transaction() as cursor:
        for slot in (1, 2):
            cursor.execute(
                f"""
                INSERT INTO public."OPERATOR_{slot}"
                    ("NIK","OPERATOR","NAMA_KONSUMER","UPDATED_TIME","CREATED_TIME","KUOTA","STATUS_CODE")
                SELECT %s + i, %s, 'Synthetic Customer',
                       timestamp '2026-12-01 00:00' + ((i + %s) %% 2) * interval '1 day',
                       timestamp '2026-11-01 00:00', %s, 409
                FROM generate_series(1,%s) AS i
                """,
                (NUMBER_BASE, f"Example {slot}", slot, slot, pairs),
            )
            if unpaired:
                cursor.execute(
                    f"""
                    INSERT INTO public."OPERATOR_{slot}" ("NIK", "OPERATOR", "KUOTA")
                    SELECT %s + i, %s, 1 FROM generate_series(1,%s) AS i
                    """,
                    (9999000000000000 + slot * 100000, f"Example {slot}", unpaired),
                )


def counts(database: Fixture) -> tuple[int, int]:
    with database.admin.transaction() as cursor:
        cursor.execute(
            """
            SELECT (SELECT count(*) FROM taskbot_app.dedupe_archive),
                   (SELECT count(*) FROM public."OPERATOR_1" JOIN public."OPERATOR_2" USING("NIK"))
            """
        )
        return tuple(cursor.fetchone())


def table_contents(database: AppDatabase) -> list[Any]:
    with database.transaction() as cursor:
        cursor.execute(
            """
            SELECT 1 AS slot, to_jsonb(op) FROM public."OPERATOR_1" AS op
            UNION ALL SELECT 2, to_jsonb(op) FROM public."OPERATOR_2" AS op
            ORDER BY 1, 2
            """
        )
        return cursor.fetchall()


@pytest.mark.parametrize(
    ("pairs", "sample"),
    [(1, 0), (2, 0), (3, 0), *((100, sample) for sample in range(1, 6))],
)
def test_deduplication_counts_restore_and_reference(
    database: Fixture,
    pairs: int,
    sample: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seed(database.admin, pairs, unpaired=9900 if pairs == 100 else 0)
    before = table_contents(database.admin) if pairs == 2 else []
    plan, job = database.submit(pairs)
    assert plan["allocation_before"]["inside"] == [pairs, pairs]
    assert sum(plan["allocation_after"]["inside"]) == pairs
    if pairs == 100:
        acquired_at: float | None = None
        lock_elapsed: list[float] = []

        def measure_lock(cursor: Cursor) -> None:
            nonlocal acquired_at
            lock_tables(cursor)
            acquired_at = perf_counter()

        class MeasuredDatabase(AppDatabase):
            @contextmanager
            def transaction(self, *, readonly: bool = False) -> Iterator[Cursor]:
                with super().transaction(readonly=readonly) as cursor:
                    yield cursor
                if acquired_at is not None:
                    lock_elapsed.append((perf_counter() - acquired_at) * 1000)

        monkeypatch.setattr(dedupe_execution, "lock_tables", measure_lock)
        assert dedupe_execution.process_next_job(
            MeasuredDatabase(database.worker.connect), database.config
        )
        assert len(lock_elapsed) == 1
        print(
            f"100 pairs, 10,000 rows per operator, sample {sample}, lock through commit and close: {lock_elapsed[0]:.2f} ms"
        )
        status = deduplication.job_status(database.api, job.job_id)
    else:
        status = database.execute(job)
    assert status["status"] == "succeeded"
    assert sum(status["result"]["deleted"].values()) == pairs
    assert counts(database) == (pairs, 0)
    assert not dedupe_execution.process_next_job(database.worker, database.config)
    replay, created = deduplication.confirm_plan(database.api, plan["plan_id"], JOB_KEY)
    assert (replay.status, created) == ("succeeded", False)
    if pairs != 2:
        return
    with database.reference() as reference:
        seed(reference, 2)
        assert before == table_contents(reference)
        with closing(reference.connect()) as connection, connection.cursor() as cursor:
            connection.autocommit = True
            cursor.execute(
                (ROOT / "db_query" / "maintenance" / "deduplicate.sql").read_text(
                    encoding="utf-8"
                )
            )
        assert table_contents(database.admin) == table_contents(reference)
    with database.admin.transaction() as cursor:
        cursor.execute(
            "SELECT source_table, approval->>'pair_id' FROM taskbot_app.dedupe_archive ORDER BY source_table"
        )
        source, pair_id = cursor.fetchone()
        cursor.execute(
            "SELECT taskbot_app.restore_dedupe_row(%s, %s, %s)",
            (job.job_id, source, pair_id),
        )
    assert counts(database) == (2, 1)
    assert (
        len(deduplication.job_status(database.api, job.job_id)["reappeared_pairs"]) == 1
    )
    with (
        pytest.raises(psycopg2.Error, match="No unrestored archive row"),
        database.admin.transaction() as cursor,
    ):
        cursor.execute(
            "SELECT taskbot_app.restore_dedupe_row(%s, %s, %s)",
            (job.job_id, source, pair_id),
        )
    with (
        pytest.raises(psycopg2.Error, match="archive contains rows"),
        database.admin.transaction() as cursor,
    ):
        cursor.execute(
            (MIGRATIONS / "006-deduplication.undo.sql").read_text(encoding="utf-8")
        )


def test_preview_paging_and_held_pairs_remain_unchanged(database: Fixture) -> None:
    seed(database.admin, 105)
    with database.admin.transaction() as cursor:
        cursor.execute(
            'ALTER TABLE public."OPERATOR_1" ALTER COLUMN "UPDATED_TIME" DROP NOT NULL'
        )
        cursor.execute(
            'UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = NULL WHERE "NIK" = %s',
            (NUMBER_BASE + 1,),
        )
        cursor.execute(
            'UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = "OPERATOR_2"."UPDATED_TIME" FROM public."OPERATOR_2" WHERE "OPERATOR_1"."NIK" = %s AND "OPERATOR_2"."NIK" = %s',
            (NUMBER_BASE + 2, NUMBER_BASE + 2),
        )
        cursor.execute(
            """UPDATE public."OPERATOR_2" SET "LAST_TRANSACTION_TIME" = timestamp '2026-12-04'
               WHERE "NIK" = %s""",
            (NUMBER_BASE + 4,),
        )
    first = database.preview()
    assert first["total"] == 105
    assert len(first["rows"]) == 100
    assert len(database.preview(offset=100, snapshot=first["snapshot_id"])["rows"]) == 5
    assert [row["held_reason"] for row in first["rows"][:4]] == [
        "missing_update_time",
        "tied_update_time",
        None,
        "newer_sale_on_older_row",
    ]
    assert all("*" in row["nik"] for row in first["rows"])
    _, job = database.submit(1)
    assert database.execute(job)["status"] == "succeeded"
    assert counts(database) == (1, 104)
    with pytest.raises(ConflictError, match="preview changed"):
        database.preview(offset=100, snapshot=first["snapshot_id"])


@pytest.mark.parametrize("drift", ["update", "insert", "delete", "swap"])
def test_drift_after_confirmation_rolls_back_entire_job(
    database: Fixture, drift: str
) -> None:
    seed(database.admin, 3)
    _, job = database.submit(2)
    number = NUMBER_BASE + 1
    with database.admin.transaction() as cursor:
        if drift == "update":
            cursor.execute(
                'UPDATE public."OPERATOR_1" SET "MAX_KUOTA" = 9 WHERE "NIK" = %s',
                (number,),
            )
        elif drift == "insert":
            for slot in (1, 2):
                cursor.execute(
                    f"""INSERT INTO public."OPERATOR_{slot}" ("NIK","OPERATOR") VALUES (%s,'Example')""",
                    (NUMBER_BASE + 9,),
                )
        elif drift == "delete":
            cursor.execute(
                'DELETE FROM public."OPERATOR_1" WHERE "NIK" = %s', (number,)
            )
        else:
            cursor.execute(
                """UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = timestamp '2026-12-10' WHERE "NIK" = %s""",
                (number,),
            )
            cursor.execute(
                """UPDATE public."OPERATOR_2" SET "UPDATED_TIME" = timestamp '2026-11-01' WHERE "NIK" = %s""",
                (number,),
            )
    changed = table_contents(database.admin)
    status = database.execute(job)
    assert (
        status["result"]["code"]
        == {
            "update": "selected_pair_changed",
            "insert": "unselected_or_held_pair_changed",
            "delete": "selected_pair_missing",
            "swap": "selected_pair_changed",
        }[drift]
    )
    assert counts(database)[0] == 0
    assert table_contents(database.admin) == changed


@pytest.mark.parametrize(
    ("guard", "expected"),
    [
        ("queued", "active_runs"),
        ("running", "active_runs"),
        ("batch", "pending_batch_items"),
        ("expiry", "plan_expired"),
        ("trigger", "unsupported_table_schema"),
        ("foreign_key", "unsupported_table_schema"),
        ("multiplicity", "unsupported_table_schema"),
    ],
)
def test_worker_refuses_late_unsafe_state(
    database: Fixture, guard: str, expected: str
) -> None:
    seed(database.admin, 1)
    plan, job = database.submit()
    with database.admin.transaction() as cursor:
        if guard in ("queued", "running"):
            cursor.execute(
                """
                INSERT INTO taskbot_app.run
                    (run_id, operator_id, source, idempotency_key, request_digest, status)
                VALUES (%s, 'operator_01', 'database_queue', 'example-run', %s, %s)
                """,
                (uuid4(), b"synthetic", guard),
            )
        elif guard == "batch":
            batch = uuid4()
            cursor.execute(
                """
                INSERT INTO taskbot_app.customer_batch
                    (batch_id, operator_id, idempotency_key, request_digest, status, total_count, pending_count)
                VALUES (%s, 'operator_02', 'example-batch', %s, 'open', 1, 1)
                """,
                (batch, b"synthetic"),
            )
            cursor.execute(
                """INSERT INTO taskbot_app.batch_item (batch_id, position, customer_number, state)
                   VALUES (%s, 1, %s, 'pending')""",
                (batch, str(NUMBER_BASE + 1)),
            )
        elif guard == "expiry":
            cursor.execute(
                "UPDATE taskbot_app.dedupe_plan SET expires_at = clock_timestamp() WHERE plan_id = %s",
                (plan["plan_id"],),
            )
        elif guard == "trigger":
            cursor.execute(
                """
                CREATE FUNCTION public.synthetic_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN RETURN OLD; END $$;
                CREATE TRIGGER synthetic_check BEFORE DELETE ON public."OPERATOR_1"
                FOR EACH ROW EXECUTE FUNCTION public.synthetic_trigger();
                """
            )
        elif guard == "foreign_key":
            cursor.execute(
                'CREATE TABLE public.synthetic_fk (nik bigint REFERENCES public."OPERATOR_1" ("NIK"))'
            )
        else:
            cursor.execute(
                'ALTER TABLE public."OPERATOR_1" DROP CONSTRAINT "OPERATOR_1_pkey"'
            )
    assert database.execute(job)["result"] == {"code": expected}
    assert counts(database) == (0, 1)


def test_job_refuses_unrelated_recovery_folder_and_reports_affected_pair(
    database: Fixture,
) -> None:
    seed(database.admin, 2)
    _, job = database.submit()
    destination = (
        database.config.host,
        database.config.port,
        database.config.name,
        "OPERATOR_1",
        "alternate_cli_id",
    )
    with closing(QuotaJournal(database.journal, destination, destination[-1])) as alias:
        alias.begin(str(NUMBER_BASE + 1), "2026-12-02T08:00:00+07:00", "synthetic")
    unrelated = (
        database.config.host,
        database.config.port,
        "taskbot_quota_test_00000000",
        "OPERATOR_2",
        "prior_identity",
    )
    with closing(QuotaJournal(database.journal, unrelated, unrelated[-1])) as prior:
        prior.stage(
            {"nik": str(NUMBER_BASE + 9), "operator_id": unrelated[-1]}, "synthetic"
        )
    assert database.preview()["rows"][0]["held_reason"] == "journal_event_outstanding"
    assert database.execute(job)["result"] == {
        "code": "journal_events_outstanding",
        "outstanding_folders": 2,
    }
    assert counts(database) == (0, 2)


def test_parallel_confirmation_replays_and_plan_cannot_be_used_twice(
    database: Fixture,
) -> None:
    seed(database.admin, 1)
    preview = database.preview()
    ids = [preview["rows"][0]["pair_id"]]
    plan, _ = deduplication.create_plan(
        database.api, preview["snapshot_id"], ids, PLAN_KEY
    )
    assert deduplication.create_plan(
        database.api, preview["snapshot_id"], ids, PLAN_KEY
    ) == (plan, False)
    with ThreadPoolExecutor(max_workers=2) as workers:
        submitted = list(
            workers.map(
                lambda _: deduplication.confirm_plan(
                    database.api, plan["plan_id"], JOB_KEY
                ),
                range(2),
            )
        )
    assert len({job.job_id for job, _ in submitted}) == 1
    assert sorted(created for _, created in submitted) == [False, True]
    with pytest.raises(ConflictError, match="already used"):
        deduplication.confirm_plan(database.api, plan["plan_id"], "different-job")
    with pytest.raises(ConflictError, match="another request"):
        deduplication.confirm_plan(database.api, uuid4(), JOB_KEY)


def test_leases_admission_and_deadlines_remain_in_force_at_terminal_write(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    alias = (
        database.config.host,
        database.config.port,
        database.config.name,
        "OPERATOR_1",
        "legacy_cli",
    )
    QuotaJournal(database.journal, alias, alias[-1]).close()
    finish = dedupe_store.finish_job

    def check(cursor: Cursor, job_id: Any, status: str, result: dict[str, Any]) -> None:
        assert status == "succeeded"
        cursor.execute(
            """
            SELECT current_setting('lock_timeout'), current_setting('transaction_timeout'),
                   current_setting('transaction_isolation')
            """
        )
        assert cursor.fetchone() == ("500ms", "30s", "read committed")
        with pytest.raises(RuntimeError, match="locked"):
            QuotaJournal(database.journal, alias, alias[-1])
        with database.admin.transaction() as other:
            assert not maintenance_lock.try_join(other)
            other.execute("SET LOCAL lock_timeout = '250ms'")
            batch_store.lock_intake(other)
        assert counts(database) == (0, 1)
        finish(cursor, job_id, status, result)

    monkeypatch.setattr(dedupe_store, "finish_job", check)
    assert database.execute(job)["status"] == "succeeded"
    assert counts(database) == (1, 0)
    QuotaJournal(database.journal, alias, alias[-1]).close()


def test_archive_restore_conflicts_and_role_privileges(database: Fixture) -> None:
    seed(database.admin, 1)
    with database.api.transaction() as cursor:
        cursor.execute(
            """
            SELECT has_table_privilege(current_user, 'taskbot_app.dedupe_archive', 'select'),
                   has_table_privilege(current_user, 'public."OPERATOR_1"', 'delete'),
                   has_column_privilege(current_user, 'public."OPERATOR_1"', 'NIK', 'select'),
                   has_column_privilege(current_user, 'public."OPERATOR_1"', 'UPDATED_TIME', 'select')
            """
        )
        assert cursor.fetchone() == (False, False, True, False)
    with database.worker.transaction() as cursor:
        cursor.execute(
            """
            SELECT has_table_privilege(current_user, 'taskbot_app.dedupe_archive', 'select'),
                   has_table_privilege(current_user, 'taskbot_app.dedupe_archive', 'insert'),
                   has_table_privilege(current_user, 'public."OPERATOR_1"', 'delete')
            """
        )
        assert cursor.fetchone() == (False, True, True)
    _, job = database.submit()
    assert database.execute(job)["status"] == "succeeded"
    with database.admin.transaction() as cursor:
        cursor.execute(
            "SELECT source_table, approval->>'pair_id', row_data->>'NAMA_KONSUMER' FROM taskbot_app.dedupe_archive"
        )
        source, pair_id, name = cursor.fetchone()
        assert source == "OPERATOR_1"
        assert name == "Synthetic Customer"
        cursor.execute(
            'INSERT INTO public."OPERATOR_1" ("NIK","OPERATOR") VALUES (%s,\'Intervening record\')',
            (NUMBER_BASE + 1,),
        )
    with (
        pytest.raises(psycopg2.Error, match="target row already exists"),
        database.admin.transaction() as cursor,
    ):
        cursor.execute(
            "SELECT taskbot_app.restore_dedupe_row(%s, %s, %s)",
            (job.job_id, source, pair_id),
        )
    assert counts(database) == (1, 1)


def test_empty_archive_allows_undo_and_reinstall(database: Fixture) -> None:
    with closing(database.admin.connect()) as connection, connection.cursor() as cursor:
        connection.autocommit = True
        cursor.execute(
            (MIGRATIONS / "006-deduplication.undo.sql").read_text(encoding="utf-8")
        )
        assert not dedupe_store.is_installed(cursor)
        cursor.execute(
            (MIGRATIONS / "006-deduplication.sql").read_text(encoding="utf-8")
        )
        assert dedupe_store.is_installed(cursor)


_CRASH_WORKER = """
import os
from src.controllers.dedupe_execution import process_next_job
from src.database.app_store import dedupe_store
from src.database.app_store.connection import AppDatabase
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.database.quota_delivery.quota_journal import recovery_directory
from pathlib import Path

assert recovery_directory() == Path(os.environ['DEDUPE_TEST_JOURNAL'])
config = DatabaseConfig.from_env(load_env_file=False)
if os.environ['DEDUPE_TEST_CRASH'] == 'before':
    original = dedupe_store.finish_job
    def crash(cursor, job_id, status, result):
        assert status == 'succeeded'
        original(cursor, job_id, status, result)
        os._exit(73)
    dedupe_store.finish_job = crash
assert process_next_job(AppDatabase.for_writer(config), config)
os._exit(74)
"""


def test_process_crash_before_and_after_commit_replays_safely(
    database: Fixture,
) -> None:
    seed(database.admin, 1)
    plan, job = database.submit()
    config = database.config
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        in {
            "SYSTEMROOT",
            "WINDIR",
            "PATH",
            "LOCALAPPDATA",
            "XDG_STATE_HOME",
            "TEMP",
            "TMP",
        }
    }
    env.update(
        DB_HOST=config.host,
        DB_PORT=str(config.port),
        DB_NAME=config.name,
        DB_USER=config.user,
        DB_PASSWORD=config.password,
        PYTHON_DOTENV_DISABLED="1",
        DEDUPE_TEST_JOURNAL=str(database.journal),
    )
    for phase, code, state in (("before", 73, (0, 1)), ("after", 74, (1, 0))):
        result = subprocess.run(
            [sys.executable, "-c", _CRASH_WORKER],
            cwd=ROOT,
            env=env | {"DEDUPE_TEST_CRASH": phase},
            capture_output=True,
            timeout=30,
            check=False,
        )
        assert result.returncode == code
        assert counts(database) == state
        replay, created = deduplication.confirm_plan(
            database.api, plan["plan_id"], JOB_KEY
        )
        assert replay.job_id == job.job_id
        assert replay.status == ("queued" if phase == "before" else "succeeded")
        assert not created


def test_claim_is_prompt_during_fifty_thousand_entry_intake(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    holding, release = Event(), Event()
    create = batches.create_batch_in_transaction
    read_settings = settings_store.read_settings
    claims: list[bool] = []

    def record_claim(cursor: Cursor, *, for_update: bool = False) -> Any:
        if for_update:
            claims.append(True)
        return read_settings(cursor, for_update=for_update)

    def hold_after_insert(*args: Any, **kwargs: Any) -> batches.BatchCreated:
        result = create(*args, **kwargs)
        holding.set()
        assert release.wait(15)
        return result

    monkeypatch.setattr(batches, "create_batch_in_transaction", hold_after_insert)
    monkeypatch.setattr(settings_store, "read_settings", record_claim)
    numbers = ",".join(f"999995{i:010d}" for i in range(50_000))
    with ThreadPoolExecutor(max_workers=2) as workers:
        intake = workers.submit(
            batches.create_batch,
            database.api,
            "operator_01",
            numbers,
            idempotency_key="large-intake",
        )
        try:
            assert holding.wait(30)
            started = perf_counter()
            claim = workers.submit(
                run_execution.claim_runs, database.worker, database.config
            )
            assert claim.result(timeout=2) == []
            assert claims == [True]
            print(
                f"Claim while 50,000-entry intake holds its lock: {(perf_counter() - started) * 1000:.2f} ms"
            )
            busy = workers.submit(
                batches.create_batch,
                database.api,
                "operator_01",
                "9999990000000001",
                idempotency_key="busy-intake",
            )
            with pytest.raises(TimeoutError):
                busy.result(timeout=2.3)
        finally:
            release.set()
        assert intake.result(timeout=5).batch.total_count == 50_000
        assert busy.result(timeout=5).batch.total_count == 1


def test_claim_with_admission_blocks_deduplication(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    holding, release = Event(), Event()
    read_settings = settings_store.read_settings

    def hold(cursor: Cursor, *, for_update: bool = False) -> Any:
        if for_update:
            holding.set()
            assert release.wait(10)
        return read_settings(cursor, for_update=for_update)

    monkeypatch.setattr(settings_store, "read_settings", hold)
    with ThreadPoolExecutor(max_workers=1) as workers:
        claim = workers.submit(
            run_execution.claim_runs, database.worker, database.config
        )
        try:
            assert holding.wait(5)
            status = database.execute(job)
            assert status["status"] == "queued" and status["admission_wait_polls"] == 1
            assert counts(database) == (0, 1)
        finally:
            release.set()
        assert claim.result(timeout=5) == []
    assert database.execute(job)["status"] == "succeeded"


def test_running_deduplication_excludes_claim_and_a_second_worker(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    holding, release = Event(), Event()
    finish = dedupe_store.finish_job

    def hold(cursor: Cursor, job_id: Any, status: str, result: dict[str, Any]) -> None:
        assert status == "succeeded"
        holding.set()
        assert release.wait(10)
        finish(cursor, job_id, status, result)

    monkeypatch.setattr(dedupe_store, "finish_job", hold)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(database.execute, job)
        try:
            assert holding.wait(5)
            claim = workers.submit(
                run_execution.claim_runs, database.worker, database.config
            )
            assert claim.result(timeout=2) == []
            assert dedupe_execution.process_next_job(database.worker, database.config)
            with (
                pytest.raises(psycopg2.Error) as busy,
                database.admin.transaction() as other,
            ):
                other.execute(
                    "SELECT job_id FROM taskbot_app.dedupe_job WHERE job_id = %s FOR UPDATE NOWAIT",
                    (job.job_id,),
                )
            assert busy.value.pgcode == "55P03"
            assert (
                deduplication.job_status(database.api, job.job_id)["status"] == "queued"
            )
            assert counts(database) == (0, 1)
        finally:
            release.set()
        assert first.result(timeout=5)["status"] == "succeeded"
    assert counts(database) == (1, 0)


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ("keeper", "keeper_changed"),
        ("held", "unselected_or_held_pair_changed"),
        ("allocation", "allocation_count_mismatch"),
    ],
)
def test_post_delete_mismatch_rolls_back(
    database: Fixture, monkeypatch: pytest.MonkeyPatch, change: str, code: str
) -> None:
    seed(database.admin, 2)
    if change == "held":
        with database.admin.transaction() as cursor:
            cursor.execute(
                """UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = timestamp '2026-12-01' WHERE "NIK" = %s""",
                (NUMBER_BASE + 2,),
            )
    _, job = database.submit()
    before = table_contents(database.admin)

    def corrupt(cursor: Cursor, **kwargs: Any) -> list[int]:
        result = archive_and_delete(cursor, **kwargs)
        if change == "allocation":
            cursor.execute(
                """INSERT INTO public."OPERATOR_1" ("NIK", "OPERATOR") VALUES (%s, 'Synthetic')""",
                (NUMBER_BASE + 99,),
            )
        else:
            number = NUMBER_BASE + (1 if change == "keeper" else 2)
            cursor.execute(
                'UPDATE public."OPERATOR_2" SET "KUOTA" = 900 WHERE "NIK" = %s',
                (number,),
            )
        return result

    monkeypatch.setattr(dedupe_execution, "archive_and_delete", corrupt)
    assert database.execute(job)["result"] == {"code": code}
    assert counts(database) == (0, 2)
    assert table_contents(database.admin) == before


def test_held_pair_drift_refuses_before_touching_archive(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 2)
    with database.admin.transaction() as cursor:
        cursor.execute(
            """UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = timestamp '2026-12-01' WHERE "NIK" = %s""",
            (NUMBER_BASE + 2,),
        )
    _, job = database.submit()
    with database.admin.transaction() as cursor:
        cursor.execute(
            'UPDATE public."OPERATOR_1" SET "KUOTA" = 900 WHERE "NIK" = %s',
            (NUMBER_BASE + 2,),
        )
    archive = Mock(wraps=archive_and_delete)
    monkeypatch.setattr(dedupe_execution, "archive_and_delete", archive)
    assert database.execute(job)["result"] == {
        "code": "unselected_or_held_pair_changed"
    }
    archive.assert_not_called()
    assert counts(database) == (0, 2)


def test_expiry_is_rechecked_under_operator_locks(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 1)
    plan, job = database.submit()

    def expire(cursor: Cursor) -> None:
        check_schema(cursor)
        with database.admin.transaction() as other:
            other.execute(
                "UPDATE taskbot_app.dedupe_plan SET expires_at = clock_timestamp() WHERE plan_id = %s",
                (plan["plan_id"],),
            )

    monkeypatch.setattr(dedupe_execution, "check_schema", expire)
    assert database.execute(job)["result"] == {"code": "plan_expired"}
    assert counts(database) == (0, 1)


def test_registry_rechecked_after_leases_are_acquired(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.database.deduplication_journals import hold_journal_leases

    seed(database.admin, 1)
    _, job = database.submit()

    @contextmanager
    def rename(*args: Any) -> Iterator[None]:
        with hold_journal_leases(*args):
            with database.admin.transaction() as cursor:
                cursor.execute(
                    "UPDATE taskbot_app.operator SET operator_id = 'new_registry_id' WHERE operator_id = 'operator_01'"
                )
            yield

    monkeypatch.setattr(dedupe_execution, "hold_journal_leases", rename)
    assert database.execute(job)["result"] == {"code": "operator_registry_changed"}
    assert counts(database) == (0, 1)


def test_worker_refuses_a_different_destination(database: Fixture) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    assert dedupe_execution.process_next_job(
        database.worker, replace(database.config, host="localhost")
    )
    assert deduplication.job_status(database.api, job.job_id)["result"] == {
        "code": "destination_changed"
    }
    assert counts(database) == (0, 1)


def test_transaction_deadline_rolls_back_and_records_refusal(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()

    def timeout(cursor: Cursor, **kwargs: Any) -> list[int]:
        result = archive_and_delete(cursor, **kwargs)
        cursor.execute("SELECT pg_sleep(3)")
        return result

    monkeypatch.setattr(dedupe_execution, "_TRANSACTION_TIMEOUT", "1500ms")
    monkeypatch.setattr(dedupe_execution, "archive_and_delete", timeout)
    assert database.execute(job)["result"]["code"] in {
        "transaction_deadline",
        "database_connection_lost",
    }
    assert counts(database) == (0, 1)


def test_writer_without_delete_leaves_rows_and_archive_untouched(
    database: Fixture,
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    with database.admin.transaction() as cursor:
        cursor.execute(
            sql.SQL('REVOKE DELETE ON public."OPERATOR_1" FROM {}').format(
                sql.Identifier(database.config.user)
            )
        )
    with database.worker.transaction() as cursor:
        cursor.execute(
            """SELECT has_table_privilege(current_user, 'public."OPERATOR_1"', 'DELETE')"""
        )
        assert cursor.fetchone() == (False,)
    assert database.execute(job)["result"] == {"code": "writer_permissions"}
    assert counts(database) == (0, 1)


def test_cancelled_job_replays_and_cannot_delete(database: Fixture) -> None:
    seed(database.admin, 1)
    plan, job = database.submit()
    cancelled = deduplication.cancel_job(database.api, job.job_id)
    assert cancelled.status == "cancelled"
    assert deduplication.cancel_job(database.api, job.job_id) == cancelled
    assert deduplication.confirm_plan(database.api, plan["plan_id"], JOB_KEY) == (
        cancelled,
        False,
    )
    assert not dedupe_execution.process_next_job(database.worker, database.config)
    assert counts(database) == (0, 1)


def test_purge_removes_plan_payloads_without_removing_job_or_restore(
    database: Fixture,
) -> None:
    seed(database.admin, 2)
    preview = database.preview()
    selected = [preview["rows"][0]["pair_id"]]
    unused, _ = deduplication.create_plan(
        database.api, preview["snapshot_id"], selected, "unused-plan"
    )
    plan, job = database.submit()
    with database.api.transaction() as cursor:
        stored = dedupe_store.get_plan(cursor, plan["plan_id"])
    assert (
        stored is not None
        and stored.baseline is not None
        and stored.selected is not None
    )
    assert len(stored.baseline["unselected"]) == 1
    assert str(NUMBER_BASE + 2) not in repr(stored.baseline)
    assert [item["number"] for item in stored.selected] == [NUMBER_BASE + 1]
    assert database.execute(job)["status"] == "succeeded"
    with database.admin.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.dedupe_plan SET expires_at = clock_timestamp() WHERE plan_id = %s",
            (unused["plan_id"],),
        )
        cursor.execute(
            "UPDATE taskbot_app.dedupe_job SET finished_at = clock_timestamp() - interval '31 days' WHERE job_id = %s",
            (job.job_id,),
        )
    dedupe_execution.purge_plans(database.worker)
    with database.api.transaction() as cursor:
        assert dedupe_store.get_plan(cursor, unused["plan_id"]) is None
        erased = dedupe_store.get_plan(cursor, plan["plan_id"])
        assert (
            erased is not None
            and erased.selected is erased.baseline is erased.destination is None
        )
    assert deduplication.create_plan(
        database.api, preview["snapshot_id"], selected, PLAN_KEY
    ) == (plan, False)
    status = deduplication.job_status(database.api, job.job_id)
    assert status["status"] == "succeeded" and status["reappeared_pairs"] is None
    with database.admin.transaction() as cursor:
        cursor.execute(
            "SELECT taskbot_app.restore_dedupe_row(%s, 'OPERATOR_1', %s)",
            (job.job_id, selected[0]),
        )
    assert counts(database) == (1, 2)


def test_restore_refuses_and_names_mismatching_columns(database: Fixture) -> None:
    seed(database.admin, 1)
    selected = database.preview()["rows"][0]["pair_id"]
    _, job = database.submit()
    assert database.execute(job)["status"] == "succeeded"
    with database.admin.transaction() as cursor:
        cursor.execute(
            'ALTER TABLE public."OPERATOR_1" ADD COLUMN "ADDED_COL" text, DROP COLUMN "PROBLEM"'
        )
    with (
        pytest.raises(
            psycopg2.Error,
            match=r"Archive only: \{PROBLEM\}\. Table only: \{ADDED_COL\}",
        ),
        database.admin.transaction() as cursor,
    ):
        cursor.execute(
            "SELECT taskbot_app.restore_dedupe_row(%s, 'OPERATOR_1', %s)",
            (job.job_id, selected),
        )
    assert counts(database) == (1, 0)


def test_four_submission_threads_do_not_starve_forty_claims(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = Event()
    read_settings = settings_store.read_settings
    claim_reads: list[bool] = []

    def record_claim(cursor: Cursor, *, for_update: bool = False) -> Any:
        if for_update:
            claim_reads.append(True)
        return read_settings(cursor, for_update=for_update)

    def submit(index: int) -> int:
        count = 0
        while not stop.is_set():
            nik = str(9999930000000000 + index * 100_000 + count)
            batches.create_batch(
                database.api,
                "operator_01",
                nik,
                idempotency_key=f"stress-{index}-{count}",
            )
            count += 1
        return count

    monkeypatch.setattr(settings_store, "read_settings", record_claim)
    with ThreadPoolExecutor(max_workers=4) as workers:
        submissions = [workers.submit(submit, index) for index in range(4)]
        try:
            for _ in range(40):
                assert run_execution.claim_runs(database.worker, database.config) == []
                sleep(0.05)
        finally:
            stop.set()
        total = sum(result.result(timeout=5) for result in submissions)
    print(
        f"Four submission threads completed {total} batches; {len(claim_reads)} of 40 claims reached settings"
    )
    assert total >= 4
    assert len(claim_reads) == 40


def test_maintenance_wait_is_bounded_without_blocking_intake(database: Fixture) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    with database.admin.transaction() as other:
        maintenance_lock.join(other)
        for poll in range(1, 11):
            status = database.execute(job)
            assert status["admission_wait_polls"] == poll
            assert status["status"] == ("queued" if poll < 10 else "refused")
            assert run_execution.claim_runs(database.worker, database.config) == []
        assert status["result"] == {"code": "maintenance_busy"}
    assert counts(database) == (0, 1)


def test_run_submission_and_intake_wait_only_during_active_maintenance(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    arrived, release = Event(), Event()
    entered = [Event() for _ in range(3)]
    joins = iter(entered)
    join = maintenance_lock.join
    finish = dedupe_store.finish_job

    def record_join(cursor: Cursor) -> None:
        next(joins).set()
        join(cursor)

    def hold(cursor: Cursor, job_id: Any, status: str, result: dict[str, Any]) -> None:
        arrived.set()
        assert release.wait(10)
        finish(cursor, job_id, status, result)

    monkeypatch.setattr(maintenance_lock, "join", record_join)
    monkeypatch.setattr(dedupe_store, "finish_job", hold)
    with ThreadPoolExecutor(max_workers=4) as workers:
        active = workers.submit(database.execute, job)
        try:
            assert arrived.wait(5)
            batch = workers.submit(
                batches.create_batch,
                database.api,
                "operator_01",
                "9999900000000001",
                idempotency_key="wait-batch",
            )
            single = workers.submit(
                runs.create_run,
                database.api,
                "operator_01",
                source="database_queue",
                batch_id=None,
                max_items=None,
                first_processing_day=False,
                idempotency_key="wait-single",
            )
            all_runs = workers.submit(
                runs.create_run_all,
                database.api,
                idempotency_key="wait-all",
                request={},
                area=None,
                first_processing_day=False,
                max_items=None,
                outside_sales={},
                customer_numbers={},
                operator_ids=None,
            )
            assert all(event.wait(5) for event in entered)
            assert not any(future.done() for future in (batch, single, all_runs))
        finally:
            release.set()
        assert active.result(timeout=5)["status"] == "succeeded"
        assert batch.result(timeout=5).batch.total_count == 1
        with pytest.raises(ConflictError) as disabled:
            single.result(timeout=5)
        assert disabled.value.code == "database_queue_disabled"
        with pytest.raises(ConflictError) as no_work:
            all_runs.result(timeout=5)
        assert no_work.value.code == "nothing_to_run"


def test_operator_table_lock_blocks_an_external_writer(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    locked, waiting, release = Event(), Event(), Event()

    def hold(cursor: Cursor) -> None:
        lock_tables(cursor)
        locked.set()
        assert release.wait(10)

    def external_write() -> None:
        with database.admin.transaction() as cursor:
            waiting.set()
            cursor.execute(
                'UPDATE public."OPERATOR_2" SET "KUOTA" = 11 WHERE "NIK" = %s',
                (NUMBER_BASE + 1,),
            )

    monkeypatch.setattr(dedupe_execution, "lock_tables", hold)
    with ThreadPoolExecutor(max_workers=2) as workers:
        active = workers.submit(database.execute, job)
        try:
            assert locked.wait(5)
            writer = workers.submit(external_write)
            assert waiting.wait(5)
            with pytest.raises(TimeoutError):
                writer.result(timeout=0.3)
        finally:
            release.set()
        assert active.result(timeout=5)["status"] == "succeeded"
        writer.result(timeout=5)
    assert counts(database) == (1, 0)


@pytest.mark.parametrize("target", ["archive", "delete"])
def test_dedupe_rolls_back_on_recorded_count_mismatch(
    database: Fixture, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    keyword = (
        "INSERT INTO taskbot_app.dedupe_archive"
        if target == "archive"
        else "DELETE FROM"
    )

    def wrong_count(cursor: Cursor, **kwargs: Any) -> list[int]:
        proxy = Mock(wraps=cursor)

        def execute(query: str, parameters: Any) -> None:
            cursor.execute(query, parameters)
            proxy.rowcount = 0 if query.strip().startswith(keyword) else cursor.rowcount

        proxy.execute.side_effect = execute
        return archive_and_delete(proxy, **kwargs)

    monkeypatch.setattr(dedupe_execution, "archive_and_delete", wrong_count)
    assert database.execute(job)["result"] == {"code": f"{target}_count_mismatch"}
    assert counts(database) == (0, 1)


def test_cancellation_after_discovery_is_rechecked(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.database.deduplication_journals import hold_journal_leases

    seed(database.admin, 1)
    _, job = database.submit()

    @contextmanager
    def cancel_during_discovery(*args: Any) -> Iterator[None]:
        with hold_journal_leases(*args):
            assert (
                deduplication.cancel_job(database.api, job.job_id).status == "cancelled"
            )
            yield

    monkeypatch.setattr(
        dedupe_execution, "hold_journal_leases", cancel_during_discovery
    )
    assert database.execute(job)["status"] == "cancelled"
    assert counts(database) == (0, 1)


def test_refusal_cannot_overwrite_terminal_success(database: Fixture) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    original = database.execute(job)
    assert original["status"] == "succeeded"
    with database.worker.transaction() as cursor:
        dedupe_store.finish_job(
            cursor, job.job_id, "refused", {"code": "synthetic_late_refusal"}
        )
    assert deduplication.job_status(database.api, job.job_id) == original
    assert counts(database) == (1, 0)


def test_stale_and_held_pairs_cannot_create_plan(database: Fixture) -> None:
    seed(database.admin, 1)
    original = database.preview()
    with database.admin.transaction() as cursor:
        cursor.execute(
            """UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = timestamp '2026-12-02' WHERE "NIK" = %s""",
            (NUMBER_BASE + 1,),
        )
    with pytest.raises(ConflictError) as stale:
        deduplication.create_plan(
            database.api,
            original["snapshot_id"],
            [original["rows"][0]["pair_id"]],
            PLAN_KEY,
        )
    assert stale.value.code == "preview_changed"
    fresh = database.preview()
    with pytest.raises(ConflictError) as held:
        deduplication.create_plan(
            database.api, fresh["snapshot_id"], [fresh["rows"][0]["pair_id"]], PLAN_KEY
        )
    assert held.value.code == "pair_held_or_missing"


@pytest.mark.parametrize(
    ("condition", "code"),
    [("expired", "dedupe_plan_expired"), ("active", "dedupe_active_runs")],
)
def test_confirmation_rechecks_expiry_and_active_runs(
    database: Fixture, condition: str, code: str
) -> None:
    seed(database.admin, 1)
    preview = database.preview()
    plan, _ = deduplication.create_plan(
        database.api, preview["snapshot_id"], [preview["rows"][0]["pair_id"]], PLAN_KEY
    )
    with database.admin.transaction() as cursor:
        if condition == "expired":
            cursor.execute(
                "UPDATE taskbot_app.dedupe_plan SET expires_at = clock_timestamp() WHERE plan_id = %s",
                (plan["plan_id"],),
            )
        else:
            cursor.execute(
                """
                INSERT INTO taskbot_app.run (run_id,operator_id,source,idempotency_key,request_digest,status)
                VALUES (%s,'operator_01','database_queue','active-run',%s,'queued')
                """,
                (uuid4(), b"synthetic"),
            )
    with pytest.raises(ConflictError) as refused:
        deduplication.confirm_plan(database.api, plan["plan_id"], JOB_KEY)
    assert refused.value.code == code


def test_plan_purge_preserves_live_and_queued_plans(database: Fixture) -> None:
    seed(database.admin, 1)
    preview = database.preview()
    pending, _ = deduplication.create_plan(
        database.api,
        preview["snapshot_id"],
        [preview["rows"][0]["pair_id"]],
        "live-plan",
    )
    queued, _ = database.submit()
    with database.admin.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.dedupe_plan SET expires_at = clock_timestamp() WHERE plan_id = %s",
            (queued["plan_id"],),
        )
    dedupe_execution.purge_plans(database.worker)
    with database.api.transaction() as cursor:
        for record in (pending, queued):
            stored = dedupe_store.get_plan(cursor, record["plan_id"])
            assert stored is not None and stored.selected is not None


@pytest.mark.parametrize(
    ("field", "value"), [("approved", "false"), ("remove_slot", "1")]
)
def test_worker_rejects_corrupted_approval_or_side(
    database: Fixture, field: str, value: str
) -> None:
    seed(database.admin, 1)
    plan, job = database.submit()
    with database.admin.transaction() as cursor:
        cursor.execute(
            "UPDATE taskbot_app.dedupe_plan SET selected = jsonb_set(selected, %s::text[], %s::jsonb) WHERE plan_id = %s",
            (["0", field], value, plan["plan_id"]),
        )
    assert database.execute(job)["result"] == {"code": "selected_pair_approval_changed"}
    assert counts(database) == (0, 1)


@pytest.mark.parametrize("held", ["job_row", "operator_table"])
def test_maintenance_lock_wait_is_bounded(database: Fixture, held: str) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    with database.admin.transaction() as cursor:
        if held == "job_row":
            cursor.execute(
                "SELECT job_id FROM taskbot_app.dedupe_job WHERE job_id = %s FOR UPDATE",
                (job.job_id,),
            )
        else:
            cursor.execute('LOCK TABLE public."OPERATOR_2" IN ROW EXCLUSIVE MODE')
        started = perf_counter()
        status = database.execute(job)
        elapsed = perf_counter() - started
        print(f"Maintenance poll with {held} held: {elapsed * 1000:.2f} ms")
        assert elapsed < 2
        if held == "job_row":
            assert status["status"] == "queued"
        else:
            assert status["result"] == {"code": "database_lock_timeout"}
        assert counts(database) == (0, 1)


def test_legacy_intake_and_run_all_order_make_progress_while_job_defers(
    database: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(database.admin, 1)
    _, job = database.submit()
    entering_intake = Event()
    lock_intake = batch_store.lock_intake

    def observe(cursor: Cursor) -> None:
        entering_intake.set()
        lock_intake(cursor)

    with ThreadPoolExecutor(max_workers=1) as workers:
        with database.admin.transaction() as holder:
            maintenance_lock.join(holder)
            lock_intake(holder)
            monkeypatch.setattr(batch_store, "lock_intake", observe)
            run_all = workers.submit(
                runs.create_run_all,
                database.api,
                idempotency_key="overlap-all",
                request={"customer_numbers": {"operator_01": "9999000000000001"}},
                area=None,
                first_processing_day=False,
                max_items=None,
                outside_sales={},
                customer_numbers={"operator_01": "9999000000000001"},
                operator_ids=None,
            )
            assert entering_intake.wait(5)
            assert not run_all.done()
            status = database.execute(job)
            assert status["status"] == "queued" and status["admission_wait_polls"] == 1
        with pytest.raises(ConflictError) as no_credentials:
            run_all.result(timeout=5)
        assert no_credentials.value.code == "operator_without_credentials"
    assert database.execute(job)["status"] == "succeeded"
