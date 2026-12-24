"""Rehearse backup, restore, adoption and rollback of the normalized customer tables.

GitHub issue #20 and phases DB3 and DB4 of the database plan. It answers whether a later
adoption could be undone without losing a sale. It adopts nothing: every row is synthetic,
and every database is in two private servers that this program makes and deletes.

    uv run --locked python tests/harness/adoption_rehearsal.py <new folder>

The folder keeps `summary.json` and the logs. Port 55432 must be free, because migration
003 and the normalized writer refuse every other port.
"""

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from secrets import token_hex
from statistics import median
from typing import Any
from uuid import UUID
from xml.etree import ElementTree

import psycopg2
from disposable_cluster import (
    HOST,
    OWN_SERVER_PORT,
    SUPERUSER,
    Cluster,
    Refused,
    disposable_cluster,
    require_free_port,
)
from isolation import PROJECT, system_environment
from process_job import JobProcess, launch
from psycopg2.extensions import connection, cursor

sys.path.insert(0, str(PROJECT))

from src.database.customer_selection_preview import (
    OutsideSales,
    capture_preview,
    preview_statement,
    read_preview,
)
from src.database.manual_report_sync import sync_saved_report
from src.database.operator_quota_store._operator_sql import COLUMN_NAMES
from src.database.operator_quota_store.normalized_operator_store import (
    NormalizedOperatorDatabaseManager,
)
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import sale_void
from src.shared.logging_utils import logger
from src.shared.status_rules import rule_for

WIB = timezone(timedelta(hours=7))
MIGRATIONS = PROJECT / "db_query" / "migrations"
ADOPT = MIGRATIONS / "003-customer-selection-copy.sql"
UNDO = MIGRATIONS / "003-customer-selection-copy.undo.sql"
PAPER = PROJECT / "db_query" / "examples" / "db1-customer-queue-example.sql"
# Every tracked test that reads the queue from synthetic rows, without a browser. Each part
# is one pytest session with its own database, and takes about as long as the others.
QUEUE_TESTS = (
    ("tests/contract/test_operator_customer_views_postgres.py",),
    (
        "tests/contract/test_api_app_store_postgres.py",
        "tests/contract/test_db1_customer_queue_example.py",
        "tests/unit/test_customer_anomaly_selection.py",
        "tests/unit/test_db2_preview.py",
        "tests/unit/test_operator_database.py",
        "tests/unit/test_status_rules.py",
        "tests/unit/test_terminal_db2_preview.py",
    ),
    ("tests/contract/test_customer_anomalies_api_postgres.py",),
    ("tests/contract/test_customer_anomalies_postgres.py",),
    (
        "tests/contract/test_api_db2_preview.py",
        "tests/contract/test_status_rules_postgres.py",
        "tests/integration/test_db2_preview_parity.py",
    ),
)
API, PREVIEW = "taskbot_rehearsal_api", "taskbot_rehearsal_preview"
OLD, NEW = "public", "taskbot_db3"
TARGETS = OperatorTargets(
    (
        OperatorTarget("OPERATOR_1", "Fixture 1", operator_id="operator_01"),
        OperatorTarget("OPERATOR_2", "Fixture 2", operator_id="operator_02"),
    )
)
LOCAL = "local"  # Tests look for the server below the local application data.
RUNS = 5  # A time is the median of this many runs.
FEW = 500  # Ordinary customers per operator in every step but the timed one.


def inside(index: int) -> int:
    """A number in the Lowokwaru area whose birth day is 00, so it belongs to nobody."""
    return 3_573_050_000_000_000 + index


def outside(index: int) -> int:
    return 9_999_990_000_000_000 + index


OVERLAP, ANOMALY, VOIDED = inside(103), inside(104), inside(105)


# --- Evidence ---------------------------------------------------------------------------


class RehearsalFailed(AssertionError):
    """A claim did not hold. The summary names it."""


@dataclass
class Evidence:
    claims: list[dict[str, object]] = field(default_factory=list)
    seconds: dict[str, list[float]] = field(default_factory=dict)
    facts: dict[str, object] = field(default_factory=dict)
    began: float = field(default_factory=time.perf_counter)

    def check(self, claim: str, holds: bool, **seen: object) -> None:
        at = round(time.perf_counter() - self.began, 1)
        self.claims.append({"claim": claim, "holds": holds, "seen": seen, "second": at})
        shown = f" {json.dumps(seen, default=str)}" if seen else ""
        print(f"{'PASS' if holds else 'FAIL'} {claim}{shown}", flush=True)
        if not holds:
            raise RehearsalFailed(claim)

    def refused(
        self,
        claim: str,
        attempt: Callable[[], object],
        expected: type[Exception] = Refused,
    ) -> None:
        """The attempt must fail with this error."""
        try:
            attempt()
        except expected as error:
            self.check(claim, True, error=type(error).__name__)
        else:
            self.check(claim, False)

    @contextmanager
    def timed(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        yield
        self.seconds.setdefault(name, []).append(time.perf_counter() - start)

    def summary(self) -> dict[str, object]:
        return {
            "passed": bool(self.claims)
            and all(claim["holds"] for claim in self.claims),
            "facts": self.facts,
            "median_seconds": {
                name: {"median": round(median(runs), 3), "runs": len(runs)}
                for name, runs in self.seconds.items()
            },
            "claims": self.claims,
        }


# --- Comparing whole databases ----------------------------------------------------------

type Snapshot = dict[str, Counter[str]]

# Two databases that received the same outcomes separately differ only in these.
MADE_ON_INSERT = {"public.taskbot_customer_months": ["entry_id", "recorded_at"]}


def snapshot(conn: connection, *, apart: bool = False) -> Snapshot:
    """Every row of every table and the state of every sequence, as text."""
    found: Snapshot = {}
    with conn.cursor() as cur:
        cur.execute(
            "SELECT format('%I.%I', schemaname, tablename), schemaname || '.' || tablename "
            "FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema')"
        )
        for table, name in cur.fetchall():
            left_out = MADE_ON_INSERT.get(name, []) if apart else []
            cur.execute(
                f"SELECT (to_jsonb(t) - %s::text[])::text FROM {table} AS t",
                (left_out,),
            )
            found[name] = Counter(row for (row,) in cur.fetchall())
        cur.execute(
            "SELECT schemaname || '.' || sequencename || '=' || last_value FROM pg_sequences"
        )
        found["sequences"] = Counter(row for (row,) in cur.fetchall())
    return found


def differences(left: Snapshot, right: Snapshot) -> dict[str, int]:
    """Rows found on one side only, per table. -1: the table itself is on one side only."""
    found: dict[str, int] = {}
    for table in sorted(left.keys() | right.keys()):
        if table not in left or table not in right:
            found[table] = -1
        elif left[table] != right[table]:
            only = (left[table] - right[table]) + (right[table] - left[table])
            found[table] = only.total()
    return found


def rows_of(server: Cluster, database: str, *, apart: bool = False) -> Snapshot:
    with closing(server.connect(database, readonly=True)) as conn:
        return snapshot(conn, apart=apart)


def schema_of(server: Cluster, database: str) -> str:
    done = server.run("pg_dump", database, "--schema-only", "--restrict-key=rehearsal")
    require(done)
    return done.stdout


def operator_rows(server: Cluster, database: str, schema: str) -> list[Counter[str]]:
    """The 14 columns of each operator, by name, from the old tables or from the copy."""
    columns = ", ".join(f'"{name}"' for name in COLUMN_NAMES)
    found = []
    with closing(server.connect(database, readonly=True)) as conn, conn.cursor() as cur:
        for number in (1, 2):
            cur.execute(
                f"SELECT to_jsonb(t)::text FROM (SELECT {columns} "
                f'FROM {schema}."OPERATOR_{number}") AS t'
            )
            found.append(Counter(row for (row,) in cur.fetchall()))
    return found


def value(server: Cluster, database: str, query: str, *values: object) -> Any:
    with closing(server.connect(database, readonly=True)) as conn, conn.cursor() as cur:
        cur.execute(query, values or None)
        row = cur.fetchone()
        assert row is not None
        return row[0]


def change(server: Cluster, database: str, *statements: str) -> None:
    with closing(server.connect(database)) as conn, conn, conn.cursor() as cur:
        for statement in statements:
            cur.execute(statement)


# --- The tracked paper example, read through the application's own queue --------------------


@dataclass(frozen=True)
class Paper:
    """The customers, scenarios and queues of the tracked DB1 example."""

    customers: tuple[tuple[str, str, str, str, str | None], ...]
    scenarios: tuple[tuple[str, str, str, int, str, str], ...]
    queues: dict[str, list[str]]

    @property
    def numbers(self) -> dict[str, int]:
        """A customer number per label. Ties break by number, as they do by label."""
        return {
            label: (inside if area == "inside" else outside)(index)
            for index, (label, area, *_) in enumerate(sorted(self.customers), start=1)
        }


# "ordinary" is any status that waits a day and nothing else.
PAPER_STATUS = {
    "": "",
    "out of stock": rule_for("skipped_out_of_stock").description,
    "registration limit": rule_for("skipped_registration_request_limited").description,
    "maximum quota": rule_for("skipped_max_kuota").description,
    "completed": rule_for("completed").description,
    "ordinary": rule_for("failed_puzzle_solve").description,
}


def read_paper() -> Paper:
    text = PAPER.read_text(encoding="utf-8")
    rows, found, _ = text.partition("\nSELECT scenario, label")
    if not found:
        raise RehearsalFailed("The tracked example has another shape")
    queues: dict[str, list[str]] = {}
    with closing(sqlite3.connect(":memory:")) as db:
        customers = db.execute(f"{rows}\nSELECT * FROM customers").fetchall()
        scenarios = db.execute(f"{rows}\nSELECT * FROM scenarios").fetchall()
        for scenario, label in db.execute(text):
            queues.setdefault(scenario, []).append(label)
    return Paper(tuple(customers), tuple(scenarios), queues)


def _keep_only(cur: cursor, schema: str, numbers: list[int]) -> None:
    if schema == OLD:
        cur.execute(
            'DELETE FROM public."OPERATOR_1" WHERE "NIK" <> ALL(%s)', (numbers,)
        )
        return
    for table in ("customer_month", "customer_assignment", "operator_customer_state"):
        cur.execute(
            f"DELETE FROM taskbot_db3.{table} WHERE customer_number <> ALL(%s)",
            (numbers,),
        )


def _queue(
    cur: cursor,
    schema: str,
    operator: int,
    day: date,
    *,
    first: bool = False,
    sales: OutsideSales | None = None,
) -> list[tuple[Any, ...]]:
    """The application's queue query, on the old tables or on the copy's views."""
    if schema == OLD:
        return list(
            read_preview(
                cur,
                operator=operator,
                business_day=day,
                first_processing_day=first,
                outside_sales=sales,
            )
        )
    statement, values = preview_statement(
        operator=operator,
        business_day=day,
        first_processing_day=first,
        outside_sales=sales,
        anomalies=[ANOMALY] if operator == 1 else [],
    )
    cur.execute(statement.replace(f'{OLD}."OPERATOR_', f'{NEW}."OPERATOR_'), values)
    return list(cur.fetchall())


def replay_paper(
    server: Cluster, database: str, schema: str, paper: Paper
) -> dict[str, list[str]]:
    """Each scenario on the stored rows, in a transaction that is always rolled back."""
    labels = {number: label for label, number in paper.numbers.items()}
    areas = {label: area for label, area, *_ in paper.customers}
    found: dict[str, list[str]] = {}
    with closing(server.connect(database)) as conn:
        for scenario, day, _, first, area, finished in paper.scenarios:
            with conn.cursor() as cur:
                # The outside queue opens only when nobody inside is left.
                _keep_only(
                    cur,
                    schema,
                    [
                        number
                        for number, label in labels.items()
                        if areas[label] == area
                    ],
                )
                if finished:
                    cur.execute(
                        f'UPDATE {schema}."OPERATOR_1" SET "UPDATED_TIME" = %s, '
                        '"LAST_TRANSACTION_TIME" = %s, "STATUS_CODE_DESCRIPTION" = %s '
                        'WHERE "NIK" = %s',
                        (day, day, PAPER_STATUS["completed"], paper.numbers[finished]),
                    )
                offered = _queue(
                    cur,
                    schema,
                    1,
                    date.fromisoformat(day),
                    first=bool(first),
                    sales=OutsideSales(10, 2, closed=False)
                    if area == "outside"
                    else None,
                )
            conn.rollback()
            found[scenario] = [labels[row[1]] for row in offered if row[0] is not None]
    return found


def queues_of(server: Cluster, database: str, schema: str) -> list[Any]:
    """Both operators' whole answers for both areas, with every reason to wait."""
    with closing(server.connect(database, readonly=True)) as conn, conn.cursor() as cur:
        today = datetime.now(WIB).date()
        return [
            _queue(cur, schema, operator, today, sales=sales)
            for operator in (1, 2)
            for sales in (None, OutsideSales(10, 2, closed=False))
        ]


# --- One synthetic day --------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    """One result of a run. As in TaskBot, only a sale has a delivery ID and a receipt."""

    operator: int
    number: int
    status: str
    finished: datetime
    report: str
    event: str | None = None

    @property
    def row(self) -> dict[str, Any]:
        operator = f"operator_0{self.operator}"
        return {
            "run_id": self.report,
            "operator_id": operator,
            "operator": operator,
            "nik": str(self.number),
            "nama_pengguna": "Synthetic Customer",
            "jenis_pengguna": "Rumah Tangga",
            "status": self.status,
            "started_at": (self.finished - timedelta(seconds=20)).isoformat(),
            "finished_at": self.finished.isoformat(),
            "error": "",
            "error_label": "",
            "reason": "",
        }


def one_day(now: datetime) -> list[Outcome]:
    base = now.replace(second=0, microsecond=0) - timedelta(minutes=40)
    last_month = base.replace(day=1, hour=23, minute=40) - timedelta(days=1)
    today, older = f"{base:%Y%m%d_%H%M%S}_beef", f"{last_month:%Y%m%d_%H%M%S}_beef"
    planned = (
        (1, 201, "completed", base, today),
        (1, 202, "skipped_max_kuota", base + timedelta(minutes=1), today),
        (1, 203, "skipped_out_of_stock", base + timedelta(minutes=2), today),
        (1, 301, "completed", base + timedelta(minutes=3), today),  # A new customer.
        (1, 204, "completed", base + timedelta(minutes=4), today),
        (1, 205, "error", base + timedelta(minutes=5), today),
        (1, 204, "completed", base + timedelta(minutes=14), today),
        (2, 207, "completed", base + timedelta(minutes=1), today),
        (
            2,
            209,
            "skipped_registration_request_limited",
            base + timedelta(minutes=2),
            today,
        ),
        (2, 208, "completed", last_month, older),  # Delivered late.
    )
    return [
        Outcome(
            operator,
            inside(index),
            status,
            finished,
            report,
            str(UUID(int=place)) if status == "completed" else None,
        )
        for place, (operator, index, status, finished, report) in enumerate(planned, 1)
    ]


def writer(
    server: Cluster,
    database: str,
    kind: type[OperatorDatabaseManager] = OperatorDatabaseManager,
) -> OperatorDatabaseManager:
    server.connect(
        database
    ).close()  # Proves the target before the application connects.
    config = DatabaseConfig(HOST, server.port, database, SUPERUSER, server.password)
    return kind(config, TARGETS)


def start(manager: OperatorDatabaseManager) -> None:
    """What TaskBot does before its first delivery, including the monthly reset."""
    manager.ensure_database_and_tables()
    connect: Callable[[], connection] = manager.open_connection
    with closing(connect()) as conn:
        manager.ensure_delivery_receipts(conn)


def deliver(manager: OperatorDatabaseManager, outcomes: Iterable[Outcome]) -> None:
    for outcome in outcomes:
        manager.sync_report_payloads(
            [outcome.row], source="rehearsal", delivery_id=outcome.event
        )


# --- The database as it would be today -----------------------------------------------------


def psql(
    server: Cluster, database: str, script: str, *args: str
) -> subprocess.CompletedProcess[str]:
    return server.run(
        "psql",
        database,
        "--no-psqlrc",
        "--set=ON_ERROR_STOP=1",
        *args,
        "--file=-",
        text=script,
    )


def require(done: subprocess.CompletedProcess[str]) -> None:
    if done.returncode:
        raise RehearsalFailed(
            f"{Path(done.args[0]).stem}: {done.stderr.strip()[-600:]}"
        )


def migrate(server: Cluster, database: str) -> None:
    """Migrations 004 and 006 to 012 with their rights. 005 only upgrades an older 004."""
    steps = {
        "004-taskbot-app.sql": "",
        "004-taskbot-app-grants.sql": f"taskbot_app.grant_access('{API}', '{SUPERUSER}')",
        "006-deduplication.sql": f"taskbot_app.grant_deduplication_access('{API}', '{SUPERUSER}')",
        "007-rekap-settlement.sql": f"taskbot_app.grant_rekap_settlement_access('{API}', '{SUPERUSER}')",
        "008-recovery-actions.sql": f"taskbot_app.grant_recovery_access('{API}', '{SUPERUSER}')",
        "009-recovery-correction.sql": f"taskbot_app.grant_correction_access('{API}', '{SUPERUSER}')",
        "010-customer-month-history.sql": f"public.taskbot_grant_month_history('{PREVIEW}', '{API}', '{SUPERUSER}')",
        "011-maintenance-jobs.sql": f"taskbot_app.grant_maintenance_access('{API}', '{SUPERUSER}')",
        "012-owner-action.sql": f"taskbot_app.grant_owner_action_access('{API}')",
    }
    for name, grant in steps.items():
        script = (MIGRATIONS / name).read_text(encoding="utf-8")
        require(
            psql(server, database, script + (f"\nSELECT {grant};" if grant else ""))
        )
    change(
        server,
        database,
        f'GRANT SELECT ON public."OPERATOR_1", public."OPERATOR_2" TO {PREVIEW}',
    )


FILLED = (
    '("NIK", "OPERATOR", "NAMA_KONSUMER", "KUOTA", "MAX_KUOTA", "STATUS_CODE", '
    '"STATUS_CODE_DESCRIPTION", "UPDATED_TIME", "CREATED_TIME", "LAST_TRANSACTION_TIME")'
)


def add_customers(server: Cluster, database: str, first: int, last: int) -> None:
    """Ordinary customers for each operator, three in ten of them outside Lowokwaru."""
    moment = "timestamp '2026-11-01 08:00' + g * interval '1 minute'"
    change(
        server,
        database,
        *(
            f"""
            INSERT INTO public."OPERATOR_{number}" {FILLED}
            SELECT CASE WHEN mod(g, 10) < 3 THEN {outside(0)} ELSE {inside(0)} END
                       + {number} * 1000000 + g,
                   'Fixture {number}', 'Example ' || g, mod(g, 5), 4, 200,
                   '{PAPER_STATUS["completed"]}', {moment}, {moment},
                   CASE WHEN mod(g, 5) > 0 THEN {moment} END
            FROM generate_series({first}, {last}) AS g
            """
            for number in (1, 2)
        ),
    )


def stored(
    number: int,
    name: str,
    status: str = "",
    *,
    operator: int = 1,
    quota: int = 0,
    updated: str = "2026-11-01 09:30:00",
    created: str = "2026-10-01 00:00:00.000001",
    sold: str | None = None,
) -> tuple[object, ...]:
    """One row for `FILLED`."""
    label = f"Fixture {operator}"
    return (number, label, name, quota, 4, 0, status, updated, created, sold)


def fill(server: Cluster, database: str, paper: Paper) -> None:
    """One row of everything that a copy can get wrong."""
    limit, sale = PAPER_STATUS["maximum quota"], PAPER_STATUS["completed"]
    fraction = "2026-11-01 09:30:00.123456"
    first = [
        stored(
            paper.numbers[label], label, PAPER_STATUS[was], updated=updated, sold=sold
        )
        for label, _, was, updated, sold in paper.customers
    ]
    first += [
        stored(inside(101), "Contoh \"kutip\", 'petik', \\ garis;\n\tbaris kedua é"),
        stored(inside(102), "", sale, quota=1, updated=fraction, sold=fraction),
        stored(OVERLAP, "Example both", quota=2, sold="2026-11-01 09:30:00"),
        stored(ANOMALY, "Example waits", limit),
        *(stored(inside(index), f"Day {index}") for index in range(201, 207)),
    ]
    second = [
        stored(OVERLAP, "Example Both", limit, operator=2, quota=1),
        *(
            stored(inside(index), f"Day {index}", operator=2, quota=1)
            for index in range(207, 210)
        ),
    ]
    with closing(server.connect(database)) as conn, conn, conn.cursor() as cur:
        for number, rows in ((1, first), (2, second)):
            cur.executemany(
                f'INSERT INTO public."OPERATOR_{number}" {FILLED} '
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                rows,
            )
        # Recording began before three full months, all of them at the limit for one customer.
        cur.execute(
            "UPDATE public.taskbot_month_recording SET started_at = now() - interval '5 months'"
        )
        cur.execute(
            """
            INSERT INTO public.taskbot_customer_months
                (customer_number, month_start, operator_table, limit_reached)
            SELECT %s, date_trunc('month', now() AT TIME ZONE 'Asia/Jakarta')
                       - make_interval(months => back), 'OPERATOR_1', true
            FROM generate_series(1, 3) AS back
            """,
            (ANOMALY,),
        )
        batch, run = str(UUID(int=901)), str(UUID(int=902))
        cur.execute(
            "INSERT INTO taskbot_app.operator (operator_id, display_name, legacy_table) VALUES "
            "('operator_01', 'Fixture 1', 'OPERATOR_1'), "
            "('operator_02', 'Fixture 2', 'OPERATOR_2')"
        )
        cur.execute(
            "INSERT INTO taskbot_app.operator_credential VALUES "
            "('operator_01', '\\x00ff10', '\\x0a0d00', 1, now())"
        )
        cur.execute(
            "INSERT INTO taskbot_app.customer_batch (batch_id, operator_id, idempotency_key, "
            "request_digest, status, total_count, pending_count) "
            "VALUES (%s, 'operator_01', 'rehearsal', %s, 'open', 3, 1)",
            (batch, bytes(range(32))),
        )
        cur.executemany(
            "INSERT INTO taskbot_app.batch_item "
            "(batch_id, position, customer_number, state, last_run_id) VALUES (%s, %s, %s, %s, %s)",
            [
                (batch, 1, str(inside(401)), "done", run),
                (batch, 2, str(inside(402)), "pending", None),
                (batch, 3, str(inside(403)), "held", run),
            ],
        )
        cur.execute(
            "INSERT INTO taskbot_app.run (run_id, operator_id, source, batch_id, "
            "idempotency_key, request_digest, status) "
            "VALUES (%s, 'operator_01', 'batch', %s, 'rehearsal', %s, 'needs_review')",
            (run, batch, bytes(32)),
        )
        cur.execute(
            "INSERT INTO taskbot_app.rekap_hold (run_id, customer_number, operator_id, "
            "batch_id, position, outcome) "
            "VALUES (%s, %s, 'operator_01', %s, 3, 'unverified_hold')",
            (run, str(inside(403)), batch),
        )


def build_today(server: Cluster, database: str, paper: Paper, login: str) -> None:
    """The operator tables, receipts, voids, rights and API tables that TaskBot has now."""
    server.create(database)
    manager = writer(server, database)
    start(manager)
    change(
        server,
        database,
        f"CREATE ROLE {API} LOGIN PASSWORD '{login}'",
        f"CREATE ROLE {PREVIEW} LOGIN PASSWORD '{login}'",
    )
    migrate(server, database)
    fill(server, database, paper)
    add_customers(server, database, 1, FEW)
    now = datetime.now(WIB).replace(microsecond=0)
    earlier, just = now - timedelta(days=35), now - timedelta(minutes=50)
    deliver(
        manager,
        [
            Outcome(1, VOIDED, "completed", just, "", str(UUID(int=801))),
            Outcome(2, inside(207), "completed", earlier, "", str(UUID(int=802))),
        ],
    )
    sale_void.void_sale(
        manager.open_connection, TARGETS.targets[0], str(UUID(int=801)), lambda _: True
    )
    start(manager)


# --- The steps -------------------------------------------------------------------------------


@dataclass
class Rehearsal:
    server: Cluster
    run: str
    folder: Path
    evidence: Evidence
    paper: Paper

    @property
    def dump(self) -> Path:
        return self.folder / "backup.dump"

    def name(self, purpose: str) -> str:
        return database_name(self.run, purpose)

    def restore(
        self, server: Cluster, database: str, archive: Path
    ) -> subprocess.CompletedProcess[str]:
        """All or nothing, into a database that must be empty."""
        return server.run(
            "pg_restore",
            database,
            "--exit-on-error",
            "--single-transaction",
            str(archive),
        )

    def backup(self, database: str, archive: Path) -> subprocess.CompletedProcess[str]:
        return self.server.run(
            "pg_dump", database, "--format=custom", "--file", str(archive)
        )

    def script(self, database: str, path: Path) -> subprocess.CompletedProcess[str]:
        return psql(self.server, database, path.read_text(encoding="utf-8"))

    def offered(self, server: Cluster, database: str, operator: int) -> list[int]:
        """The queue as TaskBot reads it, with its own read-only login."""
        server.connect(database).close()
        _, rows = capture_preview(
            host=HOST,
            port=server.port,
            database=database,
            user=PREVIEW,
            operator=operator,
        )
        return [row[1] for row in rows if row[0] is not None]


DATABASES = (
    "source",
    "restored",
    "broken",
    "refused",
    "control",
    "candidate",
    "undo_first",
    "undo_late",
    "old_backup",
    "copy_back",
    "stray",
    "large",
    *(f"timing_{place}" for place in range(RUNS)),
)


def database_name(run: str, purpose: str) -> str:
    """003 accepts only `taskbot_quota_test_db3_*`, so `refused` lacks that part."""
    middle = "" if purpose == "refused" else "db3_"
    return f"taskbot_quota_test_{middle}{run}_{purpose}"


def _test_database(run: str, part: int) -> str:
    return f"taskbot_quota_test_{run}{part}"


@contextmanager
def tracked_tests(
    server: Cluster, run: str, folder: Path, seen: Evidence
) -> Iterator[Callable[[], None]]:
    """Start every tracked queue test beside the other steps.

    Gives the function that waits for the results and checks them.
    """
    seed = server.create(
        "taskbot_phase1_seed"
    )  # The harness copies its databases from it.
    writer(server, seed).ensure_tables_exist()
    waiting: list[tuple[JobProcess, Path]] = []

    def finish() -> None:
        counts: Counter[str] = Counter()
        for process, report in waiting:
            counts["failed_parts"] += process.wait(900) != 0
            for suite in ElementTree.parse(report).getroot().iter("testsuite"):
                for name in ("tests", "failures", "errors", "skipped"):
                    counts[name] += int(suite.get(name, "0"))
        seen.check(
            "Every tracked queue test passes on the new server, with none skipped",
            counts["tests"] > 0 and counts["tests"] == counts.total(),
            files=sum(map(len, QUEUE_TESTS)),
            **counts,
        )

    with ExitStack() as parts:
        for part, files in enumerate(QUEUE_TESTS, start=1):
            profile, report = (
                folder / f"tests-{part}",
                folder / f"queue-tests-{part}.xml",
            )
            profile.mkdir()
            command = [sys.executable, "-m", "pytest", *files, "-q"]
            command += [f"--basetemp={profile / 'pytest'}", f"--junitxml={report}"]
            env = {
                **system_environment(),
                **dict.fromkeys(
                    ("APPDATA", "USERPROFILE", "TEMP", "TMP"), str(profile)
                ),
                "LOCALAPPDATA": str(folder / LOCAL),
                "PYTHON_DOTENV_DISABLED": "1",
                "PYTHONUTF8": "1",
                "PGUSER": SUPERUSER,
                "PGPASSWORD": server.password,
                "PILOT_DB_PASSWORD": server.password,
                "TASKBOT_QUOTA_TEST_DB": server.create(_test_database(run, part)),
            }
            log = parts.enter_context(report.with_suffix(".log").open("wb"))
            process = parts.enter_context(
                launch(command, cwd=PROJECT, env=env, log=log)
            )
            waiting.append((process, report))
        yield finish


def check_guards(here: Rehearsal) -> None:
    server, seen = here.server, here.evidence
    seen.refused(
        "The harness refuses the PC's own PostgreSQL port",
        lambda: require_free_port(OWN_SERVER_PORT),
    )
    seen.refused(
        "The harness refuses a port that is in use",
        lambda: require_free_port(server.port),
    )
    seen.refused(
        "The harness refuses a database that is not on its list",
        lambda: server.connect(f"taskbot_quota_test_db3_{here.run}_other"),
    )
    seen.refused(
        "The harness refuses a server with another identity",
        lambda: replace(server, system="1").connect(here.name("source")),
    )
    seen.refused(
        "The harness refuses a server with another data folder",
        lambda: replace(server, root=here.folder).connect(here.name("source")),
    )


def rehearse_backup(here: Rehearsal) -> None:
    server, seen, source = here.server, here.evidence, here.name("source")
    require(here.backup(source, here.dump))
    require(server.dump_roles(here.folder / "roles.sql"))
    before = rows_of(server, source)
    restored = server.create(here.name("restored"))
    require(here.restore(server, restored, here.dump))
    seen.facts["backup_bytes"] = here.dump.stat().st_size
    seen.facts["source_rows"] = {
        table: rows.total() for table, rows in before.items() if rows
    }
    seen.check(
        "The restored database has every row of every table",
        differences(before, rows_of(server, restored)) == {},
        tables=len(before),
        rows=sum(rows.total() for rows in before.values()),
    )
    seen.check(
        "The restored schema and rights match byte for byte",
        schema_of(server, source) == schema_of(server, restored),
    )
    seen.check(
        "TaskBot's read-only login gets the same queues from the restored database",
        all(
            here.offered(server, source, operator)
            == here.offered(server, restored, operator)
            for operator in (1, 2)
        ),
        first=len(here.offered(server, restored, 1)),
        second=len(here.offered(server, restored, 2)),
    )
    seen.check(
        "The six tracked queues come out of the restored database",
        replay_paper(server, restored, OLD, here.paper) == here.paper.queues,
        queues={name: "".join(found) for name, found in here.paper.queues.items()},
    )
    access = (
        "SELECT COALESCE(datacl::text, '') FROM pg_database "
        "WHERE datname = current_database()"
    )
    seen.check(
        "A restore leaves out the rights on the database itself, until 004's grant runs again",
        API in value(server, source, access) and not value(server, restored, access),
    )
    change(server, restored, f"SELECT taskbot_app.grant_access('{API}', '{SUPERUSER}')")
    seen.check(
        "After that grant the database rights match too",
        value(server, source, access) == value(server, restored, access),
    )


def reject_bad_backups(here: Rehearsal) -> None:
    server, seen = here.server, here.evidence
    whole = here.dump.read_bytes()
    cut = here.folder / "cut.dump"
    cut.write_bytes(whole[:-2000])
    listed = server.read_archive("--list", str(cut)).returncode
    read = server.read_archive(f"--file={os.devnull}", str(cut)).returncode
    seen.check(
        "`pg_restore --list` accepts a backup whose end is missing",
        listed == 0,
        exit_code=listed,
    )
    seen.check(
        "Reading the whole archive finds the cut, without a database",
        read != 0
        and server.read_archive(f"--file={os.devnull}", str(here.dump)).returncode == 0,
        exit_code=read,
    )
    broken = server.create(here.name("broken"))
    failed = here.restore(server, broken, cut)
    seen.check(
        "Restoring the cut backup fails and leaves an empty database",
        failed.returncode != 0
        and not any(name != "sequences" for name in rows_of(server, broken)),
    )
    restored = here.name("restored")
    before = rows_of(server, restored)
    again = here.restore(server, restored, here.dump)
    seen.check(
        "A restore into a database that has tables fails and changes nothing",
        again.returncode != 0 and differences(before, rows_of(server, restored)) == {},
    )
    damage = {
        "one changed quota": (
            f'UPDATE public."OPERATOR_1" SET "KUOTA" = "KUOTA" + 1 WHERE "NIK" = {OVERLAP}',
            {"public.OPERATOR_1": 2},
        ),
        "one lost receipt": (
            f"DELETE FROM public.taskbot_quota_receipts WHERE event_id = '{UUID(int=802)}'",
            {"public.taskbot_quota_receipts": 1},
        ),
        "one microsecond": (
            'UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = "UPDATED_TIME" + '
            + f"interval '1 microsecond' WHERE \"NIK\" = {inside(102)}",
            {"public.OPERATOR_1": 2},
        ),
    }
    for name, (statement, expected) in damage.items():
        with closing(server.connect(restored)) as conn, conn.cursor() as cur:
            cur.execute(statement)
            found = differences(before, snapshot(conn))
            conn.rollback()
        seen.check(f"The comparison finds {name}", found == expected, found=found)


def restore_on_a_new_server(here: Rehearsal, programs: Path, port: int) -> None:
    """The case of a lost PC: nothing exists there but PostgreSQL itself."""
    seen = here.evidence
    database = here.name("restored")
    with disposable_cluster(
        here.folder / "second-server",
        programs,
        port=port,
        label="taskbot_restore_rehearsal",
        databases=frozenset({database}),
        # `roles.sql` also sets the superuser's password to the first server's.
        password=here.server.password,
        log=here.folder / "second-server.log",
    ) as second:
        seen.refused(
            "The harness refuses the first server's identity on the second",
            lambda: replace(second, port=here.server.port).admin(),
        )
        second.create(database)
        failed = here.restore(second, database, here.dump)
        unknown = re.search(
            r'role "taskbot_rehearsal_\w+" does not exist', failed.stderr
        )
        seen.check(
            "On a new server the backup alone fails, because it does not hold the logins",
            failed.returncode != 0 and unknown is not None,
        )
        second.load_roles(here.folder / "roles.sql")
        require(here.restore(second, database, here.dump))
        source = here.name("source")
        seen.check(
            "With the separate logins file every row, right and object is there",
            differences(rows_of(here.server, source), rows_of(second, database)) == {}
            and schema_of(here.server, source) == schema_of(second, database),
        )
        seen.check(
            "TaskBot's read-only login works on the new server with its old password",
            here.offered(second, database, 1) == here.offered(here.server, source, 1),
        )


def rehearse_adoption(here: Rehearsal) -> None:
    server, seen = here.server, here.evidence
    source, candidate = here.name("source"), here.name("candidate")
    refused = server.create(here.name("refused"), source)
    before = rows_of(server, refused)
    seen.check(
        "Migration 003 refuses a database outside its own list and changes nothing",
        here.script(refused, ADOPT).returncode != 0
        and differences(before, rows_of(server, refused)) == {},
    )
    server.create(candidate)
    require(here.restore(server, candidate, here.dump))
    require(here.script(candidate, ADOPT))
    after = rows_of(server, candidate)
    original = {name: rows for name, rows in after.items() if not name.startswith(NEW)}
    seen.check(
        "The copy leaves every existing table as it was",
        differences(rows_of(server, source), original) == {},
    )
    seen.check(
        "Both operators' 14 columns read the same from the copy",
        operator_rows(server, candidate, OLD) == operator_rows(server, candidate, NEW),
        rows=[rows.total() for rows in operator_rows(server, candidate, NEW)],
    )
    seen.check(
        "The customer of both operators has no owner in the copy and waits for review",
        value(
            server,
            candidate,
            "SELECT ARRAY(SELECT customer_number FROM taskbot_db3.ownership_overlaps)",
        )
        == [OVERLAP]
        and not value(
            server,
            candidate,
            "SELECT count(*) FROM taskbot_db3.customer_assignment WHERE customer_number = %s",
            OVERLAP,
        ),
    )
    seen.check(
        "The six tracked queues come out of the copy",
        replay_paper(server, candidate, NEW, here.paper) == here.paper.queues,
    )
    seen.check(
        "Today's queues and reasons match in the old tables and the copy",
        queues_of(server, candidate, OLD) == queues_of(server, candidate, NEW),
        rows=[len(rows) for rows in queues_of(server, candidate, NEW)],
    )
    seen.check(
        "A second copy is refused and changes nothing",
        here.script(candidate, ADOPT).returncode != 0
        and differences(after, rows_of(server, candidate)) == {},
    )


def undo_before_the_first_write(here: Rehearsal) -> None:
    server, seen, source = here.server, here.evidence, here.name("source")
    database = server.create(here.name("undo_first"), here.name("candidate"))
    change(server, database, "CREATE TABLE taskbot_db3.unrelated (note text)")
    before = rows_of(server, database)
    seen.check(
        "The undo stops at an object that it does not know and changes nothing",
        here.script(database, UNDO).returncode != 0
        and differences(before, rows_of(server, database)) == {},
    )
    change(server, database, "DROP TABLE taskbot_db3.unrelated")
    require(here.script(database, UNDO))
    seen.check(
        "Before the first write the undo gives back every row, right and object",
        differences(rows_of(server, source), rows_of(server, database)) == {}
        and schema_of(server, source) == schema_of(server, database),
    )


FINGERPRINT = " || ".join(
    f"(SELECT md5(COALESCE(string_agg(t::text, E'\\n' ORDER BY \"NIK\"), '')) "
    f'FROM public."OPERATOR_{number}" AS t)'
    for number in (1, 2)
)


def fingerprint(server: Cluster, database: str) -> str:
    """Changes with any change to the old tables."""
    return str(value(server, database, f"SELECT {FINGERPRINT}"))


class FailsBeforeCommit(NormalizedOperatorDatabaseManager):
    def _record_delivered_outcome(self, *args: Any, **kwargs: Any) -> None:
        super()._record_delivered_outcome(*args, **kwargs)
        raise RuntimeError("synthetic failure after every write")


WAITING = f"WHERE customer_number = '{inside(402)}'"


def sell_for_a_day(here: Rehearsal, outcomes: list[Outcome]) -> str:
    """The same day through both writers. Returns the old tables' fingerprint."""
    server, seen = here.server, here.evidence
    control = server.create(here.name("control"), here.name("source"))
    candidate = here.name("candidate")
    before = fingerprint(server, candidate)
    today = writer(server, control)
    normalized = writer(server, candidate, NormalizedOperatorDatabaseManager)
    for manager in (today, normalized):
        start(manager)
        deliver(manager, outcomes)
    for database in (control, candidate):  # A batch run also ended that day.
        change(
            server,
            database,
            "UPDATE taskbot_app.batch_item SET state = 'done' " + WAITING,
        )
    seen.check(
        "After one day both writers hold the same 14 columns for both operators",
        operator_rows(server, control, OLD) == operator_rows(server, candidate, NEW),
    )
    shared = ("public.taskbot_quota_receipts", "public.taskbot_customer_months")
    left, right = (
        rows_of(server, database, apart=True) for database in (control, candidate)
    )
    sales = sum(outcome.event is not None for outcome in outcomes)
    seen.check(
        "After one day both have the same receipts and monthly history",
        all(left[table] == right[table] for table in shared),
        sales=sales,
        receipts=left[shared[0]].total(),
    )
    seen.check(
        "The normalized writer never touches the old tables",
        before == fingerprint(server, candidate),
    )
    held = {database: rows_of(server, database) for database in (control, candidate)}
    sold = [outcome for outcome in outcomes if outcome.event]
    for _ in range(2):
        deliver(today, sold)
        deliver(normalized, sold)
    seen.check(
        "Delivering every sale twice more changes nothing in either",
        all(
            differences(rows, rows_of(server, name)) == {}
            for name, rows in held.items()
        ),
    )
    late = replace(sold[0], number=inside(206), event=str(UUID(int=50)))
    seen.refused(
        "A failure before the commit stops the normalized delivery",
        lambda: deliver(writer(server, candidate, FailsBeforeCommit), [late]),
        RuntimeError,
    )
    for name, number in (
        ("another operator's", inside(207)),
        ("an unresolved", OVERLAP),
    ):
        seen.refused(
            f"The normalized writer refuses a confirmed sale to {name} customer",
            lambda number=number: deliver(  # type: ignore[misc]  # bound per pass
                normalized, [replace(late, number=number)]
            ),
            ValueError,
        )
    seen.check(
        "None of these three left a trace",
        differences(held[candidate], rows_of(server, candidate)) == {},
    )
    return before


def read_after_adoption(here: Rehearsal, outcomes: list[Outcome]) -> None:
    """What still reads the old tables. These are reasons not to adopt yet."""
    server, seen = here.server, here.evidence
    control, candidate = here.name("control"), here.name("candidate")
    served = {
        outcome.number
        for outcome in outcomes
        if outcome.operator == 1 and outcome.status != "error"
    }
    again = {
        name: served.intersection(here.offered(server, name, 1))
        for name in (control, candidate)
    }
    seen.check(
        "With the normalized writer TaskBot's queue offers today's customers again",
        not again[control] and len(again[candidate]) >= 4,
        with_the_old_writer=len(again[control]),
        with_the_normalized_writer=len(again[candidate]),
    )
    months = (
        "SELECT ARRAY[count(*) FILTER (WHERE max_quota_hit), sum(confirmed_sales)] "
        "FROM taskbot_db3.customer_month"
    )
    limits = sum(outcome.status == "skipped_max_kuota" for outcome in outcomes)
    sales = sum(outcome.event is not None for outcome in outcomes)
    seen.check(
        "`customer_month` counts the sales but misses a limit, which has no receipt",
        value(server, candidate, months) == [0, sales] and limits > 0,
        limits_in_the_day=limits,
    )


def quota_total(server: Cluster, database: str) -> int:
    total = value(
        server,
        database,
        'SELECT (SELECT sum("KUOTA") FROM public."OPERATOR_1") '
        '+ (SELECT sum("KUOTA") FROM public."OPERATOR_2")',
    )
    return int(total)


def undo_after_the_first_write(here: Rehearsal, outcomes: list[Outcome]) -> None:
    server, seen, control = here.server, here.evidence, here.name("control")
    database = server.create(here.name("undo_late"), here.name("candidate"))
    accepted = here.script(database, UNDO).returncode
    today = writer(server, database)
    start(today)
    expected = rows_of(server, control, apart=True)
    found = differences(expected, rows_of(server, database, apart=True))
    missing = quota_total(server, control) - quota_total(server, database)
    seen.check(
        "The undo alone runs after a day of sales and loses their quota, but not their receipts",
        accepted == 0
        and missing > 0
        and set(found) == {"public.OPERATOR_1", "public.OPERATOR_2"},
        quota_missing=missing,
        rows_that_differ=found,
    )
    deliver(today, [outcome for outcome in outcomes if outcome.event])
    seen.check(
        "Delivering those sales again does not repair it: their receipts say they are done",
        missing == quota_total(server, control) - quota_total(server, database),
    )


def restore_the_old_backup(here: Rehearsal, outcomes: list[Outcome]) -> None:
    """The backup from before the adoption, then the day's own reports."""
    server, seen, control = here.server, here.evidence, here.name("control")
    database = server.create(here.name("old_backup"))
    require(here.restore(server, database, here.dump))
    manager = writer(server, database)
    start(manager)
    sales = sum(outcome.event is not None for outcome in outcomes)
    receipts = "SELECT count(*) FROM public.taskbot_quota_receipts"
    seen.check(
        "The old backup misses every sale since it was made, with its receipt",
        value(server, control, receipts) - value(server, database, receipts) == sales
        and quota_total(server, control) > quota_total(server, database),
        sales=sales,
    )
    states = [
        value(server, name, "SELECT state FROM taskbot_app.batch_item " + WAITING)
        for name in (control, database)
    ]
    seen.check(
        "The old backup puts a batch customer who was finished since back in line",
        states == ["done", "pending"],
    )
    reports: dict[Path, list[Outcome]] = {}
    for outcome in outcomes:
        folder = (
            here.folder / "reports" / outcome.report / f"operator_0{outcome.operator}"
        )
        reports.setdefault(folder, []).append(outcome)
    for folder, rows in reports.items():
        folder.mkdir(parents=True)
        text = "".join(json.dumps(outcome.row) + "\n" for outcome in rows)
        (folder / "items.jsonl").write_text(text, encoding="utf-8")
        summary = {
            "run_id": folder.parent.name,
            "operator_id": folder.name,
            "counts": {},
        }
        (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    counts: Counter[str] = Counter()
    for _ in range(2):  # The second time must find nothing new.
        for folder in reports:
            result = sync_saved_report(manager, folder / "items.jsonl")
            counts["added"] += result.sales_added
            counts["held"] += result.held
    seen.check(
        "`sync-report` brings both operators' rows back from the reports, once",
        operator_rows(server, control, OLD) == operator_rows(server, database, OLD)
        and counts["added"] == sales,
        reports=len(reports),
        **counts,
    )
    seen.check(
        "The receipts of those sales stay lost",
        value(server, control, receipts) - value(server, database, receipts) == sales,
        receipts_missing=sales,
    )


_COLUMNS = ", ".join(f'"{name}"' for name in COLUMN_NAMES)
_CHANGES = ", ".join(
    f'"{name}" = EXCLUDED."{name}"' for name in COLUMN_NAMES if name != "NIK"
)
_EITHER_SIDE = " UNION ALL ".join(
    f'(SELECT {_COLUMNS} FROM {left}."OPERATOR_{number}" EXCEPT ALL '
    f'SELECT {_COLUMNS} FROM {right}."OPERATOR_{number}")'
    for number in (1, 2)
    for left, right in ((OLD, NEW), (NEW, OLD))
)
# Rehearsal only, like 003 itself. An adoption needs a reviewed migration of its own.
COPY_BACK = f"""
BEGIN;
SET LOCAL search_path = pg_catalog;
SELECT set_config('rehearsal.before', :'before', true);
LOCK TABLE public."OPERATOR_1", public."OPERATOR_2", taskbot_db3.operator_customer_state
    IN ACCESS EXCLUSIVE MODE;
DO $before$ BEGIN
    IF ({FINGERPRINT}) IS DISTINCT FROM current_setting('rehearsal.before') THEN
        RAISE EXCEPTION 'Something wrote to the old tables after the copy.';
    END IF;
END $before$;
{
    "".join(
        f'INSERT INTO public."OPERATOR_{number}" ({_COLUMNS}) SELECT {_COLUMNS} '
        f'FROM taskbot_db3."OPERATOR_{number}" ON CONFLICT ("NIK") DO UPDATE SET {_CHANGES};'
        for number in (1, 2)
    )
}
DO $after$ BEGIN
    IF EXISTS ({_EITHER_SIDE}) THEN
        RAISE EXCEPTION 'The old tables do not match the copy.';
    END IF;
END $after$;
COMMIT;
"""


def copy_back_then_undo(
    here: Rehearsal, outcomes: list[Outcome], old_tables: str
) -> None:
    server, seen = here.server, here.evidence
    source, control = here.name("source"), here.name("control")
    before = f"--set=before={old_tables}"
    stray = server.create(here.name("stray"), here.name("candidate"))
    extra = replace(outcomes[0], number=inside(206), event=str(UUID(int=60)))
    deliver(writer(server, stray), [extra])
    held = rows_of(server, stray)
    seen.check(
        "The copy back refuses when the old writer also sold meanwhile, and changes nothing",
        psql(server, stray, COPY_BACK, before).returncode != 0
        and differences(held, rows_of(server, stray)) == {},
    )
    database = server.create(here.name("copy_back"), here.name("candidate"))
    held = rows_of(server, database)
    fault = COPY_BACK.replace("COMMIT;", "SELECT 1 / 0;\nCOMMIT;")
    seen.check(
        "A failure just before its commit changes nothing",
        psql(server, database, fault, before).returncode != 0
        and differences(held, rows_of(server, database)) == {},
    )
    require(psql(server, database, COPY_BACK, before))
    require(here.script(database, UNDO))
    seen.check(
        "Copy back and then undo equals a database that never adopted, sales included",
        differences(
            rows_of(server, control, apart=True), rows_of(server, database, apart=True)
        )
        == {}
        and schema_of(server, source) == schema_of(server, database),
    )
    managers = [writer(server, name) for name in (control, database)]
    sold = [outcome for outcome in outcomes if outcome.event]
    for manager in managers:
        start(manager)
        deliver(manager, [*sold, extra])
    seen.check(
        "TaskBot goes on there: old deliveries stay counted once and the next sale lands",
        differences(
            rows_of(server, control, apart=True), rows_of(server, database, apart=True)
        )
        == {}
        and value(
            server,
            database,
            'SELECT "KUOTA" FROM public."OPERATOR_1" WHERE "NIK" = %s',
            extra.number,
        )
        == 1
        and here.offered(server, control, 1) == here.offered(server, database, 1),
    )


def time_every_step(here: Rehearsal, customers: int) -> None:
    """Alone on the server, with as many customers per operator as the owner named."""
    server, seen, large = here.server, here.evidence, here.name("large")
    server.create(large, here.name("source"))
    add_customers(server, large, FEW + 1, customers)
    start, archive = rows_of(server, large), here.folder / "timing.dump"
    same = True
    for place in range(RUNS):
        with seen.timed("backup"):
            require(here.backup(large, archive))
        database = server.create(here.name(f"timing_{place}"))
        with seen.timed("restore"):
            require(here.restore(server, database, archive))
        before = f"--set=before={fingerprint(server, database)}"
        with seen.timed("adopt"):
            require(here.script(database, ADOPT))
        with seen.timed("copy_back"):
            require(psql(server, database, COPY_BACK, before))
        with seen.timed("undo"):
            require(here.script(database, UNDO))
        same = same and differences(start, rows_of(server, database)) == {}
    seen.facts["timed_backup_bytes"] = archive.stat().st_size
    seen.check(
        "At full size every run of all five steps ends with the rows it began with",
        same,
        runs=RUNS,
        rows=sum(rows.total() for rows in start.values()),
    )


# --- The whole rehearsal ------------------------------------------------------------------


def rehearse(
    folder: Path, programs: Path, customers: int, port: int, seen: Evidence
) -> None:
    now = datetime.now().astimezone()
    if now.utcoffset() != timedelta(hours=7):
        raise SystemExit("TaskBot stores the PC's local time. Run this on a PC in WIB.")
    if not (now.hour >= 1 and (now.hour, now.minute) < (23, 40)):
        raise SystemExit(
            "Start between 01:00 and 23:40: the day must not end meanwhile."
        )
    run, password, login = token_hex(4), token_hex(24), token_hex(24)
    paper = read_paper()
    names = {database_name(run, purpose) for purpose in DATABASES}
    names |= {_test_database(run, part) for part in range(1, len(QUEUE_TESTS) + 1)}
    passfile = folder / "pgpass.txt"
    with disposable_cluster(
        folder / LOCAL / "TaskBot" / "phase1-pg18",
        programs,
        port=55432,
        label="taskbot_phase1",  # Migration 003 and the normalized writer ask for it.
        databases=frozenset({*names, "taskbot_phase1_seed"}),
        password=password,
        log=folder / "server.log",
    ) as server:
        here = Rehearsal(server, run, folder, seen, paper)
        seen.facts["postgresql"] = server.version()
        source = here.name("source")
        passfile.write_text(
            "".join(
                f"{HOST}:{one}:*:{PREVIEW}:{login}\n" for one in (server.port, port)
            ),
            encoding="ascii",
        )
        os.environ["PGPASSFILE"] = str(passfile)
        try:
            with tracked_tests(server, run, folder, seen) as finish:
                build_today(server, source, paper, login)
                check_guards(here)
                seen.check(
                    "The six tracked queues come out of today's tables",
                    replay_paper(server, source, OLD, paper) == paper.queues,
                )
                rehearse_backup(here)
                reject_bad_backups(here)
                rehearse_adoption(here)
                undo_before_the_first_write(here)
                outcomes = one_day(now)
                old_tables = sell_for_a_day(here, outcomes)
                read_after_adoption(here, outcomes)
                undo_after_the_first_write(here, outcomes)
                restore_the_old_backup(here, outcomes)
                copy_back_then_undo(here, outcomes, old_tables)
                restore_on_a_new_server(here, programs, port)
                finish()
            time_every_step(here, customers)
        finally:
            os.environ.pop("PGPASSFILE", None)
            passfile.unlink()


def _revision() -> dict[str, object]:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=PROJECT, capture_output=True, text=True, check=True
        ).stdout.strip()

    return {"commit": git("rev-parse", "HEAD"), "clean": not git("status", "--short")}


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
    parser.add_argument(
        "--customers",
        type=int,
        default=10_000,
        help="Customers per operator while timing",
    )
    parser.add_argument(
        "--second-port", type=int, default=55433, help="For the new, empty server"
    )
    args = parser.parse_args()
    folder: Path = args.folder.resolve()
    folder.mkdir(parents=True)
    for name in [name for name in os.environ if name.upper().startswith("PG")]:
        del os.environ[name]
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["LOCALAPPDATA"] = str(folder / "profile")  # TaskBot's quota journals.
    logger.remove()
    seen = Evidence()
    seen.facts |= {
        **_revision(),
        "python": sys.version.split()[0],
        "psycopg2": re.split(r"\s", psycopg2.__version__)[0],
        "timed_customers_per_operator": args.customers,
    }
    try:
        rehearse(
            folder, args.postgres.resolve(), args.customers, args.second_port, seen
        )
    finally:
        # Synthetic or not, a backup has no use after the run.
        for name in ("backup.dump", "cut.dump", "timing.dump", "roles.sql"):
            (folder / name).unlink(missing_ok=True)
        used = [folder / name for name in (LOCAL, "profile", "reports")]
        for path in (*used, *folder.glob("tests-*")):
            shutil.rmtree(path, ignore_errors=True)
        summary = json.dumps(seen.summary(), indent=2, default=str)
        (folder / "summary.json").write_text(summary + "\n", encoding="utf-8")
    print(f"{len(seen.claims)} claims hold. Evidence: {folder / 'summary.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
