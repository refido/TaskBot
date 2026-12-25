"""Make one private PostgreSQL 18 server, check it before every use, and delete it.

It never uses a server that already runs: the folder must be new and the port must be free.
Every connection and every client program first proves that it reached this very server and
one of the databases that the caller named. The PC's own PostgreSQL port is refused.
"""

import os
import re
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator, Mapping
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

import psycopg2
from isolation import PG_CONNECT, PROJECT, check_dotenv, system_environment
from process_job import JobProcess, launch
from psycopg2 import sql
from psycopg2.extensions import connection

HOST = "127.0.0.1"
OWN_SERVER_PORT = 5432  # PostgreSQL's default: the PC's own service, with real data.
MAJOR = 18
SUPERUSER = "postgres"
MAINTENANCE = "postgres"
DATABASE = re.compile(r"taskbot_quota_test_[a-z0-9_]{8,48}|taskbot_phase1_seed")


class Refused(RuntimeError):
    """The target is not the disposable server or database that this run made."""


def require_free_port(port: int) -> None:
    if port == OWN_SERVER_PORT or not 1024 <= port <= 65535:
        raise Refused(f"Port {port} is not a port for a disposable server")
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as probe:
        probe.settimeout(1)
        if probe.connect_ex((HOST, port)) == 0:
            raise Refused(f"Another program already listens on {HOST}:{port}")


@dataclass
class Cluster:
    """One server of this run. `databases` is the whole list of names it may use."""

    root: Path
    programs: Path
    port: int
    label: str
    databases: frozenset[str]
    password: str
    system: str = ""

    @property
    def data(self) -> Path:
        return self.root / "data"

    def require_listed(self, database: str) -> str:
        if database not in self.databases or not DATABASE.fullmatch(database):
            raise Refused(f"Database {database!r} is not on this run's list")
        return database

    def admin(self) -> connection:
        """The maintenance database, only to create, copy and drop listed databases."""
        conn = self._open(MAINTENANCE)
        conn.autocommit = True
        return conn

    def version(self) -> str:
        with closing(self.admin()) as conn, conn.cursor() as cur:
            cur.execute("SHOW server_version")
            return str(cur.fetchone()[0])

    def connect(self, database: str, *, readonly: bool = False) -> connection:
        conn = self._open(self.require_listed(database))
        if readonly:
            conn.set_session(readonly=True)
        return conn

    def _open(self, database: str) -> connection:
        conn = PG_CONNECT(
            host=HOST,
            port=self.port,
            dbname=database,
            user=SUPERUSER,
            password=self.password,
            connect_timeout=5,
        )
        try:
            self._verify(conn, database)
        except BaseException:
            conn.close()
            raise
        return conn

    def _verify(self, conn: connection, database: str) -> None:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT current_setting('cluster_name'), current_setting('data_directory'), "
                "(SELECT system_identifier::text FROM pg_control_system()), "
                "host(inet_server_addr()), inet_server_port(), current_database(), "
                "current_setting('server_version_num')::int / 10000"
            )
            label, folder, *found = cur.fetchone()
        conn.rollback()
        wanted = [self.system, HOST, self.port, database, MAJOR]
        if (label, Path(folder).resolve(), found) != (
            self.label,
            self.data.resolve(),
            wanted,
        ):
            raise Refused("The connection reached another PostgreSQL server")

    def create(self, database: str, template: str = "template0") -> str:
        """Make a listed database, empty or as a copy of another listed one."""
        self.require_listed(database)
        if template != "template0":
            self.require_listed(template)
        with closing(self.admin()) as conn, conn.cursor() as cur:
            cur.execute(
                sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                    sql.Identifier(database),  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                    sql.Identifier(template),  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                )
            )
        return database

    def drop(self, database: str) -> None:
        self.require_listed(database)
        with closing(self.admin()) as conn, conn.cursor() as cur:
            cur.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                    sql.Identifier(database)  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                )
            )

    def run(
        self,
        program: str,
        database: str,
        *args: str,
        text: str | None = None,
        login: tuple[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run a PostgreSQL client program on a listed database. The caller reads the code.

        `login` is a role and its password, for a program that must not be a superuser.
        """
        self.connect(database).close()
        return self._client(
            program, "--dbname", database, *args, text=text, login=login
        )

    def dump_roles(self, target: Path) -> subprocess.CompletedProcess[str]:
        self.admin().close()
        return self._client("pg_dumpall", "--roles-only", "--file", str(target))

    def load_roles(self, source: Path) -> subprocess.CompletedProcess[str]:
        """`postgres` exists on every server, so psql goes on after that one error."""
        self.admin().close()
        return self._client("psql", "--no-psqlrc", "--file", str(source), MAINTENANCE)

    def read_archive(self, *args: str) -> subprocess.CompletedProcess[str]:
        """`pg_restore` on a file alone. It connects to nothing."""
        return self._start("pg_restore", *args)

    def _client(
        self,
        program: str,
        *args: str,
        text: str | None = None,
        login: tuple[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        user, password = login or (SUPERUSER, self.password)
        target = ("--host", HOST, "--port", str(self.port), "--username", user)
        return self._start(
            program, *target, "--no-password", *args, text=text, password=password
        )

    def _start(
        self,
        program: str,
        *args: str,
        text: str | None = None,
        password: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(self.programs / f"{program}.exe"), *args],
            env={
                **system_environment(),
                "PGPASSWORD": password or self.password,
                "PGCONNECT_TIMEOUT": "5",
                "PGCLIENTENCODING": "UTF8",
            },
            input=text,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            check=False,
        )


def _initialize(cluster: Cluster) -> None:
    secret = cluster.root / "password.txt"
    secret.write_text(cluster.password, encoding="ascii")
    try:
        made = subprocess.run(
            [
                str(cluster.programs / "initdb.exe"),
                f"--pgdata={cluster.data}",
                f"--username={SUPERUSER}",
                f"--pwfile={secret}",
                "--auth=scram-sha-256",
                "--encoding=UTF8",
                "--locale=C",
                "--no-sync",  # Only while it is made. The server itself keeps fsync on.
            ],
            env=system_environment(),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            check=False,
        )
    finally:
        secret.unlink()
    if made.returncode:
        raise RuntimeError(f"initdb failed: {made.stderr.strip()[-400:]}")
    control = subprocess.run(
        [str(cluster.programs / "pg_controldata.exe"), str(cluster.data)],
        env={**system_environment(), "LC_MESSAGES": "C"},
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=True,
    ).stdout
    found = re.search(r"system identifier:\s+(\d+)", control)
    if found is None:
        raise RuntimeError("The new server has no system identifier")
    cluster.system = found[1]


def _wait_until_ready(cluster: Cluster, server: JobProcess) -> None:
    deadline = time.monotonic() + 60
    while True:
        try:
            cluster.admin().close()
        except psycopg2.OperationalError:
            if server.poll() is not None or time.monotonic() >= deadline:
                raise
            time.sleep(0.2)
        else:
            return


def _stop(cluster: Cluster, server: JobProcess) -> None:
    subprocess.run(
        [
            str(cluster.programs / "pg_ctl.exe"),
            "stop",
            f"--pgdata={cluster.data}",
            "--mode=immediate",  # Nothing of it is kept, so it need not tidy up.
            "--wait",
        ],
        env=system_environment(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=120,
        check=False,
    )
    server.wait(30)


@contextmanager
def disposable_cluster(
    root: Path,
    programs: Path,
    *,
    port: int,
    label: str,
    databases: frozenset[str],
    password: str,
    log: Path,
    extra: Mapping[str, str] | None = None,
) -> Iterator[Cluster]:
    """Serve a new cluster in the new folder `root`, then stop it and delete the folder.

    `extra` holds more server settings. It cannot replace the ones that identify it.
    """
    check_dotenv(PROJECT)
    if any(
        key.upper().startswith("PG") and key.upper() != "PGPASSFILE"
        for key in os.environ
    ):
        raise Refused("An inherited PG* setting could change the destination")
    require_free_port(port)
    root.mkdir(parents=True)  # Fails when the folder exists: it is somebody else's.
    cluster = Cluster(root.resolve(), programs, port, label, databases, password)
    try:
        _initialize(cluster)
        settings = {
            **(extra or {}),
            "port": str(port),
            "listen_addresses": HOST,
            "cluster_name": label,
            "timezone": "Asia/Jakarta",
            "log_timezone": "Asia/Jakarta",
        }
        command = [str(programs / "postgres.exe"), "-D", str(cluster.data)]
        for name, value in settings.items():
            command += ["-c", f"{name}={value}"]
        with (
            log.open("wb") as output,
            # The job ends the server too when this program is killed.
            launch(command, cwd=root, env=system_environment(), log=output) as server,
        ):
            _wait_until_ready(cluster, server)
            try:
                yield cluster
            finally:
                _stop(cluster, server)
    finally:
        shutil.rmtree(root)
    require_free_port(port)
