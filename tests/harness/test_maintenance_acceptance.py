"""The parts of the maintenance acceptance that need no PostgreSQL server."""

from pathlib import Path
from typing import get_args

import maintenance_acceptance as acceptance
import maintenance_tasks as tasks
import pytest
from isolation import PROJECT
from limited_logins import (
    CONNECT,
    CREATE_PUBLIC,
    TEMPORARY,
    USE_APP,
    Answer,
    Right,
    ServerLog,
    denied_in,
    execute,
    table,
)

from src.database.app_store import maintenance_store

LOG = """\
00000 i23_task@one LOG:  statement: SELECT 1
42501 i23_task@one ERROR:  permission denied for table run
42501 i23_task@one STATEMENT:  UPDATE taskbot_app.run SET status = 'x'
42P01 i23_task@one ERROR:  relation "nothing" does not exist
42501 i23_reader@two FATAL:  permission denied for database "two"
"""


def test_a_refusal_is_read_with_its_database() -> None:
    assert denied_in(LOG) == {
        "one": ["permission denied for table run"],
        "two": ['permission denied for database "two"'],
    }


def test_the_server_log_is_read_on_from_its_last_whole_line(tmp_path: Path) -> None:
    path = tmp_path / "server.log"
    path.write_bytes(LOG[:-20].encode())
    log = ServerLog(path)
    assert log.denied("one") == ["permission denied for table run"]
    assert log.denied("two") == []
    path.write_bytes(LOG.encode() + b"42501 i23_task@one ERROR:  permission denied")
    assert log.denied("two") == ['permission denied for database "two"']
    assert log.denied("one") == ["permission denied for table run"]


@pytest.mark.parametrize(
    ("right", "grant", "shown"),
    [
        (CONNECT, 'GRANT CONNECT ON DATABASE "db" TO "me"', "CONNECT ON the database"),
        (USE_APP, 'GRANT USAGE ON SCHEMA taskbot_app TO "me"', "USAGE ON taskbot_app"),
        (
            table("UPDATE", "public.a", "b", "c"),
            'GRANT UPDATE (b, c) ON TABLE public.a TO "me"',
            "UPDATE (b, c) ON public.a",
        ),
        (
            Right("SELECT", "ALL TABLES IN SCHEMA", "public"),
            'GRANT SELECT ON ALL TABLES IN SCHEMA public TO "me"',
            "SELECT ON all tables in schema public",
        ),
    ],
)
def test_a_right_is_given_taken_and_shown(right: Right, grant: str, shown: str) -> None:
    assert right.grant("db", "me") == grant
    assert right.revoke("db", "me") == grant.replace("GRANT", "REVOKE", 1).replace(
        " TO ", " FROM "
    )
    assert str(right) == shown


def test_a_write_right_has_a_statement_that_tries_it_and_a_reading_one_has_none() -> (
    None
):
    assert table("INSERT", "a.b").trespass("c") == (
        "INSERT INTO a.b (c) SELECT NULL FROM pg_catalog.pg_class WHERE false"
    )
    assert table("UPDATE", "a.b", "d").trespass("c") == (
        "UPDATE a.b SET d = DEFAULT WHERE false"
    )
    assert table("DELETE", "a.b").trespass() == "DELETE FROM a.b WHERE false"
    assert execute("a.f(uuid,text)").trespass() == "SELECT a.f(NULL::uuid, NULL::text)"
    assert execute("a.f()").trespass() == "SELECT a.f()"
    assert CREATE_PUBLIC.trespass() == "CREATE TABLE public.trespass (a integer)"
    assert TEMPORARY.trespass() == "CREATE TEMPORARY TABLE trespass (a integer)"
    assert table("SELECT", "a.b").trespass("c") is None
    assert CONNECT.trespass() is USE_APP.trespass() is None


def test_only_a_named_refusal_proves_that_a_right_is_needed() -> None:
    def attempt(*denied: str, said: str = "", reached: bool = False) -> str:
        answer = Answer(1, said, "timeout")
        return acceptance.Attempt(reached, denied, {}, False, answer).refusal

    denied = "permission denied for table run"
    assert attempt(denied) == attempt(denied, reached=True) == denied
    assert attempt(said="preview_unavailable") == "preview_unavailable"
    assert attempt(said="preview_unavailable", reached=True) == ""
    assert attempt(said="database_unavailable") == attempt() == ""


def test_every_task_names_its_rights_once() -> None:
    names = [task.name for task in tasks.TASKS]
    assert len(set(names)) == len(names)
    for task in tasks.TASKS:
        assert CONNECT in tasks.rights_of(task), task.name
        assert len(set(task.rights)) == len(task.rights), task.name
        writes = any(right.trespass("x") for right in task.rights if right != TEMPORARY)
        assert writes == task.writes, task.name


def test_every_program_and_sql_file_is_a_task_or_has_a_reason() -> None:
    """A new maintenance script fails here until somebody decides how it is accepted."""
    programs = " ".join(task.program for task in tasks.TASKS)
    steps = Path(acceptance.__file__).read_text("utf-8")
    files = [
        *PROJECT.glob("scripts/[!_]*.py"),
        *PROJECT.glob("db_query/maintenance/*.sql"),
        *PROJECT.glob("db_query/migrations/*.sql"),
    ]
    assert len(files) > 30
    for path in files:
        name = path.relative_to(PROJECT).as_posix()
        installed = path.name.replace(".undo", "") in steps
        assert (name in programs) + (name in tasks.NOT_REHEARSED) + installed >= 1, name


def test_every_kind_of_maintenance_job_is_a_task_or_has_a_reason() -> None:
    accepted = {"database_init", "report_sync"}
    kinds = set(get_args(maintenance_store.Kind.__value__))
    assert kinds == accepted | (kinds & tasks.NOT_REHEARSED.keys())
