"""Fail-closed destinations and child configuration for the Windows pilot."""

import os
import re
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg2
from loopback import HOST as LOOPBACK_HOST
from process_job import launch
from psycopg2 import sql
from psycopg2.extensions import connection
from shop import CUSTOMERS, EMAIL, PERSISTENCE_CASES, PIN, queue

PROJECT = Path(__file__).resolve().parents[2]
HOST = LOOPBACK_HOST
PORT = 55432
MAINTENANCE = "postgres"
DB_PATTERN = re.compile(r"taskbot_quota_test_[0-9a-f]{8,12}")
API_ROLE = re.compile(r"taskbot_test_api_[0-9a-f]{12}")
PREVIEW_ROLE = re.compile(r"taskbot_test_preview_[0-9a-f]{12}")
PG_CONNECT: Callable[..., connection] = psycopg2.connect
DOTENV_FILES = {".env", ".env.local", ".env.backup.prod"}
SYSTEM_VARS = {
    "SYSTEMROOT",
    "WINDIR",
    "SYSTEMDRIVE",
    "COMSPEC",
    "PATH",
    "PATHEXT",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMDATA",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
}


def check_dotenv(project: Path) -> None:
    for folder in (project, *project.parents):
        for name in DOTENV_FILES:
            path = folder / name
            if path.exists() or path.is_symlink():
                raise RuntimeError(
                    "Operational dotenv path found in project or ancestor"
                )


def database_name(name: str) -> str:
    if not DB_PATTERN.fullmatch(name):
        raise ValueError("Database is outside the disposable test allow-list")
    return name


def system_environment() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key in SYSTEM_VARS}


def child_environment(
    scratch: Path, cluster: Path, origin: str, name: str, case: str, password: str
) -> dict[str, str]:
    local = scratch / "local"
    temp = scratch / "tmp"
    for folder in (local, temp):
        folder.mkdir()
    return {
        **system_environment(),
        "APPDATA": str(local),
        "LOCALAPPDATA": str(local),
        "USERPROFILE": str(local),
        "TEMP": str(temp),
        "TMP": str(temp),
        "PLAYWRIGHT_BROWSERS_PATH": str(cluster.parent.parent / "ms-playwright"),
        "PYTHON_DOTENV_DISABLED": "1",
        "PILOT_MONTH_RESET": "1" if case == "month" else "0",
        "PILOT_PERSISTENCE_FAULT": case if case in PERSISTENCE_CASES else "",
        "URL_APPLICATION": origin,
        "DB_HOST": HOST,
        "DB_PORT": str(PORT),
        "DB_MAINTENANCE_NAME": MAINTENANCE,
        "DB_NAME": database_name(name),
        "DB_USER": MAINTENANCE,
        "DB_PASSWORD": password,
        "HEADLESS": "TRUE",
        "MASK": "FALSE",
        "EMAIL_1": EMAIL,
        "PIN_1": PIN,
        "NAME_OPERATORS_1": "Fixture 1",
        "NIK_1": ",".join(CUSTOMERS[label] for label in queue(case)),
        "MAX_CONCURRENT_ACCOUNTS": "1",
        "CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS": "0",
        "CUSTOMER_UPDATE_JITTER_SECONDS": "0",
    }


def verify_cluster(conn: connection, cluster: Path, name: str) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT current_setting('cluster_name'), current_setting('data_directory'), "
            "inet_server_port(), current_database(), "
            "current_setting('server_version_num')::int / 10000"
        )
        label, directory, port, database, major = cur.fetchone()
    if (label, Path(directory).resolve(), port, database, major) != (
        "taskbot_phase1",
        cluster / "data",
        PORT,
        name,
        18,
    ):
        raise RuntimeError("Unexpected PostgreSQL cluster identity")
    conn.rollback()


def verify_role_cluster(conn: connection, name: str) -> None:
    """Verify an application login that cannot inspect data_directory."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT current_setting('cluster_name'), inet_server_port(), current_database()"
        )
        if cur.fetchone() != ("taskbot_phase1", PORT, name):
            raise RuntimeError("Unexpected application database identity")
    conn.rollback()


def connect(cluster: Path, name: str, password: str) -> connection:
    if name != MAINTENANCE:
        database_name(name)
    conn = PG_CONNECT(
        host=HOST,
        port=PORT,
        dbname=name,
        user=MAINTENANCE,
        password=password,
        connect_timeout=5,
    )
    try:
        verify_cluster(conn, cluster, name)
    except BaseException:
        conn.close()
        raise
    return conn


@contextmanager
def disposable_database(
    cluster: Path,
    password: str,
    case: str,
    *,
    accounts: tuple[tuple[str, ...], ...] | None = None,
    clear_operator_tables: bool = False,
) -> Iterator[str]:
    name = database_name("taskbot_quota_test_" + uuid4().hex[:12])
    identifier = sql.Identifier(name)  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
    with closing(connect(cluster, MAINTENANCE, password)) as admin:
        admin.autocommit = True
        with admin.cursor() as cur:
            cur.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE taskbot_phase1_seed").format(  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                    identifier
                )
            )
        try:
            with (
                closing(connect(cluster, name, password)) as conn,
                conn,
                conn.cursor() as cur,
            ):
                if clear_operator_tables:
                    cur.execute(
                        'TRUNCATE TABLE public."OPERATOR_1", public."OPERATOR_2"'
                    )
                seeds = accounts or (tuple(CUSTOMERS[label] for label in queue(case)),)
                for index, numbers in enumerate(seeds, 1):
                    table = sql.Identifier(f"OPERATOR_{index}")  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                    cur.executemany(
                        sql.SQL(  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                            'INSERT INTO {} ("NIK","OPERATOR","KUOTA","MAX_KUOTA",'
                            '"UPDATED_TIME","CREATED_TIME","LAST_TRANSACTION_TIME") '
                            "VALUES (%s,%s,2,2,%s,%s,%s)"
                        ).format(table),
                        [
                            (
                                int(nik),
                                f"operator_{index:02}",
                                *("2026-11-20 12:00:00",) * 3,
                            )
                            for nik in numbers
                        ],
                    )
            yield name
        finally:
            database_name(name)
            with admin.cursor() as cur:
                cur.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(identifier))  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations


def run_child(
    command: list[str], scratch: Path, env: dict[str, str], log_path: Path
) -> int:
    with (
        log_path.open("wb") as log,
        launch(command, cwd=scratch, env=env, log=log) as process,
    ):
        return process.wait(timeout=360)
