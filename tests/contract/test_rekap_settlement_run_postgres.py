"""Rekap settlement joined to a real application run, on a disposable PostgreSQL database.

Opt-in like `test_rekap_batch_fence_postgres.py`. The run, batch, hold, operator table,
quota receipt, journal, settlement store, report files and recovery command are real; only
the shop is the synthetic ledger. All customer numbers are synthetic (9999...).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_api_app_store_postgres import add_operator, number
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_rekap_batch_fence_postgres import context  # noqa: F401 - fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from detail_pages import connect_pages
from rekap_fixture import RekapLedger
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
from src.business_workflow.operator_run.rekap_settlement import Approval, Policy
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.controllers import ControllerContext, batches, rekap_recovery, run_execution
from src.controllers import runs as run_cases
from src.database.app_store import batch_store, run_store
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer
from src.shared.settings import AccountSettings, AppSettings


@dataclass
class World:
    context: ControllerContext
    root: Path
    monkeypatch: pytest.MonkeyPatch
    ledger: RekapLedger = field(default_factory=RekapLedger)

    def start(self, count: int) -> None:
        """One claimed batch run with `count` customers, as the worker prepares it."""
        add_operator(self.context)
        numbers = [number(index) for index in range(1, count + 1)]
        self.batch_id = batches.create_batch(
            self.context, OPERATOR, ",".join(numbers), idempotency_key="run-batch"
        ).batch.batch_id
        queued, _ = run_cases.create_run(
            self.context,
            OPERATOR,
            source="batch",
            batch_id=self.batch_id,
            max_items=None,
            first_processing_day=False,
            idempotency_key="run-settled",
        )
        self.run_id = queued.run_id
        self.report = Run(self.root / "reports", recent_start())
        with self.context.transaction() as cursor:
            # The attempts below started a few minutes ago, after the intake.
            cursor.execute(
                "UPDATE taskbot_app.customer_batch SET submitted_at = "
                "%s - interval '6 minutes'",
                (self.report.started,),
            )
            claimed = run_store.claim_next(cursor, settings_version=1)
        assert claimed is not None and claimed.run_id == self.run_id
        assert self.context.cipher is not None
        _, prepared = run_execution.prepare_runs(
            self.context.database, self.context.cipher, [self.run_id]
        )
        (self.prepared,) = prepared
        assert self.prepared.customer_numbers == tuple(numbers)

    def manager(self) -> OperatorDatabaseManager:
        return OperatorDatabaseManager(
            DatabaseConfig(
                "127.0.0.1",
                55432,
                os.environ["TASKBOT_QUOTA_TEST_DB"],
                os.environ["PGUSER"],
                os.environ["PGPASSWORD"],
            ),
            OperatorTargets(
                (OperatorTarget("OPERATOR_1", "Fixture", operator_id=OPERATOR),)
            ),
        )

    def open(self) -> DatabaseReportSyncer:
        syncer = DatabaseReportSyncer(api_run_id=self.run_id)
        syncer.open_journal(OPERATOR, self.manager(), allow_deferrals=True)
        return syncer

    def attempt(
        self,
        syncer: DatabaseReportSyncer,
        index: int,
        *,
        sold: bool,
        deferred: bool = True,
    ) -> str:
        sale = Sale(number(index), self.report.started + timedelta(minutes=index - 1))
        journal = syncer._require_journal()
        journal.begin(
            sale.number,
            sale.started_at,
            self.report.source,
            api_run_id=str(self.run_id),
        )
        event = journal.active_id
        assert event is not None
        if deferred:
            journal.defer(event)
        sale.event_id = event
        self.report.sales.append(sale)
        if sold:
            self.ledger.add(OPERATOR, sale.number, when=sale.sold_at)
        return event

    def finish(self, outcomes: dict[str, str], holds: dict[str, str]) -> str:
        return run_execution.finish_run(
            self.context.database,
            self.prepared,
            outcome={"status": "needs_review", "execution_status": "completed"},
            customer_outcomes=outcomes,
            report_run_id=self.report.run_id,
            holds=holds,
        )

    def reconcile(self) -> int:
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
            manager=self.manager,
            shop_session=shop,
        )
        argv = ["--operator", OPERATOR, "--run", self.report.run_id, "--apply"]
        return command.main(argv, dependencies=dependencies)

    def items(self) -> dict[str, tuple[str, str | None, int]]:
        with self.context.transaction() as cursor:
            cursor.execute(
                "SELECT customer_number, state, outcome, attempts "
                "FROM taskbot_app.batch_item ORDER BY position"
            )
            return {row[0]: tuple(row[1:]) for row in cursor.fetchall()}

    def quota(self) -> list[tuple[int, int]]:
        with self.context.transaction() as cursor:
            cursor.execute(
                'SELECT "NIK", "KUOTA" FROM public."OPERATOR_1" ORDER BY "NIK"'
            )
            return [tuple(row) for row in cursor.fetchall()]

    def holds(self) -> dict[str, tuple[str, bool]]:
        with self.context.transaction() as cursor:
            cursor.execute(
                "SELECT customer_number, outcome, acknowledged_at IS NOT NULL "
                "FROM taskbot_app.rekap_hold"
            )
            return {row[0]: tuple(row[1:]) for row in cursor.fetchall()}


@pytest.fixture
def world(
    context: ControllerContext,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> World:
    fix_clock(monkeypatch)
    for name, value in {
        "TASKBOT_REKAP_RECOVERY": "1",
        "TASKBOT_REKAP_SETTLEMENT": "1",
        "TASKBOT_QUOTA_DEFERRED_EVENTS": "1",
        "TASKBOT_REKAP_REREADS": "0",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(
        report_syncer, "recovery_directory", lambda: tmp_path / "journal"
    )
    monkeypatch.setattr(rekap_recovery, "REPORTS_ROOT", tmp_path / "reports")
    monkeypatch.setattr(command, "REPORTS_ROOT", tmp_path / "reports")
    limits = Settings()
    monkeypatch.setattr(
        rekap_settlement,
        "APPROVED",
        Approval(Policy("positive-test"), limits.skew, limits.window_seconds),
    )
    defaults = rekap_settlement.Settlement.__init__.__kwdefaults__ or {}
    monkeypatch.setitem(defaults, "host_offset", lambda: timedelta(hours=7))
    return World(context, tmp_path, monkeypatch)


@pytest.mark.parametrize("published", [True, False])
def test_the_command_settles_a_stopped_run_once(
    world: World, published: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    """Whether the run ended and published its holds, or its worker was killed."""
    world.start(3)
    with closing(world.open()) as syncer:
        world.attempt(syncer, 1, sold=False)
        # The run stops at this sale and leaves its event undeferred.
        world.attempt(syncer, 2, sold=True, deferred=False)
    write_run(world.report)
    held = {number(1): "unverified", number(2): "unverified"}
    if published:
        world.finish(held, dict.fromkeys(held, "unverified_hold"))
    else:
        run_execution.link_running_reports(
            world.context.database, [world.run_id], world.report.run_id
        )
        assert run_execution.recover_interrupted_runs(world.context.database) == [
            world.run_id
        ]
    for _ in range(2):
        assert world.reconcile() == command.EXIT_HELD, capsys.readouterr()
        assert world.quota() == [(int(number(2)), 1)]
        items = world.items()
        assert items[number(1)] == ("held", "unverified", 1)
        assert items[number(2)] == ("done", "completed", 1)
        assert items[number(3)] == ("pending", None, 0)
        assert world.holds() == {
            number(1): ("unverified_hold", False),
            number(2): ("sold", True),
        }
    assert number(2) not in capsys.readouterr().out


def test_a_sale_on_a_later_detail_page_needs_every_page(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """TaskBot cannot read a later page, so the sale stays held (Rekap pilot Q11). With
    the dummy shop's pages, a gap still holds it, and the whole list settles it once."""
    world.start(1)
    with closing(world.open()) as syncer:
        event = world.attempt(syncer, 1, sold=True)
    write_run(world.report)
    world.finish({number(1): "unverified"}, {number(1): "unverified_hold"})
    world.ledger.detail_page_size = 1
    for minutes in (-20, 2):  # Counter sales, so the held sale is the second of three.
        counter = world.report.started + timedelta(minutes=minutes)
        world.ledger.add(OPERATOR, number(1), when=counter)

    def held() -> None:
        assert world.reconcile() == command.EXIT_HELD
        held_line = f"{event} unverified_hold detail_pagination_unverified"
        assert held_line in capsys.readouterr().out
        assert world.quota() == []
        assert world.items() == {number(1): ("held", "unverified", 1)}
        assert world.holds() == {number(1): ("unverified_hold", False)}

    held()
    assert world.ledger.later_pages == []
    with pytest.MonkeyPatch.context() as patch:
        connect_pages(patch, lambda pages: list(pages)[::2])
        held()
    assert len(world.ledger.later_pages) == 2
    with pytest.MonkeyPatch.context() as patch:
        connect_pages(patch)
        for _ in range(2):
            assert world.reconcile() == command.EXIT_OK, capsys.readouterr()
            assert world.quota() == [(int(number(1)), 1)]
            assert world.items() == {}  # The batch is finished.
            assert world.holds() == {number(1): ("sold", True)}


def test_a_run_that_settles_its_last_customer_keeps_the_batch_counts(
    world: World,
) -> None:
    """The batch can finish before `finish_run` records the run's results."""
    world.start(1)
    with closing(world.open()) as syncer:
        world.attempt(syncer, 1, sold=True)
        write_run(world.report)
        report = rekap_recovery.StoppedRunReport(world.report.folder)
        settlement = rekap_recovery.run_settlement(
            world.context.database,
            world.prepared.run,
            world.prepared.legacy_table,
            reporter=SimpleNamespace(
                run_dir=str(world.report.folder),
                apply_settlement=report.apply_settlement,
            ),
            syncer=syncer,
        )
        result = settlement.settle(
            LedgerReader(world.ledger), Settings(rereads=0), None
        )
        assert (result.state, result.verdicts) == ("settled", {"sold": 1})
        assert syncer.review_count() == 0
    with world.context.transaction() as cursor:
        before = batch_store.get_batch(cursor, world.batch_id)
    assert before is not None and before.status == "finished"
    world.finish({number(1): "completed"}, {number(1): "sold"})
    with world.context.transaction() as cursor:
        after = batch_store.get_batch(cursor, world.batch_id)
    assert after is not None
    assert (after.status, after.counts) == ("finished", before.counts)
    assert after.counts["outcomes"] == {"completed": 1}
    assert world.quota() == [(int(number(1)), 1)]
    assert world.holds() == {number(1): ("sold", True)}
