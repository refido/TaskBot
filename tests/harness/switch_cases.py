"""Observe switch-off cancellation at the HTTP update and supervisor claim boundaries."""

from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

from database_cases import check_no_browser, check_outcome
from evidence import database_snapshot, dump, read_json
from isolation import connect
from recovery_runner import read_ledger
from shop import CUSTOMERS, OPERATOR, DummyShop


def switch_case(
    case: str,
    cluster: Path,
    scratch: Path,
    env: dict[str, str],
    admin: str,
    name: str,
    shop: DummyShop,
    http: Callable[..., Any],
    process: Callable[..., Any],
    wait_for: Callable[..., Any],
    wait_exit: Callable[..., None],
    version: int,
) -> None:
    def queue(key: str) -> str:
        run = http(
            "POST",
            f"/operators/{OPERATOR}/runs",
            status=202,
            body={"source": "database_queue", "max_items": 1},
            **{"Idempotency-Key": key},
        )
        if run["status"] != "queued":
            raise AssertionError("Expected an initially queued database run")
        return "/runs/" + str(run["run_id"])

    def check_cancelled(row: dict[str, Any]) -> None:
        dump(scratch / "cancelled-run.json", row)
        if (
            row["status"],
            row["status_reason"],
            row["started_at"],
            row["report_run_id"],
        ) != (
            "cancelled",
            "database_queue_disabled",
            None,
            None,
        ):
            raise AssertionError("Expected a switch-disabled cancellation before claim")

    reports = scratch / "reports"
    if case == "db_switch_claim":
        waiting = queue("t5-claim-disabled")
        # Model a stale queued row with a switched-off setting. The public PATCH
        # cancels it atomically, so it cannot construct this pre-claim fixture.
        with closing(connect(cluster, name, admin)) as db, db, db.cursor() as cur:
            cur.execute(
                "UPDATE taskbot_app.runtime_setting SET database_queue_enabled = false WHERE singleton"
            )
            if cur.rowcount != 1:
                raise AssertionError("Expected one disposable runtime setting")
        if http("GET", waiting)["status"] != "queued":
            raise AssertionError(
                "Fixture must leave the queued row for supervisor claim"
            )
        with process(
            "entry.py", scratch, env, cluster, reports, "supervisor", log="worker.log"
        ):
            cancelled = wait_for(
                lambda: http("GET", waiting),
                lambda row: row["status"] != "queued",
                "claim-time database cancellation",
            )
            check_cancelled(cancelled)
        requests = shop.requests.copy()
        dump(scratch / "shop-requests.json", requests)
        check_no_browser(scratch, requests)
        ledger = read_ledger(shop, False)
        dump(scratch / "ledger.json", ledger)
        dump(scratch / "final-db.json", database_snapshot(cluster, name, admin))
        if (
            any(ledger.values())
            or any(reports.iterdir())
            or (scratch / "local/TaskBot/quota-recovery").exists()
            or read_json(scratch / "initial-db.json")
            != read_json(scratch / "final-db.json")
        ):
            raise AssertionError(
                "Claim-time cancellation started an execution or changed quota"
            )
        return

    initial = queue("t5-running-before-switch")
    with process(
        "entry.py",
        scratch,
        {**env, "HARNESS_HOLD_WORKER": "1"},
        cluster,
        reports,
        "supervisor",
        log="worker.log",
    ):
        wait_for(
            (scratch / "worker-held").is_file,
            bool,
            "running child before browser launch",
        )
        if http("GET", initial)["status"] != "running":
            raise AssertionError(
                "First run must be running when the source switch changes"
            )
        waiting = queue("t5-queued-before-switch")
        switched = http(
            "PATCH",
            "/settings",
            body={"database_queue_enabled": False},
            **{"If-Match": str(version)},
        )
        if switched["database_queue_enabled"]:
            raise AssertionError("HTTP settings did not switch off")
        check_cancelled(http("GET", waiting))
        if http("GET", initial)["status"] != "running":
            raise AssertionError("Switch-off interrupted the in-flight run")
        (scratch / "worker-release").touch()
        final = wait_for(
            lambda: http("GET", initial),
            lambda row: row["status"] != "running",
            "original run completing after switch-off",
        )
        dump(scratch / "run.json", final)
        wait_exit(scratch / "worker.log", 0)
    if (final["status"], final["settings_version"]) != ("completed", version):
        raise AssertionError("In-flight run did not finish with its claimed settings")
    check_outcome(cluster, scratch, admin, name, shop, [CUSTOMERS["later"]], [], case)
