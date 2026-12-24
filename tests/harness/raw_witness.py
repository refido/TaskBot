"""Keep what the journal file, PostgreSQL's own log and the shop's socket really hold.

Each step of a harness case leaves plain files: a copy of the SQLite journal before and
after it, the tables as `psql` prints them, PostgreSQL's write-ahead log as `pg_waldump`
prints it, and the bytes that arrived at the shop's socket. `independent_check.py` judges
them afterwards.

This module uses neither TaskBot's code nor the harness's readers in `evidence.py`, so an
error that both sides of a comparison share cannot hide here as well. It must not import
`isolation` or `shop` either: a replay of the archive has an older `shop` on its path.
"""

import json
import re
import shutil
import socket
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Self
from uuid import uuid4

HOST = "127.0.0.1"
PORT = 55432
LABEL = "taskbot_phase1"
DATABASE = re.compile(r"taskbot_quota_test_[0-9a-f]{8,12}")
TABLES = ("OPERATOR_1", "OPERATOR_2", "taskbot_quota_receipts")
CHECKER = Path(__file__).with_name("independent_check.py")


class _Tap(socket.socket):
    """An accepted connection that also keeps every byte it receives."""

    arrived: list[tuple[int, bytes]]
    number: int

    def recv_into(self, buffer: Any, nbytes: int = 0, flags: int = 0) -> int:
        size = super().recv_into(buffer, nbytes, flags)
        if size:
            self.arrived.append((self.number, bytes(memoryview(buffer)[:size])))
        return size


def _listen(shop: Any) -> list[tuple[int, bytes]]:
    """Record at the shop's socket, below its routes and its own ledger. Once per shop."""
    if hasattr(shop, "raw_arrivals"):
        arrivals: list[tuple[int, bytes]] = shop.raw_arrivals
        return arrivals
    arrivals = shop.raw_arrivals = []
    accept = shop.get_request
    count = 0

    def get_request() -> tuple[socket.socket, Any]:
        nonlocal count
        connection, address = accept()
        tap = _Tap(
            connection.family,
            connection.type,
            connection.proto,
            fileno=connection.detach(),
        )
        count += 1
        tap.number, tap.arrived = count, arrivals
        return tap, address

    shop.get_request = get_request
    return arrivals


class RawWitness:
    """One database, one journal and one shop, from the first step to the last.

    Close it before the database is dropped. Its open session keeps the server's log.
    """

    def __init__(
        self,
        folder: Path,
        cluster: Path,
        database: str,
        password: str,
        shop: Any,
        journal: Path,
        *,
        customers: list[str],
        sold_in: str,
    ) -> None:
        if not DATABASE.fullmatch(database):
            raise ValueError("Database is outside the disposable test allow-list")
        self.folder, self.cluster, self.journal = folder, cluster, journal
        self.database, self._password = database, password
        # The programs of the server that runs, so that they always fit its log.
        started = (cluster / "data" / "postmaster.opts").read_text(encoding="utf-8")
        self.programs = Path(started.split(".exe", 1)[0]).parent
        self._arrivals = _listen(shop)
        self._heard = len(self._arrivals)
        self._steps: list[dict[str, Any]] = []
        folder.mkdir()
        self._write(
            "plan.json",
            {
                "customers": customers,
                "sold_in": sold_in,
                "table": "OPERATOR_1",
                "operator": "Fixture 1",
            },
        )
        (folder / "start").mkdir()
        self._keeper = self._keep_log()
        try:
            self._relations = self._tables(folder / "start")
            self._position = self._mark()
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """End the session as `psql` itself does at the end of its input."""
        try:
            self._keeper.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self._keeper.kill()
            self._keeper.communicate()

    def step(self, name: str, run: Callable[[], int]) -> int:
        """Run one TaskBot process and keep everything that it changed."""
        folder = self.folder / name
        folder.mkdir()
        self._copy_journal(folder / "journal-before.sqlite3")
        code = run()
        end = self._mark()
        self._copy_journal(folder / "journal-after.sqlite3")
        self._log(folder / "wal.txt", self._position, end)
        relations = self._tables(folder)
        heard, self._heard = self._heard, len(self._arrivals)
        (folder / "http.jsonl").write_text(
            "".join(
                json.dumps({"connection": number, "data": data.decode("latin-1")})
                + "\n"
                for number, data in self._arrivals[heard : self._heard]
            ),
            encoding="utf-8",
        )
        self._steps.append(
            {
                "name": name,
                "exit": code,
                "from": self._position,
                "to": end,
                "relations_before": self._relations,
                "relations_after": relations,
            }
        )
        self._position, self._relations = end, relations
        self._write("steps.json", self._steps)
        return code

    def _write(self, name: str, data: object) -> None:
        (self.folder / name).write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8"
        )

    def _copy_journal(self, target: Path) -> None:
        found = list(self.journal.glob("*/pending.sqlite3*"))
        if [path.name for path in found] not in ([], ["pending.sqlite3"]):
            raise RuntimeError("Expected one closed journal file")
        if found:
            shutil.copyfile(found[0], target)

    def _keep_log(self) -> subprocess.Popen[bytes]:
        """Hold the log files that a later step still has to print.

        Any checkpoint may recycle them, and each database that another run creates or
        drops forces one. The slot is temporary: PostgreSQL removes it with this session,
        also after a crash.
        """
        name = f"raw_witness_{uuid4().hex}"
        keeper = subprocess.Popen(
            [*self._session(), "--file", "-"],
            env=self._environment(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert keeper.stdin is not None and keeper.stdout is not None
        keeper.stdin.write(
            f"{self._guard()};\n"
            "SELECT slot_name FROM "
            f"pg_create_physical_replication_slot('{name}', true, true);\n".encode()
        )
        keeper.stdin.flush()
        if keeper.stdout.readline().strip().decode() != name:
            keeper.kill()
            problem = keeper.communicate()[1].decode(errors="replace")
            raise RuntimeError(f"PostgreSQL does not keep its log: {problem}")
        return keeper

    def _mark(self) -> str:
        """Flush the log up to here and return the place. It writes to no table."""
        return self._query(
            "SELECT pg_logical_emit_message(false, 'raw-witness', 'step', true)"
        ).decode()

    def _tables(self, folder: Path) -> dict[str, str]:
        found = self._query(
            "SELECT c.relname || '=' || d.oid || '/' || pg_relation_filenode(c.oid) "
            "FROM pg_class c JOIN pg_database d ON d.datname=current_database() "
            "WHERE c.relnamespace='public'::regnamespace AND c.relname IN "
            f"('{"', '".join(TABLES)}') ORDER BY 1"
        ).decode()
        relations = dict(line.split("=") for line in found.splitlines())
        for table in relations:
            rows = self._query(
                f'COPY (SELECT ctid, * FROM public."{table}" ORDER BY ctid) '
                "TO STDOUT WITH (FORMAT csv, HEADER)"
            )
            (folder / f"{table}.csv").write_bytes(rows + b"\n")
        return relations

    def _query(self, query: str) -> bytes:
        return self._program(
            *self._session(), "--command", self._guard(), "--command", query
        ).strip()

    def _guard(self) -> str:
        """Each session first proves which server and database it reached."""
        data = (self.cluster / "data").resolve().as_posix()
        return (
            "DO $$BEGIN IF (current_setting('cluster_name'), inet_server_port(), "
            "current_database()::text, lower(current_setting('data_directory'))) IS DISTINCT FROM "
            f"('{LABEL}', {PORT}, '{self.database}', lower('{data}')) "
            "THEN RAISE EXCEPTION 'Unexpected PostgreSQL server'; END IF; END$$"
        )

    def _session(self) -> list[str]:
        return [
            str(self.programs / "psql.exe"),
            *("--no-psqlrc", "--quiet", "--tuples-only", "--no-align"),
            *("--set", "ON_ERROR_STOP=1", "--no-password"),
            *("--host", HOST, "--port", str(PORT), "--username", "postgres"),
            *("--dbname", self.database),
        ]

    def _log(self, target: Path, start: str, end: str) -> None:
        kinds = ("Heap", "Heap2", "Transaction", "LogicalMessage")
        target.write_bytes(
            self._program(
                str(self.programs / "pg_waldump.exe"),
                *("--path", str(self.cluster / "data" / "pg_wal")),
                *("--start", start, "--end", end),
                *(f"--rmgr={kind}" for kind in kinds),
            )
        )

    def _environment(self) -> dict[str, str]:
        return {
            "SYSTEMROOT": r"C:\Windows",
            "PGPASSWORD": self._password,
            "PGCONNECT_TIMEOUT": "5",
            "PGCLIENTENCODING": "UTF8",
            # A case may make the database read-only for TaskBot. Marking the log is not a
            # change of a table, and the printed times must not follow the PC.
            "PGOPTIONS": "-c default_transaction_read_only=off -c timezone=UTC "
            "-c datestyle=ISO",
        }

    def _program(self, program: str, *args: str) -> bytes:
        done = subprocess.run(
            [program, *args],
            env=self._environment(),
            capture_output=True,
            timeout=60,
            check=False,
        )
        if done.returncode:
            problem = done.stderr.decode(errors="replace")
            raise RuntimeError(f"{Path(program).stem} failed: {problem}")
        return done.stdout


def judge(folder: Path) -> list[dict[str, Any]]:
    """Judge the files in a separate process, and return what happened in each step."""
    done = subprocess.run(
        [sys.executable, "-I", "-B", str(CHECKER), str(folder)],
        capture_output=True,
        encoding="utf-8",
        timeout=60,
        check=False,
    )
    (folder / "verdict.json").write_text(done.stdout, encoding="utf-8")
    if done.returncode:
        broken = done.stderr.strip() or done.stdout[-2000:]
        raise AssertionError(f"Independent check failed:\n{broken}")
    story: list[dict[str, Any]] = json.loads(done.stdout)["story"]
    return story
