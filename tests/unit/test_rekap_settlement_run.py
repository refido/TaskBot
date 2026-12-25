"""Settlement joined to a run: the stopped-run adapters and the in-run step.

The journal, the settlement store, the report files, the engine, the day check and the
history are the real ones. The shop is the synthetic ledger and the application database
is replaced; `tests/contract/test_rekap_settlement_run_postgres.py` covers PostgreSQL.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, nullcontext
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeout

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from rekap_fixture import CUSTOMER_NAME, TYPES, WIB, CounterSaleLedger, RekapLedger
from settlement_run import (
    OPERATOR,
    LedgerReader,
    Run,
    Sale,
    fix_clock,
    recent_start,
    write_run,
)

from scripts import rekap_reconcile as command
from src.business_workflow.operator_run import rekap_settlement
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.business_workflow.operator_run.rekap_history import ATTEMPT_LOG, log_pre_click
from src.business_workflow.operator_run.rekap_in_run import (
    RunSettlement,
    SettlementResult,
    receipt_evidence,
)
from src.business_workflow.operator_run.rekap_matching import (
    Attempt,
    RekapError,
    RekapRow,
    SaleNotSelectable,
)
from src.business_workflow.operator_run.rekap_receipt import (
    ReceiptCapture,
    ReceiptRecorder,
)
from src.business_workflow.operator_run.rekap_settlement import (
    Approval,
    Policy,
    Receipt,
    approved_policy,
)
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.controllers import rekap_recovery, run_execution
from src.controllers.recovery_actions import Decision, apply_decision
from src.controllers.rekap_recovery import AppRunScope, StoppedRunReport
from src.database.app_store.run_store import RunRecord
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer
from src.database.quota_delivery.rekap_settlement_store import (
    VERDICTS,
    SettlementRecord,
    SettlementState,
    SettlementStore,
)
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer
from src.shared.rekap_settlement_projection import (
    SettlementEffect,
    read_effects,
    read_settlement_summary,
)
from src.shared.settings import AccountSettings, AppSettings

FIRST = "9999000000000001"
SECOND = "9999000000000002"
APP_RUN = uuid.UUID(int=7)
SETTINGS = Settings(rereads=0)
POLICY = Policy(version="positive-test")


def _manager() -> OperatorDatabaseManager:
    return OperatorDatabaseManager(
        DatabaseConfig("127.0.0.1", 9, "taskbot_fixture", "fixture", ""),
        OperatorTargets(
            (OperatorTarget("OPERATOR_1", "Fixture", operator_id=OPERATOR),)
        ),
    )


def _record(run: Run, **changes: Any) -> RunRecord:
    record = RunRecord(
        run_id=APP_RUN,
        operator_id=OPERATOR,
        source="batch",
        batch_id=uuid.UUID(int=8),
        max_items=None,
        first_processing_day=False,
        status="needs_review",
        status_reason="sale_unconfirmed",
        settings_version=1,
        report_run_id=run.run_id,
        execution_status=None,
        persistence_status=None,
        counts=None,
        submitted_at=run.started,
        started_at=run.started,
        ended_at=None,
    )
    return replace(record, **changes)


class World:
    """One run whose sales are in the journal and, when the shop sold them, in Rekap."""

    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.reports = root / "reports"
        self.monkeypatch = monkeypatch
        self.ledger = RekapLedger()
        self.run = Run(self.reports, recent_start())
        self.record = _record(self.run)
        self.batch: list[tuple[str, str]] = []
        self.acknowledged: list[str] = []
        self.quota: list[dict[str, Any]] = []
        self.delivered: set[str] = set()

    def syncer(self) -> DatabaseReportSyncer:
        syncer = DatabaseReportSyncer(api_run_id=APP_RUN)
        self.connect(syncer)
        syncer.open_journal(OPERATOR, _manager(), allow_deferrals=True)
        return syncer

    def connect(self, syncer: DatabaseReportSyncer) -> None:
        """Replace PostgreSQL behind one syncer; the journal stays real."""

        def sync(_: Any, __: Any, rows: Any, *, event_id: str) -> None:
            self.quota.extend(rows)
            self.delivered.add(event_id)

        setattr(syncer, "_sync", sync)  # noqa: B010 - an instance override.
        setattr(syncer, "settle_review_batch", Mock())  # noqa: B010
        setattr(syncer, "delivered", self.delivered.__contains__)  # noqa: B010

    def attempt(
        self,
        syncer: DatabaseReportSyncer,
        number: str,
        *,
        minute: int = 0,
        sold: bool = True,
        deferred: bool = True,
    ) -> str:
        """One submitted sale whose result TaskBot did not see."""
        journal = syncer._require_journal()
        sale = Sale(number, self.run.started + timedelta(minutes=minute))
        journal.begin(number, sale.started_at, self.run.source, api_run_id=str(APP_RUN))
        event = journal.active_id
        assert event is not None
        if deferred:
            journal.defer(event)
        sale.event_id = event
        self.run.sales.append(sale)
        if sold:
            self.ledger.add(OPERATOR, number, when=sale.sold_at)
        return event

    def stopped(
        self, *attempts: tuple[str, bool], last_deferred: bool = True
    ) -> list[str]:
        syncer = self.syncer()
        try:
            return [
                self.attempt(
                    syncer,
                    number,
                    minute=minute,
                    sold=sold,
                    deferred=last_deferred or minute + 1 < len(attempts),
                )
                for minute, (number, sold) in enumerate(attempts)
            ]
        finally:
            write_run(self.run)
            syncer.close()

    def reconcile(self, *extra: str) -> int:
        @contextmanager
        def shop(*_: Any) -> Iterator[LedgerReader]:
            yield LedgerReader(self.ledger)

        dependencies = replace(
            command.default_dependencies(OPERATOR),
            settings=lambda: AppSettings(
                url_application="http://127.0.0.1:9",
                accounts=(
                    AccountSettings("operator1@example.invalid", "1", (), OPERATOR),
                ),
            ),
            manager=_manager,
            shop_session=shop,
        )
        argv = ["--operator", OPERATOR, "--run", self.run.run_id, *extra]
        return command.main(argv, dependencies=dependencies)

    def summary(self) -> dict[str, Any]:
        path = self.run.folder / "summary.json"
        loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return loaded


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    fix_clock(monkeypatch)
    world = World(tmp_path, monkeypatch)
    for name, value in {
        "TASKBOT_REKAP_RECOVERY": "1",
        "TASKBOT_REKAP_SETTLEMENT": "1",
        "TASKBOT_QUOTA_DEFERRED_EVENTS": "1",
        "TASKBOT_REKAP_REREADS": "0",
    }.items():
        monkeypatch.setenv(name, value)
    for name in ("DEBUG", "PWDEBUG", "TASKBOT_INTERACTION_DEBUG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        report_syncer, "recovery_directory", lambda: tmp_path / "journal"
    )
    monkeypatch.setattr(rekap_recovery, "REPORTS_ROOT", world.reports)
    monkeypatch.setattr(command, "REPORTS_ROOT", world.reports)
    monkeypatch.setattr(
        rekap_settlement, "APPROVED", Approval(POLICY, SETTINGS.skew, 300)
    )
    original = rekap_settlement.Settlement.__init__
    monkeypatch.setattr(
        original,
        "__kwdefaults__",
        {
            **(original.__kwdefaults__ or {}),
            "host_offset": lambda: timedelta(hours=7),
        },
    )
    monkeypatch.setattr(
        rekap_recovery,
        "AppDatabase",
        Mock(
            for_writer=lambda _: Mock(
                transaction=lambda **__: nullcontext(SimpleNamespace())
            )
        ),
    )
    runs = Mock()
    runs.active_operator_ids.return_value = set()
    runs.find_report_run.side_effect = lambda _, operator, report_run: (
        world.record if (operator, report_run) == (OPERATOR, world.run.run_id) else None
    )
    monkeypatch.setattr(rekap_recovery, "run_store", runs)
    monkeypatch.setattr(
        run_execution,
        "apply_settlement_effect",
        lambda _, *, run_id, customer_number, event_id, outcome: world.batch.append(
            (event_id, outcome)
        ),
    )
    monkeypatch.setattr(
        run_execution,
        "acknowledge_settlement_effect",
        lambda _, *, event_id: world.acknowledged.append(event_id),
    )
    connect = DatabaseReportSyncer.__init__

    def initialize(syncer: DatabaseReportSyncer, **options: Any) -> None:
        connect(syncer, **options)
        world.connect(syncer)

    monkeypatch.setattr(DatabaseReportSyncer, "__init__", initialize)
    return world


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


# --- The recovery command with its real adapters ----------------------------------------


@pytest.mark.parametrize("deferred", [True, False])
def test_a_stopped_run_is_settled_by_the_command(
    world: World, deferred: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    """Also the last sale, which a run that stops at it leaves undeferred."""
    absent, sold = world.stopped((FIRST, False), (SECOND, True), last_deferred=deferred)
    assert world.reconcile("--apply") == command.EXIT_HELD
    output = capsys.readouterr().out
    assert f"{sold} sold exact_detail_match" in output
    assert f"{absent} unverified_hold" in output
    assert FIRST not in output and SECOND not in output
    assert "original stop: sale_unconfirmed (status needs_review)" in output
    assert world.batch == [(absent, "unverified_hold"), (sold, "sold")]
    assert world.acknowledged == [sold]
    (row,) = world.quota
    assert (row["nik"], row["status"]) == (SECOND, "completed")
    assert datetime.fromisoformat(row["finished_at"]) == world.run.sales[1].sold_at
    stored = read_effects(world.run.folder)
    assert stored is not None
    assert {event: r.effective_status for event, r in stored.records.items()} == {
        sold: "completed",
        absent: "error",
    }
    block = read_settlement_summary(world.run.folder, world.summary())
    assert block is not None
    assert (block["publication"], block["held"]) == ("complete", 1)
    assert block["effective_counts"] == {"completed": 1, "error": 1}

    # Repeating it decides only the held sale again and delivers nothing twice.
    assert world.reconcile("--apply") == command.EXIT_HELD
    assert len(world.quota) == 1 and world.acknowledged == [sold]


@pytest.mark.parametrize("second", [45, 55], ids=["sold_before", "sold_after"])
def test_a_run_across_midnight_holds_only_the_sale_on_both_days(
    world: World, second: int, capsys: pytest.CaptureFixture[str]
) -> None:
    """The shop sold both. The later attempt began at 23:59 and ended after midnight."""
    world.run = Run(world.reports, datetime(2026, 11, 17, 23, 58, second, tzinfo=WIB))
    world.record = _record(world.run)
    before, across = world.stopped((FIRST, True), (SECOND, True))
    assert world.reconcile("--apply") == command.EXIT_HELD
    output = capsys.readouterr().out
    assert f"{before} sold exact_detail_match" in output
    assert f"{across} unverified_hold count_evidence_missing" in output
    assert [row["nik"] for row in world.quota] == [FIRST]
    assert world.acknowledged == [before]


def test_a_dry_run_changes_no_file(world: World, capsys) -> None:
    (event,) = world.stopped((FIRST, True), last_deferred=False)
    root = world.reports.parent
    before = _files(root)
    assert world.reconcile() == command.EXIT_OK
    assert f"{event} sold exact_detail_match" in capsys.readouterr().out
    assert _files(root) == before
    assert world.batch == [] and world.quota == []


def test_an_interrupted_settlement_is_finished_without_the_journal_row(
    world: World, capsys
) -> None:
    (event,) = world.stopped((FIRST, True))

    def crash(*_: Any, **__: Any) -> None:
        raise RuntimeError("lost connection")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run_execution, "acknowledge_settlement_effect", crash)
        assert world.reconcile("--apply") == command.EXIT_HELD
    assert len(world.quota) == 1 and world.acknowledged == []
    capsys.readouterr()
    # The journal row is gone; only the settlement store still knows the event.
    assert world.reconcile("--apply") == command.EXIT_OK
    assert "resumed=1" in capsys.readouterr().out
    assert len(world.quota) == 1 and world.acknowledged == [event]
    assert world.reconcile("--apply") == command.EXIT_OK
    assert "No held events" in capsys.readouterr().out


def test_without_an_approved_policy_nothing_is_read(world: World, capsys) -> None:
    world.stopped((FIRST, True))
    world.monkeypatch.setattr(rekap_settlement, "APPROVED", None)
    assert world.reconcile("--apply") == command.EXIT_REFUSED
    assert "owner-approved settlement policy" in capsys.readouterr().err
    assert world.ledger.requests == [] and world.batch == []


def test_the_released_approval_is_the_owners_pilot_6_limits() -> None:
    # DEC-088 replaces test_the_released_code_has_no_approval_yet.
    approval = rekap_settlement.APPROVED
    assert approval is not None
    assert approval == Approval(Policy("pilot6-2026-12-15"), 5, 300)
    assert approval.policy.stock_rule is None
    assert approval.policy.no_sale_rule is None
    assert approval.policy.no_sale_enabled is False
    assert approval.policy.rule_version == "pilot6-2026-12-15"


def test_the_real_default_limits_get_the_approved_policy(monkeypatch) -> None:
    approval = rekap_settlement.APPROVED
    assert approval is not None
    monkeypatch.delenv("TASKBOT_REKAP_SKEW", raising=False)
    monkeypatch.delenv("TASKBOT_REKAP_WINDOW_SECONDS", raising=False)
    defaults = Settings.from_environment()
    assert (defaults.skew, defaults.window_seconds) == (5, 300)
    assert approved_policy(defaults) is approval.policy
    assert approved_policy(Settings()) is approval.policy
    monkeypatch.setenv("TASKBOT_REKAP_SKEW", "5")
    monkeypatch.setenv("TASKBOT_REKAP_WINDOW_SECONDS", "300")
    assert approved_policy(Settings.from_environment()) is approval.policy


@pytest.mark.parametrize(
    ("skew", "window"),
    [("4", "300"), ("6", "300"), ("5", "299"), ("5", "301"), ("0", "900")],
)
def test_limits_the_owner_did_not_approve_get_no_policy(
    monkeypatch, skew, window
) -> None:
    monkeypatch.setenv("TASKBOT_REKAP_SKEW", skew)
    monkeypatch.setenv("TASKBOT_REKAP_WINDOW_SECONDS", window)
    settings = Settings.from_environment()
    assert (settings.skew, settings.window_seconds) == (int(skew), int(window))
    assert approved_policy(settings) is None


def test_an_approval_holds_only_for_its_own_read_limits(world: World) -> None:
    assert approved_policy(SETTINGS) is POLICY
    assert approved_policy(replace(SETTINGS, skew=6)) is None
    assert approved_policy(replace(SETTINGS, window_seconds=299)) is None


def test_only_a_stopped_batch_run_of_the_operator_is_accepted(
    world: World, capsys
) -> None:
    world.stopped((FIRST, True))
    for changes, message in (
        ({"status": "running"}, "has not stopped"),
        ({"source": "input"}, "is not a batch or database-queue run"),
    ):
        world.record = _record(world.run, **changes)
        assert world.reconcile() == command.EXIT_REFUSED
        assert message in capsys.readouterr().err
    assert world.ledger.requests == []


def test_run_scope_lists_only_the_events_of_this_run(world: World) -> None:
    (event,) = world.stopped((FIRST, True))
    syncer = world.syncer()
    journal = syncer._require_journal()
    journal._run_deferrals.update(journal.deferred_event_ids())
    other = replace(world.run, suffix="beef", sales=[])
    journal.begin(SECOND, world.run.started.isoformat(), other.source)
    syncer.close()
    world.record = _record(
        world.run, counts={"review": {"stop_cause": "consecutive_holds_limit"}}
    )
    run = AppRunScope(_manager(), OPERATOR).stopped_run(world.run.run_id)
    assert run is not None
    assert run.held_event_ids == (event,)
    assert (run.run_id, run.settlement_run_id) == (world.run.run_id, str(APP_RUN))
    assert run.stop_reason == "consecutive_holds_limit"
    assert AppRunScope(_manager(), OPERATOR).stopped_run("20260101_000000_0000") is None


def test_one_shop_row_never_settles_two_attempts(world: World) -> None:
    """One customer tried twice within overlapping windows, and the shop sold once."""
    syncer = world.syncer()
    first = world.attempt(syncer, FIRST, sold=False)
    journal = syncer._require_journal()
    syncer.settle_stopped([first])
    journal.reconcile(first, confirmed_at=None)
    second = world.attempt(syncer, FIRST, minute=1)
    # The only row lies in both windows: they overlap because the first was long.
    world.run.sales[0].seconds = 90
    write_run(world.run)
    syncer.close()
    assert world.reconcile("--apply") == command.EXIT_HELD
    assert world.quota == []
    assert world.batch == [(second, "unverified_hold")]


def _settle(world: World, caller: str, *, held: bool = True) -> None:
    if caller == "command":
        code = command.EXIT_HELD if held else command.EXIT_OK
        assert world.reconcile("--apply") == code
        return
    syncer = world.syncer()
    journal = syncer._require_journal()
    journal._run_deferrals.update(journal.deferred_event_ids())
    _in_run(world, syncer, write=False).settle(
        LedgerReader(world.ledger), SETTINGS, None
    )
    syncer.close()


@pytest.mark.parametrize("caller", ["command", "run"])
def test_an_event_never_settles_on_another_attempts_sale(
    world: World, caller: str
) -> None:
    """One customer, two attempts, and a log that names each event at the other."""
    (held,) = world.stopped((FIRST, False))
    # The later attempt's event is no longer open, so only its report row shows it.
    later = Sale(FIRST, world.run.started + timedelta(minutes=2), str(uuid.uuid4()))
    world.run.sales.append(later)
    world.ledger.add(OPERATOR, FIRST, when=later.sold_at)
    log = world.run.folder / ATTEMPT_LOG
    log.unlink()
    write_run(world.run)
    first, last = (json.loads(line) for line in log.read_text().splitlines())
    first["event_id"], last["event_id"] = last["event_id"], first["event_id"]
    log.write_text(f"{json.dumps(first)}\n{json.dumps(last)}\n", encoding="utf-8")
    _settle(world, caller)
    assert world.quota == [] and world.acknowledged == []
    assert world.batch == [(held, "unverified_hold")]


@pytest.mark.parametrize("caller", ["command", "run"])
@pytest.mark.parametrize(
    ("sold_at", "clicks"),
    [(1, (5,)), (10, (5, 15)), (4, (5,))],
    ids=["before_click", "between_clicks", "just_before_click"],
)
def test_a_sale_from_before_the_click_is_not_this_attempt(
    world: World, caller: str, sold_at: int, clicks: tuple[int, ...]
) -> None:
    """The same customer was served by hand while TaskBot was still preparing."""
    (held,) = world.stopped((FIRST, False))
    sale = world.run.sales[0]
    for seconds in clicks[1:]:
        again = sale.started + timedelta(seconds=seconds)
        log_pre_click(world.run.folder, held, sale.started_at, again)
    world.ledger.add(OPERATOR, FIRST, when=sale.started + timedelta(seconds=sold_at))
    _settle(world, caller)
    assert world.quota == [] and world.acknowledged == []
    assert world.batch == [(held, "unverified_hold")]


@pytest.mark.parametrize("caller", ["command", "run"])
def test_a_sale_that_the_page_cannot_select_leaves_the_others_to_settle(
    world: World, caller: str
) -> None:
    """F845: before, the browser's own error ended the session and held every sale."""
    listed_twice, sold = world.stopped((FIRST, True), (SECOND, True))
    detail = LedgerReader.detail

    def select(reader: LedgerReader, day: date, row: RekapRow) -> object:
        if row.mask.endswith(FIRST[-3:]):
            raise SaleNotSelectable("search_attribution_ambiguous")
        return detail(reader, day, row)

    world.monkeypatch.setattr(LedgerReader, "detail", select)
    _settle(world, caller)
    assert world.batch == [(listed_twice, "unverified_hold"), (sold, "sold")]
    assert [row["nik"] for row in world.quota] == [SECOND]
    assert world.acknowledged == [sold]
    stored = read_effects(world.run.folder)
    assert stored is not None
    assert stored.records[listed_twice].effect.reason == "insufficient_evidence"


@pytest.mark.parametrize(
    "sold",
    [
        "2026-12-31T12:00:00",
        "2026-12-31T23:59:59.999999",
        "2027-01-01T00:00:00",
        "2027-01-01T00:00:30",
        "2027-01-01T00:59:59.999999",
        "2027-01-01T01:00:00",
    ],
)
def test_a_counter_sale_stays_on_the_day_of_the_sale(sold: str) -> None:
    """The browser test of F845 needs both rows on one day and only one in the attempt,
    whenever it runs. The sale is added as the dummy shop adds a browser sale."""
    when = datetime.fromisoformat(sold).replace(tzinfo=WIB)
    ledger = CounterSaleLedger()
    sale = ledger.add(OPERATOR, FIRST, when=when)
    reader = LedgerReader(ledger)
    days = [when.date() + timedelta(days=n) for n in (-1, 0, 1)]
    assert [len(reader.search(day, FIRST)) for day in days] == [0, 2, 0]
    skew, limit = 60, 900  # The highest values that the settings accept.
    longest = timedelta(seconds=limit)
    for started, finished in ((when - longest, when), (when, when + longest)):
        attempt = Attempt(
            None, FIRST, CUSTOMER_NAME, TYPES[0], started, when, finished, False
        )
        (owned,) = attempt.candidates(reader.search(when.date(), FIRST), skew, limit)
        assert owned.report_id == sale.report_id


def _late_puzzle_result(world: World, number: str, *, second: int) -> datetime:
    """F836: the report says the puzzle failed, but the shop has the sale."""
    started = world.run.started + timedelta(seconds=second)
    row = {
        "nik": number,
        "nama_pengguna": CUSTOMER_NAME,
        "jenis_pengguna": TYPES[0],
        "status": "failed_puzzle_solve",
        "error_label": "",
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": (started + timedelta(seconds=20)).isoformat(timespec="seconds"),
    }
    with (world.run.folder / "items.jsonl").open("a", encoding="utf-8") as items:
        items.write(json.dumps(row) + "\n")
    return world.ledger.add(OPERATOR, number, when=started + timedelta(seconds=15)).when


@pytest.mark.parametrize("caller", ["command", "run"])
@pytest.mark.parametrize("sold", [True, False])
def test_a_late_puzzle_result_of_the_same_customer_is_not_the_held_sale(
    world: World, caller: str, sold: bool
) -> None:
    """The customer was tried again two minutes later, and that sale was held."""
    (event,) = world.stopped((FIRST, sold))
    unnoticed = _late_puzzle_result(world, FIRST, second=-120)
    _settle(world, caller, held=not sold)
    assert world.batch == [(event, "sold" if sold else "unverified_hold")]
    taken = [datetime.fromisoformat(row["finished_at"]) for row in world.quota]
    assert taken == ([world.run.sales[0].sold_at] if sold else [])
    assert unnoticed not in taken


@pytest.mark.parametrize("caller", ["command", "run"])
@pytest.mark.parametrize("second", [180, 3], ids=["outside", "inside_a_window"])
def test_a_late_puzzle_result_of_another_customer_settles_and_reports_nothing(
    world: World, caller: str, second: int
) -> None:
    """Its shop sale stays unnoticed, or holds the day of the attempt that it touches."""
    (held,) = world.stopped((FIRST, True))
    _late_puzzle_result(world, SECOND, second=second)
    inside = second == 3
    _settle(world, caller, held=inside)
    assert [row["nik"] for row in world.quota] == ([] if inside else [FIRST])
    # Neither the settlement nor the owner's review list ever names the other customer.
    assert {event for event, _ in world.batch} == {held}


@pytest.mark.parametrize("caller", ["command", "run"])
def test_a_row_that_changed_since_the_day_snapshot_settles_nothing(
    world: World, caller: str
) -> None:
    (held,) = world.stopped((FIRST, True))
    read_day = LedgerReader.day_payloads

    def then_changed(reader: LedgerReader, day: Any) -> Any:
        payloads = read_day(reader, day)
        sales = reader.ledger.sales[OPERATOR]
        sales[0] = replace(sales[0], when=sales[0].when + timedelta(seconds=1))
        return payloads

    world.monkeypatch.setattr(LedgerReader, "day_payloads", then_changed)
    _settle(world, caller)
    assert world.quota == [] and world.acknowledged == []
    assert world.batch == [(held, "unverified_hold")]


def _one_transaction(world: World, spell: Callable[[str], str] = str) -> str:
    """Make the shop answer both customers' details with the first transaction."""
    one, two = world.ledger.sales[OPERATOR]
    world.ledger.sales[OPERATOR][1] = replace(
        two, transaction_id=spell(one.transaction_id)
    )
    return one.transaction_id


def _compact(value: str) -> str:
    return value.replace("-", "")


SPELLINGS = pytest.mark.parametrize("spell", [str, str.upper, _compact])


@pytest.mark.parametrize("caller", ["command", "run"])
@SPELLINGS
def test_two_shop_rows_with_one_transaction_settle_nothing(
    world: World, caller: str, spell: Callable[[str], str]
) -> None:
    world.stopped((FIRST, True), (SECOND, True))
    _one_transaction(world, spell)
    _settle(world, caller)
    assert world.quota == [] and world.acknowledged == []


@SPELLINGS
def test_a_shop_transaction_settles_one_event_in_any_later_session(
    world: World, capsys, spell: Callable[[str], str]
) -> None:
    first, second = world.stopped((FIRST, True), (SECOND, True))
    transaction = _one_transaction(world, spell)
    assert world.reconcile("--apply", "--event", first) == command.EXIT_OK
    for extra in ((), ("--apply",)):
        capsys.readouterr()
        assert world.reconcile(*extra) == command.EXIT_HELD
        assert f"{second} unverified_hold detail_conflict" in capsys.readouterr().out
    assert len(world.quota) == 1 and world.acknowledged == [first]
    (path,) = (world.reports.parent / "journal").glob("*/settlement.sqlite3")
    assert transaction.encode() not in path.read_bytes()


@pytest.mark.parametrize("missing", ["lease", "index"])
def test_a_dry_run_never_repairs_the_journal(
    world: World, capsys, missing: str
) -> None:
    world.stopped((FIRST, True))
    (lease,) = (world.reports.parent / "journal").glob("*/owner.sqlite3")
    if missing == "lease":
        lease.unlink()
    else:
        with closing(sqlite3.connect(lease.with_name("pending.sqlite3"))) as db:
            db.execute("DROP INDEX one_active_checkpoint")
    before = _files(world.reports.parent)
    assert world.reconcile() == command.EXIT_REFUSED
    assert "a dry run never repairs it" in capsys.readouterr().err
    assert _files(world.reports.parent) == before and world.ledger.requests == []


def test_the_report_correction_survives_a_crash_before_the_summary(
    world: World,
) -> None:
    (event,) = world.stopped((FIRST, True))
    report = StoppedRunReport(world.run.folder)
    effect = SettlementEffect(
        event_id=event,
        item_started_at=world.run.sales[0].started_at,
        outcome="sold",
        reason="exact_detail_match",
        rule_version="positive-test",
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(report, "_publish_summary", Mock(side_effect=OSError("full")))
        with pytest.raises(OSError):
            report.apply_settlement(effect)
    assert "rekap_settlement" not in world.summary()
    assert report.apply_settlement(effect) is False
    assert world.summary()["rekap_settlement"]["revision"] == 1
    unknown = replace(effect, item_started_at="2026-01-01T00:00:00+07:00")
    with pytest.raises(LookupError):
        report.apply_settlement(unknown)


# --- The in-run step --------------------------------------------------------------------


def _in_run(world: World, syncer: DatabaseReportSyncer, *, write: bool = True) -> Any:
    if write:
        write_run(world.run)
    reporter = SimpleNamespace(
        run_dir=str(world.run.folder),
        apply_settlement=StoppedRunReport(world.run.folder).apply_settlement,
    )
    return rekap_recovery.run_settlement(
        Mock(), world.record, "OPERATOR_1", reporter=reporter, syncer=syncer
    )


def test_a_live_run_settles_its_held_sales(world: World) -> None:
    syncer = world.syncer()
    absent = world.attempt(syncer, FIRST, sold=False)
    sold = world.attempt(syncer, SECOND, minute=1)
    settlement = _in_run(world, syncer)
    result = settlement.settle(LedgerReader(world.ledger), SETTINGS, None)
    assert result.state == "settled"
    assert result.verdicts == {"sold": 1, "unverified_hold": 1}
    assert world.acknowledged == [sold]
    assert syncer.list_deferred() == (absent,)
    assert syncer.review_count() == 1
    assert len(world.quota) == 1
    syncer.close()


def test_a_live_run_without_held_sales_or_approval_reads_nothing(world: World) -> None:
    syncer = world.syncer()
    reader = LedgerReader(world.ledger)
    settlement = _in_run(world, syncer)
    assert settlement.settle(reader, SETTINGS, None).state == "nothing_held"
    world.attempt(syncer, FIRST)
    world.monkeypatch.setattr(rekap_settlement, "APPROVED", None)
    assert settlement.settle(reader, SETTINGS, None).state == "policy_unapproved"
    assert world.ledger.requests == []
    assert not list((world.reports.parent / "journal").glob("*/settlement.sqlite3"))
    syncer.close()


def test_a_failed_read_records_nothing(world: World) -> None:
    syncer = world.syncer()
    event = world.attempt(syncer, FIRST)
    reader = LedgerReader(world.ledger)
    world.monkeypatch.setattr(
        reader, "detail", Mock(side_effect=RekapError("time_budget_exhausted"))
    )
    result = _in_run(world, syncer).settle(reader, SETTINGS, None)
    assert (result.state, result.reasons) == (
        "read_failed",
        {"time_budget_exhausted": 1},
    )
    assert world.batch == [] and syncer.list_deferred() == (event,)
    syncer.close()


@pytest.mark.parametrize("caller", ["command", "run"])
def test_a_row_whose_report_id_changed_is_held(world: World, caller: str) -> None:
    """F806: the search names the row with another ID than the day list did."""
    world.ledger.rotating_ids = True
    world.stopped((FIRST, True), (SECOND, False))
    _settle(world, caller)
    assert world.quota == [] and world.acknowledged == []
    assert [outcome for _, outcome in world.batch] == ["unverified_hold"] * 2


@pytest.mark.parametrize("listed", ["other", "both"])
def test_two_transactions_that_look_the_same_never_settle(
    world: World, listed: str
) -> None:
    """Two shop sales share every visible field, and only the ID and transaction differ.

    The day lists the other one (or both) and the search returns this one.
    """
    syncer = world.syncer()
    world.attempt(syncer, FIRST)
    sales = world.ledger.sales[OPERATOR]
    (sale,) = sales
    other = replace(sale, report_id="z" * 88, transaction_id=str(uuid.uuid4()))
    sales.append(other)
    reader = LedgerReader(world.ledger)
    day_payloads, search = reader.day_payloads, reader.search

    def day_list(day: Any) -> Any:
        sales[:] = [other] if listed == "other" else [sale, other]
        return day_payloads(day)

    def searched(*args: Any) -> Any:
        sales[:] = [sale]
        return search(*args)

    world.monkeypatch.setattr(reader, "day_payloads", day_list)
    world.monkeypatch.setattr(reader, "search", searched)
    result = _in_run(world, syncer).settle(reader, SETTINGS, None)
    assert result.verdicts == {"unverified_hold": 1}, result
    assert world.quota == [] and syncer.review_count() == 1
    syncer.close()


def test_a_day_reread_with_changed_report_ids_is_unstable(world: World) -> None:
    """The reread stays strict: a row that is not the same row holds the day."""
    world.ledger.rotating_ids = True
    syncer = world.syncer()
    world.attempt(syncer, FIRST)
    late = Sale(
        SECOND,
        world.run.started + timedelta(minutes=2),
        str(uuid.uuid4()),
        confirmed=True,
    )
    world.run.sales.append(late)
    reader = LedgerReader(world.ledger)
    world.monkeypatch.setattr(
        reader,
        "wait",
        lambda _: world.ledger.add(OPERATOR, SECOND, when=late.sold_at),
    )
    result = _in_run(world, syncer).settle(reader, replace(SETTINGS, rereads=1), None)
    assert result.reasons == {"unstable_reread": 1}, result
    assert world.acknowledged == [] and syncer.review_count() == 1
    syncer.close()


class _FlakyReader(LedgerReader):
    """A reader whose first reads fail and whose `restart` answers `allowed`."""

    def __init__(
        self, world: World, step: str, errors: list[Exception], allowed: bool = True
    ) -> None:
        super().__init__(world.ledger)
        self.errors, self.allowed, self.restarts = errors, allowed, 0
        original = getattr(self, step)

        def read(*args: Any) -> Any:
            if self.errors:
                raise self.errors.pop(0)
            return original(*args)

        setattr(self, step, read)

    def restart(self) -> bool:
        self.restarts += 1
        return self.allowed


TRANSIENT = pytest.mark.parametrize(
    ("step", "error"),
    [
        ("day_payloads", RekapError("unexpected_route")),
        ("day_payloads", RekapError("expected_read_missing")),
        ("day_payloads", PlaywrightTimeout("synthetic")),
        ("search", RekapError("expected_read_missing")),
        ("search", PlaywrightTimeout("synthetic")),
        ("detail", RekapError("navigation_control_missing")),
    ],
    ids=[
        "day-route",
        "day-missing",
        "day-timeout",
        "search-missing",
        "search-timeout",
        "detail-control",
    ],
)


@TRANSIENT
def test_one_transient_read_failure_is_read_again(
    world: World, step: str, error: Exception
) -> None:
    """F807: one slow answer or stray page no longer holds every sale of the run."""
    syncer = world.syncer()
    events = [world.attempt(syncer, FIRST), world.attempt(syncer, SECOND, minute=1)]
    reader = _FlakyReader(world, step, [error])
    result = _in_run(world, syncer).settle(reader, SETTINGS, None)
    assert (result.state, result.verdicts, reader.restarts) == (
        "settled",
        {"sold": 2},
        1,
    )
    assert world.acknowledged == events and len(world.quota) == 2
    syncer.close()


@TRANSIENT
@pytest.mark.parametrize("allowed", [True, False], ids=["second", "refused"])
def test_a_second_or_refused_retry_keeps_the_sale_held(
    world: World, step: str, error: Exception, allowed: bool
) -> None:
    syncer = world.syncer()
    world.attempt(syncer, FIRST)
    reader = _FlakyReader(world, step, [error] * (2 if allowed else 1), allowed)
    try:
        result = _in_run(world, syncer).settle(reader, SETTINGS, None)
        assert "sold" not in result.verdicts
    except PlaywrightTimeout:
        assert step == "search"  # `ShadowRun._settle` records a failed settlement.
    assert reader.restarts == 1 and not reader.errors
    assert world.quota == [] and syncer.review_count() == 1
    syncer.close()


@pytest.mark.parametrize(
    "error", [RekapError("time_budget_exhausted"), PlaywrightTimeout("synthetic")]
)
def test_a_retry_that_cannot_finish_keeps_what_the_first_read_proved(
    error: Exception,
) -> None:
    """A run over midnight: one day was read, the other failed, and so did the retry."""
    first: list[Any] = [("read", None, None), ("unread", None, "expected_read_missing")]
    observe = Mock(side_effect=[first, error])
    reader = Mock()
    reader.restart.return_value = True
    assert RunSettlement._evidence(reader, observe) is first
    assert observe.call_count == 2 and reader.restart.call_count == 1


@pytest.mark.parametrize(
    "code", ["session_lost", "shop_throttled", "time_budget_exhausted", "invalid_shape"]
)
def test_a_failure_that_is_not_transient_is_never_read_again(
    world: World, code: str
) -> None:
    syncer = world.syncer()
    world.attempt(syncer, FIRST)
    reader = _FlakyReader(world, "day_payloads", [RekapError(code)])
    result = _in_run(world, syncer).settle(reader, SETTINGS, None)
    assert (result.verdicts, result.reasons) == ({"unverified_hold": 1}, {code: 1})
    assert reader.restarts == 0 and world.quota == []
    syncer.close()


# --- The owner's answer after settlement stored a hold (F805) ---------------------------


def _answer(world: World, event: str, *, sold_at: datetime | None) -> str:
    action = "no-sale" if sold_at is None else "confirmed"
    decision = Decision(
        uuid.UUID(event), OPERATOR, action, "needs_receipt_check", sold_at
    )
    return apply_decision(_manager(), decision, uuid.uuid4())


@pytest.fixture
def no_conflict(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        DatabaseReportSyncer, "review_settlement_conflict", lambda *_, **__: False
    )


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
def test_the_owner_settles_two_held_sales_of_one_run_one_by_one(
    world: World, no_conflict: None, order: tuple[int, int]
) -> None:
    """The run's own settlement stored a hold for each, as on 22 December."""
    events = world.stopped((FIRST, False), (SECOND, False))
    _settle(world, "run")
    assert world.batch == [(event, "unverified_hold") for event in events]
    answers = [None, world.run.sales[1].sold_at]
    open_events = set(events)
    for index in order:
        event = events[index]
        assert _answer(world, event, sold_at=answers[index]) == "succeeded"
        open_events.remove(event)
        syncer = world.syncer()
        assert syncer._require_journal().unresolved_event_ids() == open_events
        syncer.close()
        # The same answer again finds no open event and changes nothing.
        assert _answer(world, event, sold_at=answers[index]) == "refused"
    (row,) = world.quota
    assert (row["nik"], row["status"]) == (SECOND, "completed")


@pytest.mark.parametrize("sold", [False, True], ids=["unpublished-hold", "decided"])
def test_an_unfinished_settlement_still_refuses_the_owners_answer(
    world: World, no_conflict: None, sold: bool
) -> None:
    """A hold not yet published, and a decided sale, must finish their own replay."""
    (event,) = world.stopped((FIRST, sold))
    crash = Mock(side_effect=RuntimeError("lost connection"))
    with pytest.MonkeyPatch.context() as patch:
        if sold:
            patch.setattr(DatabaseReportSyncer, "resolve_deferred", crash)
        else:
            patch.setattr(run_execution, "apply_settlement_effect", crash)
        _settle(world, "run")
    assert crash.called
    for sold_at in (None, world.run.sales[0].sold_at):
        assert _answer(world, event, sold_at=sold_at) == "refused"
    assert world.quota == []
    syncer = world.syncer()
    assert syncer.review_count() == 1
    syncer.close()


@pytest.mark.parametrize("state", list(SettlementState))
@pytest.mark.parametrize("verdict", sorted(VERDICTS))
def test_the_worker_accepts_an_answer_only_after_a_published_or_complete_hold(
    world: World, no_conflict: None, verdict: str, state: SettlementState
) -> None:
    """F805: `apply_decision` for every stored verdict in every state."""
    (event,) = world.stopped((FIRST, False))
    _settle(world, "run")
    stored = SettlementStore.get

    def get(store: SettlementStore, event_id: str) -> SettlementRecord | None:
        record = stored(store, event_id)
        assert record is not None and record.state is SettlementState.PUBLISHED
        return replace(
            record, command=replace(record.command, verdict=verdict), state=state
        )

    world.monkeypatch.setattr(SettlementStore, "get", get)
    allowed = verdict == "unverified_hold" and state.value in ("published", "complete")
    expected = "succeeded" if allowed else "refused"
    assert _answer(world, event, sold_at=None) == expected
    assert world.quota == []
    syncer = world.syncer()
    assert syncer.review_count() == int(not allowed)
    syncer.close()


def test_a_failed_write_stops_and_leaves_the_rest_to_recovery(world: World) -> None:
    syncer = world.syncer()
    events = [
        world.attempt(syncer, FIRST),
        world.attempt(syncer, SECOND, minute=1),
    ]
    world.monkeypatch.setattr(
        run_execution,
        "apply_settlement_effect",
        Mock(side_effect=RuntimeError("lost connection")),
    )
    result = _in_run(world, syncer).settle(LedgerReader(world.ledger), SETTINGS, None)
    assert (result.state, result.verdicts) == ("apply_failed", {})
    assert syncer.list_deferred() == tuple(events)
    assert world.quota == []
    syncer.close()


def test_a_shop_sale_already_confirmed_for_another_customer_is_a_conflict() -> None:
    event, other = str(uuid.uuid4()), str(uuid.uuid4())
    shop = str(uuid.uuid4())
    recorder = ReceiptRecorder("http://127.0.0.1:9", lambda: None)
    now = recent_start()

    def captured(owner: str, transaction: str | None) -> ReceiptCapture:
        reason = "captured" if transaction else "capture_failed"
        return ReceiptCapture(
            owner,
            now.isoformat(),
            now,
            reason,  # type: ignore[arg-type]
            transaction_id=transaction,
        )

    assert receipt_evidence(None, event, shop) is Receipt.ABSENT
    assert receipt_evidence(recorder, event, shop) is Receipt.ABSENT
    recorder.captures.append(captured(other, shop))
    assert receipt_evidence(recorder, event, shop.upper()) is Receipt.CONFLICT
    assert receipt_evidence(recorder, event, str(uuid.uuid4())) is Receipt.ABSENT
    assert receipt_evidence(recorder, other, shop) is Receipt.LINKED
    recorder.captures[:] = [captured(event, None)]
    assert receipt_evidence(recorder, event, shop) is Receipt.UNLINKED


# --- The account runner -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "open_events", "settled"),
    [
        ("settled", 0, True),
        ("settled", 1, False),
        ("apply_failed", 0, False),
        ("failed", 0, False),
        (None, 0, False),
    ],
)
def test_review_ends_only_when_settlement_left_nothing_open(
    state: str | None, open_events: int, settled: bool
) -> None:
    runner = AccountRunner(
        reporter_factory=Mock(),
        limiter_factory=Mock(),
        browser_session_factory=Mock(),
        transaction_processor_factory=Mock(),
        logger=Mock(),
        report_syncer=Mock(review_count=lambda: open_events),
    )
    result = SettlementResult(state) if state else None
    shadow: Any = SimpleNamespace(settlement_result=result)
    assert runner._settled_all(shadow) is settled
    assert runner._settled_all(None) is False


def test_a_failing_settlement_factory_never_blocks_the_run() -> None:
    runner = AccountRunner(
        reporter_factory=Mock(),
        limiter_factory=Mock(),
        browser_session_factory=Mock(),
        transaction_processor_factory=Mock(),
        logger=Mock(),
        report_syncer=Mock(),
        settlement_factory=Mock(side_effect=RuntimeError("no database")),
    )
    shadow: Any = SimpleNamespace(settlement=None, receipts=None)
    runner._connect_settlement(shadow, Mock(), Mock(), "http://127.0.0.1:9")
    assert shadow.settlement is None and shadow.receipts is None
