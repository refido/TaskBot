"""Compare independently run CLI and HTTP batch paths on the same synthetic seed."""

import sys
from pathlib import Path
from typing import Any
from uuid import UUID

from evidence import (
    compare_report_bytes,
    database_snapshot,
    diagnostic_signatures,
    dump,
    journal_snapshot,
    read_json,
    report_root,
)
from isolation import child_environment, disposable_database, run_child
from recovery_runner import read_ledger
from shop import DummyShop


def normalized_database(raw: dict[str, Any]) -> dict[str, Any]:
    receipts = raw["taskbot_quota_receipts"]
    for row in receipts["rows"]:
        if UUID(row[0]).version != 4:
            raise AssertionError("Delivery receipt ID is not a generated UUID")
    receipts["rows"] = sorted(row[1:] for row in receipts["rows"])
    return raw


def compare_pair(cluster: Path, scratch: Path, admin: str, shop: DummyShop) -> None:
    cli = scratch / "cli"
    api = scratch / "api"
    cli.mkdir()
    api.mkdir()
    reports = scratch / "reports"
    reports.rename(api / "reports")
    shop.events.clear()
    shop.receipts.clear()
    shop.customer = ""
    shop.position = 0

    with disposable_database(cluster, admin, "direct", accounts=((),)) as name:
        env = child_environment(cli, cluster, shop.origin, name, "direct", admin)
        seed = database_snapshot(cluster, name, admin)
        dump(cli / "initial-db.json", seed)
        if read_json(cli / "initial-db.json") != read_json(scratch / "initial-db.json"):
            raise AssertionError("CLI and HTTP quota seeds differ")
        reports.mkdir()
        try:
            code = run_child(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-X",
                    "utf8",
                    str(Path(__file__).with_name("entry.py")),
                    str(cluster),
                    str(reports),
                ],
                cli,
                env,
                cli / "process.log",
            )
        finally:
            reports.rename(cli / "reports")
        dump(cli / "exit.json", code)
        dump(cli / "ledger.json", read_ledger(shop, False))
        dump(cli / "final-db.json", database_snapshot(cluster, name, admin))
        dump(
            cli / "journal.json", journal_snapshot(cli / "local/TaskBot/quota-recovery")
        )
    for file in ("ledger.json", "journal.json"):
        if read_json(cli / file) != read_json(scratch / file):
            raise AssertionError(f"CLI and HTTP differ in {file}")
    if normalized_database(read_json(cli / "final-db.json")) != normalized_database(
        read_json(scratch / "final-db.json")
    ):
        raise AssertionError("CLI and HTTP differ in normalized database rows")
    if (
        code != 0
        or read_json(report_root(cli) / "run_meta.json")["status"] != "completed"
    ):
        raise AssertionError("CLI differs from the completed API run")
    if (cli / "browser-isolation.log").read_text(encoding="utf-8").splitlines() != [
        "Firefox route aborted the non-loopback probe"
    ]:
        raise AssertionError("Expected one isolated Firefox context")
    for side in (cli, api):
        dump(side / "diagnostics.json", diagnostic_signatures(report_root(side)))
    if read_json(cli / "diagnostics.json") != read_json(api / "diagnostics.json"):
        raise AssertionError("CLI and HTTP differ in ordered diagnostic signatures")
    compare_report_bytes(cli, api, "HTTP/CLI")
