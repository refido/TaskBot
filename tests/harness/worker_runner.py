"""Compare each forced completion order on two concurrent real CLI accounts."""

import argparse
import csv
import os
import runpy
import sys
from datetime import datetime
from itertools import combinations
from pathlib import Path
from threading import Thread
from typing import Any
from uuid import UUID, uuid4

from evidence import (
    LOGS,
    compare_report_bytes,
    database_snapshot,
    diagnostic_signatures,
    dump,
    read_journal,
    read_json,
    read_lines,
    report_root,
)
from isolation import (
    PROJECT,
    check_dotenv,
    child_environment,
    disposable_database,
    run_child,
)
from recovery_runner import read_ledger
from worker_shop import LABELS, OPERATORS, QUEUES, WorkerShop

CASES = ("operator_01_first", "operator_02_first")
PROOF = "Firefox route aborted the non-loopback probe"


def run_order(
    cluster: Path,
    artifact: Path,
    reports: Path,
    case: str,
    password: str,
    shop: Any,
    archive: Path | None = None,
) -> None:
    first = case.removesuffix("_first")
    origin = f"http://127.0.0.1:{shop.server_port}"
    artifact.mkdir()
    dump(artifact / "origin.json", origin)
    dump(artifact / "report-root.json", str(reports))
    with disposable_database(cluster, password, "direct", accounts=QUEUES) as name:
        dump(artifact / "initial-db.json", database_snapshot(cluster, name, password))
        env = child_environment(artifact, cluster, origin, name, "direct", password)
        env["MAX_CONCURRENT_ACCOUNTS"] = "2"
        for index, numbers in enumerate(QUEUES, 1):
            env.update(
                {
                    f"EMAIL_{index}": f"operator{index}@example.invalid",
                    f"PIN_{index}": f"fixture-{index}",
                    f"NAME_OPERATORS_{index}": f"Fixture {index}",
                    f"NIK_{index}": ",".join(numbers),
                }
            )
        if archive is None:
            env["PILOT_WORKER_FIRST"] = first
            command = [
                str(Path(__file__).with_name("entry.py")),
                str(cluster),
                str(reports),
            ]
            journal = artifact / "local" / "TaskBot" / "quota-recovery"
        else:
            env.update(
                PHASE1_CLUSTER=str(cluster),
                Q_REVISION="current",
                P1_CASE="clean",
                P1_WORKER_CASE="order",
                P1_FIRST=first,
                P1_PROBE_ID=artifact.name.removeprefix("pass-"),
            )
            command = [str(archive / "entry.py")]
            journal = artifact / "local-private"
        reports.mkdir()
        try:
            code = run_child(
                [sys.executable, "-I", "-B", *command],
                artifact,
                env,
                artifact / "process.log",
            )
        finally:
            reports.rename(artifact / "reports")
        dump(artifact / "exit.json", code)
        dump(artifact / "ledger.json", read_ledger(shop, archive is not None))
        dump(artifact / "final-db.json", database_snapshot(cluster, name, password))
        files = sorted(journal.glob("*/pending.sqlite3"))
        dump(artifact / "journals.json", [read_journal(path) for path in files])


def checked(artifact: Path, case: str) -> dict[str, Any]:
    first = case.removesuffix("_first")
    order = [first, next(op for op in OPERATORS if op != first)]
    run = report_root(artifact)
    meta = read_json(run / "run_meta.json")
    if (
        read_json(artifact / "exit.json") != 0
        or meta["status"] != "completed_with_errors"
    ):
        raise AssertionError("Unexpected CLI exit or status")
    if (artifact / "browser-isolation.log").read_text(
        encoding="utf-8"
    ).splitlines() != [PROOF, PROOF]:
        raise AssertionError("Networking probe must pass separately in both contexts")
    trace = read_lines(artifact / "scheduler.jsonl")
    arrivals = [row for row in trace if row["kind"] == "arrived_before_sale_append"]
    if (
        sorted(row["operator"] for row in arrivals) != list(OPERATORS)
        or len({row["thread"] for row in arrivals}) != 2
        or max(i for i, row in enumerate(trace) if row in arrivals)
        >= next(
            i for i, row in enumerate(trace) if row["kind"] == "release_sale_append"
        )
    ):
        raise AssertionError("Both account threads must overlap")
    if [row["workers"] for row in trace if row["kind"] == "pool"] != [2] or [
        row["results"] for row in trace if row["kind"] == "returned"
    ] != [[[op, op == "operator_02"] for op in order]]:
        raise AssertionError("Unexpected pool or account results")
    kinds = {
        "release_sale_append",
        "sale_appended",
        "account.thread.finished",
        "account.thread.crashed",
    }
    if [(row["kind"], row["operator"]) for row in trace if row["kind"] in kinds] != [
        (kind, op)
        for op in order
        for kind in ("release_sale_append", "sale_appended", "account.thread.finished")
    ]:
        raise AssertionError("Unexpected release, append or real worker finish order")
    log_order = [
        line["record"]["extra"]["operator_id"]
        for line in read_lines(run / LOGS[1])
        if line["record"]["extra"].get("event") == "account.thread.finished"
    ]
    if log_order != order:
        raise AssertionError("Application diagnostics disagree with worker completion")
    ledger = read_json(artifact / "ledger.json")
    receipts = sorted(ledger["receipts"])
    if receipts != [["operator_01", "sale"], ["operator_02", "other"]]:
        raise AssertionError("Expected one shop receipt per operator")
    routes = {
        op: [row[1:] for row in ledger["events"] if row[0] == op] for op in OPERATORS
    }
    if sum(map(len, routes.values())) != len(ledger["events"]):
        raise AssertionError("The shop ledger has an event for an unknown operator")
    expected_receipts = []
    for op, numbers in zip(OPERATORS, QUEUES, strict=True):
        sale = LABELS[numbers[0]]
        expected = [["login", ""], ["lookup", sale], ["submit", sale]]
        if len(numbers) == 2:
            expected.append(["lookup", "quota"])
        if routes[op] != expected:
            raise AssertionError(f"Unexpected shop route for {op}")
        operator_reports = run / "operators" / op
        items = read_lines(operator_reports / "items.jsonl")
        if [row["nik"] for row in items] != list(numbers) or [
            row["status"] for row in items
        ] != (
            ["completed", "skipped_max_kuota"] if len(numbers) == 2 else ["completed"]
        ):
            raise AssertionError(f"Unexpected item rows for {op}")
        with (operator_reports / "items.csv").open(
            encoding="utf-8", newline=""
        ) as stream:
            if list(csv.DictReader(stream)) != [
                {key: "" if value is None else str(value) for key, value in row.items()}
                for row in items
            ]:
                raise AssertionError(f"CSV and JSONL disagree for {op}")
        snapshot_items = read_json(operator_reports / "items_snapshot.json")["items"]
        if [row["status"] for row in snapshot_items] != [
            row["status"] for row in items
        ]:
            raise AssertionError(f"Snapshot and JSONL disagree for {op}")
        expected_receipts.append(
            (
                f"OPERATOR_{int(op[-2:])}",
                numbers[0],
                datetime.fromisoformat(items[0]["finished_at"]),
                "completed",
            )
        )
        outcome = meta["account_outcomes"][op]
        if (outcome["persistence_status"], outcome["remaining_nik_count"]) != (
            "successful",
            0,
        ):
            raise AssertionError(f"Unexpected persistence for {op}")

    initial = read_json(artifact / "initial-db.json")
    final = read_json(artifact / "final-db.json")
    for index, numbers in enumerate(QUEUES, 1):
        key = f"OPERATOR_{index}"
        for snapshot, quota in ((initial, 2), (final, 3)):
            quotas = {str(row[0]): row[2] for row in snapshot[key]["rows"]}
            if [quotas[nik] for nik in numbers] != [
                quota,
                *([2] if len(numbers) == 2 else []),
            ]:
                raise AssertionError(f"Unexpected quota for {key}")
    table = final["taskbot_quota_receipts"]
    rows = table["rows"]
    if (
        len(rows) != 2
        or len({row[0] for row in rows}) != 2
        or any(UUID(row[0]).version != 4 for row in rows)
        or sorted(
            (row[1], str(row[2]), datetime.fromisoformat(row[3]), row[4])
            for row in rows
        )
        != expected_receipts
    ):
        raise AssertionError("Expected one corresponding DB receipt per operator")
    table["rows"] = sorted(row[1:] for row in rows)
    if read_json(artifact / "journals.json") != [[], []]:
        raise AssertionError("Expected two drained journals")
    diagnostics = {}
    for path, signatures in diagnostic_signatures(run).items():
        groups: dict[str, list[Any]] = {}
        for level, fields in signatures:
            operator = dict(fields).get("operator_id", "")
            groups.setdefault(operator, []).append([level, fields])
        diagnostics[path] = groups
    return {
        "initial": initial,
        "final": final,
        "ledger": [routes, receipts],
        "order": order,
        "outcomes": meta["account_outcomes"],
        "diagnostics": diagnostics,
    }


def archive_runs(root: Path, cluster: Path, case: str) -> None:
    check_dotenv(PROJECT)
    shop_type = runpy.run_path(str(root / "shop.py"))["DummyShop"]
    verifier = runpy.run_path(str(root / "verify-workers.py"))
    password = os.environ.pop("PILOT_DB_PASSWORD")
    with shop_type() as shop:
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            pairs = []
            verified = []
            for trial in range(1, 4):
                shop.reset()
                run_id = uuid4().hex[:10]
                artifact = root / f"pass-{run_id}"
                run_order(
                    cluster, artifact, root / "output", case, password, shop, root
                )
                dump(
                    artifact / "spec.json",
                    {
                        "case": "order",
                        "first": case.removesuffix("_first"),
                        "rev": "current",
                        "repeat": trial,
                        "id": run_id,
                    },
                )
                dump(
                    artifact / "process-status.json",
                    {"exit": read_json(artifact / "exit.json")},
                )
                result = verifier["getrun"](run_id)
                # The archived comparator knows the two operator tables. The
                # supplementary quota receipt UUIDs are verified separately.
                result["final"] = {
                    table: result["final"][table]
                    for table in ("OPERATOR_1", "OPERATOR_2")
                }
                verified.append(result)
                pairs.append([trial, case, run_id])
                dump(root / "paired.json", {"port": shop.server_port, "pairs": pairs})
            dump(
                root / "archived-worker-verification.json",
                [
                    verifier["compare"](left, right)
                    for left, right in combinations(verified, 2)
                ],
            )
        finally:
            shop.shutdown()
            thread.join()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    if os.name != "nt" or os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        parser.error("Run via the isolated harness launcher")
    check_dotenv(PROJECT)
    cluster = (Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "phase1-pg18").resolve(
        strict=True
    )
    verification = cluster / "verification"
    artifact = args.artifact.resolve()
    reference = args.compare.resolve(strict=True) if args.compare else None
    if not artifact.is_relative_to(verification) or (
        reference is not None and not reference.is_relative_to(verification)
    ):
        parser.error("Use paths within local verification")
    reports = reference.parent / "output" if reference else artifact / "output"
    if reference and (
        Path(read_json(reference / "report-root.json")) != reports
        or read_json(reference / "origin.json") != f"http://127.0.0.1:{args.port}"
    ):
        parser.error("Use the recorded external origin and report staging path")
    with WorkerShop(args.port) as shop:
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            run_order(
                cluster,
                artifact,
                reports,
                args.case,
                os.environ.pop("PILOT_DB_PASSWORD"),
                shop,
            )
        finally:
            shop.shutdown()
            thread.join()
    result = checked(artifact, args.case)
    if reference:
        expected = checked(reference, args.case)
        for field in expected:
            if result[field] != expected[field]:
                raise AssertionError(f"{args.case} differs in {field}")
        compare_report_bytes(reference, artifact, args.case)
    print(f"PASS {args.case}: {artifact}")


if __name__ == "__main__":
    main()
