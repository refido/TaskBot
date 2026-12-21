"""P2 end to end: the real customer loop records the receipt on the loopback shop."""

import json
from collections.abc import Callable
from functools import partial
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from playwright.sync_api import Browser, BrowserType, Route

from src.business_workflow.customer_transaction.transaction_processor import (
    TransactionProcessor,
)
from src.business_workflow.operator_run import rekap_receipt
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.business_workflow.pacing.rate_limiter import SkipRateLimiter
from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome
from src.reporting.transaction_report_coordinator import TransactionReporter
from src.shared.logging_utils import logger as app_logger
from src.web_automation.browser_session.playwright_session import PlaywrightSession
from src.web_automation.pages.sales_check_page import CekPenjualan

RUN_DEADLINE_SECONDS = 120
PREEXISTING_OUTCOME_LOG = "Transaction outcome observed {'event': 'transaction.outcome'"


class Journal:
    """Stands in for W2's ``DatabaseReportSyncer.shadow_active_event_id``."""

    def __init__(self) -> None:
        self.event_id = str(uuid4())

    def shadow_active_event_id(self) -> str:
        return self.event_id


@pytest.fixture
def run_sale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., SimpleNamespace]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "harness"))
    from rekap_fixture import RekapLedger
    from worker_shop import OPERATORS, QUEUES, WorkerShop

    launch = BrowserType.launch
    new_context = Browser.new_context
    observe = CekPenjualan.wait_for_transaction_outcome

    def launch_loopback(browser_type, *args, **kwargs):
        return launch(
            browser_type,
            *args,
            **kwargs,
            proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1"},
        )

    monkeypatch.setattr(BrowserType, "launch", launch_loopback)
    monkeypatch.setattr(TransactionProcessor, "_MAX_KUOTA_TIMEOUT_MS", 100)
    monkeypatch.setattr(TransactionProcessor, "_ZERO_STOCK_TIMEOUT_MS", 100)
    monkeypatch.setattr(
        TransactionProcessor, "_PRE_CEK_PESANAN_BLOCKER_TIMEOUT_MS", 100
    )
    monkeypatch.setattr(
        TransactionProcessor,
        "_solve_puzzle",
        lambda *_: PuzzleSolveOutcome(solved=True, attempts=1),
    )
    monkeypatch.setattr(
        CekPenjualan,
        "wait_for_transaction_outcome",
        lambda page: observe(page, timeout_ms=250),
    )
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "0")
    for name in ("TASKBOT_INTERACTION_DEBUG", "PWDEBUG", "DEBUG"):
        monkeypatch.delenv(name, raising=False)

    def run(case: str = "normal", *, enabled: bool = True) -> SimpleNamespace:
        monkeypatch.setenv(rekap_receipt.SWITCH, "1" if enabled else "0")
        out_dir = tmp_path / f"{case}-{int(enabled)}"
        ledger = RekapLedger(outcome=case)
        operator = OPERATORS[0]
        outcome: dict[str, Any] = {}
        logger = Mock()
        journal = Journal()
        processors: list[TransactionProcessor] = []
        recorders: list[rekap_receipt.ReceiptRecorder | None] = []
        traffic: list[tuple[str, str]] = []

        def build(config, page, reporter, limiter):
            processor = TransactionProcessor(config, page, reporter, limiter)
            # The integration owner's account hook (Contract in the P2 note).
            recorders.append(
                rekap_receipt.attach(processor, journal, config.url_application)
            )
            processors.append(processor)
            return processor

        messages: list[str] = []
        sink = app_logger.add(
            lambda message: messages.append(str(message)),
            format="{message} {extra}",
            level="TRACE",
        )
        with WorkerShop(0, rekap=ledger) as shop:

            def recording_context(browser, *args, **kwargs):
                context = new_context(browser, *args, **kwargs)

                def only_dummy(route: Route) -> None:
                    request = route.request
                    if request.url.startswith(shop.origin + "/"):
                        traffic.append((request.method, urlsplit(request.url).path))
                        route.continue_()
                    else:
                        route.abort()

                context.route("**/*", only_dummy)
                return context

            monkeypatch.setattr(Browser, "new_context", recording_context)
            config = SimpleNamespace(
                url_application=shop.origin,
                headless=True,
                operator_id=operator,
                email_user="operator1@example.invalid",
                pin_user="fixture-1",
                nik=[QUEUES[0][0]],
                use_database_customers=False,
            )
            runner = AccountRunner(
                reporter_factory=partial(TransactionReporter, out_dir=str(out_dir)),
                limiter_factory=SkipRateLimiter,
                browser_session_factory=PlaywrightSession,
                transaction_processor_factory=build,
                logger=logger,
                outcome=outcome,
            )
            shop_thread = Thread(target=shop.serve_forever, daemon=True)
            shop_thread.start()
            result: list[tuple[str, bool]] = []
            run_thread = Thread(
                target=lambda: result.append(runner.run(config)), daemon=True
            )
            try:
                run_thread.start()
                run_thread.join(timeout=RUN_DEADLINE_SECONDS)
                assert not run_thread.is_alive(), "account run exceeded its deadline"
                assert len(result) == 1
            finally:
                shop.shutdown()
                shop_thread.join()
                app_logger.remove(sink)

        files = {
            path.relative_to(out_dir).as_posix(): path.read_bytes()
            for path in out_dir.rglob("*")
            if path.is_file()
        }
        return SimpleNamespace(
            outcome=outcome,
            ledger=ledger,
            journal=journal,
            processor=processors[0],
            recorder=recorders[0],
            events=[event[1:] for event in shop.events],
            traffic=traffic,
            files=files,
            logger=logger,
            messages=messages,
            sales=ledger.sales[operator],
        )

    return run


def private_ids(run: SimpleNamespace) -> list[str]:
    return [sale.transaction_id for sale in run.sales]


def assert_private(run: SimpleNamespace) -> None:
    """No new public output carries the receipt identity."""
    for transaction_id in private_ids(run):
        for variant in (transaction_id, transaction_id.upper()):
            for name, data in run.files.items():
                assert variant.encode() not in data, name
            assert variant not in str(run.logger.mock_calls)
            # Pre-existing (F580): the processor's `transaction.outcome` log carries
            # the receipt URL with the switch off too. The recorder adds no other.
            leaks = [
                message.replace(variant, "<ID>")[:200]
                for message in run.messages
                if variant in message
                and not message.startswith(PREEXISTING_OUTCOME_LOG)
            ]
            assert not leaks, leaks
            assert variant not in json.dumps(run.outcome, default=str)


def test_confirmed_sale_records_its_receipt_before_returning_home(run_sale) -> None:
    run = run_sale()
    assert run.outcome["status"] == "completed"
    assert run.events == [["login", ""], ["lookup", "sale"], ["submit", "sale"]]
    (sale,) = run.sales
    capture = run.recorder.capture_for(run.journal.event_id)
    assert capture is not None and capture.captured
    assert capture.transaction_id == sale.transaction_id
    assert capture.route == "sale"  # F651
    assert capture.attempt_started_at
    # The detail transaction from the independent ledger joins by its UUID.
    assert rekap_receipt.link(capture, sale.transaction()) == "linked"
    assert run.recorder.counts() == {"captured": 1}
    # The loop still left the receipt through the home button afterwards.
    after_submit = run.traffic[run.traffic.index(("POST", "/submit")) :]
    assert ("POST", "/home") in after_submit
    assert not run.ledger.requests  # No Rekap read at all.
    assert run.messages  # The sink saw the run's application log.
    assert_private(run)


def test_outcome_log_carries_no_receipt_id_with_the_switch_off(run_sale) -> None:
    run = run_sale(enabled=False)
    (sale,) = run.sales
    outcome_logs = [
        message
        for message in run.messages
        if message.startswith(PREEXISTING_OUTCOME_LOG)
    ]
    # Not an AssertionError, so a vanished record fails instead of passing as xfail.
    if len(outcome_logs) != 1:
        raise RuntimeError("the transaction.outcome record itself disappeared")
    assert not any(sale.transaction_id in message for message in run.messages)


def test_receipt_recording_adds_no_traffic_and_keeps_the_outcome(run_sale) -> None:
    on = run_sale()
    off = run_sale(enabled=False)
    assert off.recorder is None and off.processor.rekap_receipt is None
    assert on.outcome == off.outcome
    assert on.events == off.events
    assert on.traffic == off.traffic
    # The run directory name has a timestamp; the files written are the same.
    assert sorted(Path(name).name for name in on.files) == sorted(
        Path(name).name for name in off.files
    )
    assert sum(method != "GET" for method, _ in on.traffic) == sum(
        method != "GET" for method, _ in off.traffic
    )


def test_unconfirmed_sale_records_no_receipt(run_sale) -> None:
    run = run_sale("unconfirmed_present")
    assert run.outcome["status"] == "needs_review"
    assert run.events.count(["submit", "sale"]) == 1
    assert run.recorder is not None and run.recorder.counts() == {}
    assert run.recorder.capture_for(run.journal.event_id) is None
    assert_private(run)
