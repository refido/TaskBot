"""Three sales that PostgreSQL could not take, delivered later, and then delivered again.

The database refuses every write while three sales are made, so the real journal holds
three events in the order of the sales. Four recoveries follow, each a process of its own:

1. `blocked`: PostgreSQL refuses only the second customer. Nothing may overtake that sale.
2. `restart`: the refusal is gone, and the rest is delivered in order.
3. `again`: there is nothing left to do.
4. `replayed`: the journal file from before the first delivery is put back, byte for byte,
   as after a crash that lost every acknowledgement. No quota may count twice.

`sold` makes the sales in Firefox at the dummy shop. `seeded` writes them through the
journal's own API, without a browser. The verdict comes only from `independent_check.py`.
Both refusals are PostgreSQL settings: no function of TaskBot is replaced for them.
"""

import argparse
import json
import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Thread

import raw_witness
from isolation import (
    MAINTENANCE,
    PROJECT,
    check_dotenv,
    child_environment,
    connect,
    database_name,
    disposable_database,
    run_child,
)
from psycopg2 import sql
from shop import DummyShop

CASES = ("sold", "seeded")
# Neither ascending nor descending, so no other column can give this order by accident.
CUSTOMERS = {
    "middle": "3573050101000106",
    "highest": "3573050101000107",
    "lowest": "3573050101000105",
}
ORDER = list(CUSTOMERS.values())
TIMES = (
    "2026-11-23T12:00:01+07:00",
    "2026-11-23T12:00:02+07:00",
    "2026-11-23T12:00:00+07:00",
)
REFUSED = ORDER[1]


@contextmanager
def changed(
    cluster: Path, password: str, database: str, on: str, make: str, undo: str
) -> Iterator[None]:
    """One PostgreSQL setting of the disposable database, for the length of one step."""
    name = sql.Identifier(database_name(database))  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
    with closing(connect(cluster, on, password)) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute(sql.SQL(make).format(database=name))  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
            try:
                yield
            finally:
                cur.execute(sql.SQL(undo).format(database=name))  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations


def exercise(
    cluster: Path, artifact: Path, case: str, password: str, shop: DummyShop
) -> None:
    journal, reports = artifact / "recovery-journal", artifact / "output"

    def run(name: str, step: str) -> int:
        scratch = artifact / name
        scratch.mkdir()
        reports.mkdir()
        env = child_environment(
            scratch, cluster, shop.origin, database, "direct", password
        )
        env.update(
            PILOT_RECOVERY_STEP=step,
            NIK_1=",".join(ORDER),
            HARNESS_SEED_SALES=json.dumps(list(zip(ORDER, TIMES, strict=True))),
        )
        entry = str(Path(__file__).with_name("entry.py"))
        command = [sys.executable, "-I", "-B", entry, str(cluster), str(reports)]
        try:
            return witness.step(
                name, lambda: run_child(command, scratch, env, scratch / "process.log")
            )
        finally:
            reports.rename(scratch / "reports")

    with (
        disposable_database(
            cluster, password, "direct", accounts=(tuple(sorted(ORDER)),)
        ) as database,
        raw_witness.RawWitness(
            artifact / "raw",
            cluster,
            database,
            password,
            shop,
            journal,
            customers=ORDER,
            sold_in="shop" if case == "sold" else "journal",
        ) as witness,
    ):
        with changed(
            cluster,
            password,
            database,
            MAINTENANCE,
            "ALTER DATABASE {database} SET default_transaction_read_only = on",
            "ALTER DATABASE {database} RESET default_transaction_read_only",
        ):
            code = run(case, "sell" if case == "sold" else "seed")
        if code:
            raise AssertionError(f"The sales ended with exit {code}")
        (undelivered,) = journal.glob("*/pending.sqlite3")
        kept = artifact / "undelivered.sqlite3"
        shutil.copyfile(undelivered, kept)
        with changed(
            cluster,
            password,
            database,
            database,
            'ALTER TABLE public."OPERATOR_1" ADD CONSTRAINT harness_refusal '
            f'CHECK ("NIK" <> {REFUSED}) NOT VALID',
            'ALTER TABLE public."OPERATOR_1" DROP CONSTRAINT harness_refusal',
        ):
            run("blocked", "drain")
        run("restart", "drain")
        run("again", "drain")
        shutil.copyfile(kept, undelivered)
        run("replayed", "drain")


def check(artifact: Path) -> None:
    """The verdict, and that this case really made the situations it is meant for."""
    story = raw_witness.judge(artifact / "raw")
    seen = [(step["delivered"], step["repeated"], step["left"]) for step in story]
    if seen != [
        ([], 0, ORDER),
        (ORDER[:1], 0, ORDER[1:]),
        (ORDER[1:], 0, []),
        ([], 0, []),
        ([], 3, []),
    ]:
        raise AssertionError(f"The case did not make its situations: {seen}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    if os.name != "nt" or os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        parser.error("Run via the isolated harness launcher")
    check_dotenv(PROJECT)
    cluster = (Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "phase1-pg18").resolve(
        strict=True
    )
    artifact = args.artifact.resolve()
    if not artifact.is_relative_to(cluster / "verification"):
        parser.error("Use a fresh path within local verification")
    artifact.mkdir()
    with DummyShop(0, customers=CUSTOMERS) as shop:
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(
                cluster, artifact, args.case, os.environ.pop("PILOT_DB_PASSWORD"), shop
            )
        finally:
            shop.shutdown()
            thread.join()
    check(artifact)
    print(f"PASS {args.case}: {artifact}")


if __name__ == "__main__":
    main()
