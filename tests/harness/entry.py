"""Install the fixed fixtures in the isolated CLI process before main.main runs."""

import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack, nullcontext
from datetime import datetime, tzinfo
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit

# The runner uses Python isolated mode, which omits the script directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import psycopg2
from fixture_clock import set_wib
from isolation import (
    DOTENV_FILES,
    HOST,
    MAINTENANCE,
    PG_CONNECT,
    PORT,
    PREVIEW_ROLE,
    PROJECT,
    check_dotenv,
    database_name,
    verify_cluster,
    verify_role_cluster,
)
from loopback import isolated_port
from persistence_fixture import interrupt_persistence
from playwright.sync_api import Browser, BrowserContext, BrowserType, Error, Page, Route
from psycopg2.extensions import connection
from recovery_seed import seed
from worker_schedule import schedule_workers

FIXED = datetime.fromisoformat(
    "2026-12-01T00:05:00+07:00"
    if os.environ.get("PILOT_MONTH_RESET") == "1"
    else "2026-11-23T12:00:00+07:00"
)
# Only a case whose Rekap check compares the run with the shop's own sale times needs it.
REAL_CLOCK = os.environ.get("HARNESS_REAL_CLOCK") == "1"


class FixedClock(datetime):
    @classmethod
    def now(cls, tz: tzinfo | None = None) -> FixedClock:
        value = FIXED.astimezone(tz) if tz else FIXED.astimezone().replace(tzinfo=None)
        return cls.fromisoformat(value.isoformat())


def block_dotenv(event: str, args: tuple[Any, ...]) -> None:
    if (
        event == "open"
        and isinstance(args[0], (str, bytes))
        and Path(os.fsdecode(args[0])).name.casefold() in DOTENV_FILES
    ):
        raise PermissionError("Operational dotenv access is prohibited")


def run(cluster: Path, reports: Path, role: str = "cli", *run_ids: str) -> None:
    check_dotenv(PROJECT)
    scratch = Path.cwd().resolve()
    local = scratch / "local"
    configured_origin = os.environ.get("URL_APPLICATION", "")
    origin = os.environ.get("HARNESS_SHOP_ORIGIN") or configured_origin
    shop_port = isolated_port(origin)
    if "URL_APPLICATION" in os.environ and configured_origin != origin:
        raise RuntimeError("Configured shop differs from the isolated shop origin")
    if (
        os.environ["PYTHON_DOTENV_DISABLED"] != "1"
        or Path(os.environ["LOCALAPPDATA"]) != local
        or Path(os.environ["APPDATA"]) != local
        or os.environ["DB_HOST"] != HOST
        or os.environ["DB_PORT"] != str(PORT)
    ):
        raise RuntimeError("CLI child isolation was not configured")
    name = database_name(os.environ["DB_NAME"])
    verification = cluster / "verification"
    if not scratch.is_relative_to(verification) or not reports.is_relative_to(
        verification
    ):
        raise RuntimeError(
            "CLI working directory and reports must be in verification scratch"
        )
    sys.addaudithook(block_dotenv)
    sys.path.insert(0, str(PROJECT))
    if os.environ.get("PILOT_MONTH_RESET") == "1":
        set_wib()

    import main
    from src.business_workflow.customer_transaction.transaction_processor import (
        TransactionProcessor,
    )
    from src.database.operator_quota_store import operator_store
    from src.database.quota_delivery import recover_quota, report_syncer
    from src.database.quota_delivery.quota_journal import (
        QuotaJournal,
        recovery_directory,
    )
    from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome
    from src.reporting import transaction_report_coordinator as reporter
    from src.reporting.run_summaries import analytics
    from src.shared.run_context import RunContext
    from src.shared.settings import AppSettings

    if recovery_directory() != local / "TaskBot" / "quota-recovery":
        raise RuntimeError("Quota journal is outside CLI scratch state")
    recovery_step = os.environ.get("PILOT_RECOVERY_STEP", "")

    def guarded_connect(*args: object, **kwargs: Any) -> connection:
        target = kwargs.get("dbname")
        user = kwargs.get("user")
        preview = user != MAINTENANCE
        if (
            args
            or kwargs.get("host") != HOST
            or str(kwargs.get("port")) != str(PORT)
            or target not in {name, MAINTENANCE}
            or (
                preview
                and (
                    role not in {"worker", "cli"}
                    or not isinstance(user, str)
                    or user != os.environ.get("DB_PREVIEW_USER")
                    or not PREVIEW_ROLE.fullmatch(user)
                    or target != name
                    or Path(os.environ.get("PGPASSFILE", "")) != scratch / "pgpass"
                    or kwargs.get("options") != "-c search_path=pg_catalog"
                    or "password" in kwargs
                )
            )
        ):
            raise RuntimeError("Unexpected CLI PostgreSQL destination")
        kwargs.setdefault("connect_timeout", 5)
        conn = PG_CONNECT(**kwargs)
        try:
            if preview:
                verify_role_cluster(conn, name)
            else:
                verify_cluster(conn, cluster, target)
        except BaseException:
            conn.close()
            raise
        return conn

    probe_url = "http://192.0.2.1/taskbot-harness-probe"

    launch = BrowserType.launch
    new_context = Browser.new_context

    def guarded_launch(browser: BrowserType, **kwargs: Any) -> Browser:
        if browser.name != "firefox":
            raise RuntimeError("The pilot only supports isolated Firefox")
        hold = {
            "cli": ("HARNESS_HOLD_LEASE", "cli-held-lease", "cli-release-lease"),
            "worker": ("HARNESS_HOLD_WORKER", "worker-held", "worker-release"),
        }.get(role)
        if hold and os.environ.get(hold[0]) == "1":
            (scratch / hold[1]).touch()
            deadline = time.monotonic() + 45
            while not (scratch / hold[2]).is_file():
                if time.monotonic() > deadline:
                    raise RuntimeError(
                        "Timed out waiting for the harness to release browser launch"
                    )
                time.sleep(0.05)
        if os.environ["URL_APPLICATION"] != origin:
            raise RuntimeError("Browser settings differ from the isolated shop origin")
        with (scratch / "browser-launch.log").open("a", encoding="utf-8") as log:
            log.write("Firefox launch requested\n")
        return launch(
            browser,
            **kwargs,
            proxy={"server": "http://127.0.0.1:1", "bypass": HOST},
            firefox_user_prefs={
                "network.captive-portal-service.enabled": False,
                "network.connectivity-service.enabled": False,
                "network.dns.disablePrefetch": True,
                "network.proxy.failover_direct": False,
                "network.trr.mode": 5,
                "media.peerconnection.enabled": False,
                "browser.safebrowsing.downloads.remote.enabled": False,
            },
        )

    def guarded_context(browser: Browser, **kwargs: Any) -> BrowserContext:
        blocked_probe = False

        def local_only(route: Route) -> None:
            nonlocal blocked_probe
            url = urlsplit(route.request.url)
            if (url.scheme, url.hostname, url.port) == ("http", HOST, shop_port):
                route.continue_()
            else:
                blocked_probe |= route.request.url == probe_url
                route.abort()

        # The Rekap check asks for the same block itself.
        ctx = new_context(browser, **{**kwargs, "service_workers": "block"})
        ctx.route("**/*", local_only)
        # An unconnected route cannot reach the shop. Closing it here can
        # block sync Playwright before the callback returns.
        ctx.route_web_socket("**/*", lambda _: None)
        probe = ctx.new_page()
        try:
            probe.goto(probe_url, timeout=5000)
        except Error:
            if not blocked_probe:
                raise
        else:
            raise RuntimeError("Firefox accepted a non-loopback request")
        finally:
            probe.close()
        with (scratch / "browser-isolation.log").open("a", encoding="utf-8") as log:
            log.write("Firefox route aborted the non-loopback probe\n")
        return ctx

    def unsupported_browser(*args: object, **kwargs: object) -> Any:
        raise RuntimeError("This browser entry point has no pilot isolation")

    create_context = RunContext.from_settings

    def fixed_context(settings: AppSettings) -> RunContext:
        return create_context(
            settings,
            now=None if REAL_CLOCK else FIXED,
            suffix=os.environ.get("HARNESS_REPORT_SUFFIX", "ab01"),
            reports_root=reports,
        )

    class FixturePuzzle:
        def __init__(self, page: Page) -> None:
            self.page = page

        def solve(self, _customer: object) -> PuzzleSolveOutcome:
            marker = self.page.locator('meta[name="phase1-fixture"]')
            # A sale lands on the receipt route (DEC-073); the unclear case
            # stays on the submission page.
            url = urlsplit(self.page.url)
            if (
                f"{url.scheme}://{url.netloc}" != origin
                or url.path not in ("/submit", "/merchant/app/sale/struk")
                or marker.count() != 1
                or marker.get_attribute("content") != "locally-submitted"
            ):
                raise RuntimeError("Puzzle fixture requires a local submission")
            return PuzzleSolveOutcome(solved=True, attempts=1)

    def fixture_puzzle(processor: TransactionProcessor) -> FixturePuzzle:
        return FixturePuzzle(processor.page)

    with (
        patch.object(psycopg2, "connect", guarded_connect),
        patch.object(BrowserType, "launch", guarded_launch),
        patch.object(BrowserType, "launch_persistent_context", unsupported_browser),
        patch.object(BrowserType, "connect", unsupported_browser),
        patch.object(BrowserType, "connect_over_cdp", unsupported_browser),
        patch.object(Browser, "new_context", guarded_context),
        patch.object(Browser, "new_page", unsupported_browser),
        patch.object(RunContext, "from_settings", side_effect=fixed_context),
        patch.object(TransactionProcessor, "_get_puzzle_service", fixture_puzzle),
        (
            interrupt_persistence(
                fault,
                reports,
                int(os.environ["NIK_1"].split(",")[0]),
                lambda: guarded_connect(
                    host=HOST,
                    port=PORT,
                    dbname=name,
                    user=MAINTENANCE,
                    password=os.environ["DB_PASSWORD"],
                ),
            )
            if (fault := os.environ.get("PILOT_PERSISTENCE_FAULT"))
            else nullcontext()
        ),
        ExitStack() as recovery,
    ):
        if not REAL_CLOCK:
            recovery.enter_context(
                patch.object(reporter, "now_iso", return_value=FIXED.isoformat())
            )
            for module in (analytics, main, operator_store):
                recovery.enter_context(patch.object(module, "datetime", FixedClock))
        if role in {"supervisor", "worker"}:
            import api_worker
            from src.controllers import run_execution
            from src.database.operator_quota_store.operator_targets import (
                DatabaseConfig,
            )

            if role == "worker":
                if os.environ.get("HARNESS_CRASH_AFTER_CONFIRM") == "1":
                    confirm = QuotaJournal.confirm
                    link = run_execution.link_running_reports
                    linked = Event()

                    def observe_link(*args: Any, **kwargs: Any) -> None:
                        link(*args, **kwargs)
                        linked.set()

                    def crash_worker(
                        journal: QuotaJournal, *args: Any, **kwargs: Any
                    ) -> None:
                        confirm(journal, *args, **kwargs)
                        link_returned = linked.wait(4)
                        main.logger.complete()
                        os._exit(77 if link_returned else 78)

                    recovery.enter_context(
                        patch.object(
                            run_execution, "link_running_reports", observe_link
                        )
                    )
                    recovery.enter_context(
                        patch.object(QuotaJournal, "confirm", crash_worker)
                    )
                raise SystemExit(api_worker.main(["--execute", *run_ids]))

            children = 0

            def isolated_child(
                command: list[str],
                *,
                cwd: Path,
                env: dict[str, str],
                creationflags: int = 0,
            ) -> int:
                nonlocal children
                expected = [sys.executable, str(PROJECT / "api_worker.py"), "--execute"]
                if command[:3] != expected or cwd != PROJECT or len(command) < 4:
                    raise RuntimeError("Unexpected supervisor child command")
                children += 1
                suffix = (
                    env.get("HARNESS_REPORT_SUFFIX", "ab01")
                    if children == 1
                    else f"{children:04x}"
                )
                return subprocess.call(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        str(Path(__file__)),
                        str(cluster),
                        str(reports),
                        "worker",
                        *command[3:],
                    ],
                    cwd=scratch,
                    env={**env, "HARNESS_REPORT_SUFFIX": suffix},
                    creationflags=creationflags,
                )

            with (
                patch.object(
                    api_worker,
                    "subprocess",
                    SimpleNamespace(
                        call=isolated_child,
                        CREATE_NO_WINDOW=subprocess.CREATE_NO_WINDOW,
                    ),
                ),
                patch.object(sys, "argv", [str(PROJECT / "api_worker.py")]),
            ):
                if os.environ.get("HARNESS_OBSERVE_LEASE") == "1":
                    lease_free = run_execution.journal_lease_free

                    def observed_lease(
                        config: DatabaseConfig,
                        table: str,
                        operator: str,
                        held: ExitStack | None = None,
                    ) -> bool:
                        available = lease_free(config, table, operator, held)
                        if not available:
                            (scratch / "worker-saw-held-lease").touch()
                        return available

                    recovery.enter_context(
                        patch.object(
                            run_execution, "journal_lease_free", observed_lease
                        )
                    )
                # For the supervisor these are its options, such as `--stop-file <path>`.
                raise SystemExit(api_worker.main(run_ids))
        if first := os.environ.get("PILOT_WORKER_FIRST"):
            recovery.enter_context(
                schedule_workers(main, first, scratch / "scheduler.jsonl")
            )
        if not recovery_step:
            main.main()
            return
        recovery.enter_context(
            patch.object(
                report_syncer,
                "recovery_directory",
                return_value=scratch.parent / "recovery-journal",
            )
        )
        if recovery_step == "drain":
            recover_quota.main(["operator_01", "drain"])
            return
        if recovery_step == "seed":
            if sales := os.environ.get("HARNESS_SEED_SALES"):
                seed(json.loads(sales))
            else:
                seed()
            return
        if recovery_step == "sell":
            main.main()
            return
        targets = {
            "after_confirm": (QuotaJournal, "confirm"),
            "after_commit": (
                operator_store.OperatorDatabaseManager,
                "sync_report_payloads",
            ),
        }
        target, method = targets[recovery_step]
        original = getattr(target, method)

        def crash_after(instance: Any, *args: Any, **kwargs: Any) -> None:
            original(instance, *args, **kwargs)
            # Retain the completed diagnostic events at this exact cut point.
            main.logger.complete()
            os._exit(77)

        recovery.enter_context(patch.object(target, method, crash_after))
        main.main()


if __name__ == "__main__":
    run(
        Path(sys.argv[1]).resolve(strict=True),
        Path(sys.argv[2]).resolve(strict=True),
        *sys.argv[3:],
    )
