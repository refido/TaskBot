"""Exercise HTTP intake and the real supervisor against a local synthetic shop."""

import argparse
import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from secrets import token_urlsafe
from threading import Thread
from typing import Any

from api_http import request
from api_parity import compare_pair
from api_roles import grant_preview, install_month_rule, install_schema, test_role
from batch_cases import BATCH_CASES, parallel_batches
from database_cases import (
    DATABASE_CASES,
    OUTSIDE_CASES,
    OUTSIDE_CUSTOMERS,
    SWITCH_CASES,
    database_case,
    seed_for,
)
from evidence import database_snapshot, dump, journal_snapshot, read_json, read_lines
from hold_cases import (
    HOLD_CASES,
    HOLD_SWITCHES,
    PLANNED,
    Rehearsal,
    hold_case,
    install_holds,
)
from hold_shop import HoldShop
from isolation import (
    HOST,
    PORT,
    PROJECT,
    check_dotenv,
    child_environment,
    disposable_database,
    system_environment,
)
from loopback import isolated_port
from month_rule_case import HELD, MONTH_RULE, SEED, month_rule_case
from process_job import JobProcess, launch
from recovery_runner import read_ledger
from settlement_cases import (
    SETTLEMENT_CASES,
    SETTLEMENT_CUSTOMERS,
    SWITCHES,
    install_settlement,
    settlement_case,
)
from settlement_cases import seed_for as settlement_seed
from shop import CUSTOMERS, EMAIL, OPERATOR, PIN, DummyShop
from switch_cases import switch_case
from worker_shop import WorkerShop

HARNESS = Path(__file__).resolve().parent


@contextmanager
def process(
    module: str,
    scratch: Path,
    env: dict[str, str],
    *arguments: object,
    log: str,
) -> Iterator[JobProcess]:
    with (
        (scratch / log).open("wb") as output,
        launch(
            [
                sys.executable,
                "-I",
                "-B",
                "-X",
                "utf8",
                str(HARNESS / module),
                *map(str, arguments),
            ],
            cwd=scratch,
            env=env,
            log=output,
        ) as child,
    ):
        try:
            yield child
        finally:
            try:
                child.close()
            except OSError as error:
                (scratch / f"{log}.cleanup").write_text(str(error), encoding="utf-8")
                raise


def wait_for[T](
    fetch: Callable[[], T],
    predicate: Callable[[T], bool],
    label: str,
    *,
    seconds: float = 90,
) -> T:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = fetch()
        if predicate(value):
            return value
        time.sleep(0.15)
    raise AssertionError(f"Timed out waiting for {label}")


def wait_exit(path: Path, code: int, count: int = 1) -> None:
    wait_for(
        lambda: path.read_text(encoding="utf-8", errors="replace").count(
            f"Runs finished (exit {code});"
        ),
        lambda actual: actual >= count,
        f"supervised child exit {code}",
    )


def sequence(
    cluster: Path,
    scratch: Path,
    env: dict[str, str],
    http: Callable[..., Any],
    queue_run: Callable[[str], str],
    terminal: Callable[[str], dict[str, Any]],
    batch_id: str,
    version: int,
) -> None:
    reports = scratch / "reports"
    worker_log = scratch / "worker.log"
    run_id = queue_run("fixture-run-stock")
    with ExitStack() as stack:
        cli = stack.enter_context(
            process(
                "entry.py",
                scratch,
                {**env, "HARNESS_HOLD_LEASE": "1"},
                cluster,
                reports,
                log="lease-cli.log",
            )
        )
        wait_for(
            (scratch / "cli-held-lease").is_file,
            bool,
            "CLI reaching browser under lease",
        )
        stack.enter_context(
            process(
                "entry.py",
                scratch,
                {**env, "HARNESS_OBSERVE_LEASE": "1", "HARNESS_REPORT_SUFFIX": "ab02"},
                cluster,
                reports,
                "supervisor",
                log=worker_log.name,
            )
        )
        wait_for(
            (scratch / "worker-saw-held-lease").is_file,
            bool,
            "supervisor observing the held lease",
        )
        queued = http("GET", "/runs/" + run_id)
        dump(scratch / "lease-queued.json", queued)
        if queued["status"] != "queued" or queued["started_at"] is not None:
            raise AssertionError("Worker claimed the run while CLI held the lease")
        (scratch / "cli-release-lease").touch()
        if cli.wait(timeout=60) != 0:
            raise AssertionError("CLI lease holder failed")
        stock = terminal(run_id)
        dump(scratch / "stock-run.json", stock)
        wait_exit(worker_log, 0)
        if (stock["status"], stock["settings_version"], stock["counts"]) != (
            "completed_with_errors",
            version,
            {"total": 1, "skipped_out_of_stock": 1},
        ):
            raise AssertionError("Out-of-stock run did not stop after first item")
        paused = http("GET", "/batches/" + batch_id)
        dump(scratch / "stock-batch.json", paused)
        if (paused["status"], paused["pending_count"]) != ("open", 1):
            raise AssertionError(
                "Unreached customer must remain pending after stock stop"
            )
        current = http(
            "PATCH", "/settings", body={"mask_nik": True}, **{"If-Match": str(version)}
        )
        resumed = terminal(queue_run("fixture-run-stock-resume"))
        dump(scratch / "resumed-run.json", resumed)
        wait_exit(worker_log, 0, count=2)
        if (resumed["status"], resumed["settings_version"], resumed["counts"]) != (
            "completed",
            current["version"],
            {"total": 1, "completed": 1},
        ):
            raise AssertionError(
                "Resume must apply the next settings version to one sale"
            )
        done = http("GET", "/batches/" + batch_id)
        dump(scratch / "batch.json", done)
        if (done["status"], done["pending_count"]) != ("finished", 0):
            raise AssertionError("Resume left the synthetic batch open")
        for run, nik in ((stock, CUSTOMERS["stock"]), (resumed, "357305****000006")):
            (path,) = reports.rglob(
                f"{run['report_run_id']}/operators/{OPERATOR}/items.jsonl"
            )
            if [str(row["nik"]) for row in read_lines(path)] != [nik]:
                raise AssertionError(
                    "Report did not reflect masking from the claimed settings"
                )


def check_sequence(
    cluster: Path,
    scratch: Path,
    admin: str,
    name: str,
    shop: DummyShop,
) -> None:
    ledger = read_ledger(shop, False)
    database = database_snapshot(cluster, name, admin)
    journal = journal_snapshot(scratch / "local/TaskBot/quota-recovery")
    dump(scratch / "ledger.json", ledger)
    dump(scratch / "final-db.json", database)
    dump(scratch / "journal.json", journal)
    if (
        [event[2] for event in ledger["events"] if event[1] == "lookup"]
        != ["direct", "stock", "later"]
        or ledger["receipts"] != [[OPERATOR, "direct"], [OPERATOR, "later"]]
        or journal
    ):
        raise AssertionError(
            "Unexpected shop order, receipt ledger or undrained journal"
        )
    receipts = sorted(
        (table, str(nik), status)
        for _, table, nik, _, status in database["taskbot_quota_receipts"]["rows"]
    )
    if receipts != sorted(
        [
            ("OPERATOR_1", CUSTOMERS["direct"], "completed"),
            ("OPERATOR_1", CUSTOMERS["later"], "completed"),
        ]
    ):
        raise AssertionError("Unexpected receipt rows after stock resume")
    if (scratch / "browser-isolation.log").read_text(encoding="utf-8").splitlines() != [
        "Firefox route aborted the non-loopback probe"
    ] * 3:
        raise AssertionError("Expected one isolated browser per execution")


def exercise(cluster: Path, scratch: Path, admin: str, case: str) -> None:
    sys.path.insert(0, str(PROJECT))
    from src.shared.credential_cipher import generate_key

    settlement = case in SETTLEMENT_CASES
    hold = case in HOLD_CASES
    month_rule = case == MONTH_RULE
    database_queue = case in DATABASE_CASES or case == "db_settlement" or month_rule
    served: DummyShop | WorkerShop = (
        HoldShop(0, PLANNED[case])
        if hold
        else WorkerShop(0)
        if case in BATCH_CASES or month_rule
        else DummyShop(
            0,
            customers={**CUSTOMERS, **OUTSIDE_CUSTOMERS, **SETTLEMENT_CUSTOMERS},
        )
    )
    with (
        served as shop,
        test_role(cluster, admin, "api") as (login, password),
        (
            test_role(cluster, admin, "preview")
            if database_queue
            else nullcontext(("", ""))
        ) as (reader, reader_password),
        disposable_database(
            cluster,
            admin,
            "direct",
            accounts=(
                ()
                if hold
                else settlement_seed(case)
                if settlement
                else SEED
                if month_rule
                else seed_for(case),
            ),
            clear_operator_tables=hold or case in OUTSIDE_CASES,
        ) as name,
        ExitStack() as files,
    ):
        isolated_port(shop.origin)
        install_schema(cluster, name, admin, login)
        if settlement:
            install_settlement(cluster, name, admin, login)
        if hold:
            install_holds(cluster, name, admin, login)
        env = child_environment(scratch, cluster, shop.origin, name, "direct", admin)
        env.update(
            HARNESS_SHOP_ORIGIN=shop.origin,
            TASKBOT_SECRET_KEY=generate_key(),
            TASKBOT_WORKER_POLL_SECONDS="0.2",
        )
        reports = scratch / "reports"
        reports.mkdir()
        passfile = scratch / "api-pgpass"
        files.callback(passfile.unlink, missing_ok=True)
        passfile.write_text(
            f"{HOST}:{PORT}:{name}:{login}:{password}\n", encoding="ascii"
        )
        preview_passfile = scratch / "pgpass"
        if reader:
            grant_preview(cluster, name, admin, reader, writable=case == "db_writable")
            files.callback(preview_passfile.unlink, missing_ok=True)
            preview_passfile.write_text(
                f"{HOST}:{PORT}:{name}:{reader}:{reader_password}\n", encoding="ascii"
            )
            env.update(
                PGPASSFILE=str(preview_passfile),
                DB_PREVIEW_USER={"db_missing": "", "db_writer": "postgres"}.get(
                    case, reader
                ),
            )
        if month_rule:
            install_month_rule(cluster, name, admin, login, reader, HELD)
            with passfile.open("a", encoding="ascii") as entries:
                entries.write(f"{HOST}:{PORT}:{name}:{reader}:{reader_password}\n")
        server_env = {
            **{
                key: env[key]
                for key in (
                    "APPDATA",
                    "LOCALAPPDATA",
                    "USERPROFILE",
                    "TEMP",
                    "TMP",
                    "PYTHON_DOTENV_DISABLED",
                    "DB_HOST",
                    "DB_PORT",
                    "DB_NAME",
                    "TASKBOT_SECRET_KEY",
                )
            },
            **system_environment(),
            "DB_API_USER": login,
            "PGPASSFILE": str(passfile),
            "TASKBOT_API_TOKEN": token_urlsafe(32),
            # The API's batch intake applies Rekap holds only with the switch on.
            **(SWITCHES if settlement else HOLD_SWITCHES if hold else {}),
            # The owner's review list reads through the preview login.
            **({"DB_PREVIEW_USER": reader} if month_rule else {}),
        }
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            dump(scratch / "initial-db.json", database_snapshot(cluster, name, admin))
            dump(
                scratch / "destinations.json",
                {
                    "database": name,
                    "api_role": login,
                    "preview_role": reader,
                    "shop": shop.origin,
                },
            )
            with process(
                "api_http.py", scratch, server_env, cluster, log="api.log"
            ) as server:
                marker = scratch / "api-origin.txt"

                def api_ready() -> str:
                    if server.poll() is not None:
                        raise RuntimeError("Test API exited before startup")
                    return (
                        marker.read_text(encoding="ascii") if marker.is_file() else ""
                    )

                origin = wait_for(api_ready, bool, "isolated API socket")
                token = server_env["TASKBOT_API_TOKEN"]

                def http(method: str, path: str, **kwargs: Any) -> Any:
                    return request(origin, token, method, "/v1" + path, **kwargs)

                def ready() -> bool:
                    try:
                        result: object = http("GET", "/health")
                        return result == {"status": "ok"}
                    except ConnectionError, TimeoutError:
                        return False

                wait_for(ready, bool, "API health")
                current = http("GET", "/settings")
                settings = http(
                    "PATCH",
                    "/settings",
                    body={
                        "url_application": shop.origin,
                        "headless": True,
                        "mask_nik": False,
                        "max_concurrent_accounts": 1,
                        "customer_update_min_interval_seconds": 0,
                        "customer_update_jitter_seconds": 0,
                        "database_queue_enabled": database_queue,
                    },
                    **{"If-Match": str(current["version"])},
                )
                http(
                    "POST",
                    "/operators",
                    status=201,
                    body={
                        "operator_id": OPERATOR,
                        "display_name": "Fixture 1",
                        "legacy_table": "OPERATOR_1",
                        "email": EMAIL,
                        "pin": PIN,
                    },
                )
                group = f"/operators/{OPERATOR}"
                if isinstance(shop, HoldShop):
                    hold_case(
                        case,
                        Rehearsal(
                            cluster,
                            scratch,
                            env,
                            admin,
                            name,
                            shop,
                            http,
                            process,
                            wait_for,
                        ),
                    )
                elif isinstance(shop, WorkerShop) and month_rule:
                    month_rule_case(
                        cluster,
                        scratch,
                        env,
                        admin,
                        name,
                        reader,
                        reader_password,
                        shop,
                        http,
                        process,
                        wait_for,
                        wait_exit,
                    )
                elif isinstance(shop, WorkerShop):
                    parallel_batches(
                        cluster,
                        scratch,
                        env,
                        admin,
                        name,
                        case,
                        shop,
                        http,
                        process,
                        wait_for,
                        wait_exit,
                    )
                elif case in SWITCH_CASES:
                    switch_case(
                        case,
                        cluster,
                        scratch,
                        env,
                        admin,
                        name,
                        shop,
                        http,
                        process,
                        wait_for,
                        wait_exit,
                        settings["version"],
                    )
                elif settlement:
                    settlement_case(
                        cluster,
                        scratch,
                        env,
                        admin,
                        name,
                        reader,
                        reader_password,
                        case,
                        shop,
                        http,
                        process,
                        wait_for,
                        wait_exit,
                    )
                elif case in DATABASE_CASES:
                    database_case(
                        cluster,
                        scratch,
                        env,
                        admin,
                        name,
                        reader,
                        reader_password,
                        case,
                        shop,
                        http,
                        process,
                        wait_for,
                        wait_exit,
                    )
                else:
                    batch_case(
                        cluster,
                        scratch,
                        env,
                        admin,
                        name,
                        case,
                        shop,
                        http,
                        group,
                        settings["version"],
                    )
        finally:
            shop.shutdown()
            thread.join()
    dump(
        scratch / "cleanup.json",
        {
            "database_dropped": name,
            "role_dropped": login,
            "preview_role_dropped": reader or None,
        },
    )


def batch_case(
    cluster: Path,
    scratch: Path,
    env: dict[str, str],
    admin: str,
    name: str,
    case: str,
    shop: DummyShop,
    http: Callable[..., Any],
    group: str,
    version: int,
) -> None:
    labels = ("stock", "later") if case == "sequence" else ("direct",)
    numbers = ",".join(CUSTOMERS[label] for label in labels)
    inline = None
    if case == "run_all_input":
        response = http(
            "POST",
            "/runs",
            body={"operator_ids": [OPERATOR], "customer_numbers": {OPERATOR: numbers}},
            status=202,
            **{"Idempotency-Key": "t5-run-all-input"},
        )
        dump(scratch / "run-all.json", response)
        (inline,) = response["runs"]
        if (
            response["mode"] != "input"
            or response["skipped"]
            or (inline["source"], inline["area"], inline["status"])
            != ("batch", None, "queued")
            or not inline["batch_id"]
        ):
            raise AssertionError("Run-all did not create the inline-list batch")
        batch = http("GET", "/batches/" + inline["batch_id"])
    else:
        batch = http(
            "POST",
            group + "/batches",
            status=201,
            body={"customer_numbers": numbers},
            **{"Idempotency-Key": "fixture-batch-direct"},
        )
    if batch["pending_count"] != len(labels):
        raise AssertionError("Expected each synthetic customer to be queued")

    def queue_run(key: str) -> str:
        if inline is not None:
            if key != "fixture-run-direct":
                raise AssertionError("Run-all input must queue exactly one run")
            return str(inline["run_id"])
        queued = http(
            "POST",
            group + "/runs",
            status=202,
            body={"source": "batch", "batch_id": batch["batch_id"]},
            **{"Idempotency-Key": key},
        )
        if queued["status"] != "queued":
            raise AssertionError("HTTP intake must queue the run")
        return str(queued["run_id"])

    def terminal(run: str) -> dict[str, Any]:
        return wait_for(
            lambda: http("GET", "/runs/" + run),
            lambda row: row["status"] not in {"queued", "running"},
            "terminal API status",
        )

    if case == "sequence":
        sequence(
            cluster,
            scratch,
            env,
            http,
            queue_run,
            terminal,
            batch["batch_id"],
            version,
        )
        check_sequence(cluster, scratch, admin, name, shop)
    else:
        single_run(
            cluster,
            scratch,
            env,
            http,
            queue_run,
            terminal,
            batch["batch_id"],
            version,
            admin,
            name,
            shop,
            case,
        )
        if case == "parity":
            compare_pair(cluster, scratch, admin, shop)


def single_run(
    cluster: Path,
    scratch: Path,
    env: dict[str, str],
    http: Callable[..., Any],
    queue_run: Callable[[str], str],
    terminal: Callable[[str], dict[str, Any]],
    batch_id: str,
    version: int,
    admin: str,
    name: str,
    shop: DummyShop,
    case: str,
) -> None:
    reports = scratch / "reports"
    run_id = queue_run("fixture-run-direct")
    worker = {
        **env,
        "HARNESS_CRASH_AFTER_CONFIRM": str(int(case == "crash")),
    }
    with process(
        "entry.py",
        scratch,
        worker,
        cluster,
        reports,
        "supervisor",
        log="worker.log",
    ):
        result = terminal(run_id)
        dump(scratch / "run.json", result)
        if case == "crash" and result["report_run_id"] is None:
            raise AssertionError("The crashed worker did not link its report at start")
        wait_exit(scratch / "worker.log", 77 if case == "crash" else 0)
    if result["settings_version"] != version:
        raise AssertionError("Worker did not claim the configured settings")
    if case == "crash":
        check_crash(cluster, scratch, admin, name, shop, result)
        summary = http("GET", f"/runs/{run_id}/summary")
        if summary["running"] or summary["status"] != "needs_review":
            raise AssertionError("The crashed run's partial summary must be terminal")
        retry = queue_run("fixture-run-recovery")
        recover_env = {**env, "HARNESS_REPORT_SUFFIX": "ab02"}
        with process(
            "entry.py",
            scratch,
            recover_env,
            cluster,
            reports,
            "supervisor",
            log="restarted-worker.log",
        ):
            recovered = terminal(retry)
            dump(scratch / "recovered-run.json", recovered)
            wait_exit(scratch / "restarted-worker.log", 0)
        # The supervisor writes the known sale before it claims the run, so the run finds
        # no customer to sell to. It never logs in and has no report. check_delivery()
        # proves the rest: one sale, one login, the receipt of the crashed event.
        if (
            recovered["status"],
            recovered["status_reason"],
            recovered["report_run_id"],
        ) != ("completed", "nothing_to_process", None):
            raise AssertionError("Restart did not deliver the sale before its claim")
        final_batch = http("GET", "/batches/" + batch_id)
        dump(scratch / "batch.json", final_batch)
        if (final_batch["status"], final_batch["pending_count"]) != ("finished", 0):
            raise AssertionError("The sold customer remains in the batch")
    else:
        if (
            result["status"],
            result["execution_status"],
            result["persistence_status"],
        ) != (
            "completed",
            "completed",
            "successful",
        ):
            raise AssertionError("Supervisor did not complete the sale")
        final_batch = http("GET", "/batches/" + batch_id)
        dump(scratch / "batch.json", final_batch)
        if (final_batch["status"], final_batch["pending_count"]) != (
            "finished",
            0,
        ):
            raise AssertionError("Completed customer remains in the batch")
    check_delivery(cluster, scratch, admin, name, shop, case)


def check_crash(
    cluster: Path,
    scratch: Path,
    admin: str,
    name: str,
    shop: DummyShop,
    result: dict[str, Any],
) -> None:
    if (result["status"], result["status_reason"]) != (
        "needs_review",
        "worker_stopped_during_run",
    ):
        raise AssertionError("Crash did not leave the run for review")
    ledger = read_ledger(shop, False)
    database = database_snapshot(cluster, name, admin)
    journal = journal_snapshot(scratch / "local/TaskBot/quota-recovery")
    dump(scratch / "crash-ledger.json", ledger)
    dump(scratch / "crash-db.json", database)
    dump(scratch / "crash-journal.json", journal)
    if ledger["receipts"] != [[OPERATOR, "direct"]] or database.get(
        "taskbot_quota_receipts", {}
    ).get("rows"):
        raise AssertionError(
            "Crash cut point must be after sale and before database delivery"
        )
    if len(journal) != 1 or journal[0][2] != 2:
        raise AssertionError("Crash must leave one confirmed journal event")


def check_delivery(
    cluster: Path,
    scratch: Path,
    admin: str,
    name: str,
    shop: DummyShop,
    case: str,
) -> None:
    ledger = read_ledger(shop, False)
    database = database_snapshot(cluster, name, admin)
    journal = journal_snapshot(scratch / "local/TaskBot/quota-recovery")
    dump(scratch / "ledger.json", ledger)
    dump(scratch / "final-db.json", database)
    dump(scratch / "journal.json", journal)
    if ledger != {
        "events": [
            [OPERATOR, "login", ""],
            [OPERATOR, "lookup", "direct"],
            [OPERATOR, "submit", "direct"],
        ],
        "receipts": [[OPERATOR, "direct"]],
    }:
        raise AssertionError("Expected exactly one shop sale with no replay")
    [(key, table, customer, _, status)] = database["taskbot_quota_receipts"]["rows"]
    if (table, str(customer), status) != (
        "OPERATOR_1",
        CUSTOMERS["direct"],
        "completed",
    ) or journal:
        raise AssertionError(
            "Expected the same single sale persisted and a drained journal"
        )
    if case == "crash":
        if key != read_json(scratch / "crash-journal.json")[0][1]:
            raise AssertionError("Recovered receipt differs from the ready event")
    else:
        (path,) = (scratch / "reports").rglob("items.jsonl")
        [(nik, status)] = [(str(row["nik"]), row["status"]) for row in read_lines(path)]
        if (nik, status) != (CUSTOMERS["direct"], "completed"):
            raise AssertionError("Report did not record the confirmed sale")
    if (scratch / "browser-isolation.log").read_text(encoding="utf-8").splitlines() != [
        "Firefox route aborted the non-loopback probe"
    ]:
        raise AssertionError("Expected a single isolated browser context")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "case",
        choices=(
            "direct",
            "crash",
            "sequence",
            "parity",
            "run_all_input",
            *BATCH_CASES,
            MONTH_RULE,
            *DATABASE_CASES,
            *SETTLEMENT_CASES,
            *HOLD_CASES,
        ),
    )
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    if os.name != "nt" or os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        parser.error(
            "Run on the isolated Windows Phase 1 test host with dotenv disabled"
        )
    check_dotenv(PROJECT)
    cluster = (Path(os.environ["LOCALAPPDATA"]) / "TaskBot/phase1-pg18").resolve(
        strict=True
    )
    scratch = args.artifact.resolve()
    if (
        not scratch.is_relative_to(cluster / "verification")
        or scratch == cluster / "verification"
    ):
        parser.error("Choose a fresh path below local verification")
    scratch.mkdir()
    exercise(cluster, scratch, os.environ.pop("PILOT_DB_PASSWORD"), args.case)
    print(f"PASS {args.case}: {scratch}")


if __name__ == "__main__":
    main()
