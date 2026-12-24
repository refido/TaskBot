"""Rekap settlement switched on, through the real API, worker, DB2 selection and shop.

DEC-091: a run of either source is fenced at its selection and again just before each
sale. The cases seed a cross-operator hold before the run and change the database while
the run is going, from the shop's lookup hook: a hold that appears after the customer's
lookup, and another operator's sale written after the run started. Migration 007 is
installed on the disposable database; every value is synthetic.
"""

import uuid
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from api_roles import migrate
from database_cases import preview
from evidence import (
    database_snapshot,
    dump,
    journal_snapshot,
    read_json,
    read_lines,
    report_root,
)
from isolation import connect, database_name
from recovery_runner import read_ledger
from shop import OPERATOR, DummyShop

SETTLEMENT_CASES = ("db_settlement", "input_settlement")
# In DB2 preview order (oldest update first, then by number).
SETTLEMENT_CUSTOMERS = {
    "held": "3573050101000201",  # held by another operator's run before this run
    "late": "3573050101000202",  # held by another operator's run at its lookup
    "sold": "3573050101000203",
    "stale": "3573050101000204",  # sold by another operator at its lookup
    "cap": "3573050101000205",  # beyond the run's limit
}
OTHER_OPERATOR = "operator_02"
SWITCHES = {"TASKBOT_REKAP_SETTLEMENT": "1", "TASKBOT_QUOTA_DEFERRED_EVENTS": "1"}


def seed_for(case: str) -> tuple[str, ...]:
    """The database queue's OPERATOR_1 rows; input numbers must be new to DB2."""
    return tuple(SETTLEMENT_CUSTOMERS.values()) if case == "db_settlement" else ()


def _hold(cluster: Path, name: str, admin: str, label: str) -> None:
    """An open Rekap hold of another operator's run, as its settlement records it."""
    with (
        closing(connect(cluster, database_name(name), admin)) as conn,
        conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            "INSERT INTO taskbot_app.rekap_hold "
            "(run_id, customer_number, operator_id, outcome) "
            "VALUES (%s, %s, %s, 'unverified_hold')",
            (str(uuid.uuid4()), SETTLEMENT_CUSTOMERS[label], OTHER_OPERATOR),
        )


def _other_sale(cluster: Path, name: str, admin: str, label: str) -> None:
    """Another operator's sale of the customer, written now in WIB like the writer."""
    with (
        closing(connect(cluster, database_name(name), admin)) as conn,
        conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            'INSERT INTO public."OPERATOR_2" ("NIK","OPERATOR","KUOTA","MAX_KUOTA",'
            '"UPDATED_TIME","CREATED_TIME","LAST_TRANSACTION_TIME") VALUES '
            "(%s, %s, 1, 2, now() AT TIME ZONE 'Asia/Jakarta', "
            "now() AT TIME ZONE 'Asia/Jakarta', now() AT TIME ZONE 'Asia/Jakarta')",
            (int(SETTLEMENT_CUSTOMERS[label]), OTHER_OPERATOR),
        )


def install_settlement(cluster: Path, name: str, admin: str, login: str) -> None:
    """Migration 007 with its grants, and the hold that exists before the run."""
    migrate(
        cluster,
        name,
        admin,
        login,
        "007-rekap-settlement.sql",
        "grant_rekap_settlement_access",
    )
    _hold(cluster, name, admin, "held")


def settlement_case(
    cluster: Path,
    scratch: Path,
    env: dict[str, str],
    admin: str,
    name: str,
    reader: str,
    reader_password: str,
    case: str,
    shop: DummyShop,
    http: Callable[..., Any],
    process: Callable[..., Any],
    wait_for: Callable[..., Any],
    wait_exit: Callable[..., None],
) -> None:
    numbers = SETTLEMENT_CUSTOMERS
    changed: list[str] = []

    def during_run(label: str) -> None:
        if label == "late":
            _hold(cluster, name, admin, "late")
        elif label == "stale":
            _other_sale(cluster, name, admin, "stale")
        else:
            return
        changed.append(label)

    shop.on_lookup = during_run
    if case == "db_settlement":
        rows = preview(name, reader, reader_password)
        dump(scratch / "preview-rows.json", rows)
        order = [str(nik) for position, nik, _, _ in rows if position is not None]
        if order != list(numbers.values()):
            # The preview does not know Rekap holds: the worker applies them.
            raise AssertionError("DB2 preview differs from the seeded queue")
        queued = http(
            "POST",
            f"/operators/{OPERATOR}/runs",
            body={"source": "database_queue", "max_items": 3},
            status=202,
            **{"Idempotency-Key": "settlement-db-case"},
        )
        batch = None
    else:
        listed = ",".join(numbers[label] for label in ("held", "late", "sold", "cap"))
        response = http(
            "POST",
            "/runs",
            body={
                "operator_ids": [OPERATOR],
                "customer_numbers": {OPERATOR: listed},
                "max_items": 2,
            },
            status=202,
            **{"Idempotency-Key": "settlement-input-case"},
        )
        dump(scratch / "run-all.json", response)
        (queued,) = response["runs"]
        if response["mode"] != "input" or queued["source"] != "batch":
            raise AssertionError("Run-all did not create the inline-list batch")
        batch = http("GET", "/batches/" + queued["batch_id"])
        dump(scratch / "batch-intake.json", batch)
        if batch["pending_count"] != 3:
            raise AssertionError("Intake must leave out only the held customer")
    if queued["status"] != "queued":
        raise AssertionError("Settlement run was not queued")
    run_path = "/runs/" + queued["run_id"]
    with process(
        "entry.py",
        scratch,
        {**env, **SWITCHES},
        cluster,
        scratch / "reports",
        "supervisor",
        log="worker.log",
    ):
        run = wait_for(
            lambda: http("GET", run_path),
            lambda row: row["status"] not in {"queued", "running"},
            "terminal settlement run",
        )
        dump(scratch / "run.json", run)
        wait_exit(scratch / "worker.log", 0)
    shop.on_lookup = None
    if run["status"] != "completed":
        raise AssertionError(f"Unexpected settlement run status {run['status']}")
    # The worker's child recorded it itself: settlement on, the Rekap check off (P4).
    summary = http("GET", run_path + "/summary")
    dump(scratch / "summary.json", summary)
    if summary.get("rekap_policy") != {
        "status": "off",
        "limits": None,
        "limits_used": None,
    }:
        raise AssertionError("The run summary must show that the Rekap check was off")
    looked_up = (
        ["late", "sold", "stale"] if case == "db_settlement" else ["late", "sold"]
    )
    if changed != [label for label in looked_up if label in {"late", "stale"}]:
        raise AssertionError("The database did not change during the run as planned")
    check_settlement(
        cluster,
        scratch,
        admin,
        name,
        shop,
        looked_up,
        database_queue=case == "db_settlement",
    )
    if batch is not None:
        final = http("GET", "/batches/" + batch["batch_id"])
        dump(scratch / "batch.json", final)
        listed_items = http("GET", f"/batches/{batch['batch_id']}/items")
        dump(scratch / "batch-items.json", listed_items)
        items = {
            item["customer_number"]: (item["state"], item.get("skip_reason"))
            for item in listed_items
        }
        # Held at intake: skipped. Held at the sale: never attempted, so it waits again.
        if items != {
            numbers["held"]: ("skipped", "rekap_hold"),
            numbers["late"]: ("pending", None),
            numbers["sold"]: ("done", None),
            numbers["cap"]: ("pending", None),
        }:
            raise AssertionError("Batch items after the settlement run differ")


def check_settlement(
    cluster: Path,
    scratch: Path,
    admin: str,
    name: str,
    shop: DummyShop,
    looked_up: list[str],
    *,
    database_queue: bool,
) -> None:
    numbers = SETTLEMENT_CUSTOMERS
    ledger = read_ledger(shop, False)
    db = database_snapshot(cluster, name, admin)
    journal = journal_snapshot(scratch / "local/TaskBot/quota-recovery")
    dump(scratch / "ledger.json", ledger)
    dump(scratch / "final-db.json", db)
    dump(scratch / "journal.json", journal)
    lookups = [event[2] for event in ledger["events"] if event[1] == "lookup"]
    submits = [event[2] for event in ledger["events"] if event[1] == "submit"]
    # Held before the run: never looked up. Held or sold elsewhere after the lookup:
    # never submitted. Beyond the limit: never reached. Only the free customer sold.
    if (
        lookups != looked_up
        or submits != ["sold"]
        or ledger["receipts"] != [[OPERATOR, "sold"]]
    ):
        raise AssertionError("Shop lookups, submits or receipts differ")
    if journal:
        raise AssertionError("A held customer left a quota event open")
    items = read_lines(report_root(scratch) / "operators" / OPERATOR / "items.jsonl")
    if [(str(row["nik"]), row["status"]) for row in items] != [
        (numbers["sold"], "completed")
    ]:
        raise AssertionError("Only the sold customer may have a report row")
    receipt_rows = db.get("taskbot_quota_receipts", {}).get("rows", [])
    if [(table, str(nik), status) for _, table, nik, _, status in receipt_rows] != [
        ("OPERATOR_1", numbers["sold"], "completed")
    ]:
        raise AssertionError("Only the sold customer may have a quota receipt")
    seed = _rows(scratch / "initial-db.json")
    final = _rows(scratch / "final-db.json")
    for label, number in numbers.items():
        if label == "sold":
            if number not in final or final[number] == seed.get(number):
                raise AssertionError("The sold customer's operator row was not written")
        elif seed.get(number) != final.get(number):
            raise AssertionError(f"The {label} customer's operator row changed")
    with (
        closing(connect(cluster, database_name(name), admin)) as conn,
        conn.cursor() as cur,
    ):
        cur.execute(
            "SELECT customer_number, operator_id, outcome FROM taskbot_app.rekap_hold "
            "ORDER BY customer_number"
        )
        holds = cur.fetchall()
    dump(scratch / "holds.json", holds)
    # The run recorded no hold of its own; the other operator's holds are unchanged.
    if holds != [
        (numbers["held"], OTHER_OPERATOR, "unverified_hold"),
        (numbers["late"], OTHER_OPERATOR, "unverified_hold"),
    ]:
        raise AssertionError("Rekap holds changed during the run")
    log = read_lines(report_root(scratch) / "application.jsonl")
    events = [line["record"]["extra"].get("event") for line in log]
    stages = [
        line["record"]["extra"].get("stage")
        for line in log
        if line["record"]["extra"].get("event") == "transaction.rekap_hold_skipped"
    ]
    dump(scratch / "fence-events.json", stages)
    # Both customers changed after their lookup are held at the last check.
    if stages != ["before_sale"] * (len(looked_up) - 1):
        raise AssertionError("The run did not hold the changed customers at the sale")
    # The database queue leaves the held customer out of its selection; the batch
    # intake already skipped it.
    if ("account.database_customers.rekap_hold_skipped" in events) != database_queue:
        raise AssertionError("A database selection must leave out the held customer")


def _rows(path: Path) -> dict[str, list[Any]]:
    """OPERATOR_1 rows by customer number, as JSON values."""
    table = read_json(path).get("OPERATOR_1", {})
    fields = [column[0] for column in table.get("columns", [])]
    nik = fields.index("NIK") if fields else 0
    return {str(row[nik]): row for row in table.get("rows", [])}
