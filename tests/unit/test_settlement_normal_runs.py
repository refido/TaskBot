"""DEC-091: Rekap settlement for every run source, fenced before each customer.

The processor and account runner use stand-ins for the shop; the worker wiring uses a
stand-in CLI. The PostgreSQL behavior is in
`tests/contract/test_settlement_normal_runs_postgres.py`. All values are synthetic.
"""

from __future__ import annotations

import sys
import uuid
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, Mock

import pytest

import api_worker
import main as taskbot_main
from src.business_workflow.customer_transaction import transaction_processor
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.business_workflow.session_recovery.session_recovery import (
    DashboardRecoveryError,
)
from src.controllers import run_execution
from src.database.app_store.run_store import RunRecord
from src.shared.settings import AccountSettings, AppSettings
from src.shared.transaction_outcome import DASHBOARD_UNUSABLE, CustomerFenceError
from src.web_automation.pages.base_page import ClickNotSentError

FIRST, HELD, LAST = (f"9999{index:012d}" for index in (1, 2, 3))
NOW = datetime(2026, 12, 16, tzinfo=UTC)
QUEUE_RUN = RunRecord(
    run_id=uuid.UUID(int=21),
    operator_id="operator_01",
    source="database_queue",
    batch_id=None,
    max_items=None,
    first_processing_day=False,
    status="running",
    status_reason=None,
    settings_version=1,
    report_run_id=None,
    execution_status=None,
    persistence_status=None,
    counts=None,
    submitted_at=NOW,
    started_at=NOW,
    ended_at=None,
    area="inside",
)


# --- The processor's customer boundary ----------------------------------------------------


def _processor(numbers: list[str], monkeypatch: pytest.MonkeyPatch) -> Any:
    """A processor whose `sold` list records each customer it would sell to."""
    processor: Any = transaction_processor.TransactionProcessor.__new__(
        transaction_processor.TransactionProcessor
    )
    processor.config = SimpleNamespace(nik=numbers)
    processor.operator_id = "operator_01"
    processor._unconfirmed_transaction_niks = set()
    processor.sold = []
    monkeypatch.setattr(
        processor, "process_single_nik", lambda nik: processor.sold.append(nik)
    )
    return processor


def test_without_a_fence_every_customer_is_processed(monkeypatch) -> None:
    processor = _processor([FIRST, HELD, LAST], monkeypatch)
    assert processor.customer_fence is None
    assert processor.process_all_niks() is None
    assert processor.sold == [FIRST, HELD, LAST]
    assert processor.fenced_customers == ()


def test_a_customer_held_during_the_run_is_skipped(monkeypatch) -> None:
    """Another run's hold can appear after selection: asked again for each customer."""
    processor = _processor([FIRST, HELD, LAST], monkeypatch)
    asked: list[str] = []

    def fence(nik: str) -> bool:
        asked.append(nik)
        return nik == HELD and processor.sold == [FIRST]

    processor.customer_fence = fence
    assert processor.process_all_niks() is None
    assert asked == [FIRST, HELD, LAST]
    assert processor.sold == [FIRST, LAST]
    assert processor.fenced_customers == (HELD,)


def test_an_unreadable_fence_stops_before_that_customer(monkeypatch) -> None:
    processor = _processor([FIRST, HELD, LAST], monkeypatch)

    def fence(nik: str) -> bool:
        if nik == HELD:
            raise RuntimeError("database unavailable")
        return False

    processor.customer_fence = fence
    with pytest.raises(CustomerFenceError) as stopped:
        processor.process_all_niks()
    assert isinstance(stopped.value.__cause__, RuntimeError)
    assert processor.sold == [FIRST]


def test_a_stop_is_honored_before_the_fence_is_asked(monkeypatch) -> None:
    processor = _processor([FIRST], monkeypatch)
    processor.customer_fence = Mock(return_value=False)
    assert processor.process_all_niks(should_stop=lambda: True) == "stopped_by_owner"
    processor.customer_fence.assert_not_called()


# --- The last check before the sale ---------------------------------------------------------


class _SaleShop:
    """Stand-ins for the sale pages: records each order check, sale evidence and click."""

    def __init__(self) -> None:
        self.events: list[str] = []
        self.unready_clicks = 0
        shop = self

        class Penjualan:
            def __init__(self, page: Any) -> None:
                pass

            def cek_pesanan(self) -> None:
                shop.events.append("cek_pesanan")

        class CekPenjualan:
            def __init__(self, page: Any) -> None:
                pass

            def proses_penjualan(self) -> None:
                if shop.unready_clicks:
                    shop.unready_clicks -= 1
                    shop.events.append("button_not_ready")
                    raise ClickNotSentError(RuntimeError("synthetic unready button"))
                shop.events.append("click")

        self.Penjualan = Penjualan
        self.CekPenjualan = CekPenjualan


def _sale_processor(
    monkeypatch: pytest.MonkeyPatch,
    fence: Any,
    *,
    errors: list[Exception] | None = None,
) -> tuple[Any, _SaleShop, Mock]:
    """A processor running the real retry loop, `_submit_sale` and fence handling.

    `errors` are raised by the first attempts, before the sale step, to force retries.
    The puzzle always fails after a click, which is enough to see that a click happened.
    """
    shop = _SaleShop()
    monkeypatch.setattr(transaction_processor, "Penjualan", shop.Penjualan)
    monkeypatch.setattr(transaction_processor, "CekPenjualan", shop.CekPenjualan)
    processor: Any = transaction_processor.TransactionProcessor.__new__(
        transaction_processor.TransactionProcessor
    )
    processor.config = SimpleNamespace(nik=[FIRST, LAST])
    processor.operator_id = "operator_01"
    processor.page = Mock(url="http://127.0.0.1:9/sale")
    processor._confirmed_success_niks = set()
    processor._unconfirmed_transaction_niks = set()
    reporter = Mock(rows=[])

    def start_item(nik: str) -> str:
        shop.events.append(f"start:{nik}")
        return "2026-12-16T00:00:00+00:00"

    reporter.start_item.side_effect = start_item
    reporter.abandon_item.side_effect = lambda nik: shop.events.append(f"abandon:{nik}")
    processor.reporter = reporter
    processor.customer_fence = fence
    pending = list(errors or [])

    def attempt(run: Any) -> Any:
        if pending:
            raise pending.pop(0)
        return processor._submit_sale(run)

    def failed_puzzle(nik: str) -> Any:
        shop.events.append("puzzle")
        return SimpleNamespace(
            solved=False, attempts=1, retry_count=0, retry_process=""
        )

    recovery = Mock(side_effect=lambda: shop.events.append("recover"))
    for name, value in {
        "_run_attempt": attempt,
        "_read_customer_information": Mock(return_value=Mock()),
        "_merge_customer_information": Mock(return_value=Mock()),
        "_probe_session_if_due": Mock(),
        "_check_transaction_blocker": Mock(return_value=False),
        "_log_transaction_stage": Mock(),
        "_review_deferral_available": Mock(return_value=False),
        "_record_rekap_pre_click": Mock(
            side_effect=lambda run: shop.events.append("pre_click")
        ),
        "_solve_puzzle": failed_puzzle,
        "_end_after_puzzle_failure": Mock(
            side_effect=lambda run, exc: shop.events.append(f"puzzle_row:{run.nik}")
        ),
        "_record_retry": Mock(),
        "_recover_after_customer_error": Mock(),
        "_report_error": Mock(),
        "_handle_session_recovery": recovery,
    }.items():
        monkeypatch.setattr(processor, name, value)
    processor.rekap_pre_click = Mock()
    return processor, shop, recovery


def test_a_hold_that_appears_after_the_lookup_stops_the_click(monkeypatch) -> None:
    """A's reproduction: the hold appears while the order is checked."""
    asked: list[str] = []

    def fence(nik: str) -> bool:
        asked.append(nik)
        # Free at the customer boundary, held once the order check has run.
        return nik == FIRST and "cek_pesanan" in shop.events

    processor, shop, recovery = _sale_processor(monkeypatch, fence)
    assert processor.process_all_niks() is None
    assert asked == [FIRST, FIRST, LAST, LAST]
    assert shop.events == [
        f"start:{FIRST}",
        "cek_pesanan",
        f"abandon:{FIRST}",  # Its open quota event is closed, with no row.
        "recover",  # The sale page is left before the next customer.
        f"start:{LAST}",
        "cek_pesanan",
        "pre_click",
        "click",
        "puzzle",
        f"puzzle_row:{LAST}",
    ]
    assert processor.fenced_customers == (FIRST,)
    processor.reporter.skip_out_of_stock.assert_not_called()
    processor._report_error.assert_not_called()
    assert recovery.call_count == 1


def test_an_unreadable_fence_at_the_sale_stops_without_retry(monkeypatch) -> None:
    calls: list[str] = []

    def fence(nik: str) -> bool:
        calls.append(nik)
        if len(calls) == 2:
            raise RuntimeError("database unavailable")
        return False

    processor, shop, recovery = _sale_processor(monkeypatch, fence)
    with pytest.raises(CustomerFenceError) as stopped:
        processor.process_all_niks()
    assert isinstance(stopped.value.__cause__, RuntimeError)
    assert shop.events == [f"start:{FIRST}", "cek_pesanan", f"abandon:{FIRST}"]
    processor._record_retry.assert_not_called()
    processor._report_error.assert_not_called()
    recovery.assert_not_called()
    assert processor.fenced_customers == ()


def test_a_retried_attempt_is_checked_again_before_its_sale(monkeypatch) -> None:
    """Each attempt reaches the last check: a hold during a retry still stops the click."""
    asked: list[str] = []

    def fence(nik: str) -> bool:
        asked.append(nik)
        return len(asked) > 2

    processor, shop, _ = _sale_processor(monkeypatch, fence)
    shop.unready_clicks = 1
    processor.config.nik = [FIRST]
    assert processor.process_all_niks() is None
    # Boundary, the first attempt's check, then the retry's check.
    assert asked == [FIRST, FIRST, FIRST]
    processor._record_retry.assert_called_once()
    assert shop.events == [
        f"start:{FIRST}",
        "cek_pesanan",
        "pre_click",
        "button_not_ready",  # No click was sent, so the customer is retried.
        "cek_pesanan",
        f"abandon:{FIRST}",
        "recover",
    ]
    assert processor.fenced_customers == (FIRST,)


def test_a_page_error_before_the_check_is_retried_then_checked(monkeypatch) -> None:
    events: list[str] = []
    processor, shop, _ = _sale_processor(
        monkeypatch,
        lambda nik: "cek_pesanan" in events,
        errors=[RuntimeError("synthetic page error")],
    )
    shop.events = events
    processor.config.nik = [FIRST]
    assert processor.process_all_niks() is None
    processor._record_retry.assert_called_once()
    assert shop.events == [
        f"start:{FIRST}",
        "cek_pesanan",
        f"abandon:{FIRST}",
        "recover",
    ]


def test_a_customer_checked_free_twice_is_sold_once(monkeypatch) -> None:
    processor, shop, _ = _sale_processor(monkeypatch, Mock(return_value=False))
    processor.config.nik = [FIRST]
    assert processor.process_all_niks() is None
    assert shop.events == [
        f"start:{FIRST}",
        "cek_pesanan",
        "pre_click",
        "click",
        "puzzle",
        f"puzzle_row:{FIRST}",
    ]
    assert processor.customer_fence.call_count == 2


def test_without_a_fence_the_sale_step_is_unchanged(monkeypatch) -> None:
    processor, shop, _ = _sale_processor(monkeypatch, None)
    processor.config.nik = [FIRST]
    assert processor.process_all_niks() is None
    assert "click" in shop.events
    processor.reporter.abandon_item.assert_not_called()


def test_a_failed_recovery_after_a_late_hold_stops_the_run(monkeypatch) -> None:
    events: list[str] = []
    processor, shop, recovery = _sale_processor(
        monkeypatch, lambda nik: "cek_pesanan" in events
    )
    shop.events = events
    recovery.side_effect = DashboardRecoveryError("broken")
    assert processor.process_all_niks() == DASHBOARD_UNUSABLE
    assert shop.events == [f"start:{FIRST}", "cek_pesanan", f"abandon:{FIRST}"]
    assert processor.fenced_customers == (FIRST,)


def test_an_open_event_that_cannot_be_closed_stops_the_run(monkeypatch) -> None:
    events: list[str] = []
    processor, shop, recovery = _sale_processor(
        monkeypatch, lambda nik: "cek_pesanan" in events
    )
    shop.events = events
    processor.reporter.abandon_item.side_effect = ValueError("journal mismatch")
    with pytest.raises(CustomerFenceError):
        processor.process_all_niks()
    assert "click" not in shop.events
    recovery.assert_not_called()


# --- The account runner -------------------------------------------------------------------


class _Processor:
    def __init__(self, config, page, reporter, limiter) -> None:
        self.config = config
        self.reporter = reporter
        self.customer_fence = None
        self.fenced_customers: tuple[str, ...] = ()

    def process_all_niks(self, **_: Any) -> None:
        for nik in self.config.nik:
            if self.customer_fence is not None and self.customer_fence(nik):
                self.fenced_customers = (*self.fenced_customers, nik)
                continue
            self.reporter.rows.append(SimpleNamespace(nik=nik, status="completed"))


def _runner(fence: Any, *, select: list[str] | None = None, **options: Any) -> Any:
    syncer = Mock()
    syncer.prepare_delivery.return_value = False
    syncer.select_customer_numbers.return_value = select or []
    sessions: list[str] = []

    def open_session(config, **_kwargs):
        sessions.append(config.operator_id)
        return nullcontext(Mock())

    reporter = SimpleNamespace(
        rows=[],
        configure_batch_sync=lambda *_args, **_kwargs: None,
        flush_pending_batches=lambda: None,
        write_files=lambda: None,
        print_summary=lambda: None,
    )
    runner = AccountRunner(
        reporter_factory=lambda **_: reporter,
        limiter_factory=Mock(),
        browser_session_factory=open_session,
        transaction_processor_factory=_Processor,
        logger=MagicMock(),
        report_syncer=syncer,
        customer_fence=fence,
        **options,
    )
    return runner, syncer, sessions


def test_a_queue_selection_leaves_out_held_customers_before_its_limit() -> None:
    fence = Mock(side_effect=lambda numbers: {HELD} & set(numbers))
    runner, _, sessions = _runner(
        fence, select=[FIRST, HELD, LAST], max_items=2, database_area="inside"
    )
    config = SimpleNamespace(
        operator_id="operator_01", nik=[], use_database_customers=True
    )
    assert runner.run(config) == ("operator_01", True)
    assert config.nik == [FIRST, LAST]
    assert fence.call_args_list[0].args == ([FIRST, HELD, LAST],)
    # Then each customer is asked again at its boundary.
    assert [call.args for call in fence.call_args_list[1:]] == [([FIRST],), ([LAST],)]
    assert sessions == ["operator_01"]
    assert runner.outcome["status"] == "completed"


def test_a_customer_fenced_at_its_boundary_is_not_requested() -> None:
    held_later = {LAST}
    fence = Mock(side_effect=lambda numbers: held_later & set(numbers))
    runner, _, _ = _runner(fence)
    config = SimpleNamespace(operator_id="operator_01", nik=[FIRST, LAST])
    assert runner.run(config) == ("operator_01", True)
    assert runner.outcome["requested_nik_count"] == 1
    assert runner.outcome["remaining_nik_count"] == 0
    assert runner.outcome["transaction_status"] == "completed"


def test_an_unreadable_fence_at_selection_never_logs_in() -> None:
    runner, syncer, sessions = _runner(
        Mock(side_effect=RuntimeError("database unavailable")), select=[FIRST]
    )
    config = SimpleNamespace(
        operator_id="operator_01", nik=[], use_database_customers=True
    )
    assert runner.run(config) == ("operator_01", False)
    assert sessions == []
    assert runner.outcome["status"] == "failed"
    syncer.close.assert_called_once_with()


def test_without_a_fence_the_selection_is_unchanged() -> None:
    runner, _, _ = _runner(None, select=[FIRST, HELD], max_items=1)
    config = SimpleNamespace(
        operator_id="operator_01", nik=[], use_database_customers=True
    )
    assert runner.run(config) == ("operator_01", True)
    assert config.nik == [FIRST]


def test_the_outcome_counts_customers_held_at_selection_and_at_the_sale() -> None:
    # P0: the run detail shows these aggregates instead of only the log events.
    fence = Mock(side_effect=lambda numbers: {HELD} & set(numbers))
    runner, _, _ = _runner(fence, select=[FIRST, HELD, LAST], database_area="inside")
    config = SimpleNamespace(
        operator_id="operator_01", nik=[], use_database_customers=True
    )
    assert runner.run(config) == ("operator_01", True)
    assert runner.outcome["rekap_fence"] == {
        "selection_held": 1,
        "sale_step_held": 0,
        "fence_failed": False,
        "settlement_state": None,
    }
    # Held at the customer boundary, after the selection let it through.
    runner, _, _ = _runner(Mock(side_effect=lambda numbers: {LAST} & set(numbers)))
    config = SimpleNamespace(operator_id="operator_01", nik=[FIRST, LAST])
    runner.run(config)
    assert runner.outcome["rekap_fence"]["selection_held"] == 0
    assert runner.outcome["rekap_fence"]["sale_step_held"] == 1


def test_the_outcome_marks_an_unreadable_fence() -> None:
    runner, _, _ = _runner(
        Mock(side_effect=RuntimeError("database unavailable")), select=[FIRST]
    )
    config = SimpleNamespace(
        operator_id="operator_01", nik=[], use_database_customers=True
    )
    runner.run(config)
    assert runner.outcome["rekap_fence"]["fence_failed"] is True
    assert runner.outcome["status"] == "failed"


def test_without_a_fence_the_outcome_has_no_rekap_block() -> None:
    runner, _, _ = _runner(None, select=[FIRST])
    config = SimpleNamespace(
        operator_id="operator_01", nik=[], use_database_customers=True
    )
    runner.run(config)
    assert "rekap_fence" not in runner.outcome


# --- The worker ---------------------------------------------------------------------------


def _wired_runners(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Mock, dict[str, AccountRunner]]:
    """Run `_run_accounts` with a stand-in CLI; give its database and each runner."""
    batch_run = replace(
        QUEUE_RUN,
        run_id=uuid.UUID(int=22),
        operator_id="operator_02",
        source="batch",
        batch_id=uuid.UUID(int=23),
        area=None,
    )
    prepared = [
        run_execution.PreparedRun(
            run, slot, run.operator_id, f"OPERATOR_{slot}", "", "", ()
        )
        for slot, run in enumerate((QUEUE_RUN, batch_run), start=1)
    ]
    settings = AppSettings(
        "http://127.0.0.1:9",
        tuple(AccountSettings("", "", (), run.run.operator_id) for run in prepared),
    )
    monkeypatch.setattr(AppSettings, "from_env", Mock(return_value=settings))
    runners: dict[str, AccountRunner] = {}

    def process_account(account, *, account_runner):
        runners[account.operator_id] = account_runner
        return account.operator_id, True

    cli = Mock()
    cli.Config.side_effect = lambda *, settings: SimpleNamespace(
        run_context=SimpleNamespace(run_id="20261216_010000_0001"),
        account_configs=lambda: settings.accounts,
    )
    cli.configure_logging.return_value = {"run_id": "20261216_010000_0001"}
    cli.process_account.side_effect = process_account
    cli.process_accounts.side_effect = lambda accounts, *, run_account, **_: [
        run_account(account) for account in accounts
    ]
    cli._aggregate_run_status.return_value = "completed"
    monkeypatch.setitem(sys.modules, "main", cli)
    monkeypatch.setattr(run_execution, "finish_run", Mock())
    monkeypatch.setattr(run_execution, "link_running_reports", Mock())
    database = Mock()
    assert api_worker._run_accounts(database, prepared, report_database=Mock()) == 0
    return database, runners


def test_the_worker_fences_and_settles_every_source(monkeypatch) -> None:
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "1")
    database, runners = _wired_runners(monkeypatch)
    for operator_id, queue_rules in (("operator_01", True), ("operator_02", False)):
        runner = runners[operator_id]
        assert runner.settlement_factory is not None
        fence = runner.customer_fence
        assert isinstance(fence, partial)
        assert fence.func is run_execution.held_customer_numbers
        assert fence.keywords == {"queue_rules": queue_rules, "sold_since": NOW}
        assert fence.args == (database,)


def test_with_the_switch_off_the_worker_wires_nothing(monkeypatch) -> None:
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    for runner in _wired_runners(monkeypatch)[1].values():
        assert runner.settlement_factory is None
        assert runner.customer_fence is None


# --- The CLI ------------------------------------------------------------------------------


def test_the_cli_refuses_to_sell_with_the_switch_on(monkeypatch) -> None:
    monkeypatch.setattr(taskbot_main, "load_environment", Mock())
    config = Mock(side_effect=AssertionError("no run may start"))
    monkeypatch.setattr(taskbot_main, "Config", config)
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    with pytest.raises(SystemExit) as stopped:
        taskbot_main.main()
    assert stopped.value.code == taskbot_main.SETTLEMENT_REFUSAL
    config.assert_not_called()


def test_the_cli_runs_as_before_with_the_switch_off(monkeypatch) -> None:
    monkeypatch.setattr(taskbot_main, "load_environment", Mock())
    monkeypatch.setattr(
        taskbot_main, "Config", Mock(side_effect=RuntimeError("reached the run"))
    )
    monkeypatch.setattr(taskbot_main, "_write_run_meta", Mock())
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "0")
    with pytest.raises(RuntimeError, match="reached the run"):
        taskbot_main.main()
