"""Reconcile-only command: fresh login and guarded reads against the loopback shop.

P1, P4 and P5 are fakes that use the real guarded reader, so the shop's own
ledger shows exactly which requests the command made. No sale is processed.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from typing import Any

import pytest
from playwright.sync_api import Browser, BrowserType, Route

from scripts import rekap_reconcile as command
from scripts.rekap_reconcile import EngineScope, StoppedRun
from src.business_workflow.operator_run.rekap_matching import WIB
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import report_syncer
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.shared import privacy
from src.shared.settings import AccountSettings, AppSettings

DEADLINE_SECONDS = 120
RUN_ID = "20261205_100000_a1b2c3"
DEST = ("fixture", 1, "test", "OPERATOR_1", "operator_01")

pytestmark = pytest.mark.usefixtures("away_from_midnight")


class Search(StrEnum):
    UNIQUE = "unique"
    EMPTY = "empty"
    AMBIGUOUS = "ambiguous"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class Observation:
    search: Any
    detail: Any
    stock: Any
    receipt: Any
    day_safe: bool
    negative: Any = None
    shop_row: Any = None
    detail_reason: str | None = None
    canonical_id: str | None = None


@dataclass(frozen=True)
class Command:
    event_id: str
    operator_id: str
    run_id: str
    verdict: str
    reason: str


class Verdict(StrEnum):
    SOLD = "sold"
    NOT_SOLD = "not_sold"
    HOLD = "unverified_hold"


# The names P3 uses from P1's `rekap_settlement` (63396e8).
P1 = SimpleNamespace(
    Verdict=Verdict,
    Search=Search,
    Detail=StrEnum(
        "Detail",
        {
            "MATCH": "match",
            "NONE": "none",
            "CONFLICT": "conflict",
            "UNAVAILABLE": "unavailable",
        },
    ),
    Stock=StrEnum("Stock", {"UNKNOWN": "unknown"}),
    Receipt=StrEnum("Receipt", {"ABSENT": "absent"}),
    NegativeChecks=lambda *args: args,
    Observation=Observation,
    SettlementHeld=type("SettlementHeld", (RuntimeError,), {}),
    VERDICTS=("sold", "not_sold", "unverified_hold", "audit_hold"),
    FINAL_VERDICTS=frozenset({"sold", "not_sold"}),
    HOLD_VERDICTS=frozenset({"unverified_hold", "audit_hold"}),
    REASON_CODES=frozenset({"exact_unique_detail_match", "search_unavailable"}),
)


@dataclass
class Scope:
    run: StoppedRun

    def operator_busy(self, operator_id: str) -> bool:
        return False

    def stopped_run(self, run_id: str) -> StoppedRun | None:
        return self.run if run_id == self.run.run_id else None


@dataclass(frozen=True)
class Sale:
    """P4 `LocalSale` stand-in: the attempt window in WIB days."""

    event_id: str
    started: datetime
    finished: datetime

    def days(self, policy: Any) -> list[date]:
        return sorted({self.started.date(), self.finished.date()})

    def owns(self, row: Any, policy: Any) -> bool:
        return True


@dataclass
class History:
    sales: dict[str, Sale]

    def sale(self, event_id: str) -> Sale | None:
        return self.sales.get(event_id)

    def pages(self, operator_id: str, days: Any) -> list[Any]:
        return []


@dataclass
class Days:
    """P4 stand-in that reads each day's snapshot through the real reader."""

    checked: list[date] = field(default_factory=list)

    def module(self) -> SimpleNamespace:
        def check_days(
            reader: Any, days: list[date], history: Any, policy: Any, *, clock: Any
        ) -> Any:
            results = {}
            for day in days:
                self.checked.append(day)
                results[day] = SimpleNamespace(rows=reader.snapshot(day))
            return SimpleNamespace(
                results=results,
                policy=policy,
                hold_reason=lambda sale: None,
                ready=lambda sale: True,
            )

        return SimpleNamespace(
            DayPolicy=SimpleNamespace(from_settings=lambda settings: "policy"),
            collect_history=lambda days, pages: list(pages),
            check_days=check_days,
            fresh_day_complete=lambda *_, **__: False,
        )


@dataclass
class Engine:
    """P1 stand-in: sold on a unique matching detail, held otherwise."""

    settled: list[str] = field(default_factory=list)
    observed: list[Any] = field(default_factory=list)
    store: Any = field(
        default_factory=lambda: SimpleNamespace(get=lambda _: None, pending=list)
    )

    def plan(self, event_id: str, observation: Any, policy: Any) -> Command:
        self.observed.append(observation)
        sold = observation.search is Search.UNIQUE and observation.canonical_id
        verdict, reason = (
            ("sold", "exact_unique_detail_match")
            if sold
            else ("unverified_hold", "search_unavailable")
        )
        return Command(event_id, "operator_01", RUN_ID, verdict, reason)

    def settle(self, event_id: str, observation: Any, policy: Any) -> Any:
        self.settled.append(event_id)
        return SimpleNamespace(command=self.plan(event_id, observation, policy))

    def replay(self, event_id: str) -> None:
        raise AssertionError("nothing to replay")


def _isolate_browser(monkeypatch: pytest.MonkeyPatch, origin: str) -> None:
    launch = BrowserType.launch
    new_context = Browser.new_context

    def launch_loopback(browser_type: Any, *args: Any, **kwargs: Any) -> Any:
        return launch(
            browser_type,
            *args,
            **kwargs,
            proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1"},
        )

    def new_loopback_context(browser: Any, *args: Any, **kwargs: Any) -> Any:
        context = new_context(browser, *args, **kwargs)

        def only_dummy(route: Route) -> None:
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                route.abort()

        context.route("**/*", only_dummy)
        return context

    monkeypatch.setattr(BrowserType, "launch", launch_loopback)
    monkeypatch.setattr(Browser, "new_context", new_loopback_context)


@pytest.mark.parametrize(
    ("case", "exit_code"),
    [
        ("dry_run", command.EXIT_OK),
        ("apply", command.EXIT_OK),
        ("broken", command.EXIT_HELD),
        ("switch_off", command.EXIT_REFUSED),
    ],
)
def test_command_logs_in_and_reads_only(
    case: str,
    exit_code: int,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "harness"))
    from rekap_fixture import DETAIL, REPORT, SUMMARY, RekapLedger
    from worker_shop import OPERATORS, QUEUES, WorkerShop

    operator = OPERATORS[0]
    number = QUEUES[0][0]
    for name in ("DEBUG", "PWDEBUG", "TASKBOT_INTERACTION_DEBUG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TASKBOT_REKAP_RECOVERY", "0" if case == "switch_off" else "1")
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "1")
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1" if case == "apply" else "0")
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "35")
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    # The real login registers its credentials process-wide; keep them in this test.
    monkeypatch.setattr(privacy, "_private_values", set())

    now = datetime.now(WIB)
    ledger = RekapLedger(outcome="broken" if case == "broken" else "normal")
    ledger.add(operator, number, when=now - timedelta(seconds=30), lag=0)
    ledger.add(OPERATORS[1], number, when=now - timedelta(seconds=20), lag=0)
    with closing(
        QuotaJournal(tmp_path, DEST, operator, allow_deferrals=True)
    ) as journal:
        journal.begin(
            number,
            (now - timedelta(seconds=60)).isoformat(),
            str(Path("reports", RUN_ID, "operators", operator, "items.jsonl")),
        )
        event_id = journal.active_id
        assert event_id is not None
        journal.defer(event_id)
        before = [tuple(row) for row in journal.entries()]
    finished = now + timedelta(seconds=1)
    run = StoppedRun(
        RUN_ID,
        operator,
        "OPERATOR_1",
        "completed_with_errors",
        "stopped_by_owner",
        (event_id,),
    )
    engine = Engine()
    days = Days()
    history = History({event_id: Sale(event_id, now - timedelta(seconds=60), finished)})
    scopes: list[EngineScope] = []

    def build(journal: Any, syncer: Any, scope: EngineScope) -> Engine:
        scopes.append(scope)
        return engine

    results: list[int] = []
    with WorkerShop(0, rekap=ledger) as shop:
        _isolate_browser(monkeypatch, shop.origin)
        settings = AppSettings(
            url_application=shop.origin,
            accounts=(
                AccountSettings("operator1@example.invalid", "fixture-1", (), operator),
            ),
        )
        manager = OperatorDatabaseManager.from_env(
            {
                "DB_HOST": DEST[0],
                "DB_PORT": str(DEST[1]),
                "DB_NAME": DEST[2],
                "DB_USER": "fixture",
                "DB_PASSWORD": "fixture",
                "NAME_OPERATORS_1": "Fixture 1",
                "NAME_OPERATORS_2": "Fixture 2",
            }
        )
        dependencies = replace(
            command.default_dependencies(),
            settings=lambda: settings,
            manager=lambda: manager,
            settlement_module=lambda: P1,
            day_module=days.module,
            run_scope=lambda _: Scope(run),
            history=lambda _: history,
            engine=build,
            policy=lambda: SimpleNamespace(no_sale_rule=None),
        )
        argv = ["--operator", operator, "--run", RUN_ID]
        if case == "apply":
            argv.append("--apply")
        server = Thread(target=shop.serve_forever, daemon=True)
        server.start()

        def target() -> None:
            results.append(command.main(argv, dependencies=dependencies))

        try:
            # Sync Playwright refuses a thread with a running asyncio loop.
            worker = Thread(target=target, daemon=True)
            worker.start()
            worker.join(timeout=DEADLINE_SECONDS)
            assert not worker.is_alive(), "reconcile command exceeded its deadline"
        finally:
            shop.shutdown()
            server.join()

    assert results == [exit_code]
    with closing(
        QuotaJournal(tmp_path, DEST, operator, allow_deferrals=True)
    ) as journal:
        assert [tuple(row) for row in journal.entries()] == before
    out = capsys.readouterr().out
    assert number not in out
    if case == "switch_off":
        assert shop.events == [] and ledger.requests == []
        return
    # Independent shop traffic: one fresh login and Rekap reads, nothing else.
    assert shop.events == [[operator, "login", ""]]
    assert shop.receipts == []
    assert ledger.forbidden == 0
    # A broken ledger answers 503 before it records the request.
    assert bool(ledger.requests) == (case != "broken")
    assert {path for who, path, _ in ledger.requests} <= {SUMMARY, REPORT, DETAIL}
    assert {who for who, _, _ in ledger.requests} <= {operator}
    started = now - timedelta(seconds=60)
    assert days.checked == sorted({started.date(), finished.date()})
    assert scopes == [EngineScope(operator, RUN_ID, dry_run=case != "apply")]
    if case == "broken":
        assert engine.observed == [] and engine.settled == []
        assert "read_http_error=1" in out
        return
    assert ("operator_01", REPORT, "search") in ledger.requests
    (observation,) = engine.observed[-1:]
    assert observation.search is Search.UNIQUE and observation.canonical_id
    assert "sold=1" in out
    if case == "apply":
        assert engine.settled == [event_id]
    else:
        assert engine.settled == []
        assert "Dry run" in out
