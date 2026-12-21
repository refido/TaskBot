"""Reconcile the held quota events of one stopped operator run with Rekap Penjualan.

Off unless TASKBOT_REKAP_RECOVERY=1. A dry run is the default: it logs in, reads
Rekap through the guarded read-only path and prints what settlement would decide.
--apply also needs TASKBOT_REKAP_SETTLEMENT=1 and settles each event through the
settlement engine. Events that cannot be settled stay held.
"""

# The docstring above is the --help description.
#
# Packages this command joins (Phase 2 plan, "Work packages and ownership"):
#   P1 settlement engine: module `rekap_settlement`. The command calls
#      `Settlement.plan`, `settle` and `replay` and reads the store's records.
#   P4 day check: module `rekap_day`: `check_days`, `collect_history`,
#      `DayPolicy`, `DayGate`, `LocalSale`, `fresh_day_complete`.
#   P5 run state, engine and reports: `src/controllers/rekap_recovery.py`.
#   Local sale history: `rekap_history.ReportHistory`, from the report folders.
# The command imports P1 and P4 by module name and refuses to run while either
# is missing. It also refuses when the read limits differ from the settlement
# policy the owner approved (`rekap_settlement.APPROVED`, DEC-088).

from __future__ import annotations

import argparse
import importlib
import os
import re
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import PurePosixPath
from types import ModuleType
from typing import Any, Protocol, cast
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

from src.business_workflow.operator_run import rekap_observation, rekap_settlement
from src.business_workflow.operator_run.rekap_history import ReportHistory
from src.business_workflow.operator_run.rekap_matching import (
    RekapError,
    detail_matches,
)
from src.business_workflow.operator_run.rekap_observation import (
    unavailable_observation,
)
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.controllers.rekap_recovery import (
    REPORTS_ROOT,
    AppRunScope,
    EngineScope,
    RunStateUnreadable,
    StoppedRun,
    recovery_engine,
)
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import recover_quota
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer
from src.shared.settings import AccountSettings, AppSettings

SETTLEMENT_MODULE = "src.business_workflow.operator_run.rekap_settlement"
DAY_MODULE = "src.business_workflow.operator_run.rekap_day"

SWITCH = "TASKBOT_REKAP_RECOVERY"
SETTLEMENT_SWITCH = "TASKBOT_REKAP_SETTLEMENT"
NO_SALE_SWITCH = "TASKBOT_REKAP_NO_SALE"
DEFERRED_SWITCH = "TASKBOT_QUOTA_DEFERRED_EVENTS"
DEBUG_VARIABLES = ("DEBUG", "PWDEBUG", "TASKBOT_INTERACTION_DEBUG")

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_HELD = 3
EXIT_BUSY = 5
EXIT_INTERRUPTED = 130

# Terminal run states in `src/database/app_store/run_store.py`.
STOPPED_STATES = frozenset(
    {"completed", "completed_with_errors", "failed", "needs_review", "cancelled"}
)
# Run sources in `taskbot_app.run`. Both record their holds by application run (DEC-091).
SETTLED_SOURCES = frozenset({"batch", "database_queue"})
REASON = re.compile(r"[a-z][a-z0-9_]{0,63}")
RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
LOGIN_TIMEOUT_MS = 20_000
INTERRUPTED = "Interrupted. Unresolved events stay held; rerun to continue."


# --- Contracts -----------------------------------------------------------------


class RunScope(Protocol):
    """Read-only run state (`AppRunScope`). The command never changes a run."""

    def operator_busy(self, operator_id: str) -> bool: ...

    def stopped_run(self, run_id: str) -> StoppedRun | None: ...


class HistorySource(Protocol):
    """TaskBot's own attempts, as P4's `LocalSale` (`ReportHistory`).

    `sale` returns the held attempt's `LocalSale` (with its pre-click time), or
    `None`. `pages` returns P4 `HistoryPage`s with every attempt whose window
    touches the given days, across runs; P4's `collect_history` joins them.
    A source can also have `customer_attempts(number, day)`, the count rule's
    evidence. Without it every sale holds as `count_evidence_missing`. It can have
    `held_sale(event_id, number, started_at, run_id)`, used instead of `sale`, which
    also checks the attempt against the quota journal. `ReportHistory` has both.
    """

    def sale(self, event_id: str) -> Any | None: ...

    def pages(self, operator_id: str, days: Sequence[date]) -> Iterable[Any]: ...


class SettlementStoreView(Protocol):
    """The part of P1's `SettlementStore` the command reads."""

    def get(self, event_id: str) -> Any | None: ...

    def pending(self) -> list[Any]: ...


class SettlementEngine(Protocol):
    """P1's `Settlement` at 63396e8, as the command calls it."""

    @property
    def store(self) -> SettlementStoreView: ...

    def plan(
        self,
        event_id: str,
        observation: Any,
        policy: Any,
        *,
        local: Any | None = None,
        customer_number: str | None = None,
        item_started_at: str | None = None,
    ) -> Any: ...

    def settle(
        self,
        event_id: str,
        observation: Any,
        policy: Any,
        *,
        local: Any | None = None,
        customer_number: str | None = None,
        item_started_at: str | None = None,
    ) -> Any: ...

    def replay(self, event_id: str) -> Any: ...


@dataclass(frozen=True)
class ShopLogin:
    """The fields `PlaywrightSession` and the login form read."""

    url_application: str
    headless: bool
    operator_id: str
    email_user: str = field(repr=False)
    pin_user: str = field(repr=False)


class NotIntegrated(RuntimeError):
    """A package this command needs is missing from this build."""


def _module(name: str, package: str) -> Callable[[], ModuleType]:
    def load() -> ModuleType:
        try:
            return importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name != name:
                raise
            raise NotIntegrated(package) from None

    return load


@dataclass(frozen=True)
class Dependencies:
    settings: Callable[[], AppSettings]
    manager: Callable[[], OperatorDatabaseManager]
    settlement_module: Callable[[], Any]
    day_module: Callable[[], Any]
    run_scope: Callable[[OperatorDatabaseManager], RunScope]
    history: Callable[[OperatorDatabaseManager], HistorySource]
    engine: Callable[[QuotaJournal, DatabaseReportSyncer, EngineScope], Any]
    policy: Callable[[], Any]
    shop_session: Callable[[ShopLogin, Settings], AbstractContextManager[Any]]
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)


def _approved_policy() -> Any:
    policy = rekap_settlement.approved_policy(Settings.from_environment())
    if policy is None:
        raise NotIntegrated("owner-approved settlement policy")
    return policy


def default_dependencies(operator: str = "") -> Dependencies:
    """The real sources. `operator` scopes the run state and the sale history."""
    return Dependencies(
        settings=AppSettings.from_env,
        manager=OperatorDatabaseManager.from_env,
        settlement_module=_module(SETTLEMENT_MODULE, "P1 settlement engine"),
        day_module=_module(DAY_MODULE, "P4 day-total check"),
        run_scope=lambda manager: AppRunScope(manager, operator),
        history=lambda _: ReportHistory(REPORTS_ROOT, operator),
        engine=recovery_engine,
        policy=_approved_policy,
        shop_session=guarded_shop_session,
    )


# --- Evidence: P4's day gate plus the exact search and detail ----------------


def gather_observation(
    p1: Any,
    p4: Any,
    reader: Any,
    sale: Any,
    number: str,
    gate: Any,
    policy: Any,
    clock: Callable[[], datetime],
    customer_attempts: Any = None,
) -> Any:
    """Build P1's `Observation` for one attempt. A stopped run has no receipt."""
    return rekap_observation.gather_observation(
        p1,
        p4,
        reader,
        sale,
        number,
        gate,
        policy,
        clock,
        matches=detail_matches,
        customer_attempts=customer_attempts,
    )


# --- Guarded login and reads -------------------------------------------------


class _LoginGuard:
    """Before the read guard exists, allow only the shop's own origins."""

    def __init__(self, origins: set[tuple[str, str]], page: Any) -> None:
        self.origins = origins
        self.page = page
        self.failure: str | None = None

    def route(self, route: Any) -> None:
        request = route.request
        parsed = urlsplit(request.url)
        allowed = (parsed.scheme, parsed.netloc) in self.origins and (
            request.method in {"GET", "POST"}
        )
        if allowed:
            route.continue_()
            return
        if request.is_navigation_request() and request.frame == self.page.main_frame:
            self.failure = "unexpected_route"
        route.abort()


@contextmanager
def guarded_shop_session(login: ShopLogin, settings: Settings) -> Iterator[Any]:
    """Fresh login, then only the guarded Rekap reader. No sales processor exists."""
    from playwright.sync_api import Error as BrowserError

    from src.business_workflow.operator_run import rekap_reader
    from src.shared.config import Config
    from src.shared.privacy import register_private_values
    from src.web_automation.browser_session import playwright_session, session_state
    from src.web_automation.pages import login_page

    origin, api_origin = rekap_reader.shop_origins(login.url_application)
    # Process-wide: hides the credentials from every later log line.
    register_private_values(login.email_user, login.pin_user)
    with playwright_session.PlaywrightSession(
        cast(Config, login),
        service_workers="block",
        accept_downloads=False,
        rekap_shadow=True,
    ) as session:
        page = session.require_page()
        guard = _LoginGuard({origin, api_origin}, page)
        page.context.route("**/*", guard.route)
        try:
            page.goto(
                login.url_application,
                wait_until="domcontentloaded",
                timeout=LOGIN_TIMEOUT_MS,
            )
            login_page.Login(page).login(login.email_user, login.pin_user)
            page.wait_for_load_state("domcontentloaded", timeout=LOGIN_TIMEOUT_MS)
            landed = urlsplit(page.url)
            if (
                guard.failure
                or (landed.scheme, landed.netloc) != origin
                or session_state.is_login_page(page)
            ):
                raise RekapError(guard.failure or "login_failed")
        except BrowserError:
            raise RekapError("login_failed") from None
        if not session.prepare_rekap_shadow():
            raise RekapError("diagnostics_or_guard_unavailable")
        reader = rekap_reader.BrowserReader(page, login.url_application, settings)
        # Install the read guard before lifting the login guard, so that no
        # request is ever unguarded. The route registered last wins.
        reader.install()
        page.context.unroute("**/*", guard.route)
        try:
            yield reader
        finally:
            with suppress(Exception):
                reader.finish()


# --- Command -----------------------------------------------------------------


class Refused(RuntimeError):
    """A prerequisite failed. Nothing was read or changed."""


class Busy(RuntimeError):
    """TaskBot or another command holds the operator."""


@dataclass
class Outcome:
    event_id: str
    verdict: str
    reason: str


@dataclass(frozen=True)
class Attempt:
    """One held journal event that needs evidence. `number` is never printed."""

    event_id: str
    number: str = field(repr=False)
    sale: Any = field(repr=False)


def _reason(value: object) -> str:
    text = str(value) if value is not None else ""
    return text if REASON.fullmatch(text) else "unlisted_reason"


def _switch(name: str) -> bool:
    return os.environ.get(name, "0") == "1"


def _event_id(value: str) -> str:
    try:
        canonical = str(UUID(value))
    except ValueError:
        raise argparse.ArgumentTypeError("Use the event ID from the journal") from None
    if canonical != value:
        raise argparse.ArgumentTypeError("Use the event ID from the journal")
    return value


def _run_id(value: str) -> str:
    if not RUN_ID.fullmatch(value):
        raise argparse.ArgumentTypeError("Use the run ID from the reports folder")
    return value


def run_of_source(source: str, operator_id: str) -> str | None:
    """Report run ID from a journal source `.../<run_id>/operators/<op>/items.jsonl`."""
    parts = PurePosixPath(source.replace("\\", "/")).parts
    if (
        len(parts) >= 4
        and parts[-1] == "items.jsonl"
        and parts[-2] == operator_id
        and parts[-3] == "operators"
    ):
        return parts[-4]
    return None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.rekap_reconcile", description=__doc__
    )
    parser.add_argument("--operator", required=True, help="Configured operator ID")
    parser.add_argument(
        "--run", type=_run_id, help="Stopped run: its report run ID (folder name)"
    )
    parser.add_argument(
        "--event",
        type=_event_id,
        action="append",
        default=[],
        help="Held quota event ID; repeat for several. Limits the run's events.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Settle events. Requires TASKBOT_REKAP_SETTLEMENT=1. Default: dry run",
    )
    return parser


class Reconcile:
    def __init__(self, args: argparse.Namespace, dependencies: Dependencies) -> None:
        self.args = args
        self.deps = dependencies
        self.apply = bool(args.apply)
        self.operator: str = args.operator
        self.outcomes: list[Outcome] = []
        self.resumed = 0
        self.stopped = False
        self.p1: Any = None
        self.p4: Any = None

    # Prerequisites, in order: switches, configuration, packages, journal
    # format, lease, fence, run scope. All run before any login.

    def _check_switches(self) -> None:
        if not _switch(SWITCH):
            raise Refused(f"Reconcile-only recovery is off. Set {SWITCH}=1 to use it.")
        if not _switch(DEFERRED_SWITCH):
            raise Refused(
                f"Recovery needs the deferred quota journal ({DEFERRED_SWITCH}=1)."
            )
        if self.apply and not _switch(SETTLEMENT_SWITCH):
            raise Refused(f"--apply needs {SETTLEMENT_SWITCH}=1.")
        if any(os.environ.get(name) for name in DEBUG_VARIABLES):
            raise Refused(
                "Turn off DEBUG, PWDEBUG and TASKBOT_INTERACTION_DEBUG first."
            )

    def _login(self) -> ShopLogin:
        from src.business_workflow.operator_run.rekap_reader import (
            API_ORIGIN_SETTING,
            shop_origin,
            shop_origins,
        )

        settings = self.deps.settings()
        account: AccountSettings | None = next(
            (a for a in settings.accounts if a.operator_id == self.operator), None
        )
        if account is None or not account.email_user or not account.pin_user:
            raise Refused(f"Operator {self.operator} has no configured login.")
        url = urlsplit(settings.url_application)
        try:
            shop_origin(settings.url_application)
        except RekapError:
            raise Refused("The shop address is not an allowed shop origin.") from None
        try:
            shop_origins(settings.url_application)
        except RekapError:
            raise Refused(
                f"{API_ORIGIN_SETTING} must be the shop's exact HTTPS API origin."
            ) from None
        if (
            not url.hostname
            or url.username is not None
            or url.password is not None
            or url.fragment
            or parse_qsl(url.query, keep_blank_values=True)
        ):
            raise Refused("The shop address is not an allowed shop origin.")
        return ShopLogin(
            settings.url_application,
            settings.headless,
            self.operator,
            account.email_user,
            account.pin_user,
        )

    def _destination(self, manager: OperatorDatabaseManager) -> str:
        if manager.targets is None:
            raise Refused(f"Operator {self.operator} has no database destination.")
        try:
            return manager.targets.resolve(self.operator).table_name
        except KeyError, ValueError:
            raise Refused(
                f"Operator {self.operator} has no database destination."
            ) from None

    def _check_journal(self, manager: OperatorDatabaseManager) -> None:
        """Refuse before the lease opens anything, so a dry run writes nothing."""
        try:
            found = recover_quota.probe_journal(manager, self.operator)
        except Exception:  # noqa: BLE001 - an unreadable journal is not opened.
            raise Busy(
                f"Quota journal for {self.operator} is locked or unreadable."
            ) from None
        if found is recover_quota.JournalFormat.MISSING:
            raise Refused(f"Operator {self.operator} has no quota journal.")
        if found is recover_quota.JournalFormat.LEGACY:
            raise Refused(
                f"The quota journal for {self.operator} has no deferred events "
                "(old format). Recovery never migrates it."
            )
        if not self.apply and not recover_quota.opens_unchanged(manager, self.operator):
            raise Refused(
                f"The quota journal for {self.operator} is incomplete, and a dry run "
                "never repairs it. Run TaskBot once for this operator."
            )

    def _validate_run(self, scope: RunScope, run_id: str, table: str) -> StoppedRun:
        run = scope.stopped_run(run_id)
        subject = f"Run {run_id}"
        if run is None or run.run_id != run_id:
            raise Refused(f"{subject} was not found.")
        if run.operator_id != self.operator:
            raise Refused(f"{subject} belongs to another operator.")
        if run.legacy_table != table:
            raise Refused(f"{subject} has a different destination table.")
        if run.source not in SETTLED_SOURCES:
            raise Refused(
                f"{subject} is not a batch or database-queue run. Use quota recovery."
            )
        if run.state not in STOPPED_STATES:
            raise Refused(f"{subject} has not stopped (status {run.state}).")
        return run

    def run(self) -> int:
        self._check_switches()
        login = self._login()
        try:
            settings = Settings.from_environment()
        except RekapError:
            raise Refused("The TASKBOT_REKAP_* read limits are invalid.") from None
        manager = self.deps.manager()
        table = self._destination(manager)
        try:
            self.p1 = self.deps.settlement_module()
            self.p4 = self.deps.day_module()
            scope = self.deps.run_scope(manager)
            history = self.deps.history(manager)
            policy = self.deps.policy()
        except NotIntegrated as exc:
            raise Refused(f"This build lacks the {exc}.") from None
        self._check_journal(manager)

        syncer = DatabaseReportSyncer()
        try:
            try:
                journal = recover_quota.open_recovery_journal(
                    syncer, self.operator, manager, allow_deferrals=True
                )
            except recover_quota.JournalUnavailable:
                raise Busy(
                    f"Quota journal for {self.operator} is locked or unavailable. "
                    "Wait for TaskBot or the other recovery command to finish."
                ) from None
            if scope.operator_busy(self.operator):
                raise Busy(f"Operator {self.operator} has a queued or running run.")
            try:
                run = self._validate_run(scope, self._run_id(journal, manager), table)
            except RunStateUnreadable:
                raise Busy(
                    f"The held sales of {self.operator} cannot be read now."
                ) from None
            try:
                engine = self.deps.engine(
                    journal,
                    syncer,
                    EngineScope(
                        self.operator, run.run_id, dry_run=not self.apply, run=run
                    ),
                )
            except NotIntegrated as exc:
                raise Refused(f"This build lacks the {exc}.") from None
            return self._reconcile(
                journal, manager, run, engine, history, policy, login, settings
            )
        finally:
            syncer.close()

    def _run_id(self, journal: QuotaJournal, manager: OperatorDatabaseManager) -> str:
        if self.args.run:
            return str(self.args.run)
        runs = {
            self._source_run(journal, manager, event_id) for event_id in self.args.event
        }
        if len(runs) != 1:
            raise Refused("The events belong to different runs. Use --run.")
        (run_id,) = runs
        return run_id

    def _source_run(
        self, journal: QuotaJournal, manager: OperatorDatabaseManager, event_id: str
    ) -> str:
        source = next(
            (str(row["source"]) for row in journal.entries() if row["id"] == event_id),
            None,
        )
        if source is None:
            try:
                recover_quota.require_open_payload(journal, manager, event_id)
            except recover_quota.EventNotOpen as exc:
                raise Refused(recover_quota.event_error_message(exc)) from None
            source = ""
        run_id = run_of_source(source, self.operator)
        if run_id is None:
            raise Refused(f"Event {event_id} has no valid run for {self.operator}.")
        return run_id

    def _select(
        self,
        journal: QuotaJournal,
        manager: OperatorDatabaseManager,
        run: StoppedRun,
        engine: Any,
        history: HistorySource,
    ) -> tuple[list[Any], list[Attempt], list[tuple[str, str]]]:
        """Split the run's held events into replays, attempts and no-read holds."""
        final = self.p1.FINAL_VERDICTS
        settled_run = run.settlement_run_id or run.run_id
        resume: list[Any] = []
        attempts: list[Attempt] = []
        holds: list[tuple[str, str]] = []
        selected = list(self.args.event) or list(run.held_event_ids)
        for event_id in dict.fromkeys(selected):
            if event_id not in run.held_event_ids:
                raise Refused(f"Event {event_id} is not held by run {run.run_id}.")
            record = engine.store.get(event_id)
            if record is not None:
                command = record.command
                if (
                    command.event_id != event_id
                    or command.operator_id != self.operator
                    or command.run_id != settled_run
                ):
                    raise Refused(f"Event {event_id} was settled for another run.")
                if command.verdict in final:
                    # Only a final decision replays without new evidence. A
                    # recorded hold is decided again from fresh reads.
                    if str(record.state) != "complete":
                        resume.append(record)
                    continue
            try:
                payload = recover_quota.require_open_payload(journal, manager, event_id)
            except recover_quota.EventNotOpen as exc:
                raise Refused(recover_quota.event_error_message(exc)) from None
            if (
                payload.get("operator_id") != self.operator
                or self._source_run(journal, manager, event_id) != run.run_id
            ):
                raise Refused(f"Event {event_id} was recorded by another run.")
            try:
                recover_quota.attempt_start(payload.get("started_at"))
            except recover_quota.InvalidReceiptTime:
                holds.append((event_id, "provenance_incomplete"))
                continue
            held_sale = getattr(history, "held_sale", None)
            sale = (
                history.sale(event_id)
                if held_sale is None
                else held_sale(
                    event_id, str(payload["nik"]), payload["started_at"], run.run_id
                )
            )
            if sale is None or getattr(sale, "event_id", None) != event_id:
                holds.append((event_id, "attempt_history_missing"))
                continue
            attempts.append(Attempt(event_id, str(payload["nik"]), sale))
        return resume, attempts, holds

    def _reconcile(
        self,
        journal: QuotaJournal,
        manager: OperatorDatabaseManager,
        run: StoppedRun,
        engine: Any,
        history: HistorySource,
        policy: Any,
        login: ShopLogin,
        settings: Settings,
    ) -> int:
        resume, attempts, holds = self._select(journal, manager, run, engine, history)
        print(
            f"Operator {self.operator}, run {run.run_id}, "
            f"original stop: {_reason(run.stop_reason or 'none')} "
            f"(status {_reason(run.state)})."
        )
        if not (resume or attempts or holds):
            print("No held events in this scope.")
            return EXIT_OK

        # Recorded final decisions replay first, with no login and no new evidence.
        for record in resume:
            self._resume(engine, record)
        # Events without provenance or history hold without any read.
        for event_id, cause in holds:
            self._decide(
                engine, policy, event_id, unavailable_observation(self.p1), cause
            )
        found = self._observe(attempts, history, policy, login, settings)
        screen = getattr(engine, "screen", None)
        if screen is not None:
            checked = screen([observation for _, observation, _ in found])
            found = [
                (event_id, observation, held)
                for (event_id, _, held), observation in zip(found, checked, strict=True)
            ]
        for event_id, observation, reason in found:
            self._decide(engine, policy, event_id, observation, reason)
        return self._report()

    def _hold(self, event_id: str, reason: str) -> None:
        self.outcomes.append(Outcome(event_id, self.p1.Verdict.HOLD.value, reason))

    def _resume(self, engine: Any, record: Any) -> None:
        command = record.command
        self.resumed += 1
        if not self.apply:
            self.outcomes.append(
                Outcome(command.event_id, command.verdict, _reason(command.reason))
            )
            return
        if self._run_engine(command.event_id, lambda: engine.replay(command.event_id)):
            self.outcomes.append(
                Outcome(command.event_id, command.verdict, _reason(command.reason))
            )

    def _run_engine(self, event_id: str, step: Callable[[], Any]) -> bool:
        """Apply one step. A held settlement holds this event; others continue."""
        if self.stopped:
            self._hold(event_id, "apply_stopped")
            return False
        try:
            step()
        except self.p1.SettlementHeld as exc:
            self._hold(event_id, _reason(exc))
            return False
        except Exception:  # noqa: BLE001 - raw errors can carry private values.
            self._hold(event_id, "apply_failed")
            self.stopped = True
            return False
        return True

    def _decide(
        self,
        engine: Any,
        policy: Any,
        event_id: str,
        observation: Any,
        reason: str | None,
    ) -> None:
        """Plan without side effects; with --apply, settle the same evidence."""
        command = engine.plan(event_id, observation, policy)
        if (
            command.event_id != event_id
            or command.verdict not in self.p1.VERDICTS
            or command.reason not in self.p1.REASON_CODES
        ):
            self._hold(event_id, "decision_mismatch")
            return
        if command.verdict == self.p1.Verdict.NOT_SOLD.value and not _switch(
            NO_SALE_SWITCH
        ):
            self._hold(event_id, "no_sale_switch_off")
            return
        shown = reason or command.reason
        if not self.apply:
            self.outcomes.append(Outcome(event_id, command.verdict, _reason(shown)))
            return
        settled: list[Any] = []
        if self._run_engine(
            event_id,
            lambda: settled.append(engine.settle(event_id, observation, policy)),
        ):
            final = settled[0].command
            self.outcomes.append(
                Outcome(event_id, final.verdict, _reason(reason or final.reason))
            )

    def _observe(
        self,
        attempts: list[Attempt],
        history: HistorySource,
        policy: Any,
        login: ShopLogin,
        settings: Settings,
    ) -> list[tuple[str, Any, str | None]]:
        """One guarded session: P4's day gate, then each attempt's evidence.

        Any read failure discards everything read in the session: every
        attempt stays held and nothing reaches the engine.
        """
        if not attempts:
            return []
        p1, p4 = self.p1, self.p4
        day_policy = p4.DayPolicy.from_settings(settings)
        days = sorted({day for a in attempts for day in a.sale.days(day_policy)})
        found: list[tuple[str, Any, str | None]] = []
        try:
            local = p4.collect_history(days, history.pages(self.operator, days))
            with self.deps.shop_session(login, settings) as reader:
                gate = p4.check_days(
                    reader, days, local, day_policy, clock=self.deps.clock
                )
                for attempt in attempts:
                    held = gate.hold_reason(attempt.sale)
                    if held is not None:
                        found.append(
                            (attempt.event_id, unavailable_observation(p1), held)
                        )
                        continue
                    observation = gather_observation(
                        p1,
                        p4,
                        reader,
                        attempt.sale,
                        attempt.number,
                        gate,
                        policy,
                        self.deps.clock,
                        getattr(history, "customer_attempts", None),
                    )
                    found.append((attempt.event_id, observation, None))
        except Exception as exc:  # noqa: BLE001 - raw browser errors can carry private values.
            reason = _reason(exc) if isinstance(exc, RekapError) else "read_failed"
            for attempt in attempts:
                self._hold(attempt.event_id, reason)
            return []
        return found

    def _report(self) -> int:
        holds = set(self.p1.HOLD_VERDICTS)
        counts = {"sold": 0, "not_sold": 0, "held": 0}
        reasons: dict[str, int] = {}
        for outcome in self.outcomes:
            key = "held" if outcome.verdict in holds else outcome.verdict
            counts[key] = counts.get(key, 0) + 1
            reasons[outcome.reason] = reasons.get(outcome.reason, 0) + 1
            print(f"{outcome.event_id} {outcome.verdict} {outcome.reason}")
        mode = (
            "Applied."
            if self.apply
            else "Dry run: nothing was changed. Use --apply to settle."
        )
        print(
            f"{mode} sold={counts['sold']} not_sold={counts['not_sold']} "
            f"held={counts['held']} resumed={self.resumed}"
        )
        print("Reasons: " + " ".join(f"{k}={v}" for k, v in sorted(reasons.items())))
        return EXIT_HELD if counts["held"] else EXIT_OK


def main(
    argv: Sequence[str] | None = None, *, dependencies: Dependencies | None = None
) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.run and not args.event:
        parser.error("select a stopped run with --run or events with --event")
    try:
        return Reconcile(
            args, dependencies or default_dependencies(args.operator)
        ).run()
    except Refused as exc:
        print(f"{exc} Nothing was read or changed.", file=sys.stderr)
        return EXIT_REFUSED
    except Busy as exc:
        print(f"{exc} Nothing was read or changed.", file=sys.stderr)
        return EXIT_BUSY
    except KeyboardInterrupt:
        print(INTERRUPTED, file=sys.stderr)
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    raise SystemExit(main())
