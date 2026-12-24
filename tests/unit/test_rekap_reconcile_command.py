"""Reconcile-only recovery command (P3) against fakes of P1, P4 and P5.

The fake P1 and P4 modules carry the canonical names of P1 at 63396e8 and P4
at 55ba907, so the command binds to them the way it binds to the real modules.
Every fake records what the command asked of it, so each test checks both the
outcome and that nothing ran before the prerequisites were validated.
Customer numbers are synthetic.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from typing import Any, Self, cast

import pytest

from scripts import rekap_reconcile as command
from scripts.rekap_reconcile import Dependencies, EngineScope, StoppedRun
from src.business_workflow.operator_run import rekap_settlement
from src.business_workflow.operator_run.rekap_matching import RekapError
from src.business_workflow.operator_run.rekap_reader import API_ORIGIN_SETTING
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import recover_quota, report_syncer
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.shared.settings import AccountSettings, AppSettings

OPERATOR = "operator_01"
DEST = ("fixture", 1, "test", "OPERATOR_1", OPERATOR)
RUN_ID = "20261205_100000_a1b2c3"
OTHER_RUN = "20261205_110000_d4e5f6"
NUMBER = "3573050101000001"
SECOND = "3573050101000002"
STARTED = "2026-12-05T10:00:00+07:00"
DAY = date(2026, 12, 5)
NEXT_DAY = date(2026, 12, 6)
FINISHED = datetime(2026, 12, 5, 3, 0, 30, tzinfo=UTC)
NOW = FINISHED + timedelta(hours=1)
HORIZON_SECONDS = 600
SOLD_REASON = "exact_unique_detail_match"


def source(run_id: str = RUN_ID, operator: str = OPERATOR) -> str:
    return str(
        Path("reports", "2026", "12", "05", run_id, "operators", operator)
        / "items.jsonl"
    )


# --- Fake P1 (names of rekap_settlement at 63396e8) ---------------------------


class Verdict(StrEnum):
    SOLD = "sold"
    NOT_SOLD = "not_sold"
    HOLD = "unverified_hold"
    AUDIT_HOLD = "audit_hold"


class Search(StrEnum):
    UNIQUE = "unique"
    EMPTY = "empty"
    AMBIGUOUS = "ambiguous"
    UNAVAILABLE = "unavailable"
    NOT_NEEDED = "not_needed"


class Detail(StrEnum):
    MATCH = "match"
    NONE = "none"
    CONFLICT = "conflict"
    UNAVAILABLE = "unavailable"


class Stock(StrEnum):
    DECREMENT = "decrement"
    UNCHANGED = "unchanged"
    CONFLICT = "conflict"
    UNKNOWN = "unknown"


class Receipt(StrEnum):
    LINKED = "linked"
    ABSENT = "absent"
    UNLINKED = "unlinked"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class NegativeChecks:
    seconds_since_attempt: float
    fresh_day_complete: bool
    exact_rechecks: int


@dataclass(frozen=True)
class Observation:
    search: Search
    detail: Detail
    stock: Stock
    receipt: Receipt
    day_safe: bool
    negative: NegativeChecks | None = None
    shop_row: Any = None
    detail_reason: str | None = None
    canonical_id: str | None = None


class SettlementHeld(RuntimeError):
    pass


REASON_CODES = frozenset(
    {
        SOLD_REASON,
        "negative_rule",
        "search_unavailable",
        "search_ambiguous",
        "detail_conflict",
        "month_boundary_unsupported",
    }
)
P1 = SimpleNamespace(
    Verdict=Verdict,
    Search=Search,
    Detail=Detail,
    Stock=Stock,
    Receipt=Receipt,
    NegativeChecks=NegativeChecks,
    Observation=Observation,
    SettlementHeld=SettlementHeld,
    VERDICTS=tuple(v.value for v in Verdict),
    FINAL_VERDICTS=frozenset({"sold", "not_sold"}),
    HOLD_VERDICTS=frozenset({"unverified_hold", "audit_hold"}),
    REASON_CODES=REASON_CODES,
)


@dataclass(frozen=True)
class Command:
    event_id: str
    operator_id: str
    run_id: str
    verdict: str
    reason: str


@dataclass
class Record:
    command: Command
    state: str


@dataclass
class FakeStore:
    records: dict[str, Record] = field(default_factory=dict)

    def get(self, event_id: str) -> Record | None:
        return self.records.get(event_id)

    def pending(self) -> list[Record]:
        return [r for r in self.records.values() if r.state != "complete"]


def default_decision(observation: Observation) -> tuple[str, str]:
    if not observation.day_safe or observation.search is Search.UNAVAILABLE:
        return Verdict.HOLD, "search_unavailable"
    if observation.search is Search.UNIQUE:
        if observation.detail is Detail.MATCH:
            return Verdict.SOLD, SOLD_REASON
        return Verdict.HOLD, "detail_conflict"
    if observation.search is Search.EMPTY:
        return Verdict.NOT_SOLD, "negative_rule"
    return Verdict.HOLD, "search_ambiguous"


POLICY = SimpleNamespace(
    no_sale_rule=SimpleNamespace(visibility_horizon_seconds=HORIZON_SECONDS)
)


@dataclass
class FakeEngine:
    """Durable across command runs when the same instance is reused."""

    store: FakeStore = field(default_factory=FakeStore)
    decide: Callable[[Observation], tuple[str, str]] = default_decision
    planned: list[tuple[str, Observation]] = field(default_factory=list)
    settled: list[str] = field(default_factory=list)
    replayed: list[str] = field(default_factory=list)
    held: dict[str, str] = field(default_factory=dict)
    crash: set[str] = field(default_factory=set)
    failure: BaseException | None = None
    override: Callable[[Command], Command] | None = None

    def _command(self, event_id: str, observation: Observation) -> Command:
        verdict, reason = self.decide(observation)
        result = Command(event_id, OPERATOR, RUN_ID, str(verdict), reason)
        return self.override(result) if self.override else result

    def plan(self, event_id: str, observation: Any, policy: Any, **_: Any) -> Command:
        assert policy is POLICY
        self.planned.append((event_id, observation))
        return self._command(event_id, observation)

    def settle(self, event_id: str, observation: Any, policy: Any, **_: Any) -> Record:
        assert policy is POLICY
        self.settled.append(event_id)
        if self.failure is not None:
            raise self.failure
        decided = self._command(event_id, observation)
        if event_id in self.held:
            raise SettlementHeld(self.held[event_id])
        self.store.records[event_id] = Record(decided, "decided")
        if event_id in self.crash:
            self.crash.discard(event_id)
            raise RuntimeError("synthetic crash after the decision was recorded")
        self.store.records[event_id].state = "complete"
        return self.store.records[event_id]

    def replay(self, event_id: str) -> str:
        self.replayed.append(event_id)
        self.store.records[event_id].state = "complete"
        return "complete"


# --- Fake P4 (names of rekap_day at 55ba907) and the reader -------------------


@dataclass(frozen=True)
class FakeRow:
    report_id: str
    day: date
    number: str = field(repr=False)


@dataclass(frozen=True)
class DayPolicy:
    @classmethod
    def from_settings(cls, settings: Any) -> DayPolicy:
        return cls()


@dataclass(frozen=True)
class FakeSale:
    event_id: str
    number: str = field(repr=False)
    finished: datetime = FINISHED
    day_list: tuple[date, ...] = (DAY,)
    boundary_error: bool = False

    def days(self, policy: DayPolicy) -> list[date]:
        assert isinstance(policy, DayPolicy)
        return list(self.day_list)

    def owns(self, row: FakeRow, policy: DayPolicy) -> bool:
        if self.boundary_error:
            raise RekapError("attempt_boundary_unavailable")
        return row.number == self.number


MATCH = {"match": True, "data": {"data": [{"transactionId": "T-1"}]}}


@dataclass
class FakeReader:
    rows: dict[str, list[FakeRow]] = field(default_factory=dict)
    details: dict[str, object] = field(default_factory=dict)
    calls: list[tuple[str, Any]] = field(default_factory=list)
    fail_on: str | None = None
    failure: BaseException | None = None

    def _call(self, name: str, value: Any) -> None:
        self.calls.append((name, value))
        if self.fail_on == name and self.failure is not None:
            raise self.failure

    def day_total(self, day: date) -> None:
        self._call("day", day)

    def search(self, day: date, number: str) -> list[FakeRow]:
        self._call("search", day)
        return [row for row in self.rows.get(number, []) if row.day == day]

    def detail(self, day: date, row: FakeRow) -> object:
        self._call("detail", day)
        return self.details.get(row.report_id, MATCH)


def fake_detail_matches(payload: Any, candidate: Any) -> bool:
    if payload.get("error"):
        raise RekapError("detail_pagination_unverified")
    return bool(payload["match"])


@dataclass
class FakeGate:
    results: dict[date, Any]
    policy: DayPolicy
    holds: dict[str, str]

    def hold_reason(self, sale: FakeSale) -> str | None:
        return self.holds.get(sale.event_id)

    def ready(self, sale: FakeSale) -> bool:
        return sale.event_id not in self.holds


@dataclass
class FakeDays:
    holds: dict[str, str] = field(default_factory=dict)
    fresh: bool = True
    hidden: set[str] = field(default_factory=set)
    checked: list[list[date]] = field(default_factory=list)
    on_check: Callable[[], None] | None = None

    def collect_history(self, days: Any, pages: Any) -> tuple[str, list[Any]]:
        return ("history", list(pages))

    def check_days(
        self,
        reader: FakeReader,
        days: list[date],
        history: Any,
        policy: DayPolicy,
        *,
        clock: Callable[[], datetime],
    ) -> FakeGate:
        assert history[0] == "history" and isinstance(policy, DayPolicy)
        assert clock() == NOW
        if self.on_check is not None:
            self.on_check()
        self.checked.append(list(days))
        results = {}
        for day in days:
            reader.day_total(day)
            rows = [
                row
                for found in reader.rows.values()
                for row in found
                if row.day == day and row.report_id not in self.hidden
            ]
            results[day] = SimpleNamespace(rows=rows)
        return FakeGate(results, policy, dict(self.holds))

    def fresh_day_complete(
        self, gate: FakeGate, day: date, sale: FakeSale, *, not_before: datetime
    ) -> bool:
        assert not_before == sale.finished + timedelta(seconds=HORIZON_SECONDS)
        return self.fresh

    def module(self) -> SimpleNamespace:
        return SimpleNamespace(
            DayPolicy=DayPolicy,
            collect_history=self.collect_history,
            check_days=self.check_days,
            fresh_day_complete=self.fresh_day_complete,
        )


@dataclass
class FakeShop:
    reader: FakeReader = field(default_factory=FakeReader)
    logins: list[str] = field(default_factory=list)
    closed: int = 0

    @contextmanager
    def session(self, login: Any, settings: Any) -> Iterator[FakeReader]:
        self.logins.append(login.operator_id)
        try:
            yield self.reader
        finally:
            self.closed += 1


# --- Fake P5 -------------------------------------------------------------------


@dataclass
class FakeRunScope:
    runs: dict[str, StoppedRun]
    busy: bool = False
    calls: list[str] = field(default_factory=list)

    def operator_busy(self, operator_id: str) -> bool:
        self.calls.append("operator_busy")
        return self.busy

    def stopped_run(self, run_id: str) -> StoppedRun | None:
        self.calls.append("stopped_run")
        return self.runs.get(run_id)


@dataclass
class FakeHistory:
    sales: dict[str, FakeSale] = field(default_factory=dict)
    pages_for: list[tuple[str, list[date]]] = field(default_factory=list)

    def sale(self, event_id: str) -> FakeSale | None:
        return self.sales.get(event_id)

    def pages(self, operator_id: str, days: Any) -> list[Any]:
        self.pages_for.append((operator_id, list(days)))
        return []


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for name in ("DEBUG", "PWDEBUG", "TASKBOT_INTERACTION_DEBUG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TASKBOT_REKAP_RECOVERY", "1")
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "1")
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    monkeypatch.setenv("TASKBOT_REKAP_NO_SALE", "0")
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    monkeypatch.setattr(command, "detail_matches", fake_detail_matches)
    monkeypatch.setattr(
        "src.database.quota_delivery.recover_quota.psycopg2.connect",
        lambda **_: pytest.fail("Unexpected database lookup"),
    )
    return tmp_path


def manager() -> OperatorDatabaseManager:
    return OperatorDatabaseManager.from_env(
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


def settings(url: str = "http://127.0.0.1:9") -> AppSettings:
    return AppSettings(
        url_application=url,
        accounts=(
            AccountSettings("operator1@example.invalid", "fixture-1", (), OPERATOR),
        ),
    )


def stopped(**changes: Any) -> StoppedRun:
    run = StoppedRun(
        RUN_ID, OPERATOR, "OPERATOR_1", "completed_with_errors", "stopped_by_owner", ()
    )
    return replace(run, **changes)


def files(root: Path) -> dict[str, bytes]:
    """Every file under the recovery directory, with its bytes."""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@dataclass
class World:
    root: Path
    shop: FakeShop = field(default_factory=FakeShop)
    scope: FakeRunScope = field(default_factory=lambda: FakeRunScope({}))
    days: FakeDays = field(default_factory=FakeDays)
    history: FakeHistory = field(default_factory=FakeHistory)
    engine: FakeEngine = field(default_factory=FakeEngine)
    app: AppSettings = field(default_factory=settings)
    factories: list[str] = field(default_factory=list)
    scopes: list[EngineScope] = field(default_factory=list)

    def dependencies(self) -> Dependencies:
        def build(name: str, value: Any) -> Any:
            def factory(*_: Any) -> Any:
                self.factories.append(name)
                return value

            return factory

        def engine(journal: Any, syncer: Any, scope: EngineScope) -> FakeEngine:
            self.factories.append("engine")
            self.scopes.append(scope)
            return self.engine

        return Dependencies(
            settings=build("settings", self.app),
            manager=build("manager", manager()),
            settlement_module=build("settlement_module", P1),
            day_module=build("day_module", self.days.module()),
            run_scope=build("run_scope", self.scope),
            history=build("history", self.history),
            engine=engine,
            policy=build("policy", POLICY),
            shop_session=self.shop.session,
            clock=lambda: NOW,
        )

    def held(
        self,
        *numbers: str,
        run_id: str = RUN_ID,
        start: str | None = STARTED,
        sale: bool = True,
        day_list: tuple[date, ...] = (DAY,),
    ) -> list[str]:
        ids = []
        with closing(
            QuotaJournal(self.root, DEST, OPERATOR, allow_deferrals=True)
        ) as journal:
            # Synthetic setup across runs: adopt holds an earlier call recorded.
            journal._run_deferrals.update(journal.deferred_event_ids())
            for number in numbers:
                journal.begin(number, start or STARTED, source(run_id))
                event_id = journal.active_id
                assert event_id is not None
                if start is None:
                    _drop_start(journal, event_id)
                journal.defer(event_id)
                ids.append(event_id)
                if sale:
                    self.history.sales[event_id] = FakeSale(
                        event_id, number, day_list=day_list
                    )
                rows = self.shop.reader.rows.setdefault(number, [])
                rows.append(FakeRow(f"R-{len(self.shop.reader.rows)}", DAY, number))
        self.scope.runs.setdefault(run_id, stopped(run_id=run_id))
        run = self.scope.runs[run_id]
        self.scope.runs[run_id] = replace(
            run, held_event_ids=(*run.held_event_ids, *ids)
        )
        return ids

    def journal_rows(self) -> list[tuple[Any, ...]]:
        with closing(
            QuotaJournal(self.root, DEST, OPERATOR, allow_deferrals=True)
        ) as journal:
            return [tuple(row) for row in journal.entries()]

    def observation(self, event_id: str) -> Observation:
        (found,) = [o for e, o in self.engine.planned if e == event_id]
        return found

    def run(self, *argv: str) -> int:
        return command.main(list(argv), dependencies=self.dependencies())


def _drop_start(journal: QuotaJournal, event_id: str) -> None:
    payload = journal.open_item(event_id)
    del payload["started_at"]
    with journal._db:
        journal._db.execute(
            "UPDATE events SET payload=? WHERE id=?", (json.dumps(payload), event_id)
        )


@pytest.fixture
def world(env: Path) -> World:
    return World(env)


def scope_args(*extra: str) -> list[str]:
    return ["--operator", OPERATOR, "--run", RUN_ID, *extra]


def apply_args(monkeypatch: pytest.MonkeyPatch, *extra: str) -> list[str]:
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    return scope_args("--apply", *extra)


# --- Prerequisites: validated before any journal, login or shop read ---------


@pytest.mark.parametrize(
    ("variable", "value", "extra"),
    [
        ("TASKBOT_REKAP_RECOVERY", "0", ()),
        ("TASKBOT_REKAP_RECOVERY", None, ()),
        ("TASKBOT_QUOTA_DEFERRED_EVENTS", "0", ()),
        ("TASKBOT_REKAP_SETTLEMENT", "0", ("--apply",)),
        ("DEBUG", "pw:api", ()),
        ("PWDEBUG", "1", ()),
        ("TASKBOT_INTERACTION_DEBUG", "1", ()),
    ],
)
def test_switches_are_checked_before_anything_else(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    variable: str,
    value: str | None,
    extra: tuple[str, ...],
) -> None:
    world.held(NUMBER)
    before = files(world.root)
    if value is None:
        monkeypatch.delenv(variable, raising=False)
    else:
        monkeypatch.setenv(variable, value)
    assert world.run(*scope_args(*extra)) == command.EXIT_REFUSED
    assert world.factories == []
    assert world.shop.logins == []
    assert files(world.root) == before
    assert "Nothing was read or changed" in capsys.readouterr().err


def test_switch_must_be_exactly_one(world: World, monkeypatch) -> None:
    world.held(NUMBER)
    monkeypatch.setenv("TASKBOT_REKAP_RECOVERY", "true")
    assert world.run(*scope_args()) == command.EXIT_REFUSED
    assert world.shop.logins == []


def test_scope_is_required(world: World) -> None:
    world.held(NUMBER)
    with pytest.raises(SystemExit) as error:
        world.run("--operator", OPERATOR)
    assert error.value.code == command.EXIT_REFUSED
    with pytest.raises(SystemExit):
        world.run("--run", RUN_ID)
    assert world.shop.logins == []


@pytest.mark.parametrize(
    "app",
    [
        settings("http://shop.example.invalid"),
        settings("https://user@shop.example.invalid"),
        settings("https://shop.example.invalid/?next=1"),
        settings("https://shop.example.invalid/#x"),
        AppSettings(url_application="http://127.0.0.1:9", accounts=()),
        AppSettings(
            url_application="http://127.0.0.1:9",
            accounts=(AccountSettings("", "", (), OPERATOR),),
        ),
    ],
)
def test_shop_and_account_are_verified_before_login(
    world: World, app: AppSettings
) -> None:
    world.held(NUMBER)
    world.app = app
    assert world.run(*scope_args()) == command.EXIT_REFUSED
    assert world.shop.logins == []
    assert "run_scope" not in world.factories


@pytest.mark.parametrize(
    "value",
    [None, "https://api.shop-api.test/", "https://api.your-app.example"],
)
def test_https_shop_needs_an_exact_api_origin_before_login(
    world: World,
    value: str | None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    world.held(NUMBER)
    world.app = settings("https://shop.example.invalid")
    if value is None:
        monkeypatch.delenv(API_ORIGIN_SETTING, raising=False)
    else:
        monkeypatch.setenv(API_ORIGIN_SETTING, value)
    assert world.run(*scope_args()) == command.EXIT_REFUSED
    assert world.shop.logins == []
    assert "run_scope" not in world.factories
    error = capsys.readouterr().err
    assert f"{API_ORIGIN_SETTING} must be the shop's exact HTTPS API origin." in error
    assert "not an allowed shop origin" not in error
    assert value is None or value not in error


def test_https_shop_with_an_exact_api_origin_reaches_login(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.held(NUMBER)
    world.app = settings("https://shop.example.invalid")
    monkeypatch.setenv(API_ORIGIN_SETTING, "https://api.shop-api.test")
    world.run(*scope_args())
    assert world.shop.logins == [OPERATOR]


def test_fake_sessions_register_no_private_values(world: World) -> None:
    """Only the real login registers credentials; they redact all later output."""
    from src.shared import privacy

    world.held(NUMBER)
    manager()  # The database password is registered here, not by a shop session.
    before = set(privacy._private_values)
    world.run(*scope_args())
    world.app = AppSettings(
        url_application="http://127.0.0.1:9",
        accounts=(AccountSettings("a@example.invalid", "p", (), "operator_09"),),
    )
    world.run("--operator", "operator_09", "--run", RUN_ID)
    assert privacy._private_values == before


def test_unknown_database_operator_is_refused(world: World) -> None:
    world.held(NUMBER)
    world.app = AppSettings(
        url_application="http://127.0.0.1:9",
        accounts=(AccountSettings("a@example.invalid", "p", (), "operator_09"),),
    )
    assert (
        world.run("--operator", "operator_09", "--run", RUN_ID) == command.EXIT_REFUSED
    )
    assert world.shop.logins == []


def test_manager_without_targets_is_refused_without_assert(
    world: World, capsys
) -> None:
    """RQ3 N1: an explicit refusal, which `python -O` cannot strip."""
    world.held(NUMBER)
    dependencies = replace(
        world.dependencies(),
        manager=lambda: cast(OperatorDatabaseManager, SimpleNamespace(targets=None)),
    )
    assert command.main(scope_args(), dependencies=dependencies) == (
        command.EXIT_REFUSED
    )
    assert "has no database destination" in capsys.readouterr().err
    assert world.shop.logins == []


@pytest.mark.parametrize(
    "missing",
    ["settlement_module", "day_module", "run_scope", "history", "engine", "policy"],
)
def test_missing_package_refuses_before_login(
    world: World, missing: str, capsys
) -> None:
    world.held(NUMBER)
    before = files(world.root)

    def unavailable(*_: Any) -> Any:
        raise command.NotIntegrated(missing)

    dependencies = replace(world.dependencies(), **{missing: unavailable})
    assert command.main(scope_args(), dependencies=dependencies) == (
        command.EXIT_REFUSED
    )
    assert world.shop.logins == []
    assert world.engine.planned == []
    assert f"lacks the {missing}" in capsys.readouterr().err
    assert files(world.root) == before


@pytest.mark.parametrize("unapproved", ["no_approval", "other_skew"])
def test_default_dependencies_refuse_until_packages_are_joined(
    world: World, capsys, monkeypatch: pytest.MonkeyPatch, unapproved: str
) -> None:
    # The P1 and P4 packages are joined. Since DEC-088 the default dependencies
    # refuse only without an approval or with read limits the owner did not approve.
    if unapproved == "no_approval":
        monkeypatch.setattr(rekap_settlement, "APPROVED", None)
    else:
        monkeypatch.setenv("TASKBOT_REKAP_SKEW", "6")
    world.held(NUMBER)
    dependencies = replace(
        command.default_dependencies(),
        settings=lambda: world.app,
        manager=manager,
        shop_session=world.shop.session,
    )
    assert command.main(scope_args(), dependencies=dependencies) == (
        command.EXIT_REFUSED
    )
    assert world.shop.logins == []
    assert "This build lacks the owner-approved settlement policy" in (
        capsys.readouterr().err
    )


def test_package_modules_are_imported_by_their_canonical_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    imported: list[str] = []

    def load(name: str) -> Any:
        imported.append(name)
        return P1

    monkeypatch.setattr(command.importlib, "import_module", load)
    deps = command.default_dependencies()
    assert deps.settlement_module() is P1
    deps.day_module()
    assert imported == [
        "src.business_workflow.operator_run.rekap_settlement",
        "src.business_workflow.operator_run.rekap_day",
    ]


def test_module_loader_only_hides_the_missing_package(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(name: str) -> Any:
        raise ModuleNotFoundError("No module named 'psycopg9'", name="psycopg9")

    monkeypatch.setattr(command.importlib, "import_module", broken)
    with pytest.raises(ModuleNotFoundError):
        command.default_dependencies().settlement_module()


# --- RQ3 S1: a dry run writes nothing, a legacy journal is never migrated ----


def _legacy_journal(root: Path) -> None:
    with closing(QuotaJournal(root, DEST, OPERATOR)) as journal:
        journal.begin(NUMBER, STARTED, source())


def test_missing_journal_is_refused_and_no_file_is_created(
    world: World, monkeypatch, capsys
) -> None:
    world.scope.runs[RUN_ID] = stopped()
    for argv in (scope_args(), apply_args(monkeypatch)):
        assert world.run(*argv) == command.EXIT_REFUSED
        assert "has no quota journal" in capsys.readouterr().err
        assert list(world.root.iterdir()) == []
    assert world.shop.logins == []
    assert "engine" not in world.factories


def test_legacy_journal_is_refused_and_left_byte_identical(
    world: World, monkeypatch, capsys
) -> None:
    _legacy_journal(world.root)
    assert recover_quota.probe_journal(manager(), OPERATOR) is (
        recover_quota.JournalFormat.LEGACY
    )
    world.scope.runs[RUN_ID] = stopped()
    before = files(world.root)
    for argv in (scope_args(), apply_args(monkeypatch)):
        assert world.run(*argv) == command.EXIT_REFUSED
        assert "old format" in capsys.readouterr().err
        assert files(world.root) == before
    assert recover_quota.probe_journal(manager(), OPERATOR) is (
        recover_quota.JournalFormat.LEGACY
    )
    assert world.shop.logins == []
    assert "engine" not in world.factories


def test_dry_run_on_a_deferred_journal_changes_no_file(world: World) -> None:
    world.held(NUMBER, SECOND)
    before = files(world.root)
    assert world.run(*scope_args()) == command.EXIT_OK
    assert files(world.root) == before
    assert world.scopes == [EngineScope(OPERATOR, RUN_ID, dry_run=True)]


def test_probe_reads_the_journal_format_without_opening_it(world: World) -> None:
    assert recover_quota.probe_journal(manager(), OPERATOR) is (
        recover_quota.JournalFormat.MISSING
    )
    assert list(world.root.iterdir()) == []
    world.held(NUMBER)
    before = files(world.root)
    assert recover_quota.probe_journal(manager(), OPERATOR) is (
        recover_quota.JournalFormat.DEFERRED
    )
    assert files(world.root) == before


def test_probe_needs_configured_targets() -> None:
    with pytest.raises(ValueError, match="operator targets"):
        recover_quota.journal_destination(
            SimpleNamespace(targets=None),  # type: ignore[arg-type]
            OPERATOR,
        )


def test_probe_destination_matches_the_journal_destination() -> None:
    assert recover_quota.journal_destination(manager(), OPERATOR) == DEST


def test_journal_without_events_table_reads_as_missing(world: World) -> None:
    world.held(NUMBER)
    (pending,) = world.root.rglob("pending.sqlite3")
    with closing(sqlite3.connect(pending)) as db, db:
        db.execute("DROP TABLE events")
    assert recover_quota.probe_journal(manager(), OPERATOR) is (
        recover_quota.JournalFormat.MISSING
    )


# --- Lease and fence ---------------------------------------------------------


def test_live_lease_refuses_without_login(world: World, capsys) -> None:
    world.held(NUMBER)
    with closing(QuotaJournal(world.root, DEST, OPERATOR, allow_deferrals=True)):
        assert world.run(*scope_args()) == command.EXIT_BUSY
    assert world.shop.logins == []
    assert world.engine.planned == []
    assert "locked" in capsys.readouterr().err


def test_active_run_fence_refuses_and_releases_lease(world: World) -> None:
    world.held(NUMBER)
    world.scope.busy = True
    assert world.run(*scope_args()) == command.EXIT_BUSY
    assert world.shop.logins == []
    with closing(QuotaJournal(world.root, DEST, OPERATOR, allow_deferrals=True)):
        pass


def test_command_holds_the_writer_lease_while_reading(world: World) -> None:
    world.held(NUMBER)
    seen: list[bool] = []

    def probe() -> None:
        try:
            with closing(QuotaJournal(world.root, DEST, OPERATOR)):
                seen.append(False)
        except RuntimeError:
            seen.append(True)

    world.days.on_check = probe
    world.run(*scope_args())
    assert seen == [True]


@pytest.mark.parametrize(
    ("run", "reason"),
    [
        (None, "not found"),
        (stopped(operator_id="operator_02"), "another operator"),
        (stopped(legacy_table="OPERATOR_2"), "destination"),
        (stopped(state="running"), "has not stopped"),
        (stopped(state="queued"), "has not stopped"),
    ],
)
def test_foreign_or_live_run_is_refused(
    world: World, capsys, run: StoppedRun | None, reason: str
) -> None:
    world.held(NUMBER)
    if run is None:
        world.scope.runs.clear()
    else:
        world.scope.runs[RUN_ID] = replace(
            run, held_event_ids=world.scope.runs[RUN_ID].held_event_ids
        )
    assert world.run(*scope_args()) == command.EXIT_REFUSED
    assert world.shop.logins == []
    assert reason in capsys.readouterr().err


def test_event_from_another_run_is_refused(world: World, capsys) -> None:
    world.held(NUMBER)
    (theirs,) = world.held(SECOND, run_id=OTHER_RUN)
    assert world.run(*scope_args("--event", theirs)) == command.EXIT_REFUSED
    assert world.shop.logins == []
    assert theirs in capsys.readouterr().err


def test_event_the_run_does_not_hold_is_refused(world: World, capsys) -> None:
    held, unlisted = world.held(NUMBER, SECOND)
    world.scope.runs[RUN_ID] = stopped(held_event_ids=(held,))
    for argv in (
        scope_args("--event", unlisted),
        ["--operator", OPERATOR, "--event", unlisted],
    ):
        assert world.run(*argv) == command.EXIT_REFUSED
        assert "is not held by run" in capsys.readouterr().err
    assert world.shop.logins == []


def test_event_whose_journal_source_names_another_run_is_refused(
    world: World,
) -> None:
    (theirs,) = world.held(SECOND, run_id=OTHER_RUN)
    # P5 wrongly lists the event under this run. The journal's own source wins.
    world.scope.runs[RUN_ID] = stopped(held_event_ids=(theirs,))
    assert world.run(*scope_args()) == command.EXIT_REFUSED
    assert world.shop.logins == []


def test_unknown_event_is_refused_with_recovery_guidance(
    world: World, capsys, monkeypatch
) -> None:
    world.held(NUMBER)
    missing = "00000000-0000-4000-8000-000000000000"
    monkeypatch.setattr(command.recover_quota, "_receipt_table", lambda *_: None)
    assert world.run("--operator", OPERATOR, "--event", missing) == command.EXIT_REFUSED
    assert world.shop.logins == []
    assert "was not found" in capsys.readouterr().err


def test_events_of_two_runs_need_an_explicit_run(world: World, capsys) -> None:
    (ours,) = world.held(NUMBER)
    (theirs,) = world.held(SECOND, run_id=OTHER_RUN)
    argv = ["--operator", OPERATOR, "--event", ours, "--event", theirs]
    assert world.run(*argv) == command.EXIT_REFUSED
    assert "different runs" in capsys.readouterr().err


def test_event_scope_without_run_still_checks_the_fence(world: World) -> None:
    (event_id,) = world.held(NUMBER)
    world.scope.busy = True
    assert world.run("--operator", OPERATOR, "--event", event_id) == command.EXIT_BUSY
    assert world.shop.logins == []


# --- Dry run -----------------------------------------------------------------


def test_dry_run_is_the_default_and_only_plans(world: World, capsys) -> None:
    ids = world.held(NUMBER, SECOND)
    before = world.journal_rows()
    assert world.run(*scope_args()) == command.EXIT_OK
    assert world.shop.logins == [OPERATOR]
    assert world.shop.closed == 1
    assert [e for e, _ in world.engine.planned] == ids
    assert world.engine.settled == [] and world.engine.store.records == {}
    assert world.journal_rows() == before
    out = capsys.readouterr().out
    assert "Dry run" in out and "nothing was changed" in out
    assert "sold=2" in out
    assert NUMBER not in out and SECOND not in out


def test_dry_run_with_settlement_switch_still_changes_nothing(
    world: World, monkeypatch
) -> None:
    world.held(NUMBER)
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    monkeypatch.setenv("TASKBOT_REKAP_NO_SALE", "1")
    assert world.run(*scope_args()) == command.EXIT_OK
    assert world.engine.settled == []
    assert world.scopes[0].dry_run


def test_reads_are_only_through_the_guarded_reader(world: World) -> None:
    world.held(NUMBER)
    world.run(*scope_args())
    assert {name for name, _ in world.shop.reader.calls} <= {"day", "search", "detail"}


def test_union_of_attempt_days_is_checked_once(world: World) -> None:
    world.held(NUMBER)
    world.held(SECOND, day_list=(DAY, NEXT_DAY))
    world.run(*scope_args())
    assert world.days.checked == [[DAY, NEXT_DAY]]
    assert world.history.pages_for == [(OPERATOR, [DAY, NEXT_DAY])]


# --- Evidence: P3 builds P1's Observation from P4's gate and exact reads -----


def test_unique_owned_row_with_matching_detail_is_sold(world: World) -> None:
    (event_id,) = world.held(NUMBER)
    world.run(*scope_args())
    observation = world.observation(event_id)
    assert observation.search is Search.UNIQUE
    assert observation.detail is Detail.MATCH
    assert observation.canonical_id == "T-1"
    assert observation.shop_row == world.shop.reader.rows[NUMBER][0]
    assert observation.stock is Stock.UNKNOWN
    assert observation.receipt is Receipt.ABSENT
    assert observation.day_safe and observation.negative is None


def test_every_day_of_the_attempt_is_searched(world: World) -> None:
    world.held(NUMBER, day_list=(DAY, NEXT_DAY))
    world.run(*scope_args())
    searched = [day for name, day in world.shop.reader.calls if name == "search"]
    assert searched == [DAY, NEXT_DAY]


def test_two_owned_rows_are_ambiguous(world: World) -> None:
    (event_id,) = world.held(NUMBER)
    world.shop.reader.rows[NUMBER].append(FakeRow("R-extra", DAY, NUMBER))
    assert world.run(*scope_args()) == command.EXIT_HELD
    assert world.observation(event_id).search is Search.AMBIGUOUS
    assert ("detail", DAY) not in world.shop.reader.calls


def test_owned_row_missing_from_the_day_snapshot_is_ambiguous(world: World) -> None:
    (event_id,) = world.held(NUMBER)
    world.days.hidden = {world.shop.reader.rows[NUMBER][0].report_id}
    assert world.run(*scope_args()) == command.EXIT_HELD
    assert world.observation(event_id).search is Search.AMBIGUOUS


def test_rows_of_other_attempts_are_not_owned(world: World, monkeypatch) -> None:
    (event_id,) = world.held(NUMBER)
    world.shop.reader.rows[NUMBER] = [FakeRow("R-x", DAY, SECOND)]
    monkeypatch.setenv("TASKBOT_REKAP_NO_SALE", "1")
    assert world.run(*scope_args()) == command.EXIT_OK
    observation = world.observation(event_id)
    assert observation.search is Search.EMPTY
    assert observation.detail is Detail.NONE
    assert observation.negative == NegativeChecks(3600.0, True, 1)


def test_empty_search_before_the_horizon_has_no_recheck(world: World) -> None:
    (event_id,) = world.held(NUMBER)
    world.shop.reader.rows[NUMBER] = []
    world.history.sales[event_id] = replace(
        world.history.sales[event_id], finished=NOW - timedelta(seconds=60)
    )
    world.days.fresh = False
    world.run(*scope_args())
    assert world.observation(event_id).negative == NegativeChecks(60.0, False, 0)


def test_attempt_boundary_error_makes_the_search_unavailable(world: World) -> None:
    (event_id,) = world.held(NUMBER)
    world.history.sales[event_id] = replace(
        world.history.sales[event_id], boundary_error=True
    )
    assert world.run(*scope_args()) == command.EXIT_HELD
    observation = world.observation(event_id)
    assert observation.search is Search.UNAVAILABLE
    assert observation.detail is Detail.UNAVAILABLE


@pytest.mark.parametrize(
    ("payload", "detail"),
    [
        ({"match": False, "data": {"data": [{"transactionId": "T-1"}]}}, "conflict"),
        ({"match": True, "data": {"data": []}}, "conflict"),
        ({"error": True}, "unavailable"),
    ],
)
def test_detail_classification(world: World, payload: object, detail: str) -> None:
    (event_id,) = world.held(NUMBER)
    world.shop.reader.details[world.shop.reader.rows[NUMBER][0].report_id] = payload
    assert world.run(*scope_args()) == command.EXIT_HELD
    observation = world.observation(event_id)
    assert observation.detail == detail
    assert observation.canonical_id is None and observation.shop_row is None


def test_day_gate_hold_skips_the_search(world: World, capsys) -> None:
    (held, ready) = world.held(NUMBER, SECOND)
    world.days.holds = {held: "day_total_mismatch"}
    assert world.run(*scope_args()) == command.EXIT_HELD
    assert world.observation(held) == command.unavailable_observation(P1)
    assert world.observation(ready).search is Search.UNIQUE
    assert len([c for c in world.shop.reader.calls if c[0] == "search"]) == 1
    assert "day_total_mismatch=1" in capsys.readouterr().out


def test_incomplete_provenance_holds_without_login(world: World, capsys) -> None:
    (event_id,) = world.held(NUMBER, start=None)
    assert world.run(*scope_args()) == command.EXIT_HELD
    assert world.shop.logins == []
    assert world.observation(event_id) == command.unavailable_observation(P1)
    assert "provenance_incomplete=1" in capsys.readouterr().out


def test_missing_local_history_holds_without_login(world: World, capsys) -> None:
    world.held(NUMBER, sale=False)
    assert world.run(*scope_args()) == command.EXIT_HELD
    assert world.shop.logins == []
    assert "attempt_history_missing=1" in capsys.readouterr().out


def test_unlisted_reasons_are_masked_in_output(world: World, capsys) -> None:
    (event_id,) = world.held(NUMBER)
    world.days.holds = {event_id: f"customer {NUMBER}"}
    world.run(*scope_args())
    out = capsys.readouterr().out
    assert NUMBER not in out
    assert "unlisted_reason=1" in out


# --- Apply -------------------------------------------------------------------


def test_apply_settles_each_event_through_the_engine(
    world: World, monkeypatch, capsys
) -> None:
    ids = world.held(NUMBER)
    before = world.journal_rows()
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_OK
    assert world.engine.settled == ids
    assert world.scopes == [EngineScope(OPERATOR, RUN_ID, dry_run=False)]
    # The command itself never resolves or deletes a journal row.
    assert world.journal_rows() == before
    out = capsys.readouterr().out
    assert "Applied" in out
    assert "original stop: stopped_by_owner" in out


def test_original_stop_cause_is_only_read(world: World, monkeypatch) -> None:
    world.held(NUMBER)
    run = world.scope.runs[RUN_ID]
    world.run(*apply_args(monkeypatch))
    assert world.scope.runs[RUN_ID] == run
    assert set(world.scope.calls) <= {"operator_busy", "stopped_run"}


def test_no_sale_needs_its_own_switch(world: World, monkeypatch, capsys) -> None:
    world.held(NUMBER)
    world.shop.reader.rows[NUMBER] = []
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_HELD
    assert world.engine.settled == []
    assert "no_sale_switch_off=1" in capsys.readouterr().out
    monkeypatch.setenv("TASKBOT_REKAP_NO_SALE", "1")
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_OK
    assert "not_sold=1" in capsys.readouterr().out


def test_holds_are_settled_so_p1_records_their_effects(
    world: World, monkeypatch, capsys
) -> None:
    (event_id,) = world.held(NUMBER)
    world.shop.reader.rows[NUMBER].append(FakeRow("R-extra", DAY, NUMBER))
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_HELD
    assert world.engine.settled == [event_id]
    assert world.engine.store.records[event_id].command.verdict == Verdict.HOLD
    assert "search_ambiguous=1" in capsys.readouterr().out


@pytest.mark.parametrize(
    "override",
    [
        lambda c: replace(c, event_id="someone-else"),
        lambda c: replace(c, verdict="maybe_sold"),
        lambda c: replace(c, reason="free text"),
    ],
)
def test_inconsistent_plans_are_held(
    world: World, monkeypatch, capsys, override: Callable[[Command], Command]
) -> None:
    world.held(NUMBER)
    world.engine.override = override
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_HELD
    assert world.engine.settled == []
    assert "decision_mismatch=1" in capsys.readouterr().out


def test_settlement_held_holds_that_event_and_continues(
    world: World, monkeypatch, capsys
) -> None:
    first, second = world.held(NUMBER, SECOND)
    world.engine.held = {first: "month_boundary_unsupported"}
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_HELD
    assert world.engine.settled == [first, second]
    assert world.engine.store.records[second].state == "complete"
    out = capsys.readouterr().out
    assert f"{first} unverified_hold month_boundary_unsupported" in out
    assert "sold=1" in out and "held=1" in out


def test_apply_failure_stops_and_leaves_the_rest_held(
    world: World, monkeypatch, capsys
) -> None:
    world.held(NUMBER, SECOND)
    world.engine.failure = OSError("database down")
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_HELD
    assert len(world.engine.settled) == 1
    out = capsys.readouterr().out
    assert "apply_failed=1" in out and "apply_stopped=1" in out
    assert "database down" not in out


# --- Lost session, throttling, interruption ----------------------------------


@pytest.mark.parametrize(
    "failure",
    [
        RekapError("session_lost"),
        RekapError("shop_throttled"),
        RekapError("request_budget_exhausted"),
        RekapError("time_budget_exhausted"),
        RuntimeError("browser crashed"),
    ],
)
def test_read_failure_holds_everything_and_decides_nothing(
    world: World, monkeypatch, capsys, failure: BaseException
) -> None:
    world.held(NUMBER, SECOND)
    before = world.journal_rows()
    # The first event's evidence is complete before the second search fails.
    calls = {"search": 0}
    original = world.shop.reader.search

    def search(day: date, number: str) -> list[Any]:
        calls["search"] += 1
        if calls["search"] == 2:
            raise failure
        return original(day, number)

    world.shop.reader.search = search  # type: ignore[method-assign]
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_HELD
    assert world.engine.planned == [] and world.engine.settled == []
    assert world.journal_rows() == before
    assert world.shop.closed == 1
    out = capsys.readouterr().out
    expected = str(failure) if isinstance(failure, RekapError) else "read_failed"
    assert f"{expected}=2" in out
    assert "browser crashed" not in out


def test_interruption_releases_the_lease_and_applies_nothing(
    world: World, monkeypatch, capsys
) -> None:
    world.held(NUMBER)
    before = world.journal_rows()
    world.shop.reader.fail_on = "day"
    world.shop.reader.failure = KeyboardInterrupt()
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_INTERRUPTED
    assert world.engine.settled == []
    assert world.journal_rows() == before
    assert world.shop.closed == 1
    assert command.INTERRUPTED in capsys.readouterr().err
    with closing(QuotaJournal(world.root, DEST, OPERATOR, allow_deferrals=True)):
        pass


@pytest.mark.parametrize("stage", ["settings", "manager", "run_scope"])
def test_interruption_before_the_journal_opens_exits_cleanly(
    world: World, capsys, stage: str
) -> None:
    """RQ3 N2: Ctrl+C before the lease prints one line, no traceback."""
    world.held(NUMBER)

    def interrupted(*_: Any) -> Any:
        raise KeyboardInterrupt

    dependencies = replace(world.dependencies(), **{stage: interrupted})
    assert command.main(scope_args(), dependencies=dependencies) == (
        command.EXIT_INTERRUPTED
    )
    err = capsys.readouterr().err
    assert err.strip() == command.INTERRUPTED
    assert "Traceback" not in err


def test_failed_login_holds_everything(world: World, capsys) -> None:
    world.held(NUMBER)

    @contextmanager
    def refused(login: Any, settings: Any) -> Iterator[Any]:
        raise RekapError("login_failed")
        yield  # pragma: no cover

    world.shop.session = refused  # type: ignore[method-assign]
    assert world.run(*scope_args()) == command.EXIT_HELD
    assert world.engine.planned == []
    assert "login_failed=1" in capsys.readouterr().out


# --- RQ3 S3: replay only final decisions, re-decide holds, scope by run ------


def _record(event_id: str, verdict: str, state: str, run_id: str = RUN_ID) -> Record:
    reason = SOLD_REASON if verdict == "sold" else "search_ambiguous"
    return Record(Command(event_id, OPERATOR, run_id, verdict, reason), state)


def test_restart_resumes_the_final_decision_without_new_evidence(
    world: World, monkeypatch, capsys
) -> None:
    (event_id,) = world.held(NUMBER)
    world.engine.crash = {event_id}
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_HELD
    assert world.engine.store.records[event_id].state == "decided"
    capsys.readouterr()

    world.shop.logins.clear()
    world.engine.planned.clear()
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_OK
    assert world.shop.logins == []
    assert world.engine.planned == []
    assert world.engine.replayed == [event_id]
    assert "resumed=1" in capsys.readouterr().out


def test_recorded_hold_is_decided_again_with_fresh_evidence(
    world: World, monkeypatch, capsys
) -> None:
    (event_id,) = world.held(NUMBER)
    world.engine.store.records[event_id] = _record(
        event_id, "unverified_hold", "complete"
    )
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_OK
    assert world.engine.replayed == []
    assert world.shop.logins == [OPERATOR]
    assert world.engine.settled == [event_id]
    assert world.engine.store.records[event_id].command.verdict == "sold"
    assert "resumed=0" in capsys.readouterr().out


def test_unfinished_hold_is_decided_again_not_replayed(world: World) -> None:
    (event_id,) = world.held(NUMBER)
    world.engine.store.records[event_id] = _record(event_id, "audit_hold", "published")
    assert world.run(*scope_args()) == command.EXIT_OK
    assert world.engine.replayed == []
    assert [e for e, _ in world.engine.planned] == [event_id]


def test_dry_run_reports_a_pending_final_decision_without_applying_it(
    world: World, capsys
) -> None:
    (event_id,) = world.held(NUMBER)
    world.engine.store.records[event_id] = _record(event_id, "sold", "published")
    assert world.run(*scope_args()) == command.EXIT_OK
    assert world.engine.replayed == []
    assert world.shop.logins == []
    assert world.engine.store.records[event_id].state == "published"
    assert "resumed=1" in capsys.readouterr().out


def test_completed_final_decision_is_left_alone(world: World, monkeypatch) -> None:
    (event_id,) = world.held(NUMBER)
    world.engine.store.records[event_id] = _record(event_id, "sold", "complete")
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_OK
    assert world.engine.replayed == [] and world.engine.planned == []
    assert world.shop.logins == []


def test_pending_decision_after_journal_row_is_gone_is_completed(
    world: World, monkeypatch
) -> None:
    """The resolver deleted the row; only the settlement record remains."""
    gone = "11111111-0000-4000-8000-000000000000"
    world.held(NUMBER)  # The journal exists; this event is no longer in it.
    world.scope.runs[RUN_ID] = stopped(held_event_ids=(gone,))
    world.engine.store.records[gone] = _record(gone, "sold", "resolved")
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_OK
    assert world.engine.replayed == [gone]
    assert world.shop.logins == []


def test_pending_decision_of_another_run_is_never_resumed(
    world: World, monkeypatch, capsys
) -> None:
    world.held(NUMBER)
    (theirs,) = world.held(SECOND, run_id=OTHER_RUN)
    world.engine.store.records[theirs] = _record(theirs, "sold", "decided", OTHER_RUN)
    # Selecting it under this run is refused by the run's own held set.
    assert world.run(*apply_args(monkeypatch, "--event", theirs)) == (
        command.EXIT_REFUSED
    )
    assert "is not held by run" in capsys.readouterr().err
    # A whole-run pass never touches it either.
    world.run(*apply_args(monkeypatch))
    assert world.engine.replayed == []
    assert theirs not in world.engine.settled


def test_record_of_another_run_under_this_run_is_refused(
    world: World, monkeypatch, capsys
) -> None:
    (event_id,) = world.held(NUMBER)
    world.engine.store.records[event_id] = _record(
        event_id, "sold", "decided", OTHER_RUN
    )
    assert world.run(*apply_args(monkeypatch, "--event", event_id)) == (
        command.EXIT_REFUSED
    )
    assert world.engine.replayed == []
    assert "settled for another run" in capsys.readouterr().err


def test_second_apply_after_success_finds_nothing_to_do(
    world: World, monkeypatch, capsys
) -> None:
    world.held(NUMBER)
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_OK
    with closing(
        QuotaJournal(world.root, DEST, OPERATOR, allow_deferrals=True)
    ) as journal:
        for event_id in list(world.engine.store.records):
            journal.reconcile(event_id, confirmed_at=None)
    world.scope.runs[RUN_ID] = replace(world.scope.runs[RUN_ID], held_event_ids=())
    capsys.readouterr()
    world.shop.logins.clear()
    assert world.run(*apply_args(monkeypatch)) == command.EXIT_OK
    assert world.shop.logins == []
    assert len(world.engine.settled) == 1
    assert "No held events" in capsys.readouterr().out


# --- Pre-login origin guard and RQ3 S2 route order ---------------------------


@dataclass
class FakeRequest:
    url: str
    method: str = "GET"
    navigation: bool = False
    frame: object = "main"

    def is_navigation_request(self) -> bool:
        return self.navigation


@dataclass
class FakeRoute:
    request: FakeRequest
    result: str = ""

    def continue_(self) -> None:
        self.result = "continue"

    def abort(self) -> None:
        self.result = "abort"


@dataclass
class FakePage:
    main_frame: object = "main"


@pytest.mark.parametrize(
    ("request_", "result", "failure"),
    [
        (FakeRequest("http://127.0.0.1:9/"), "continue", None),
        (FakeRequest("http://127.0.0.1:9/home", "POST", True), "continue", None),
        (FakeRequest("http://127.0.0.1:9/x", "PUT"), "abort", None),
        (FakeRequest("https://cdn.example.invalid/font.woff"), "abort", None),
        (
            FakeRequest("https://login.example.invalid/", navigation=True),
            "abort",
            "unexpected_route",
        ),
        (
            FakeRequest("https://ads.example.invalid/", navigation=True, frame="ad"),
            "abort",
            None,
        ),
        (FakeRequest("http://127.0.0.1:10/"), "abort", None),
    ],
)
def test_login_guard_allows_only_the_shop_origins(
    request_: FakeRequest, result: str, failure: str | None
) -> None:
    guard = command._LoginGuard({("http", "127.0.0.1:9")}, FakePage())
    route = FakeRoute(request_)
    guard.route(route)
    assert route.result == result
    assert guard.failure == failure


@dataclass
class RouteLog:
    events: list[str] = field(default_factory=list)
    active: list[str] = field(default_factory=list)
    gaps: int = 0

    def route(self, name: str) -> None:
        self.events.append(f"route {name}")
        self.active.append(name)

    def unroute(self, name: str) -> None:
        self.events.append(f"unroute {name}")
        self.active.remove(name)
        if not self.active:
            self.gaps += 1


class GuardedContext:
    def __init__(self, log: RouteLog) -> None:
        self.log = log

    def route(self, pattern: str, handler: Any) -> None:
        assert pattern == "**/*"
        self.log.route("login")

    def unroute(self, pattern: str, handler: Any) -> None:
        self.log.unroute("login")


class GuardedPage:
    def __init__(self, log: RouteLog, url: str) -> None:
        self.context = GuardedContext(log)
        self.url = url
        self.main_frame = "main"

    def goto(self, url: str, **_: Any) -> None:
        self.url = url

    def wait_for_load_state(self, *_: Any, **__: Any) -> None:
        pass


def test_read_guard_is_installed_before_the_login_guard_is_lifted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.business_workflow.operator_run import rekap_reader
    from src.shared import privacy
    from src.web_automation.browser_session import playwright_session, session_state
    from src.web_automation.pages import login_page

    url = "http://127.0.0.1:9"
    log = RouteLog()
    page = GuardedPage(log, url)

    class Session:
        def __init__(self, *_: Any, **__: Any) -> None:
            pass

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_: object) -> None:
            log.events.append("close")

        def require_page(self) -> GuardedPage:
            return page

        def prepare_rekap_shadow(self) -> bool:
            return True

    class Reader:
        def __init__(self, page_: Any, url_: str, settings_: Any) -> None:
            assert page_ is page

        def install(self) -> None:
            log.route("reader")

        def finish(self) -> None:
            log.events.append("reader finish")

    class Login:
        def __init__(self, page_: Any) -> None:
            pass

        def login(self, email: str, pin: str) -> None:
            log.events.append("login")

    monkeypatch.setattr(privacy, "_private_values", set())
    monkeypatch.setattr(playwright_session, "PlaywrightSession", Session)
    monkeypatch.setattr(rekap_reader, "BrowserReader", Reader)
    monkeypatch.setattr(login_page, "Login", Login)
    monkeypatch.setattr(session_state, "is_login_page", lambda _: False)
    login = command.ShopLogin(url, True, OPERATOR, "a@example.invalid", "fixture-pin")
    with command.guarded_shop_session(login, cast(Any, None)) as reader:
        assert isinstance(reader, Reader)
        assert log.active == ["reader"]
    assert log.events[:4] == ["route login", "login", "route reader", "unroute login"]
    assert log.gaps == 0


def test_source_path_names_the_report_run() -> None:
    assert command.run_of_source(source(), OPERATOR) == RUN_ID
    windows = str(PureWindowsPath("C:/") / source())
    assert command.run_of_source(windows, OPERATOR) == RUN_ID
    assert command.run_of_source(source(), "operator_02") is None
    assert command.run_of_source("items.jsonl", OPERATOR) is None
