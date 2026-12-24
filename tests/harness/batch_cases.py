"""Named batches of two operators through run-all, the supervisor and a two-account shop."""

from collections.abc import Callable
from pathlib import Path
from threading import Barrier
from typing import Any

from evidence import database_snapshot, dump, read_journal
from recovery_runner import read_ledger
from worker_shop import OPERATORS, QUEUES, WorkerShop

BATCH_CASES = ("batches_parallel", "batches_isolated")
SALE, SPARE = QUEUES[0]
OTHER = QUEUES[1][0]


def parallel_batches(
    cluster: Path,
    scratch: Path,
    env: dict[str, str],
    admin: str,
    name: str,
    case: str,
    shop: WorkerShop,
    http: Callable[..., Any],
    process: Callable[..., Any],
    wait_for: Callable[..., Any],
    wait_exit: Callable[..., None],
) -> None:
    """`batches_parallel`: neither customer page is served until both operators ask for one.

    `batches_isolated`: operator_02 cannot log in; operator_01 must still finish.
    """
    parallel = case == "batches_parallel"
    http(
        "POST",
        "/operators",
        status=201,
        body={
            "operator_id": OPERATORS[1],
            "display_name": "Fixture 2",
            "legacy_table": "OPERATOR_2",
            "email": "operator2@example.invalid",
            "pin": "fixture-2" if parallel else "wrong-pin",
        },
    )
    current = http("GET", "/settings")
    http(
        "PATCH",
        "/settings",
        body={"max_concurrent_accounts": 2},
        **{"If-Match": str(current["version"])},
    )

    def open_batch(operator: str, number: str) -> str:
        batch = http(
            "POST",
            f"/operators/{operator}/batches",
            status=201,
            body={"customer_numbers": number},
            **{"Idempotency-Key": f"parallel-batch-{number}"},
        )
        return str(batch["batch_id"])

    # The older batch of operator_01 must stay untouched: nothing may pick it instead.
    spare = open_batch(OPERATORS[0], SPARE)
    named = {
        OPERATORS[0]: open_batch(OPERATORS[0], SALE),
        OPERATORS[1]: open_batch(OPERATORS[1], OTHER),
    }
    body = {"batch_ids": named}
    key = {"Idempotency-Key": "parallel-batches"}
    response = http("POST", "/runs", body=body, status=202, **key)
    dump(scratch / "run-all.json", response)
    if (
        response["skipped"]
        or {run["operator_id"]: run["batch_id"] for run in response["runs"]} != named
    ):
        raise AssertionError("Run-all did not queue exactly the named batches")
    if http("POST", "/runs", body=body, status=200, **key)["runs"] != response["runs"]:
        raise AssertionError("A replay must return the same runs")

    if parallel:
        both = Barrier(2)
        shop.on_lookup = lambda: both.wait(timeout=45)
    with process(
        "entry.py",
        scratch,
        env,
        cluster,
        scratch / "reports",
        "supervisor",
        log="worker.log",
    ):
        runs = {
            run["operator_id"]: wait_for(
                lambda run_id=run["run_id"]: http("GET", "/runs/" + run_id),
                lambda row: row["status"] not in {"queued", "running"},
                "terminal batch run",
            )
            for run in response["runs"]
        }
        dump(scratch / "runs.json", runs)
        wait_exit(scratch / "worker.log", 0 if parallel else 1)
    check(cluster, scratch, admin, name, shop, http, runs, named, spare, parallel)


def check(
    cluster: Path,
    scratch: Path,
    admin: str,
    name: str,
    shop: WorkerShop,
    http: Callable[..., Any],
    runs: dict[str, dict[str, Any]],
    named: dict[str, str],
    spare: str,
    parallel: bool,
) -> None:
    ledger = read_ledger(shop, False)
    database = database_snapshot(cluster, name, admin)
    batches = {
        batch: http("GET", "/batches/" + batch) for batch in (*named.values(), spare)
    }
    dump(scratch / "ledger.json", ledger)
    dump(scratch / "final-db.json", database)
    dump(scratch / "batches.json", batches)
    first, second = (runs[operator] for operator in OPERATORS)
    if (first["status"], second["status"] == "completed") != ("completed", parallel):
        raise AssertionError("Unexpected run outcomes")
    if first["report_run_id"] != second["report_run_id"] or not (
        max(first["started_at"], second["started_at"])
        < min(first["ended_at"], second["ended_at"])
    ):
        raise AssertionError("The runs did not share one worker process")
    sales = [[OPERATORS[0], "sale"], [OPERATORS[1], "other"]][: 1 + parallel]
    lookups = sorted(
        [operator, label]
        for operator, action, label in ledger["events"]
        if action == "lookup"
    )
    if sorted(ledger["receipts"]) != sales or lookups != sales:
        raise AssertionError("Each operator must sell only the named batch, once")
    state = {
        batch: (row["status"], row["pending_count"]) for batch, row in batches.items()
    }
    if state != {
        named[OPERATORS[0]]: ("finished", 0),
        named[OPERATORS[1]]: ("finished", 0) if parallel else ("open", 1),
        spare: ("open", 1),
    }:
        raise AssertionError("A batch changed that its run does not own")
    rows = sorted(
        (table, str(nik), status)
        for _, table, nik, _, status in database["taskbot_quota_receipts"]["rows"]
    )
    expected = [("OPERATOR_1", SALE, "completed"), ("OPERATOR_2", OTHER, "completed")]
    journals = scratch.glob("local/TaskBot/quota-recovery/*/pending.sqlite3")
    if rows != expected[: 1 + parallel] or any(map(read_journal, journals)):
        raise AssertionError("Receipts or journals differ from the sales")
