"""Execute the runs queued through the operator API: `uv run --locked api_worker.py`.

The supervisor loop claims queued runs (`src/controllers/run_execution.py`) and starts one
worker process for them: `api_worker.py --execute <run_id>...`. That process builds the
`.env`-shaped values from the database (settings, operators, decrypted credentials) in its
own environment, passes the customer numbers in memory, and runs the CLI's own account
runner, reporter, quota journal and writer, with one shared pacing limiter, like
`main.py`. One process per group of runs keeps masking, logging and pacing per run exactly
as in a CLI run, and a browser crash never takes the supervisor down.

Bootstrap values read from `.env` (everything else comes from the database):
`DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_MAINTENANCE_NAME`,
`DB_PREVIEW_USER`, `PGPASSFILE`, `LOG_*`, `TASKBOT_INTERACTION_DEBUG`, `TASKBOT_SECRET_KEY`
and `TASKBOT_WORKER_POLL_SECONDS`. `TASKBOT_INTERACTION_PAUSE` must be off: the worker runs
unattended. Run it as the same Windows user as the CLI, so both share the quota journal
under `%LOCALAPPDATA%\\TaskBot\\quota-recovery` (operator API plan, F278).
"""

from __future__ import annotations

import dataclasses
import os
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from functools import partial
from pathlib import Path
from threading import Thread
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.controllers.worker_ownership import WorkerDatabase

ROOT = Path(__file__).resolve().parent

BOOTSTRAP_KEYS = (
    "DB_HOST",
    "DB_PORT",
    "DB_NAME",
    "DB_USER",
    "DB_PASSWORD",
    "DB_MAINTENANCE_NAME",
    "DB_PREVIEW_USER",
    "PGPASSFILE",
    "LOG_LEVEL",
    "LOG_FILE_LEVEL",
    "LOG_ROTATION",
    "LOG_RETENTION",
    "LOG_COMPRESSION",
    "TASKBOT_INTERACTION_DEBUG",
    "TASKBOT_INTERACTION_PAUSE",
    "TASKBOT_SECRET_KEY",
    "TASKBOT_WORKER_POLL_SECONDS",
    "TASKBOT_QUOTA_DEFERRED_EVENTS",
)
# Values the database now owns. Removed from the worker process so a stale `.env` line
# can never add an operator, credential or customer list to an API run.
_DATABASE_OWNED = re.compile(
    r"^(?:EMAIL|PIN|NIK|OPERATOR_ID|URL_APPLICATION|HEADLESS|MASK|MAX_CONCURRENT_ACCOUNTS|"
    r"USE_DATABASE_CUSTOMERS|DB_PREVIEW_FIRST_PROCESSING_DAY|"
    r"CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS|CUSTOMER_UPDATE_JITTER_SECONDS)$|"
    r"^(?:EMAIL|PIN|NIK|NAME_OPERATORS)_\d+$|^OPERATOR_\d+_ID$",
    re.IGNORECASE,
)


def bootstrap_environment(source: Mapping[str, str]) -> dict[str, str]:
    values = {key: source[key] for key in BOOTSTRAP_KEYS if source.get(key, "").strip()}
    if values.get("TASKBOT_INTERACTION_PAUSE", "").strip().casefold() in {
        "1",
        "true",
        "on",
        "yes",
    }:
        raise SystemExit(
            "TASKBOT_INTERACTION_PAUSE must be off for the unattended worker."
        )
    return values


def _poll_seconds(source: Mapping[str, str]) -> float:
    raw = source.get("TASKBOT_WORKER_POLL_SECONDS", "").strip() or "2.0"
    value = float(raw)
    if not 0.2 <= value <= 3600:
        raise SystemExit("TASKBOT_WORKER_POLL_SECONDS must be between 0.2 and 3600.")
    return value


# --- Supervisor ------------------------------------------------------------------------


def supervise(stop_file: Path | None = None) -> None:
    from src.controllers import run_execution, worker_ownership
    from src.controllers.dedupe_execution import (
        DedupeDiscoveryTimeout,
        process_next_job,
        purge_plans,
    )
    from src.database.app_store.connection import AppDatabase
    from src.database.operator_quota_store.operator_targets import DatabaseConfig
    from src.shared.environment import load_environment

    source = load_environment(dotenv_path=ROOT / ".env")
    bootstrap = bootstrap_environment(source)
    poll = _poll_seconds(source)
    config = DatabaseConfig.from_env(bootstrap, load_env_file=False)
    database = worker_ownership.supervisor_database(AppDatabase.for_writer(config))

    def stopping() -> bool:
        return stop_file is not None and stop_file.exists()

    _take_gate(database, stopping)
    stopped = _recover(database, stopping)
    if stopped is None:
        return
    print(
        f"TaskBot worker started; {len(stopped)} interrupted runs marked needs_review.",
        flush=True,
    )
    child_environment = {
        key: value
        for key, value in os.environ.items()
        if not _DATABASE_OWNED.match(key)
    }
    child_environment.update(bootstrap, PYTHON_DOTENV_DISABLED="1")
    recovery_enabled = source.get(
        "TASKBOT_API_RECOVERY_ACTIONS", ""
    ).strip().casefold() in {"1", "true"}
    dedupe_enabled = True
    next_dedupe_purge = 0.0
    next_dedupe_discovery = 0.0

    while not stopping():
        _keep_gate(database)
        run_execution.apply_retention(database)
        if stopping():
            break
        try:
            claimed = run_execution.claim_runs(database, config)
        except worker_ownership.ReceiptAccessError as exc:
            raise SystemExit(f"{exc} Nothing was claimed.") from None
        except worker_ownership.WorkerOwnershipError as exc:
            raise SystemExit(
                f"{exc} Nothing was claimed. If it names a queued run, start only "
                "api_server.py, cancel that run and queue it again."
            ) from None
        if not claimed:
            if recovery_enabled:
                from src.controllers.recovery_actions import process_next_recovery

                try:
                    process_next_recovery(database, config)
                except Exception as exc:  # noqa: BLE001 - maintenance must never end supervision.
                    recovery_enabled = False
                    print(
                        f"Recovery paused for this worker: {type(exc).__name__}",
                        file=sys.stderr,
                        flush=True,
                    )
            if dedupe_enabled and time.monotonic() >= next_dedupe_discovery:
                try:
                    process_next_job(database, config)
                    if time.monotonic() >= next_dedupe_purge:
                        purge_plans(database)
                        next_dedupe_purge = time.monotonic() + 3600
                except DedupeDiscoveryTimeout:
                    next_dedupe_discovery = time.monotonic() + 5
                except Exception as exc:  # noqa: BLE001 - maintenance must never end sales supervision.
                    dedupe_enabled = False
                    print(
                        f"Deduplication paused for this worker: {type(exc).__name__}",
                        file=sys.stderr,
                        flush=True,
                    )
            if stop_file is None:
                time.sleep(poll)
            else:
                deadline = time.monotonic() + poll
                while not stopping() and (remaining := deadline - time.monotonic()) > 0:
                    time.sleep(min(remaining, 0.2))
            continue
        ids = [str(run.run_id) for run in claimed]
        print(f"Starting {len(ids)} runs: {' '.join(ids)}", flush=True)
        launch = (
            partial(subprocess.call, creationflags=subprocess.CREATE_NO_WINDOW)
            if os.name == "nt" and stop_file is not None
            else subprocess.call
        )
        stop_args = ["--stop-file", str(stop_file)] if stop_file is not None else []
        code = launch(
            [
                sys.executable,
                str(ROOT / "api_worker.py"),
                "--execute",
                *stop_args,
                *ids,
            ],
            cwd=ROOT,
            env=child_environment,
        )
        left = _recover(database, stopping, [run.run_id for run in claimed])
        if left is None:
            return
        print(f"Runs finished (exit {code}); {len(left)} left for review.", flush=True)


def _take_gate(database: WorkerDatabase, stopping: Callable[[], bool]) -> None:
    """Become the only supervisor. A worker that just ended may need a moment to leave."""
    from src.controllers.worker_ownership import WorkerAlreadyRunningError

    deadline = time.monotonic() + 10
    while True:
        try:
            database.gate.ensure()
            return
        except WorkerAlreadyRunningError as exc:
            if stopping() or time.monotonic() >= deadline:
                raise SystemExit(f"{exc} This one stops without changes.") from None
            time.sleep(0.5)


def _keep_gate(database: WorkerDatabase) -> None:
    from src.controllers.worker_ownership import WorkerAlreadyRunningError

    try:
        if database.gate.ensure():
            print("The worker took its database lock again.", flush=True)
    except WorkerAlreadyRunningError as exc:
        raise SystemExit(f"{exc} This one stops.") from None


def _recover(
    database: WorkerDatabase,
    stopping: Callable[[], bool],
    run_ids: Sequence[uuid.UUID] | None = None,
) -> list[uuid.UUID] | None:
    """Recover interrupted runs once no process executes them; None when stopped first."""
    from src.controllers import run_execution
    from src.controllers.worker_ownership import (
        MissingReceiptError,
        ReceiptAccessError,
        RunStillActiveError,
    )

    announced = False
    while True:
        _keep_gate(database)
        try:
            if run_ids is None:
                return run_execution.recover_interrupted_runs(database)
            return run_execution.recover_interrupted_runs(database, run_ids)
        except RunStillActiveError as exc:
            if not announced:
                print(f"{exc} Waiting for it to finish.", flush=True)
                announced = True
            if stopping():
                return None
            time.sleep(1)
        except MissingReceiptError as exc:
            raise SystemExit(
                f"{exc} Nothing was changed. Make sure that no TaskBot worker runs on "
                "any PC, then run: uv run --locked api_worker.py --release-unowned"
            ) from None
        except ReceiptAccessError as exc:
            raise SystemExit(f"{exc} Nothing was changed.") from None


def release_unowned() -> None:
    """Send runs without a receipt on this PC to review. Only the owner decides this."""
    from src.controllers import worker_ownership
    from src.database.app_store.connection import AppDatabase
    from src.database.operator_quota_store.operator_targets import DatabaseConfig
    from src.shared.environment import load_environment

    bootstrap = bootstrap_environment(load_environment(dotenv_path=ROOT / ".env"))
    config = DatabaseConfig.from_env(bootstrap, load_env_file=False)
    database = worker_ownership.supervisor_database(
        AppDatabase.for_writer(config), allow_missing=True
    )
    _take_gate(database, lambda: True)
    released = _recover(database, lambda: True)
    if released is None:
        raise SystemExit("Nothing was changed.")
    print(f"{len(released)} interrupted runs marked needs_review.", flush=True)


# --- One worker process ----------------------------------------------------------------


def execute(run_ids: Sequence[uuid.UUID], stop_file: Path | None = None) -> int:
    """Run claimed runs in this process, the way `main.main()` runs the `.env` accounts.

    The runs' receipts stay locked until the last write, so no other process can recover
    or execute them. Only the supervisor sends an unfinished run to review.
    """
    from src.controllers.worker_ownership import RunReceipts, WorkerOwnershipError

    with ExitStack() as held:
        try:
            held.enter_context(RunReceipts.local().execute_once(run_ids))
        except WorkerOwnershipError as exc:
            print(f"Refused to execute: {exc}", file=sys.stderr)
            return 1
        return _execute_owned(run_ids, stop_file)


def _execute_owned(run_ids: Sequence[uuid.UUID], stop_file: Path | None) -> int:
    from src.controllers import run_execution
    from src.database.app_store.connection import AppDatabase
    from src.database.operator_quota_store.operator_targets import DatabaseConfig
    from src.shared.credential_cipher import CredentialCipher

    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    for key in [key for key in os.environ if _DATABASE_OWNED.match(key)]:
        del os.environ[key]
    bootstrap = bootstrap_environment(os.environ)
    database_config = DatabaseConfig.from_env(bootstrap, load_env_file=False)
    database = AppDatabase.for_writer(database_config)
    cipher = CredentialCipher.from_env(bootstrap, load_env_file=False)
    try:
        settings, prepared = run_execution.prepare_runs(database, cipher, run_ids)
    except Exception as exc:  # noqa: BLE001 - nothing ran; the runs go to review.
        error_type = type(exc).__name__
        print(f"Could not prepare the runs: {error_type}", file=sys.stderr, flush=True)
        try:
            # Keep the error name on the runs; the supervisor's recovery would only
            # say that the worker stopped.
            run_execution.record_preparation_failure(database, run_ids, error_type)
        except Exception as record_exc:  # noqa: BLE001 - the supervisor still recovers them.
            print(
                "Could not record the preparation failure: "
                f"{type(record_exc).__name__}",
                file=sys.stderr,
                flush=True,
            )
        return 1
    to_run = [
        run for run in prepared if run.customer_numbers or run.run.source != "batch"
    ]
    for run in prepared:
        if run not in to_run:
            run_execution.finish_run(
                database, run, outcome={}, customer_outcomes={}, report_run_id=None
            )
    if not to_run:
        return 0
    os.environ.update(run_execution.run_environment(settings, to_run))
    run_accounts = (
        _run_accounts
        if stop_file is None
        else partial(_run_accounts, stop_file=stop_file)
    )
    return run_accounts(
        database,
        to_run,
        report_database=AppDatabase.for_writer(database_config, connect_timeout=2),
    )


def _customer_outcomes(rows: Sequence[Any], *, deferrals: bool) -> dict[str, str]:
    from src.shared.transaction_outcome import SALE_UNCONFIRMED

    return {
        str(row.nik): (
            SALE_UNCONFIRMED
            if deferrals and row.error_label == SALE_UNCONFIRMED
            else str(row.status)
        )
        for row in rows
    }


def _run_accounts(
    database: Any,
    prepared: Sequence[Any],
    *,
    report_database: Any,
    stop_file: Path | None = None,
) -> int:
    import main as cli
    from src.business_workflow.operator_run.account_runner import AccountRunner
    from src.controllers import run_execution
    from src.database.customer_selection_preview import OutsideSales
    from src.database.quota_delivery.quota_journal import quota_deferrals_enabled
    from src.shared.rekap_settlement_projection import settlement_enabled
    from src.shared.settings import AppSettings

    settings = AppSettings.from_env(load_env_file=False)
    by_operator = {run.run.operator_id: run for run in prepared}
    settings = dataclasses.replace(
        settings,
        accounts=tuple(
            dataclasses.replace(
                account, nik=by_operator[account.operator_id].customer_numbers
            )
            for account in settings.accounts
        ),
    )
    config = cli.Config(settings=settings)
    run_context = config.run_context
    logging_meta = cli.configure_logging(run_context=run_context)
    cli.logger.bind(
        event="run.started",
        run_id=logging_meta["run_id"],
        source="operator_api",
        api_runs=[str(run.run.run_id) for run in prepared],
    ).info("TaskBot API run started")
    account_configs = config.account_configs()
    outcomes: dict[str, dict[str, Any]] = {
        account.operator_id: {} for account in account_configs
    }
    reporters: dict[str, Any] = {}
    results: list[tuple[str, bool]] = []
    status = "failed"
    failure: str | None = None
    cli._write_run_meta(run_context, account_configs, status="running")

    run_ids = [run.run.run_id for run in prepared]

    def log_link_failure(exc: Exception) -> None:
        cli.logger.bind(
            event="run.report_link_failed",
            error_type=type(exc).__name__,
            api_runs=[str(run_id) for run_id in run_ids],
        ).warning("Could not link the live report")

    def link_report() -> None:
        try:
            run_execution.link_running_reports(
                report_database, run_ids, run_context.run_id
            )
        except Exception as exc:  # noqa: BLE001 - display-only link.
            log_link_failure(exc)

    # Even a connection stalled beyond libpq's timeout cannot hold up the sale.
    try:
        Thread(target=link_report, name="live-report-link", daemon=True).start()
    except Exception as exc:  # noqa: BLE001 - display-only link.
        log_link_failure(exc)
    update_limiter = cli._build_customer_update_rate_limiter()

    def reporter_factory(**kwargs: Any) -> Any:
        reporter = cli.TransactionReporter(run_context=run_context, **kwargs)
        reporters[str(kwargs.get("operator"))] = reporter
        return reporter

    def settlement_factory(prepared_run: Any) -> Any:
        """The in-run Rekap settlement of any run, only with the switch on (DEC-091)."""
        if not settlement_enabled():
            return None
        from src.controllers.rekap_recovery import run_settlement

        return lambda reporter, syncer: run_settlement(
            database,
            prepared_run.run,
            prepared_run.legacy_table,
            reporter=reporter,
            syncer=syncer,
        )

    def customer_fence(run: Any) -> Any:
        """With the switch on, the customers whose sale is still being settled (DEC-091).

        The database queue leaves a final decision to its own rules (`queue_rules`). A
        sale written to an operator table since the run was claimed fences too, so a
        customer chosen before another run sold it is not sold again (`sold_since`).
        """
        if not settlement_enabled():
            return None
        return partial(
            run_execution.held_customer_numbers,
            database,
            queue_rules=run.source == "database_queue",
            sold_since=run.started_at,
        )

    def run_account(account: Any) -> tuple[str, bool]:
        run = by_operator[account.operator_id].run
        syncer = (
            cli.DatabaseReportSyncer(api_run_id=run.run_id)
            if quota_deferrals_enabled()
            else cli.DatabaseReportSyncer()
        )
        runner = AccountRunner(
            reporter_factory=reporter_factory,
            limiter_factory=partial(
                cli._build_skip_rate_limiter, update_limiter=update_limiter
            ),
            browser_session_factory=cli.BrowserSession,
            transaction_processor_factory=cli.TransactionProcessor,
            report_syncer=syncer,
            logger=cli.logger,
            outcome=outcomes[account.operator_id],
            database_area=run.area or "inside"
            if run.source == "database_queue"
            else None,
            outside_sales=None
            if run.outside_sales is None
            else OutsideSales(**run.outside_sales),
            max_items=run.max_items,
            should_stop=None if stop_file is None else stop_file.exists,
            settlement_factory=settlement_factory(by_operator[account.operator_id]),
            customer_fence=customer_fence(run),
        )
        return cli.process_account(account, account_runner=runner)

    try:
        results = cli.process_accounts(
            account_configs,
            run_account=run_account,
            log=cli.logger,
            outcomes=outcomes,
            max_concurrent_accounts=getattr(config, "max_concurrent_accounts", None),
        )
        status = cli._aggregate_run_status(account_configs, results, outcomes)
        cli._print_run_summary(run_context, account_configs, outcomes=outcomes)
    except Exception as exc:  # noqa: BLE001 - recorded on each run below.
        failure = f"worker_error:{type(exc).__name__}"
        cli.logger.bind(event="run.failed", run_id=logging_meta["run_id"]).exception(
            "TaskBot API run failed"
        )
    finally:
        # Also on an interrupt: the report folder says how far the run got. The runs
        # themselves stay `running` then, and the supervisor marks them needs_review.
        cli._write_run_meta(
            run_context,
            account_configs,
            status=status,
            results=results,
            outcomes=outcomes,
        )
    for run in prepared:
        operator_id = run.run.operator_id
        customer_outcomes, holds = _customer_results(reporters.get(operator_id))
        run_execution.finish_run(
            database,
            run,
            outcome=outcomes.get(operator_id, {}),
            customer_outcomes=customer_outcomes,
            report_run_id=run_context.run_id,
            failure=failure,
            **({} if holds is None else {"holds": holds}),
        )
    cli.logger.bind(
        event="run.completed", run_id=logging_meta["run_id"], status=status
    ).info(f"TaskBot API run finished with status: {status}")
    cli.logger.complete()
    # Like main.py: only an operational failure is a failed exit.
    return 1 if status == "failed" or failure is not None else 0


def _customer_results(reporter: Any) -> tuple[dict[str, str], dict[str, str] | None]:
    """Each customer's batch outcome, and with Rekap settlement on, the run's holds.

    With settlement on, an Unverified sale's outcome is `unverified` (held, never
    retried) and a settled one its effective outcome. Off, the reporter's status, or
    `sale_unconfirmed` for a mode 1 hold (DEC-077).
    """
    from src.database.quota_delivery.quota_journal import quota_deferrals_enabled
    from src.shared.rekap_settlement_projection import settlement_enabled

    if reporter is not None and settlement_enabled():
        results = reporter.settlement_batch_results()
        if results is not None:
            return results
    rows = getattr(reporter, "rows", None) or []
    return _customer_outcomes(rows, deferrals=quota_deferrals_enabled()), None


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments[:1] == ["--execute"]:
        if len(arguments) >= 4 and arguments[1] == "--stop-file":
            return execute(
                [uuid.UUID(value) for value in arguments[3:]], Path(arguments[2])
            )
        return execute([uuid.UUID(value) for value in arguments[1:]])
    if len(arguments) == 2 and arguments[0] == "--stop-file":
        supervise(Path(arguments[1]))
        return 0
    if arguments == ["--release-unowned"]:
        release_unowned()
        return 0
    if arguments:
        raise SystemExit(
            "Usage: api_worker.py  (or --release-unowned, or --execute <run_id>...)"
        )
    supervise()
    return 0


if __name__ == "__main__":
    sys.exit(main())
