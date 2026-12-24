"""The three-month rule with the real API, supervisor, worker and browser (DEC-097).

One customer reached the limit in the last three full months and must not be offered. The
worker sells to one other customer and meets the limit at another, which it records. Then
the owner's return over HTTP puts the first one back in the queue.
"""

from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from database_cases import preview
from evidence import database_snapshot, dump
from isolation import connect, database_name
from recovery_runner import read_ledger
from worker_shop import OPERATORS, QUEUES, WorkerShop

MONTH_RULE = "db_anomaly"
SALE, LIMIT = QUEUES[0]
HELD = QUEUES[1][0]
SEED = (SALE, LIMIT, HELD)
# The harness runs the worker on a fixed clock, 23 November 2026 (entry.py).
WORKER_MONTH = "2026-11-01"


def month_rule_case(
    cluster: Path,
    scratch: Path,
    env: dict[str, str],
    admin: str,
    name: str,
    reader: str,
    reader_password: str,
    shop: WorkerShop,
    http: Callable[..., Any],
    process: Callable[..., Any],
    wait_for: Callable[..., Any],
    wait_exit: Callable[..., None],
) -> None:
    from src.database.customer_anomalies import REVIEW_REASON

    def queue() -> dict[str, tuple[int | None, str]]:
        rows = preview(name, reader, reader_password)
        return {str(nik): (position, why) for position, nik, _, why in rows}

    def months() -> dict[tuple[str, str], tuple[bool, bool]]:
        with (
            closing(connect(cluster, database_name(name), admin)) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                "SELECT customer_number::text, month_start::text, limit_reached, "
                "sale_without_receipt FROM public.taskbot_customer_months"
            )
            return {(row[0], row[1]): (row[2], row[3]) for row in cur.fetchall()}

    before = queue()
    dump(scratch / "queue-before.json", before)
    if [before[number][0] for number in SEED] != [1, 2, None] or before[HELD][
        1
    ] != REVIEW_REASON:
        raise AssertionError("The held customer is still in the queue")
    seeded = months()
    if [number for number, _ in seeded] != [HELD] * 3:
        raise AssertionError("Unexpected seeded history")

    run = http(
        "POST",
        f"/operators/{OPERATORS[0]}/runs",
        body={"source": "database_queue"},
        status=202,
        **{"Idempotency-Key": "month-rule-run"},
    )
    path = "/runs/" + run["run_id"]
    reports = scratch / "reports"
    with process(
        "entry.py", scratch, env, cluster, reports, "supervisor", log="worker.log"
    ):
        run = wait_for(
            lambda: http("GET", path),
            lambda row: row["status"] not in {"queued", "running"},
            "terminal month-rule run",
        )
        dump(scratch / "run.json", run)
        wait_exit(scratch / "worker.log", 0)
    ledger = read_ledger(shop, False)
    dump(scratch / "ledger.json", ledger)
    dump(scratch / "final-db.json", database_snapshot(cluster, name, admin))
    looked_up = [label for _, action, label in ledger["events"] if action == "lookup"]
    if (looked_up, ledger["receipts"]) != (
        ["sale", "quota"],
        [[OPERATORS[0], "sale"]],
    ):
        raise AssertionError("The shop saw the held customer or missed another")
    # The sale has its receipt, so only the limit is new in the history.
    after = months()
    dump(scratch / "months.json", [[*key, *value] for key, value in after.items()])
    if after != {**seeded, (LIMIT, WORKER_MONTH): (True, False)}:
        raise AssertionError("The worker did not record the customer at the limit")

    reviews = f"/operators/{OPERATORS[0]}/anomalies"
    listed = http("GET", reviews)
    dump(scratch / "review-list.json", listed)
    (row,) = listed["rows"]
    if (listed["recording"], listed["total"], row["nik"], row["month_count"]) != (
        "active",
        1,
        HELD,
        3,
    ):
        raise AssertionError("The review list differs from the seeded history")
    decision = http(
        "POST",
        f"{reviews}/{row['review_id']}/return",
        body={"decision": "return_to_queue", "source": "api"},
        **{"If-Match": row["fingerprint"]},
    )
    dump(scratch / "review-return.json", decision)
    if http("GET", reviews)["total"] != 0 or queue()[HELD][0] is None:
        raise AssertionError("The returned customer is not back in the queue")
