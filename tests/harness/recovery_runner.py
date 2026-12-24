"""After-confirm and after-commit subprocess chain with three independent readbacks.

`raw_witness.py` also keeps the raw files of every step, and `independent_check.py` judges
them on both sides of a comparison."""

import argparse
import importlib.util
import json
import os
import re
import sys
from contextlib import closing
from datetime import datetime
from functools import partial
from pathlib import Path
from threading import Thread
from typing import Any, cast
from uuid import UUID, uuid4

from evidence import (
    compare_report_bytes,
    database_snapshot,
    diagnostic_signatures,
    dump,
    journal_snapshot,
    read_json,
    report_root,
)
from isolation import (
    PROJECT,
    check_dotenv,
    child_environment,
    connect,
    disposable_database,
    run_child,
)
from playwright.sync_api import sync_playwright
from raw_witness import RawWitness, judge
from recovery_seed import ORDER_CUSTOMERS, ORDER_TIMES
from shop import CUSTOMERS, OPERATOR, DummyShop

CASES = ("after_confirm", "after_commit", "journal_order")


def read_ledger(shop: Any, archived: bool) -> dict[str, Any]:
    if archived:
        return {"events": shop.events, "receipts": shop.receipts}
    with sync_playwright() as playwright:
        request = playwright.request.new_context(
            base_url=shop.origin,
            proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1"},
        )
        try:
            return cast(
                dict[str, Any],
                request.get(
                    "/ledger", max_redirects=0, timeout=5000, fail_on_status_code=True
                ).json(),
            )
        finally:
            request.dispose()


def exercise(
    cluster: Path,
    artifact: Path,
    reports: Path,
    case: str,
    password: str,
    shop: Any,
    archive: Path | None = None,
) -> None:
    origin = f"http://127.0.0.1:{shop.server_port}"
    artifact.mkdir()
    dump(artifact / "origin.json", origin)
    dump(artifact / "report-root.json", str(reports))
    journal = artifact / "recovery-journal"
    seeded = case == "journal_order"
    first = "seed" if seeded else "killed"
    with (
        disposable_database(cluster, password, "direct") as name,
        RawWitness(
            artifact / "raw",
            cluster,
            name,
            password,
            shop,
            journal,
            customers=list(ORDER_CUSTOMERS) if seeded else [CUSTOMERS["direct"]],
            sold_in="journal" if seeded else "shop",
        ) as witness,
    ):
        dump(artifact / "initial-db.json", database_snapshot(cluster, name, password))
        for step in (first, "restart", "again"):
            scratch = artifact / step
            scratch.mkdir()
            env = child_environment(scratch, cluster, origin, name, "direct", password)
            if archive is None:
                env["PILOT_RECOVERY_STEP"] = (
                    case if step == "killed" else "seed" if step == "seed" else "drain"
                )
                command = [
                    str(Path(__file__).with_name("entry.py")),
                    str(cluster),
                    str(reports),
                ]
            else:
                env.update(
                    PHASE1_CLUSTER=str(cluster), Q_REVISION="current", P1_CASE="clean"
                )
                if step == "killed":
                    env["Q_CRASH"] = case
                elif step == "seed":
                    env["Q_ORDER_SETUP"] = "1"
                else:
                    env["Q_COMMAND"] = json.dumps([OPERATOR, "drain"])
                command = [str(archive / "entry.py")]
            reports.mkdir()
            child = partial(
                run_child,
                [sys.executable, "-I", "-B", *command],
                scratch,
                env,
                scratch / "process.log",
            )
            try:
                code = witness.step(step, child)
            finally:
                reports.rename(scratch / "reports")
            dump(scratch / "exit.json", code)
            dump(scratch / "ledger.json", read_ledger(shop, archive is not None))
            dump(scratch / "database.json", database_snapshot(cluster, name, password))
            dump(scratch / "journal.json", journal_snapshot(journal))
            if case == "journal_order" and step != "seed":
                with (
                    closing(connect(cluster, name, password)) as db,
                    db.cursor() as cur,
                ):
                    cur.execute(
                        "SELECT event_id, xmin::text::bigint AS insert_tx "
                        "FROM public.taskbot_quota_receipts ORDER BY insert_tx"
                    )
                    dump(
                        scratch / "commit-order.json",
                        cur.fetchall(),
                    )
            if code != (77 if step == "killed" else 0):
                raise AssertionError(f"Unexpected exit {code} at {step}")


def recovery_signatures(path: Path) -> list[str]:
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        message = re.sub(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+ \| ", "", line)
        lines.append(re.sub(r"taskbot_quota_test_[0-9a-f]+", "<test-db>", message))
    if lines.count("Quota recovery complete.") != 1:
        raise AssertionError("Recovery did not report completion")
    return lines


def checked(artifact: Path, case: str) -> dict[str, Any]:
    # The raw files of each side are judged first, by a checker that shares nothing
    # with the assertions below. What they tell must also be the same on both sides.
    story = judge(artifact / "raw")
    if case == "journal_order":
        return {"independent": story, **checked_order(artifact)}
    killed = artifact / "killed"
    run = report_root(killed)
    if read_json(run / "run_meta.json")["status"] != "running":
        raise AssertionError("Abrupt termination produced final run metadata")
    initial = read_json(artifact / "initial-db.json")
    results: dict[str, Any] = {
        "independent": story,
        "initial": initial,
        "crash-diagnostics": diagnostic_signatures(
            run, before_database_delivery=case == "after_confirm"
        ),
    }
    ledgers = []
    committed = []
    recorded_id = ""
    confirmed_at = ""
    for step in ("killed", "restart", "again"):
        folder = artifact / step
        code = read_json(folder / "exit.json")
        ledger = read_json(folder / "ledger.json")
        expected = {
            "events": [
                [OPERATOR, "login", ""],
                [OPERATOR, "lookup", "direct"],
                [OPERATOR, "submit", "direct"],
            ],
            "receipts": [[OPERATOR, "direct"]],
        }
        if ledger != expected or code != (77 if step == "killed" else 0):
            raise AssertionError(f"Unexpected sale ledger or exit at {step}")
        ledgers.append(ledger)
        snapshot = read_json(folder / "database.json")
        journal = read_json(folder / "journal.json")
        sold = int(case == "after_commit" or step != "killed")
        table = snapshot["OPERATOR_1"]
        columns = [column[0] for column in table["columns"]]
        key, quota = columns.index("NIK"), columns.index("KUOTA")
        (current,) = (
            r[quota] for r in table["rows"] if str(r[key]) == CUSTOMERS["direct"]
        )
        receipts = snapshot.get("taskbot_quota_receipts", {}).get("rows", [])
        if (current, len(receipts)) != (2 + sold, sold):
            raise AssertionError(f"Unexpected database quota or receipt at {step}")
        if step == "killed":
            ((sequence, recorded_id, ready, source, payload),) = journal
            data = json.loads(payload)
            confirmed_at = data["finished_at"]
            if (
                UUID(recorded_id).version != 4
                or sequence != 1
                or ready != (1 if sold else 2)
            ):
                raise AssertionError("Unexpected journal boundary")
            if (data["nik"], data["operator_id"], data["status"]) != (
                CUSTOMERS["direct"],
                OPERATOR,
                "completed",
            ):
                raise AssertionError("Journal does not identify the shop sale")
            results["journal"] = [sequence, ready, source, data]
        elif journal:
            raise AssertionError(f"Journal still has pending work at {step}")
        if sold:
            (receipt,) = receipts
            if (
                receipt[:3] != [recorded_id, "OPERATOR_1", int(CUSTOMERS["direct"])]
                or receipt[4] != "completed"
                or datetime.fromisoformat(receipt[3])
                != datetime.fromisoformat(confirmed_at)
            ):
                raise AssertionError(
                    "Committed receipt does not match the journal delivery"
                )
            snapshot["taskbot_quota_receipts"]["rows"] = [receipt[1:]]
            committed.append(receipt)
        results[step] = [code, ledger, snapshot]
        if step != "killed":
            if any((folder / "reports").iterdir()):
                raise AssertionError("Recovery unexpectedly wrote CLI reports")
            results[f"{step}-diagnostics"] = recovery_signatures(folder / "process.log")
    if (
        ledgers[0] != ledgers[1]
        or ledgers[1] != ledgers[2]
        or any(receipt != committed[0] for receipt in committed)
    ):
        raise AssertionError(
            "A recovery repeated the sale or changed the original receipt"
        )
    if results["restart"] != results["again"]:
        raise AssertionError("Second drain changed durable state")
    return results


def checked_order(artifact: Path) -> dict[str, Any]:
    journal = read_json(artifact / "seed" / "journal.json")
    initial = read_json(artifact / "initial-db.json")
    records = [json.loads(row[4]) for row in journal]
    identities = [row[1] for row in journal]
    if (
        [(row[0], row[2]) for row in journal] != [(1, 2), (2, 2)]
        or tuple(row["nik"] for row in records) != ORDER_CUSTOMERS
        or tuple(row["finished_at"] for row in records) != ORDER_TIMES
        or len(set(identities)) != 2
        or any(UUID(value).version != 4 for value in identities)
    ):
        raise AssertionError("Unexpected ordered seed journal")
    results = {
        "seed": [
            [row[0], row[2], row[3], record]
            for row, record in zip(journal, records, strict=True)
        ],
        "initial": initial,
    }
    if read_json(artifact / "seed" / "database.json") != initial:
        raise AssertionError("Seeding the journal touched PostgreSQL")
    first_commit_order = read_json(artifact / "restart" / "commit-order.json")
    for step in ("seed", "restart", "again"):
        folder = artifact / step
        if any((folder / "reports").iterdir()):
            raise AssertionError("Ordered recovery unexpectedly wrote CLI reports")
        if read_json(folder / "exit.json") != 0 or read_json(
            folder / "ledger.json"
        ) != {"events": [], "receipts": []}:
            raise AssertionError(f"Unexpected exit or shop activity at {step}")
        if step == "seed":
            continue
        commit_order = read_json(folder / "commit-order.json")
        if (
            read_json(folder / "journal.json")
            or [row[0] for row in commit_order] != identities
            or not commit_order[0][1] < commit_order[1][1]
            or commit_order != first_commit_order
        ):
            raise AssertionError("Receipt commit order differs from journal sequence")
        db = read_json(folder / "database.json")
        rows = db["taskbot_quota_receipts"]["rows"]
        by_id = {row[0]: row[1:] for row in rows}
        if set(by_id) != set(identities):
            raise AssertionError("Unexpected deliveries in ordered recovery")
        for event_id, record in zip(identities, records, strict=True):
            name, nik, when, status = by_id[event_id]
            if (name, str(nik), status) != (
                "OPERATOR_1",
                record["nik"],
                "completed",
            ) or datetime.fromisoformat(when) != datetime.fromisoformat(
                record["finished_at"]
            ):
                raise AssertionError("Ordered receipt differs from the journal")
        for snapshot, quota in ((initial, 2), (db, 3)):
            quotas = {str(row[0]): row[2] for row in snapshot["OPERATOR_1"]["rows"]}
            if any(quotas[nik] != quota for nik in ORDER_CUSTOMERS):
                raise AssertionError("Ordered replay changed the quota more than once")
        db["taskbot_quota_receipts"]["rows"] = [
            by_id[event_id] for event_id in identities
        ]
        results[step] = db
        results[f"{step}-diagnostics"] = recovery_signatures(folder / "process.log")
    if results["restart"] != results["again"]:
        raise AssertionError("Second ordered drain changed durable state")
    return results


def archive_runs(root: Path, cluster: Path, case: str) -> None:
    check_dotenv(PROJECT)
    sys.path.append(str(root))
    spec = importlib.util.spec_from_file_location("archived_shop", root / "shop.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Archived shop entry is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    password = os.environ.pop("PILOT_DB_PASSWORD")
    with module.DummyShop() as shop:
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            pairs = []
            for trial in range(1, 4):
                shop.reset()
                run_id = uuid4().hex[:10]
                artifact = root / f"pass-{run_id}"
                exercise(cluster, artifact, root / "output", case, password, shop, root)
                checked(artifact, case)
                pairs.append([trial, case, run_id])
                dump(root / "paired.json", {"port": shop.server_port, "pairs": pairs})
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
    with DummyShop(args.port) as shop:
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            exercise(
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
    if args.case != "journal_order" and (
        artifact / "killed" / "browser-isolation.log"
    ).read_text(encoding="utf-8").splitlines() != [
        "Firefox route aborted the non-loopback probe"
    ]:
        raise AssertionError("Expected an isolated Firefox context")
    result = checked(artifact, args.case)
    if reference:
        expected = checked(reference, args.case)
        for field in expected:
            if result[field] != expected[field]:
                raise AssertionError(f"{args.case} differs in {field}")
        if args.case != "journal_order":
            compare_report_bytes(reference / "killed", artifact / "killed", args.case)
    print(f"PASS {args.case}: {artifact}")


if __name__ == "__main__":
    main()
