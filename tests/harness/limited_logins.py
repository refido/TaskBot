"""Run TaskBot's real programs on a private server with logins that have few rights.

`Bench` makes the server, a copy of the application without a dotenv file, and one login
for each part of TaskBot. `Bench.trial` copies a prepared database, gives one login exactly
the listed rights, and keeps that trial's profile folder apart. PostgreSQL gives everyone
some rights on a new database; the bench takes them back, so every needed right is visible.

A refusal is read from the server's own log (SQLSTATE 42501), not from TaskBot's message.
"""

import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from secrets import token_hex
from threading import Lock
from typing import Any, Literal

import psycopg2
from adoption_rehearsal import RehearsalFailed, Snapshot, snapshot
from disposable_cluster import HOST, Cluster, Refused
from isolation import PG_CONNECT, PROJECT, check_dotenv, system_environment
from process_job import JobProcess, launch
from psycopg2.extensions import connection

DENIED = "42501"
# What the server writes before each message, so that a refusal names its database.
LOG_PREFIX = "%e %u@%d "
# Everything that `api_server.py`, `api_worker.py` and the owner's commands need.
APPLICATION = (
    "src",
    "scripts",
    "db_query",
    "api_server.py",
    "api_worker.py",
    "main.py",
    "taskbot_serve.py",
    "nik_region_mapping.json",
)
OPERATORS = {"operator_01": "OPERATOR_1", "operator_02": "OPERATOR_2"}
type Kind = Literal[
    "TABLE",
    "SCHEMA",
    "DATABASE",
    "FUNCTION",
    "ALL TABLES IN SCHEMA",
    "ALL SEQUENCES IN SCHEMA",
]


@dataclass(frozen=True, order=True)
class Right:
    """One privilege on one object. An empty database name is the trial's own database."""

    privilege: str
    kind: Kind
    name: str = ""
    columns: tuple[str, ...] = ()

    def __str__(self) -> str:
        columns = f" ({', '.join(self.columns)})" if self.columns else ""
        every = f"{self.kind.lower()} " if self.kind.startswith("ALL ") else ""
        return f"{self.privilege}{columns} ON {every}{self.name or 'the database'}"

    def grant(self, database: str, login: str) -> str:
        columns = f" ({', '.join(self.columns)})" if self.columns else ""
        target = self.name or f'"{database}"'
        return f'GRANT {self.privilege}{columns} ON {self.kind} {target} TO "{login}"'

    def revoke(self, database: str, login: str) -> str:
        given = self.grant(database, login).removeprefix("GRANT")
        return f"REVOKE{given.replace(' TO ', ' FROM ')}"

    def trespass(self, first_column: str = "") -> str | None:
        """A statement that needs this right to write; None for a right that only reads.

        It changes nothing also when it is allowed, apart from what a rollback undoes.
        """
        column = self.columns[0] if self.columns else first_column
        match self.privilege, self.kind:
            case "INSERT", "TABLE":
                return (
                    f"INSERT INTO {self.name} ({column}) "
                    f"SELECT NULL FROM pg_catalog.pg_class WHERE false"
                )
            case "UPDATE", "TABLE":
                return f"UPDATE {self.name} SET {column} = DEFAULT WHERE false"
            case "DELETE", "TABLE":
                return f"DELETE FROM {self.name} WHERE false"
            case "MAINTAIN", "TABLE":
                return f"LOCK TABLE {self.name} IN SHARE ROW EXCLUSIVE MODE"
            case "CREATE", "SCHEMA":
                return f"CREATE TABLE {self.name}.trespass (a integer)"
            case "TEMPORARY", "DATABASE":
                return "CREATE TEMPORARY TABLE trespass (a integer)"
            case "EXECUTE", "FUNCTION":
                name, _, types = self.name.rstrip(")").partition("(")
                values = [f"NULL::{kind}" for kind in types.split(",") if kind]
                return f"SELECT {name}({', '.join(values)})"
        return None


def table(privilege: str, name: str, *columns: str) -> Right:
    return Right(privilege, "TABLE", name, columns)


def execute(function: str) -> Right:
    return Right("EXECUTE", "FUNCTION", function)


CONNECT = Right("CONNECT", "DATABASE")
TEMPORARY = Right("TEMPORARY", "DATABASE")
USE_APP = Right("USAGE", "SCHEMA", "taskbot_app")
USE_PUBLIC = Right("USAGE", "SCHEMA", "public")
CREATE_PUBLIC = Right("CREATE", "SCHEMA", "public")


@dataclass(frozen=True)
class Login:
    name: str
    password: str = field(repr=False)


@dataclass(frozen=True)
class Answer:
    """How a program ended and everything it printed."""

    code: int
    text: str = ""
    ended: str = "exit"


def denied_in(log: str) -> dict[str, list[str]]:
    """Per database, what the server refused for a missing right."""
    found: dict[str, list[str]] = {}
    pattern = rf"^{DENIED} \S*@(\S+) (?:ERROR|FATAL):  (.+)$"
    for database, message in re.findall(pattern, log, re.MULTILINE):
        found.setdefault(database, []).append(message)
    return found


class ServerLog:
    """The refusals so far. It reads only what the server has added since the last look."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = Lock()
        self._read = 0
        self._denied: dict[str, list[str]] = {}

    def denied(self, database: str) -> list[str]:
        with self._lock:
            with self._path.open("rb") as stream:
                stream.seek(self._read)
                new = stream.read()
            whole = new[: new.rfind(b"\n") + 1]
            self._read += len(whole)
            text = whole.decode("utf-8", errors="replace").replace("\r\n", "\n")
            for name, messages in denied_in(text).items():
                self._denied.setdefault(name, []).extend(messages)
            return list(self._denied.get(database, ()))


@dataclass
class Bench:
    cluster: Cluster
    folder: Path
    log: ServerLog
    secret_key: str
    logins: dict[str, Login] = field(default_factory=dict)
    names: Iterator[str] = field(default_factory=lambda: iter(()))
    _lock: Lock = field(default_factory=Lock)

    @property
    def application(self) -> Path:
        return self.folder / "application"

    def add_login(self, purpose: str, *attributes: str) -> Login:
        login = Login(f"i23_{purpose}", token_hex(16))
        with closing(self.cluster.admin()) as conn, conn.cursor() as cur:
            cur.execute(
                f'CREATE ROLE "{login.name}" LOGIN {" ".join(attributes)} PASSWORD %s',
                (login.password,),
            )
        self.logins[purpose] = login
        return login

    def connect(self, login: Login, database: str) -> connection:
        """A limited login cannot read the data folder, so the rest of the identity decides."""
        self.cluster.require_listed(database)
        conn = PG_CONNECT(
            host=HOST,
            port=self.cluster.port,
            dbname=database,
            user=login.name,
            password=login.password,
            connect_timeout=5,
        )
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT current_setting('cluster_name'), host(inet_server_addr()), "
                    "inet_server_port(), current_database(), session_user, "
                    "(SELECT rolsuper FROM pg_roles WHERE rolname = session_user)"
                )
                found = cur.fetchone()
            conn.rollback()
            if found != (
                self.cluster.label,
                HOST,
                self.cluster.port,
                database,
                login.name,
                False,
            ):
                raise Refused("The login reached another server, or is a superuser")
        except BaseException:
            conn.close()
            raise
        return conn

    @property
    def prefix(self) -> str:
        return os.path.commonprefix(sorted(self.cluster.databases))

    def unused_name(self) -> str:
        with self._lock:
            return next(self.names)

    def new_database(self, template: str = "template0") -> str:
        """An owner's database on which nobody else has a right yet."""
        name = self.unused_name()
        self.cluster.create(name, template)
        owner = self.logins["owner"].name
        with closing(self.cluster.admin()) as conn, conn.cursor() as cur:
            cur.execute(f'ALTER DATABASE "{name}" OWNER TO "{owner}"')
            cur.execute(f'REVOKE ALL ON DATABASE "{name}" FROM PUBLIC')
        return name

    def allow(self, database: str, login: Login, rights: Iterable[Right]) -> None:
        self._change(database, [right.grant(database, login.name) for right in rights])

    def forbid(self, database: str, login: Login, right: Right) -> None:
        self._change(database, [right.revoke(database, login.name)])

    def _change(self, database: str, statements: Iterable[str]) -> None:
        with (
            closing(self.cluster.connect(database)) as conn,
            conn,
            conn.cursor() as cur,
        ):
            for statement in statements:
                cur.execute(statement)

    @contextmanager
    def trial(
        self, template: str, rights: Mapping[str, Iterable[Right]]
    ) -> Iterator[Trial]:
        """A copy of `template` in which each named login also has these rights."""
        database = self.new_database(template)
        try:
            for purpose, listed in rights.items():
                self.allow(database, self.logins[purpose], listed)
            trial = Trial(self, database, self.folder / "trials" / database)
            for folder in (trial.profile, trial.temporary):
                folder.mkdir(parents=True)
            yield trial
        finally:
            self.cluster.drop(database)


@dataclass
class Trial:
    """One database, one Windows profile folder, and the programs that use them."""

    bench: Bench
    database: str
    folder: Path
    notes: dict[str, Any] = field(default_factory=dict)
    _programs: int = 0

    @property
    def profile(self) -> Path:
        return self.folder / "local"

    @property
    def temporary(self) -> Path:
        return self.folder / "tmp"

    @property
    def journals(self) -> Path:
        return self.profile / "TaskBot" / "quota-recovery"

    def login(self, purpose: str) -> Login:
        return self.bench.logins[purpose]

    def destination(self, operator: str) -> tuple[object, ...]:
        port = self.bench.cluster.port
        return (HOST, port, self.database, OPERATORS[operator], operator)

    # --- The superuser's view, only to prepare and to check -------------------------------

    def sql(self, statement: str, *values: object) -> list[Any]:
        with (
            closing(self.bench.cluster.connect(self.database)) as conn,
            conn,
            conn.cursor() as cur,
        ):
            cur.execute(statement, values or None)
            return cur.fetchall() if cur.description else []

    def value(self, statement: str, *values: object) -> Any:
        ((found,),) = self.sql(statement, *values)
        return found

    def contents(self) -> Snapshot:
        """Every row, and every object with its owner, rights and columns."""
        with closing(self.bench.cluster.connect(self.database, readonly=True)) as conn:
            found = snapshot(conn)
            with conn.cursor() as cur:
                cur.execute(OBJECTS)
                found["objects"] = Counter(row for (row,) in cur.fetchall())
        return found

    def denied(self) -> list[str]:
        return self.bench.log.denied(self.database)

    # --- Programs --------------------------------------------------------------------------

    def environment(self, login: Login, **settings: str) -> dict[str, str]:
        """No inherited setting, no dotenv file, and only this trial's database and folders."""
        self.bench.cluster.require_listed(self.database)
        local, temporary = str(self.profile), str(self.temporary)
        return {
            **system_environment(),
            "APPDATA": local,
            "LOCALAPPDATA": local,
            "USERPROFILE": local,
            "TEMP": temporary,
            "TMP": temporary,
            "PYTHON_DOTENV_DISABLED": "1",
            "PYTHONUTF8": "1",
            "DB_HOST": HOST,
            "DB_PORT": str(self.bench.cluster.port),
            "DB_NAME": self.database,
            "DB_MAINTENANCE_NAME": "postgres",
            "DB_USER": login.name,
            "DB_PASSWORD": login.password,
            "TASKBOT_SECRET_KEY": self.bench.secret_key,
            "OPERATOR_1_ID": "operator_01",
            "OPERATOR_2_ID": "operator_02",
            "NAME_OPERATORS_1": "Fixture 1",
            "NAME_OPERATORS_2": "Fixture 2",
            **settings,
        }

    @contextmanager
    def program(
        self, arguments: Iterable[object], environment: dict[str, str]
    ) -> Iterator[tuple[JobProcess, Path]]:
        self._programs += 1
        log = self.folder / f"program-{self._programs}.log"
        command = [sys.executable, "-X", "utf8", *map(str, arguments)]
        application = self.bench.application
        check_dotenv(application)
        with (
            log.open("wb") as output,
            open(os.devnull, "rb") as nothing,
            launch(
                command, cwd=application, env=environment, log=output, stdin=nothing
            ) as process,
        ):
            yield process, log

    def run(self, login: Login, *arguments: object, **settings: str) -> Answer:
        """Run one of the owner's commands to its end."""
        with self.program(arguments, self.environment(login, **settings)) as started:
            process, log = started
            code = process.wait(120)
        return Answer(code, log.read_text(encoding="utf-8", errors="replace"))

    def work(
        self,
        login: Login,
        finished: Callable[[], bool],
        settings: Mapping[str, str],
        *,
        gives_up: str = "",
        seconds: float = 60,
    ) -> Answer:
        """Run the real worker until `finished`, it ends by itself, or it was refused.

        `gives_up` is what the worker logs when its own look at its rights stops the task.

        After a refusal it gets two more seconds, because it may go on without that right.
        """
        stop = self.folder / f"stop-{self._programs}"
        environment = self.environment(
            login, TASKBOT_WORKER_POLL_SECONDS="0.2", **settings
        )
        arguments = (
            self.bench.application / "api_worker.py",
            "--stop-file",
            stop,
        )
        with self.program(arguments, environment) as (process, log):
            limit = time.monotonic() + seconds
            earlier, refused = len(self.denied()), False
            ended = "timeout"
            while time.monotonic() < limit:
                if finished():
                    ended = "finished"
                    break
                if process.poll() is not None:
                    ended = "exit"
                    break
                if gives_up and gives_up.encode() in log.read_bytes():
                    ended = "refused"
                    break
                if not refused and len(self.denied()) > earlier:
                    refused = True
                    limit = min(limit, time.monotonic() + 2)
                    ended = "refused"
                time.sleep(0.1)
            stop.touch()
            code = process.wait(60)
        return Answer(code, log.read_text(encoding="utf-8", errors="replace"), ended)

    def psql(
        self, login: Login, *arguments: str, program: str = "psql"
    ) -> subprocess.CompletedProcess[str]:
        """A PostgreSQL client program, as the owner runs it from a terminal."""
        extra = ("--no-psqlrc", "--set=ON_ERROR_STOP=1") if program == "psql" else ()
        return self.bench.cluster.run(
            program,
            self.database,
            *extra,
            *arguments,
            login=(login.name, login.password),
        )


# An object without a stored list of rights has PostgreSQL's default ones.
OBJECTS = """
    SELECT format('%s %s.%s %s %s %s', c.relkind, n.nspname, c.relname,
                  pg_get_userbyid(c.relowner),
                  COALESCE(c.relacl, acldefault(
                      CASE c.relkind WHEN 'S' THEN 's'::"char" ELSE 'r'::"char" END, c.relowner)),
                  (SELECT array_agg(format('%s:%s:%s', a.attname, a.atttypid, a.attacl)
                                    ORDER BY a.attnum)
                   FROM pg_attribute AS a WHERE a.attrelid = c.oid AND NOT a.attisdropped))
    FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
    UNION ALL
    SELECT format('function %s %s %s %s', p.oid::regprocedure, p.prosecdef,
                  pg_get_userbyid(p.proowner),
                  COALESCE(p.proacl, acldefault('f', p.proowner)))
    FROM pg_proc AS p JOIN pg_namespace AS n ON n.oid = p.pronamespace
    WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
    UNION ALL
    SELECT format('schema %s %s %s', nspname, pg_get_userbyid(nspowner), nspacl)
    FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema'
"""


def copy_application(target: Path) -> None:
    """TaskBot's files without a dotenv file, reports or logs of the checkout."""
    check_dotenv(PROJECT)
    target.mkdir()
    for name in APPLICATION:
        source = PROJECT / name
        if source.is_dir():
            ignored = shutil.ignore_patterns("__pycache__", ".env*")
            shutil.copytree(source, target / name, ignore=ignored)
        else:
            shutil.copy2(source, target / name)
    check_dotenv(target)
    # Many programs start at once; none of them should write the same byte code.
    compiled = subprocess.run(
        [sys.executable, "-m", "compileall", "-q", "-j", "0", str(target)],
        env=system_environment(),
        check=False,
    )
    if compiled.returncode:
        raise RehearsalFailed("The copied application does not compile")


def refused_code(conn: connection, statement: str) -> str | None:
    """The SQLSTATE of the statement's error, or None when it ran. It is always undone."""
    try:
        with conn.cursor() as cur:
            cur.execute(statement)
    except psycopg2.Error as error:
        return error.pgcode or "connection"
    finally:
        conn.rollback()
    return None
