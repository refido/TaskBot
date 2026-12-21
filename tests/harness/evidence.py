"""Independent readback and the Phase 1 comparison scope for the two routes."""

import csv
import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from isolation import connect
from psycopg2 import sql
from shop import CUSTOMERS, OPERATOR, PERSISTENCE_CASES, STEPS, STOP_STATUSES, queue

LOGS = ("application.log", "application.jsonl", "database/database_events.jsonl")
STABLE_FIELDS = (
    "event",
    "operator_id",
    "nik",
    "status",
    "stage",
    "success",
    "reason",
    "error_label",
    "table_name",
    "processed",
    "inserted_or_updated",
    "skipped",
    "rows_updated",
    "transaction_confirmed",
)
TEXT_FORMAT = re.compile(
    r"^\d{4}-\d\d-\d\dT\S+ \| (\w+)\s*\| ([\w.]+) \| "
    r"run_id=([^|]*?) \| operator_id=([^|]*?) \|",
    re.MULTILINE,
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_lines(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def dump(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")


def database_snapshot(cluster: Path, database: str, password: str) -> dict[str, Any]:
    snapshot: dict[str, Any] = {}
    with closing(connect(cluster, database, password)) as conn, conn.cursor() as cur:
        for table, order in (
            ("OPERATOR_1", "NIK"),
            ("OPERATOR_2", "NIK"),
            ("taskbot_quota_receipts", "event_id"),
        ):
            cur.execute(
                "SELECT column_name,data_type,is_nullable,column_default,ordinal_position "
                "FROM information_schema.columns WHERE table_schema='public' AND table_name=%s "
                "ORDER BY ordinal_position",
                (table,),
            )
            columns = cur.fetchall()
            if not columns:
                continue
            cur.execute(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid=(quote_ident('public')||'.'||quote_ident(%s))::regclass "
                "AND contype='p'",
                (table,),
            )
            (key,) = cur.fetchone()
            cur.execute(
                sql.SQL("SELECT * FROM public.{} ORDER BY {}").format(  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                    sql.Identifier(table),  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                    sql.Identifier(order),  # type: ignore[no-untyped-call]  # psycopg2 lacks annotations
                )
            )
            snapshot[table] = {"columns": columns, "key": key, "rows": cur.fetchall()}
    return snapshot


def journal_snapshot(journal: Path) -> list[list[Any]]:
    paths = list(journal.glob("*/pending.sqlite3"))
    if len(paths) != 1:
        raise AssertionError(f"Expected one scratch journal, found {len(paths)}")
    return read_journal(paths[0])


def read_journal(path: Path) -> list[list[Any]]:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        return [
            list(row)
            for row in conn.execute(
                "SELECT sequence, id, ready, source, payload FROM events ORDER BY sequence"
            )
        ]


def report_root(artifact: Path) -> Path:
    (meta,) = (artifact / "reports").rglob("run_meta.json")
    return meta.parent


def diagnostic_signatures(
    run: Path, *, before_database_delivery: bool = False
) -> dict[str, Any]:
    run_id = read_json(run / "run_meta.json")["run_id"]
    app, db = ([line["record"] for line in read_lines(run / path)] for path in LOGS[1:])
    text_keys = Counter(
        TEXT_FORMAT.findall((run / LOGS[0]).read_text(encoding="utf-8"))
    )
    if text_keys != Counter(
        (
            record["level"]["name"],
            record["extra"]["event"],
            run_id,
            record["extra"].get("operator_id") or "",
        )
        for record in app
    ):
        raise AssertionError("Application text and structured events disagree")
    signatures: dict[str, Any] = {}
    for path, records in zip(LOGS[1:], (app, db), strict=True):
        if path == LOGS[2] and before_database_delivery:
            if records:
                raise AssertionError(
                    "Database delivery started before the crash boundary"
                )
            signatures[path] = []
            continue
        if not records or any(
            record["extra"].get("run_id") != run_id for record in records
        ):
            raise AssertionError(f"Missing or foreign run records in {path}")
        # Each pilot has one operator. Keep event order as well as counts.
        signatures[path] = [
            [
                record["level"]["name"],
                [
                    [field, str(record["extra"][field])]
                    for field in STABLE_FIELDS
                    if field in record["extra"]
                ],
            ]
            for record in records
        ]
    return signatures


def checked_run(artifact: Path, case: str) -> dict[str, Any]:
    sold = int(case not in STOP_STATUSES)
    customer = queue(case)[0]
    run = report_root(artifact)
    ledger = read_json(artifact / "ledger.json")
    expected_events = [
        [OPERATOR, "login", ""],
        [OPERATOR, "lookup", customer],
    ]
    for step in STEPS.get(case, ()):
        expected_events.append([OPERATOR, "saved" if step == "update" else step, case])
    if "update" in STEPS.get(case, ()):
        expected_events.append([OPERATOR, "lookup", case])
    if sold or case == "unclear":
        expected_events.append([OPERATOR, "submit", customer])
    if ledger != {
        "events": expected_events,
        "receipts": [[OPERATOR, customer]] if sold else [],
    }:
        raise AssertionError(f"Unexpected shop ledger for {case}")
    meta = read_json(run / "run_meta.json")
    items = read_lines(run / "operators" / OPERATOR / "items.jsonl")
    status = STOP_STATUSES.get(case, "completed")
    if case == "permanent":
        if items:
            raise AssertionError("Permanent file failure unexpectedly wrote JSONL")
    elif len(items) != 1 or (str(items[0]["nik"]), items[0]["status"]) != (
        CUSTOMERS[customer],
        status,
    ):
        raise AssertionError(f"Unexpected terminal item for {case}")
    with (run / "operators" / OPERATOR / "items.csv").open(
        encoding="utf-8", newline=""
    ) as stream:
        csv_rows = list(csv.DictReader(stream))
    if case == "permanent":
        if [(row["nik"], row["status"]) for row in csv_rows] != [
            (CUSTOMERS[customer], "completed")
        ]:
            raise AssertionError("Expected the CSV sale before JSONL failure")
    else:
        expected_row = {
            field: "" if value is None else str(value)
            for field, value in items[0].items()
        }
        if csv_rows != [expected_row]:
            raise AssertionError("Item CSV and JSONL disagree")
    process_exit = read_json(artifact / "exit.json")
    expected_run_status = "completed" if sold else "completed_with_errors"
    persistence_failed = case in {"permanent", "db_always"}
    if persistence_failed:
        expected_run_status = "failed"
    if case == "unclear":
        # An unconfirmed sale stops the operator for a receipt check (F481): the
        # account is needs_review, so the run's aggregate status is failed.
        expected_run_status = "failed"
        if items[0].get("error_label") != "sale_unconfirmed":
            raise AssertionError("Expected the unconfirmed-sale marker for unclear")
    if (
        process_exit != int(case == "permanent")
        or meta["status"] != expected_run_status
    ):
        raise AssertionError(f"Unexpected CLI exit or run status for {case}")
    outcome = meta["account_outcomes"][OPERATOR]
    if (outcome["status"] == "needs_review") != (case == "unclear"):
        raise AssertionError(f"Unexpected account status for {case}")
    if outcome["persistence_status"] != (
        "failed" if persistence_failed else "successful"
    ):
        raise AssertionError(f"Unexpected report persistence for {case}")
    if outcome["remaining_nik_count"] != int(case == "stock"):
        raise AssertionError(f"Unexpected remaining queue for {case}")
    if case == "both_update":
        workflow = read_lines(run / "operators" / OPERATOR / "workflow_events.jsonl")
        restarts = [
            row for row in workflow if row["event"] == "same_nik_restart_after_update"
        ]
        if len(restarts) != 1 or str(restarts[0]["nik"]) != CUSTOMERS[case]:
            raise AssertionError("Expected one restart of the updated customer")

    initial = read_json(artifact / "initial-db.json")
    final = read_json(artifact / "final-db.json")
    columns = [column[0] for column in final["OPERATOR_1"]["columns"]]
    number, quota = columns.index("NIK"), columns.index("KUOTA")
    quotas = {str(row[number]): row[quota] for row in final["OPERATOR_1"]["rows"]}
    delivered = sold * int(case != "db_always")
    for label in queue(case):
        starting_quota = 0 if case == "month" else 2
        if quotas[CUSTOMERS[label]] != starting_quota + delivered * int(
            label == customer
        ):
            raise AssertionError(f"Unexpected quota for {label}")
    if case == "month":
        check_month_reset(initial, final)
    receipt_table = final.get("taskbot_quota_receipts", {})
    receipt_rows = receipt_table.get("rows", [])
    if len(receipt_rows) != delivered:
        raise AssertionError(f"Unexpected database receipts for {case}")
    for receipt_id, table, nik, event_time, terminal_status in receipt_rows:
        if (
            UUID(receipt_id).version != 4
            or table != "OPERATOR_1"
            or str(nik) != CUSTOMERS[customer]
            or terminal_status != status
            or datetime.fromisoformat(event_time)
            != datetime.fromisoformat(csv_rows[0]["finished_at"])
        ):
            raise AssertionError(
                "Database receipt fields do not match the confirmed sale"
            )
    # QuotaJournal.begin assigns a fresh UUIDv4 for each execution of the sale.
    # Compare the full persisted sale identity and retain the per-run delivery
    # key in final-db.json for replay and forensic checks.
    if receipt_rows:
        receipt_table["rows"] = [row[1:] for row in receipt_rows]
    journal = read_json(artifact / "journal.json")
    if case == "db_always":
        ((sequence, event_id, ready, source, payload),) = journal
        record = json.loads(payload)
        if (
            UUID(event_id).version != 4
            or ready != 1
            or (record["nik"], record["status"]) != (CUSTOMERS[customer], "completed")
        ):
            raise AssertionError("Expected one ready delivery after repeated rollback")
        journal = [[sequence, ready, source, record]]
    elif case == "unclear":
        # The open event stays for the receipt check and blocks the next start.
        ((sequence, event_id, ready, source, payload),) = journal
        record = json.loads(payload)
        if (
            UUID(event_id).version != 4
            or ready != 0
            or str(record["nik"]) != CUSTOMERS[customer]
            or "status" in record
        ):
            raise AssertionError("Expected one open receipt check for unclear")
        journal = [[sequence, ready, record["nik"]]]
    elif journal != []:
        raise AssertionError(f"Undrained journal for {case}")
    observations = (
        checked_persistence(artifact, case) if case in PERSISTENCE_CASES else []
    )
    return {
        "initial-db": initial,
        "final-db": final,
        "ledger": ledger,
        "journal": journal,
        "status": meta["status"],
        "exit": process_exit,
        "fault-observations": observations,
        # An unconfirmed sale is never delivered, so the database log stays empty.
        "diagnostics": diagnostic_signatures(
            run, before_database_delivery=case == "unclear"
        ),
    }


def checked_persistence(artifact: Path, case: str) -> list[dict[str, Any]]:
    observations = read_lines(artifact / "reports" / "fault-observations.jsonl")
    expected: list[dict[str, Any]]
    if case in {"jsonl", "permanent"}:
        expected = [
            {
                "stage": "after_csv_before_jsonl",
                "csv": ["completed"],
                "jsonl": [],
                "committed_quota": 2,
                "writer_quota": None,
            }
        ] * (2 if case == "permanent" else 1)
    else:
        expected = [
            {
                "stage": stage,
                "csv": ["completed"],
                "jsonl": ["completed"],
                "committed_quota": 2,
                "writer_quota": writer,
            }
            for stage, writer in (
                ("after_upsert_before_commit", 3),
                ("after_rollback", None),
            )
        ] * (2 if case == "db_always" else 1)
    if observations != expected:
        raise AssertionError(f"Unexpected intermediate persistence state for {case}")
    return observations


def check_month_reset(initial: dict[str, Any], final: dict[str, Any]) -> None:
    """Prove both a queued sale and a November row outside its queue reset."""
    before, after = (snapshot["OPERATOR_1"] for snapshot in (initial, final))
    columns = [column[0] for column in before["columns"]]
    number, quota, maximum, updated = (
        columns.index(key) for key in ("NIK", "KUOTA", "MAX_KUOTA", "UPDATED_TIME")
    )
    prior = {str(row[number]): row for row in before["rows"]}
    current = {str(row[number]): row for row in after["rows"]}
    for nik, expected_quota in ((CUSTOMERS["direct"], 1), ("1000000000", 0)):
        old, new = prior[nik], current[nik]
        if (
            old[quota] != 2
            or not old[updated].startswith("2026-11-")
            or new[quota] != expected_quota
            or new[maximum] != old[maximum]
        ):
            raise AssertionError(
                "December quota reset did not preserve the seeded maximum"
            )
    if not current[CUSTOMERS["direct"]][updated].startswith("2026-12-01"):
        raise AssertionError("December sale is missing its December update")


def compare(reference: Path, candidate: Path, case: str) -> None:
    expected, actual = (checked_run(path, case) for path in (reference, candidate))
    for field in expected:
        if actual[field] != expected[field]:
            raise AssertionError(f"{case} differs in {field}")
    compare_report_bytes(reference, candidate, case)


def compare_report_bytes(reference: Path, candidate: Path, case: str) -> None:
    left, right = reference / "reports", candidate / "reports"
    inventory = {
        path.relative_to(left).as_posix() for path in left.rglob("*") if path.is_file()
    }
    if inventory != {
        path.relative_to(right).as_posix()
        for path in right.rglob("*")
        if path.is_file()
    }:
        raise AssertionError(f"{case} differs in report inventory")
    diagnostics = {
        (report_root(reference) / path).relative_to(left).as_posix() for path in LOGS
    }
    for path in sorted(inventory - diagnostics):
        a, b = (left / path).read_bytes(), (right / path).read_bytes()
        if a != b:
            offset = next(
                (i for i, pair in enumerate(zip(a, b)) if pair[0] != pair[1]),
                min(len(a), len(b)),
            )
            raise AssertionError(f"{case} differs in {path} at byte {offset}")
