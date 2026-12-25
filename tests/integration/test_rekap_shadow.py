"""Run the actual operator workflow and account hook against a loopback shop."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Thread
from time import monotonic
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest
from playwright.sync_api import Browser, BrowserContext, BrowserType, Error, Page, Route

from scripts.rekap_shadow_evidence import print_artifact
from src.business_workflow.customer_transaction.transaction_processor import (
    TransactionProcessor,
)
from src.business_workflow.operator_run import rekap_reader, rekap_run
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.business_workflow.pacing.rate_limiter import SkipRateLimiter
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer
from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome
from src.reporting.transaction_report_coordinator import TransactionReporter
from src.shared.rekap_policy import read_run_policy
from src.web_automation.browser_session.playwright_session import PlaywrightSession
from src.web_automation.pages.sales_check_page import CekPenjualan

# TASKBOT_REKAP_SECONDS below is 35 and two 6-second re-reads fit inside it. The
# sale itself takes a few seconds, so a run well past this deadline is a hang.
RUN_DEADLINE_SECONDS = 150

pytestmark = pytest.mark.usefixtures("away_from_midnight")


@pytest.mark.parametrize(
    "case,status,verdict",
    (
        ("normal", "completed", "match"),
        ("unconfirmed_present", "needs_review", "match"),
        ("unconfirmed_absent", "needs_review", "no_match_yet"),
        ("duplicate_mask", "completed", "match"),
        ("lag", "completed", "match"),
        ("broken", "completed", "error"),
        ("pagination", "needs_review", "ambiguous"),
        ("switch_off", "completed", None),
        # A graceful stop skips the shadow entirely (no reads, no re-reads).
        ("stopped_by_owner", "completed_with_errors", None),
        # The shop page opens a WebSocket during the shadow; it must not hang.
        ("websocket", "completed", "match"),
    ),
)
def test_shadow_uses_same_session_without_changing_outcome(
    case: str,
    status: str,
    verdict: str | None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "harness"))
    from rekap_fixture import CUSTOMER_NAME, DETAIL, REPORT, SUMMARY, WIB, RekapLedger
    from worker_shop import OPERATORS, QUEUES, WorkerShop

    operator = OPERATORS[0]
    number = QUEUES[0][0]
    category = (
        case
        if case in {"unconfirmed_present", "unconfirmed_absent", "broken"}
        else "normal"
    )
    if case == "pagination":
        category = "unconfirmed_present"
    ledger = RekapLedger(
        lag=7 if case == "lag" else 0,
        outcome=category,
        paginated=case == "pagination",
        websocket=case == "websocket",
    )
    now = datetime.now(WIB)
    earlier = now.replace(hour=0, minute=0, second=0, microsecond=0)
    ledger.add(operator, "1000000000000001", "Earlier Shopper", when=earlier, lag=0)
    ledger.add(OPERATORS[1], number, when=now - timedelta(seconds=1), lag=0)
    if case == "duplicate_mask":
        decoy = number[:3] + "0" * 10 + number[-3:]
        assert number != decoy
        record = ledger.add

        def record_with_decoy(seller: str, nik: str, *args: Any, **kwargs: Any) -> Any:
            sale = record(seller, nik, *args, **kwargs)
            if nik == number:
                # Stamp the decoy with the sale's own time so it always falls inside
                # the attempt window; only the name can then tell the two apart.
                record(seller, decoy, "Decoy Shopper", when=sale.when, lag=0)
            # The shop reads the returned sale (its transaction ID) for the receipt.
            return sale

        monkeypatch.setattr(ledger, "add", record_with_decoy)

    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "0" if case == "switch_off" else "1")
    monkeypatch.setenv("TASKBOT_REKAP_REREAD_SECONDS", "6")
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "35")
    monkeypatch.delenv("TASKBOT_INTERACTION_DEBUG", raising=False)
    monkeypatch.delenv("PWDEBUG", raising=False)
    monkeypatch.delenv("DEBUG", raising=False)
    monkeypatch.setattr(TransactionProcessor, "_MAX_KUOTA_TIMEOUT_MS", 100)
    monkeypatch.setattr(TransactionProcessor, "_ZERO_STOCK_TIMEOUT_MS", 100)
    monkeypatch.setattr(
        TransactionProcessor, "_PRE_CEK_PESANAN_BLOCKER_TIMEOUT_MS", 100
    )

    def solve(processor, unused_number):
        assert processor.page.locator('meta[name="phase1-fixture"]').count() == 1
        return PuzzleSolveOutcome(solved=True, attempts=1)

    original_outcome = CekPenjualan.wait_for_transaction_outcome

    def confirm(page):
        return original_outcome(page, timeout_ms=250)

    monkeypatch.setattr(TransactionProcessor, "_solve_puzzle", solve)
    unconnected: list[object] = []
    leave = rekap_reader.leave_unconnected

    def count_unconnected(socket) -> None:
        unconnected.append(socket)
        leave(socket)

    monkeypatch.setattr(rekap_reader, "leave_unconnected", count_unconnected)
    monkeypatch.setattr(CekPenjualan, "wait_for_transaction_outcome", confirm)

    outcome: dict = {}
    logger = Mock()
    with WorkerShop(0, rekap=ledger) as shop:
        # Restrict browser reads before AccountRunner installs its read-only guard.
        launch = BrowserType.launch
        new_context = Browser.new_context

        def launch_loopback(browser_type, *args, **kwargs):
            return launch(
                browser_type,
                *args,
                **kwargs,
                proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1"},
            )

        def new_loopback_context(browser, *args, **kwargs):
            context = new_context(browser, *args, **kwargs)

            def only_dummy(route: Route) -> None:
                if route.request.url.startswith(shop.origin + "/"):
                    route.continue_()
                else:
                    route.abort()

            context.route("**/*", only_dummy)
            return context

        monkeypatch.setattr(BrowserType, "launch", launch_loopback)
        monkeypatch.setattr(Browser, "new_context", new_loopback_context)
        config = SimpleNamespace(
            url_application=shop.origin,
            headless=True,
            operator_id=operator,
            email_user="operator1@example.invalid",
            pin_user="fixture-1",
            nik=[number],
            use_database_customers=False,
        )
        if case == "stopped_by_owner":
            config.nik.append(QUEUES[0][1])
        runner = AccountRunner(
            reporter_factory=partial(TransactionReporter, out_dir=str(tmp_path)),
            limiter_factory=SkipRateLimiter,
            browser_session_factory=PlaywrightSession,
            transaction_processor_factory=TransactionProcessor,
            logger=logger,
            outcome=outcome,
            should_stop=(lambda: bool(shop.receipts))
            if case == "stopped_by_owner"
            else None,
        )
        worker = Thread(target=shop.serve_forever, daemon=True)
        worker.start()
        try:
            # Sync Playwright refuses a thread with a running asyncio loop, which an
            # earlier test in the default suite can leave behind on the main thread.
            # A daemon thread also lets a hang fail the test instead of blocking it.
            results: list[tuple[str, bool]] = []
            run = Thread(target=lambda: results.append(runner.run(config)), daemon=True)
            started = monotonic()
            run.start()
            run.join(timeout=RUN_DEADLINE_SECONDS)
            assert not run.is_alive(), "account run exceeded its deadline"
            (result,) = results
            elapsed = monotonic() - started
        finally:
            shop.shutdown()
            worker.join()

    assert result == (operator, status == "completed")
    assert elapsed < RUN_DEADLINE_SECONDS
    assert outcome["status"] == status
    if case == "stopped_by_owner":
        assert outcome["status_reason"] == "stopped_by_owner"
    assert sum(event[1] == "submit" for event in shop.events) == 1
    assert ledger.forbidden == 0
    artifacts = list(tmp_path.rglob("rekap-shadow.json"))
    if case == "switch_off":
        assert not artifacts and not ledger.requests
        assert not list(tmp_path.rglob("rekap-policy.json"))
        return
    (artifact,) = artifacts
    raw = artifact.read_text(encoding="utf-8")
    payload = json.loads(raw)
    noted = json.loads(artifact.with_name("rekap-policy.json").read_text("utf-8"))
    assert read_run_policy(
        artifact.parent, run_id=noted["run_id"], operator_id=operator
    ) == {
        "status": "on",
        "limits": {
            "seconds": 35,
            "requests": 40,
            "interval_ms": 500,
            "rereads": 2,
            "reread_seconds": 6,
            "skew": 5,
            "window_seconds": 300,
        },
        "limits_used": case != "stopped_by_owner",
    }
    if case == "stopped_by_owner":
        assert payload["reasons"] == ["stopped_by_owner"]
        assert payload["attempts"] == [] and payload["days"] == []
        assert not ledger.requests
        return
    assert payload["attempts"][0]["verdict"] == verdict, payload
    assert (
        number not in raw
        and CUSTOMER_NAME not in raw
        and "synthetic-rekap-token" not in raw
    )
    shadow_logs = [
        call
        for call in logger.bind.call_args_list
        if call.kwargs.get("event") == "account.rekap_shadow"
    ]
    assert len(shadow_logs) == 1
    assert number not in str(shadow_logs) and CUSTOMER_NAME not in str(shadow_logs)
    assert "synthetic-rekap-token" not in str(shadow_logs)
    if case != "broken":
        assert all(request[0] == operator for request in ledger.requests)
        assert [request[1] for request in ledger.requests[:3]] == [
            SUMMARY,
            REPORT,
            SUMMARY,
        ]
        assert payload["days"][0]["earlier_explained"] == 1
    if case == "duplicate_mask":
        # Earlier row, sale and decoy; the decoy is in the window but unclaimed.
        day = payload["days"][0]
        assert (day["rekap_rows"], day["matched"], day["unexplained"]) == (3, 1, 1)
    if case == "websocket":
        # Sockets opened during the shadow were left unconnected by the reader;
        # every handshake that reached the shop happened before the first read.
        assert unconnected, "the shop page opened no WebSocket during the shadow"
        assert ledger.socket_handshakes and set(ledger.socket_handshakes) == {0}
    if case == "lag":
        assert payload["attempts"][0]["visible_after_seconds"] >= 7
        assert 1 <= payload["days"][0]["rereads"] <= 2
    if case in {"unconfirmed_present", "unconfirmed_absent", "pagination"}:
        assert (operator, REPORT, "search") in ledger.requests
        assert ((operator, DETAIL, "ordinary") in ledger.requests) == (
            case != "unconfirmed_absent"
        )


@pytest.fixture
def run_pilot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., SimpleNamespace]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "harness"))
    from rekap_fixture import WIB, RekapLedger
    from worker_shop import OPERATORS, QUEUES, STOCK_OUT, WorkerShop

    launch = BrowserType.launch
    navigate = CekPenjualan.wait_for_transaction_outcome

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
        lambda page: navigate(page, timeout_ms=250),
    )
    monkeypatch.setenv("TASKBOT_REKAP_REREADS", "0")
    monkeypatch.setenv("TASKBOT_REKAP_REREAD_SECONDS", "1")
    monkeypatch.setenv("TASKBOT_REKAP_SECONDS", "15")

    def run(
        case: str = "normal",
        *,
        products: str = "normal",
        enabled: bool = True,
        include_skip: bool = False,
        listener_error: bool = False,
        broken_read: str | None = None,
        receipt_route: str = "struk",
        stock_out: bool = False,
        puzzle_attempts: int = 1,
        dashboard_goto: str | None = None,
        quota_syncer: report_syncer.DatabaseReportSyncer | None = None,
        follow_up: bool = False,
        legacy_reuse: bool = False,
        rotating_ids: bool = False,
        sign_out: str | None = None,
        paginated: bool = False,
        counter_sale: bool = False,
    ) -> SimpleNamespace:
        if legacy_reuse:
            # Preserve the RS3 error probes by explicitly restoring their original
            # same-document start. Production runs keep the guarded blank tab.
            def reuse_operator_page(reader):
                reader.page.context.route("**/*", reader.route)
                reader.page.context.route_web_socket(
                    "**/*", rekap_reader.leave_unconnected
                )

            monkeypatch.setattr(
                rekap_reader.BrowserReader, "install", reuse_operator_page
            )
        monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1" if enabled else "0")
        monkeypatch.setattr(
            TransactionProcessor,
            "_solve_puzzle",
            lambda *_: PuzzleSolveOutcome(solved=True, attempts=puzzle_attempts),
        )
        ledger = RekapLedger(
            outcome=case,
            products=products,
            broken_read=broken_read,
            receipt_route=receipt_route,
            busy_sale_page=stock_out,
            dashboard_goto=dashboard_goto,
            rotating_ids=rotating_ids,
            sign_out=sign_out,
            paginated=paginated,
        )
        operator = OPERATORS[0]
        if counter_sale:
            # The same customer bought at the counter just before the run.
            a_minute_ago = datetime.now(WIB) - timedelta(minutes=1)
            ledger.add(operator, QUEUES[0][0], when=a_minute_ago)
        outcome: dict = {}
        logger = Mock()
        listeners: list[str] = []
        register = Page.on

        def record_listener(page, event, callback):
            listeners.append(event)
            if listener_error and event == "requestfinished":
                raise RuntimeError("synthetic pilot observer installation failure")
            return register(page, event, callback)

        monkeypatch.setattr(Page, "on", record_listener)
        with WorkerShop(0, rekap=ledger) as shop:
            config = SimpleNamespace(
                url_application=shop.origin,
                headless=True,
                operator_id=operator,
                email_user="operator1@example.invalid",
                pin_user="fixture-1",
                nik=list(reversed(QUEUES[0]))
                if include_skip
                else list(QUEUES[0])
                if follow_up
                else [QUEUES[0][0], STOCK_OUT]
                if stock_out
                else [QUEUES[0][0]],
                use_database_customers=False,
            )
            runner = AccountRunner(
                reporter_factory=partial(TransactionReporter, out_dir=str(tmp_path)),
                limiter_factory=SkipRateLimiter,
                browser_session_factory=PlaywrightSession,
                transaction_processor_factory=TransactionProcessor,
                logger=logger,
                outcome=outcome,
                report_syncer=quota_syncer,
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

        artifacts = list(tmp_path.rglob("rekap-shadow.json"))
        payload = (
            json.loads(artifacts[0].read_text(encoding="utf-8")) if artifacts else {}
        )
        return SimpleNamespace(
            outcome=outcome,
            payload=payload,
            ledger=ledger,
            listeners=listeners,
            logger=logger,
            submit_count=sum(event[1] == "submit" for event in shop.events),
            lookup_count=sum(event[1] == "lookup" for event in shop.events),
            login_count=sum(event[1] == "login" for event in shop.events),
        )

    return run


@pytest.mark.parametrize("mode", ["0", "1"])
def test_confirmation_timeout_with_live_dashboard_at_normal_account_entry(
    run_pilot, tmp_path, monkeypatch, mode
) -> None:
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", mode)
    monkeypatch.setattr(
        report_syncer, "recovery_directory", lambda: tmp_path / "journal"
    )
    syncer = report_syncer.DatabaseReportSyncer()
    syncer._manager = OperatorDatabaseManager(
        DatabaseConfig(
            "127.0.0.1", 55432, "taskbot_quota_test_uc_loopback", "fixture", ""
        ),
        OperatorTargets(
            (OperatorTarget("OPERATOR_1", "Fixture", operator_id="operator_01"),)
        ),
    )
    monkeypatch.setattr(syncer, "_sync", Mock())
    run = run_pilot(
        "unconfirmed_present", enabled=False, quota_syncer=syncer, follow_up=True
    )
    assert run.submit_count == 1
    assert run.outcome["status"] == "needs_review"
    if mode == "1":
        assert run.lookup_count == 2
        assert run.outcome["review"]["hold_count"] == 1
        assert run.outcome["review"]["stop_cause"] == "queue_completed"
    else:
        assert run.lookup_count == 1
        assert "review" not in run.outcome


def test_pilot_compares_stock_and_receipt_with_confirmed_sale(run_pilot) -> None:
    run = run_pilot()
    assert run.outcome["status"] == "completed"
    assert run.submit_count == 1
    assert run.ledger.product_reads == 2
    assert run.payload["attempts"][0]["verdict"] == "match"
    evidence = run.payload["pilot_evidence"]
    assert evidence["attempt_counts"] == {
        "confirmed": 1,
        "unconfirmed": 0,
        "pre_submit_failures": 0,
    }
    assert evidence["stock"]["fields"]["syntheticStock"] == {
        "first": 4321,
        "last": 4320,
        "delta": -1,
        "matches_confirmed": True,
        "matches_confirmed_and_unconfirmed": True,
    }
    assert set(evidence["stock"]["fields"]) == {"syntheticStock", "syntheticCapacity"}
    assert evidence["stock"]["attempts"]["1"]["syntheticStock"] == {
        "before": 4321,
        "after": 4320,
    }
    assert evidence["receipts"]["by_attempt"] == {"1": 1}
    assert evidence["receipts"]["matches_confirmed"] is True
    assert [item["after_attempt"] for item in evidence["stock"]["snapshots"]] == [0, 1]
    assert all(
        datetime.fromisoformat(item["observed_at"]).utcoffset() == timedelta(hours=7)
        for item in evidence["stock"]["snapshots"]
    )
    assert run.ledger.sales and not any(
        sale.transaction_id in json.dumps(evidence)
        for sales in run.ledger.sales.values()
        for sale in sales
    )


@pytest.mark.parametrize(
    "case,delta,confirmed_match,combined_match",
    [("unconfirmed_present", -1, False, True), ("unconfirmed_absent", 0, True, False)],
)
def test_pilot_stock_distinguishes_unconfirmed_sale_outcomes(
    run_pilot, case: str, delta: int, confirmed_match: bool, combined_match: bool
) -> None:
    run = run_pilot(case)
    assert run.outcome["status"] == "needs_review"
    assert run.submit_count == 1
    evidence = run.payload["pilot_evidence"]
    assert evidence["attempt_counts"] == {
        "confirmed": 0,
        "unconfirmed": 1,
        "pre_submit_failures": 0,
    }
    assert evidence["stock"]["fields"]["syntheticStock"] == {
        "first": 4321,
        "last": 4321 + delta,
        "delta": delta,
        "matches_confirmed": confirmed_match,
        "matches_confirmed_and_unconfirmed": combined_match,
    }
    assert evidence["receipts"] == {"by_attempt": {"1": 0}, "matches_confirmed": True}


@pytest.mark.parametrize("products", ["http_error", "no_integers", "invalid_json"])
def test_pilot_reports_unavailable_products_without_changing_sale(
    run_pilot, products: str
) -> None:
    run = run_pilot(products=products)
    assert run.outcome["status"] == "completed"
    assert run.submit_count == 1
    assert run.payload["attempts"][0]["verdict"] == "match"
    evidence = run.payload["pilot_evidence"]
    assert evidence["stock"]["available"] is False
    assert evidence["stock"]["fields"] == {}
    assert evidence["stock"]["snapshots"] == []
    assert evidence["receipts"]["by_attempt"] == {"1": 1}


def test_pilot_counts_pre_submit_skip_at_separate_attempt_position(run_pilot) -> None:
    run = run_pilot(include_skip=True)
    assert run.submit_count == 1
    evidence = run.payload["pilot_evidence"]
    assert evidence["attempt_counts"] == {
        "confirmed": 1,
        "unconfirmed": 0,
        "pre_submit_failures": 1,
    }
    assert evidence["receipts"] == {
        "by_attempt": {"1": 0, "2": 1},
        "matches_confirmed": True,
    }
    positions = [item["after_attempt"] for item in evidence["stock"]["snapshots"]]
    assert positions[0] == 0 and positions[-1] == 2
    pilot_log = next(
        call.kwargs["pilot"]
        for call in run.logger.bind.call_args_list
        if call.kwargs.get("event") == "account.rekap_shadow"
    )
    assert "syntheticStock" not in str(pilot_log) and "4321" not in str(pilot_log)


def test_pilot_registers_no_observers_with_switch_off(run_pilot) -> None:
    run = run_pilot(enabled=False)
    assert run.outcome["status"] == "completed"
    assert run.submit_count == 1
    assert run.payload == {}
    assert not {
        "request",
        "response",
        "requestfinished",
        "requestfailed",
        "framenavigated",
    }.intersection(run.listeners)


def test_pilot_listener_error_preserves_sale_and_rekap_verdict(run_pilot) -> None:
    run = run_pilot(listener_error=True)
    assert run.outcome["status"] == "completed"
    assert run.submit_count == 1
    assert run.payload["attempts"][0]["verdict"] == "match"
    evidence = run.payload["pilot_evidence"]
    assert evidence["stock"]["available"] is False
    assert evidence["observation_complete"] is False
    assert evidence["receipts"]["matches_confirmed"] is None


def test_pilot_filters_browser_events_and_defers_body_reads() -> None:
    page = Mock()
    pilot = rekap_run.PilotObserver(page, "http://127.0.0.1:12345")
    pilot.install()
    callbacks = dict(call.args for call in page.on.call_args_list)
    valid = "http://127.0.0.1:12345/general/products/v1/products/user"
    accepted = Mock(ok=True, url=valid, request=Mock(method="GET"))
    accepted.json.return_value = {"data": {"stock": 9}}
    callbacks["response"](accepted)
    callbacks["requestfinished"](accepted.request)
    accepted.json.assert_not_called()

    invalid = [
        Mock(
            ok=True, url=valid.replace(":12345", ":12346"), request=Mock(method="GET")
        ),
        Mock(ok=True, url=valid + "/other", request=Mock(method="GET")),
        Mock(ok=True, url=valid, request=Mock(method="POST")),
        Mock(ok=False, url=valid, request=Mock(method="GET")),
    ]
    pending = Mock(ok=True, url=valid, request=Mock(method="GET"))
    for response in invalid:
        response.json.return_value = {"data": {"stock": 999}}
        callbacks["response"](response)
        callbacks["requestfinished"](response.request)
    callbacks["response"](pending)

    detail = "http://127.0.0.1:12345/merchant/app/transaction-detail"
    transaction_id = uuid4()
    receipt = f"{detail}?receipt=true&transactionId={transaction_id}"
    pilot.position = 1
    callbacks["framenavigated"](Mock(url=receipt))
    for url in (
        receipt.replace(":12345", ":12346"),
        f"{detail}/other?receipt=true&transactionId={transaction_id}",
        f"{detail}?receipt=true",
        receipt.replace("receipt=true", "receipt=false"),
        receipt + "&receipt=false",
        receipt,
    ):
        page.main_frame.url = url
        callbacks["framenavigated"](page.main_frame)

    pilot.stop()
    stock = pilot.stock(confirmed=1, unconfirmed=0, complete=True)
    pending.json.assert_not_called()
    assert len(stock["snapshots"]) == 1
    assert stock["fields"]["stock"] == {
        "first": 9,
        "last": 9,
        "delta": None,
        "matches_confirmed": None,
        "matches_confirmed_and_unconfirmed": None,
    }
    assert pilot.receipts == {1: 1}


def test_pilot_caps_stock_samples_while_preserving_boundaries(monkeypatch) -> None:
    page = Mock()
    pilot = rekap_run.PilotObserver(page, "http://127.0.0.1:12345")
    monkeypatch.setattr(rekap_run, "MAX_STOCK_SNAPSHOTS", 4)
    pilot.install()
    callbacks = dict(call.args for call in page.on.call_args_list)
    responses = []
    for position, value in [(0, 20), (1, 18), (1, 19), (2, 18), (3, 17)]:
        pilot.position = position
        response = Mock(
            ok=True,
            url="http://127.0.0.1:12345/general/products/v1/products/user",
            request=Mock(method="GET"),
        )
        response.json.return_value = {"data": {"stock": value}}
        callbacks["response"](response)
        responses.append(response)
    # Complete the oldest response late. Order is defined by the response event.
    for response in responses[1:] + responses[:1]:
        callbacks["requestfinished"](response.request)
    pilot.stop()
    stock = pilot.stock(confirmed=3, unconfirmed=0, complete=True)
    assert stock["dropped_snapshots"] == 1
    assert [snapshot["after_attempt"] for snapshot in stock["snapshots"]] == [
        0,
        1,
        2,
        3,
    ]
    assert stock["attempts"]["1"]["stock"] == {"before": 20, "after": 19}
    assert stock["fields"]["stock"]["matches_confirmed"] is True


def _shadow_log(run: SimpleNamespace) -> dict[str, Any]:
    (event,) = [
        call.kwargs
        for call in run.logger.bind.call_args_list
        if call.kwargs.get("event") == "account.rekap_shadow"
    ]
    return event


def test_operator_guard_abort_error_preserves_sale_and_fails_closed(
    run_pilot, monkeypatch
):
    reader_type = rekap_reader.BrowserReader
    install = reader_type.install
    abort = Route.abort
    attempts = []
    sentinel = "private-operator-abort"

    def abort_once(route, *args, **kwargs):
        if route.request.headers.get("x-rrs4-probe") == sentinel:
            attempts.append("abort")
            if len(attempts) == 1:
                raise Error(sentinel)
        return abort(route, *args, **kwargs)

    def install_and_queue_operator_request(reader):
        install(reader)
        reader.operator_page.evaluate(
            'probe => { void fetch("/submit", {method: "POST", headers: {"X-RRS4-Probe": probe}}).catch(() => {}); }',
            sentinel,
        )
        reader.operator_page.wait_for_timeout(100)

    monkeypatch.setattr(Route, "abort", abort_once)
    monkeypatch.setattr(reader_type, "install", install_and_queue_operator_request)
    run = run_pilot()

    assert attempts == ["abort", "abort"]
    assert run.outcome["status"] == "completed"
    assert run.submit_count == run.login_count == 1
    assert run.payload["counts"]["match"] == 1
    assert "guarded_request_failed" not in run.payload["reasons"]
    assert sentinel not in json.dumps(run.payload) + str(_shadow_log(run))


def test_reader_opens_and_closes_one_same_context_tab(
    run_pilot, monkeypatch, capsys
) -> None:
    from src.business_workflow.operator_run.rekap_reader import BrowserReader

    original_install = BrowserReader.install
    original_finish = BrowserReader.finish
    observed = []
    sentinel = "https-private-path?token=private-query#private-fragment"

    def install(reader):
        operator = reader.page
        original_install(reader)
        observed.append(
            (reader.page is operator, reader.page.context is operator.context)
        )
        if reader.page is not operator:
            with pytest.raises(Error):
                operator.goto("://".join(reader.origin) + "/" + sentinel)

    def finish(reader):
        original_finish(reader)
        observed.append(reader.page.is_closed())

    monkeypatch.setattr(BrowserReader, "install", install)
    monkeypatch.setattr(BrowserReader, "finish", finish)
    run = run_pilot()
    assert run.submit_count == 1
    assert run.login_count == 1
    assert run.payload["counts"]["match"] == 1
    assert observed == [(False, True), True]
    event = _shadow_log(run)
    for key, value in {
        "first_refused_navigation_class": "same_origin_other",
        "first_refused_navigation_source": "operator_main_frame",
        "first_refused_navigation_phase": "before_goto",
        "intended_dashboard_seen": True,
        "intended_dashboard_status_class": "2xx",
    }.items():
        assert run.payload[key] == event[key] == value
    assert event["guard_aborts_by_source"] == run.payload["guard_aborts_by_source"]
    print_artifact(run.payload)
    published = (
        json.dumps(run.payload)
        + json.dumps(event, default=str)
        + capsys.readouterr().out
    )
    assert all(
        part not in published
        for part in ("https-private-path", "private-query", "private-fragment")
    )


@pytest.mark.parametrize(
    "mode,status_class,reason",
    [
        ("signed_out", "2xx", "session_lost"),
        ("login_redirect", "3xx", "session_lost"),
        ("refused", "4xx", "reader_tab_refused"),
    ],
)
def test_unavailable_reader_session_does_not_log_in_again(
    run_pilot, mode, status_class, reason
) -> None:
    run = run_pilot(dashboard_goto=mode)
    assert (run.outcome["status"], run.submit_count, run.login_count) == (
        "completed",
        1,
        1,
    )
    assert (
        run.payload["comparison_status"]
        == _shadow_log(run)["comparison_status"]
        == "unavailable"
    )
    assert reason in run.payload["reasons"]
    assert run.payload["intended_dashboard_status_class"] == status_class
    assert run.payload["counts"]["error"] == 1
    assert not run.ledger.requests
    assert "synthetic-redirect-secret" not in json.dumps(run.payload) + str(
        _shadow_log(run)
    )


def test_reader_tab_creation_failure_leaves_sale_completed(
    run_pilot, monkeypatch
) -> None:
    new_page = BrowserContext.new_page

    def refuse_second_page(context):
        if context.pages:
            raise Error("private create failure")
        return new_page(context)

    monkeypatch.setattr(BrowserContext, "new_page", refuse_second_page)
    run = run_pilot()
    assert (run.outcome["status"], run.submit_count, run.login_count) == (
        "completed",
        1,
        1,
    )
    assert run.payload["comparison_status"] == "unavailable"
    assert "reader_tab_open_failed" in run.payload["reasons"]
    assert run.payload["intended_dashboard_seen"] is False
    assert not run.ledger.requests
    assert "private create failure" not in json.dumps(run.payload)


def test_reader_tab_close_failure_leaves_sale_and_match_completed(
    run_pilot, monkeypatch
) -> None:
    close = Page.close
    failed = []

    def fail_reader_close(page, **kwargs):
        if kwargs.get("run_before_unload") is False:
            failed.append(page)
            raise Error("private close failure")
        return close(page, **kwargs)

    monkeypatch.setattr(Page, "close", fail_reader_close)
    run = run_pilot()
    assert (run.outcome["status"], run.submit_count, run.login_count) == (
        "completed",
        1,
        1,
    )
    assert run.payload["counts"]["match"] == 1
    assert "reader_tab_close_failed" in run.payload["reasons"]
    (reader_page,) = failed
    assert reader_page.is_closed()  # Account context teardown still closed the tab.
    assert "private close failure" not in json.dumps(run.payload)


def test_active_review_outcome_skips_shadow_without_interrupting_it(
    run_pilot, monkeypatch
) -> None:
    after_review = rekap_run.ShadowRun.after_review
    waited = []

    def start_pending_outcome(shadow, error, session, shop_url):
        page = session.require_page()
        # Hold the test receipt poll at the browser boundary until teardown.
        # This produces a real request event with no finished or failed event.
        page.route("**/rs4-outcome-pending", lambda route: None)
        with page.expect_request("**/rs4-outcome-pending", timeout=3000):
            page.evaluate(
                """() => { fetch('/rs4-outcome-pending', {method: 'POST'}).catch(() => {}); }"""
            )
        waited.append(True)
        return after_review(shadow, error, session, shop_url)

    monkeypatch.setattr(rekap_run.ShadowRun, "after_review", start_pending_outcome)
    run = run_pilot("unconfirmed_present")
    assert waited == [True]
    assert (run.outcome["status"], run.submit_count, run.login_count) == (
        "needs_review",
        1,
        1,
    )
    assert run.payload["comparison_status"] == "unavailable"
    assert "review_outcome_in_flight" in run.payload["reasons"]
    assert run.payload["pilot_evidence"]["attempt_counts"]["unconfirmed"] == 1
    assert run.ledger.dashboard_documents == 0 and not run.ledger.requests


def test_reader_reaches_rekap_after_the_dashboard_reads(run_pilot) -> None:
    # F650: the tile and the Rekap button wait for the UI's own GET requests.
    from rekap_fixture import DASHBOARD_READS, MERCHANT

    run = run_pilot()
    assert run.outcome["status"] == "completed"
    assert run.payload["attempts"][0]["verdict"] == "match"
    assert run.payload["failed_step"] is None
    assert _shadow_log(run)["failed_step"] is None
    assert set(run.ledger.dashboard_reads) == {*DASHBOARD_READS, MERCHANT}
    assert run.ledger.forbidden == 0


@pytest.mark.parametrize(
    "read,step", [("profile", "report_tile"), ("merchant", "recap_button")]
)
def test_failed_dashboard_read_names_the_missing_control(
    run_pilot, read: str, step: str
) -> None:
    from rekap_fixture import MERCHANT, PROFILE

    run = run_pilot(broken_read={"profile": PROFILE, "merchant": MERCHANT}[read])
    assert run.outcome["status"] == "completed"
    assert run.submit_count == 1
    assert run.payload["attempts"][0]["verdict"] == "error"
    assert "navigation_control_missing" in run.payload["reasons"]
    assert run.payload["failed_step"] == step
    assert _shadow_log(run)["failed_step"] == step


def test_detail_receipt_route_is_still_counted_by_kind(run_pilot) -> None:
    # The customer-history receipt route (F535) still counts, as its own kind.
    run = run_pilot(receipt_route="detail")
    assert run.outcome["status"] == "completed"
    evidence = run.payload["pilot_evidence"]
    assert evidence["receipts"] == {"by_attempt": {"1": 1}, "matches_confirmed": True}
    assert evidence["receipt_kinds"]["detail_receipt"]["attempts"] == 1
    assert evidence["receipt_kinds"]["sale_struk"] == {"attempts": 0, "navigations": 0}


def test_sale_receipt_route_is_counted_by_kind(run_pilot) -> None:
    # F651: a sale opens /merchant/app/sale/struk with one transactionId key.
    run = run_pilot()
    evidence = run.payload["pilot_evidence"]
    assert evidence["receipts"] == {"by_attempt": {"1": 1}, "matches_confirmed": True}
    assert evidence["receipt_kinds"]["sale_struk"]["attempts"] == 1
    assert evidence["receipt_kinds"]["sale_struk"]["navigations"] >= 1
    assert evidence["receipt_kinds"]["detail_receipt"] == {
        "attempts": 0,
        "navigations": 0,
    }


def test_failed_sale_page_reads_do_not_end_the_comparison(
    run_pilot, monkeypatch
) -> None:
    # Preserve the F670 probe for a reader UI GET whose fetch fails mid-goto.
    from rekap_fixture import DASHBOARD_READS, MERCHANT, SALE_READ

    # Earlier sale polls can all predate the reader's route. Keep the old
    # document alive until it polls during the guarded dashboard navigation.
    route = rekap_reader.BrowserReader._route
    poll_during_goto = False

    def observe(reader, request_route):
        nonlocal poll_during_goto
        url = request_route.request.url
        if reader.in_goto and url.endswith(SALE_READ):
            poll_during_goto = True
        if (
            reader.in_goto
            and url.endswith(rekap_reader.DASHBOARD)
            and not poll_during_goto
        ):
            reader.page.wait_for_event(
                "request",
                predicate=lambda request: request.url.endswith(SALE_READ),
                timeout=3000,
            )
        return route(reader, request_route)

    monkeypatch.setattr(rekap_reader.BrowserReader, "_route", observe)
    run = run_pilot(stock_out=True, legacy_reuse=True)
    assert poll_during_goto
    assert run.submit_count == 1
    evidence = run.payload["pilot_evidence"]
    assert evidence["attempt_counts"] == {
        "confirmed": 1,
        "unconfirmed": 0,
        "pre_submit_failures": 1,
    }
    assert run.ledger.sale_reads > 0
    assert run.payload["attempts"][0]["verdict"] == "match"
    assert run.payload["failed_step"] is None
    assert run.payload["failure_class"] is None
    assert run.payload["ui_reads_failed"] >= 1
    assert not {"shadow_failed", "guarded_request_failed"} & set(run.payload["reasons"])
    assert set(run.ledger.dashboard_reads) == {*DASHBOARD_READS, MERCHANT}
    log = _shadow_log(run)
    assert log["failure_class"] is None
    assert log["ui_reads_failed"] == run.payload["ui_reads_failed"]


@pytest.mark.parametrize("puzzle_attempts,after_retry", [(2, True), (1, False)])
def test_sale_without_receipt_route_is_counted_by_puzzle_attempts(
    run_pilot, tmp_path: Path, puzzle_attempts: int, after_retry: bool
) -> None:
    # F671: the KEMBALI button shows on /merchant/app/sale and the receipt
    # route is never opened.
    run = run_pilot(receipt_route="none", puzzle_attempts=puzzle_attempts)
    if not after_retry:
        # DEC-073 (F705, owner-approved mapping): on the first puzzle attempt
        # this is held for review as an unconfirmed sale, and the operator stops
        # because the deferred journal is off.
        assert run.outcome["status"] == "needs_review"
        assert run.submit_count == 1
        (items,) = tmp_path.rglob("items.jsonl")
        (row,) = [json.loads(line) for line in items.read_text("utf-8").splitlines()]
        assert (row["status"], row["error_label"]) == ("error", "sale_unconfirmed")
        assert "completed_off_receipt_route" in row["reason"]
        evidence = run.payload["pilot_evidence"]
        assert evidence["attempt_counts"]["confirmed"] == 0
        assert evidence["attempt_counts"]["unconfirmed"] == 1
        assert evidence["receipt_attempts"] == 0
        assert evidence["receipts_missing"]["by_puzzle_attempts"] == {
            "1": 0,
            "2": 0,
            "3+": 0,
            "unknown": 0,
        }
        return
    # F696: after a puzzle retry the sale is confirmed and Rekap has it.
    assert run.outcome["status"] == "completed"
    assert run.submit_count == 1
    assert run.payload["attempts"][0]["verdict"] == "match"
    evidence = run.payload["pilot_evidence"]
    assert evidence["attempt_counts"]["confirmed"] == 1
    assert evidence["receipts"] == {"by_attempt": {"1": 0}, "matches_confirmed": False}
    assert evidence["receipt_attempts"] == 0
    by_attempts = {"1": 0, "2": 0, "3+": 0, "unknown": 0}
    by_attempts[str(puzzle_attempts)] = 1
    assert evidence["receipts_missing"] == {
        "by_puzzle_attempts": by_attempts,
        "missing_only_after_retry": after_retry,
    }
    pilot_log = _shadow_log(run)["pilot"]
    assert pilot_log["receipts_missing"] == by_attempts
    assert pilot_log["receipt_missing_only_after_retry"] is after_retry


# RS3 (DEC-074, F693): the dashboard goto fails, and the new fields say how.
BRANCHES = (
    "blocked",
    "after_failure",
    "non_get",
    "method_override",
    "redirected",
    "subframe",
    "not_allowed",
)
KINDS = ("navigation", "ui_read", "rekap_read", "other")
GOTO_FIELDS = (
    "guard_aborts",
    "first_navigation_stop",
    "goto_error_category",
    "goto_error_detach_hint",
    "dashboard_status_class",
    "dashboard_redirect",
    "goto_navigations",
)


def _dashboard_goto_failed(run: SimpleNamespace) -> None:
    """The sale is unchanged and the comparison stopped in the dashboard goto."""
    assert run.outcome["status"] == "completed"
    assert run.submit_count == 1
    assert run.payload["attempts"][0]["verdict"] == "error"
    assert run.payload["failed_step"] == "dashboard"
    assert run.payload["step_failure_class"] == "Error"
    log = _shadow_log(run)
    for key in GOTO_FIELDS:
        assert log[key] == run.payload[key], key
    text = json.dumps(run.payload) + json.dumps(log, default=str)
    assert "127.0.0.1" not in text and "NS_" not in text and "Page.goto" not in text


def test_redirected_dashboard_document_is_named(run_pilot) -> None:
    # Lead (a): the dashboard document answers 302. The guard blocks it and
    # records it, so this is not pilot 3, which recorded no guard failure.
    run = run_pilot(dashboard_goto="redirect")
    _dashboard_goto_failed(run)
    payload = run.payload
    assert run.ledger.dashboard_documents == 1
    assert "redirect_blocked" in payload["reasons"]
    assert payload["guard_failure_request"] == "navigation"
    assert payload["first_navigation_stop"] == "redirect_blocked"
    assert payload["dashboard_status_class"] == "3xx"
    assert payload["dashboard_redirect"] is True
    assert payload["goto_error_category"] == "ns_error_failure"
    assert payload["goto_navigations"] == {"dashboard": 1, "report": 0, "detail": 0}
    assert payload["guard_aborts"]["redirected"] == dict.fromkeys(KINDS, 0)


@pytest.mark.parametrize("mode", ["interrupt_get", "interrupt_post"])
def test_operator_beforeunload_cannot_interrupt_the_reader(run_pilot, mode) -> None:
    run = run_pilot(dashboard_goto=mode)
    assert run.outcome["status"] == "completed"
    assert run.submit_count == 1
    assert run.ledger.dashboard_posts == 0
    assert run.ledger.dashboard_documents >= 1
    assert run.ledger.requests
    assert run.payload["counts"]["match"] == 1
    assert run.payload["failed_step"] is None
    assert run.payload["goto_error_category"] is None
    assert run.payload["intended_dashboard_seen"] is True
    assert run.payload["intended_dashboard_status_class"] == "2xx"


def test_report_page_that_navigates_when_left_cannot_stop_the_comparison(
    run_pilot,
) -> None:
    # Pilot 5: the first reads worked, then leaving the report page for the
    # second summary failed (`same_origin_other`, `drain`, nothing compared).
    run = run_pilot(dashboard_goto="interrupt_report")
    assert run.outcome["status"] == "completed"
    assert (run.submit_count, run.login_count) == (1, 1)
    assert run.payload["counts"]["match"] == 1
    assert run.payload["failed_step"] is None
    assert run.payload["goto_error_category"] is None
    assert run.payload["first_refused_reader_navigation_class"] is None


def _interrupted_dashboard_document(run: SimpleNamespace) -> None:
    """The goto's own dashboard document: answered 2xx, or aborted unsent.

    Usually the guard routes it during the goto and the shop answers 200
    (F716). Under load the page's navigation can start before it is routed;
    then the wait after the failed goto counts it and aborts it, so it never
    reaches the shop and has no status (review RRS3).
    """
    payload = run.payload
    assert payload["goto_navigations"]["dashboard"] == 1
    if run.ledger.dashboard_documents:
        assert payload["dashboard_status_class"] == "2xx"
        assert payload["dashboard_redirect"] is False
    else:
        assert payload["dashboard_status_class"] is None
        assert payload["dashboard_redirect"] is None


@pytest.fixture
def aborted_navigation_hints(monkeypatch) -> list[bool]:
    # Firefox may report navigationAborted before requestFailed. Only the
    # latter adds Playwright's detach hint. Observe the browser exception
    # independently of the reader, without retaining the URL or call log.
    hints: list[bool] = []
    goto = Page.goto

    def observe(page, *args, **kwargs):
        try:
            return goto(page, *args, **kwargs)
        except Error as error:
            prefix = str(error).partition("\n")[0].partition(" at ")[0]
            if prefix == "Page.goto: NS_BINDING_ABORTED":
                hints.append(False)
            elif prefix == "Page.goto: NS_BINDING_ABORTED; maybe frame was detached?":
                hints.append(True)
            raise

    monkeypatch.setattr(Page, "goto", observe)
    return hints


def test_interrupting_get_navigation_gives_the_pilot_3_shape(
    run_pilot, aborted_navigation_hints
) -> None:
    # Lead (b): the page leaves for an allowed document during the goto. The
    # guard lets it through and records no failure: pilot 3's fields exactly.
    run = run_pilot(dashboard_goto="interrupt_get", legacy_reuse=True)
    _dashboard_goto_failed(run)
    payload = run.payload
    assert payload["guard_failure_request"] is None
    assert payload["failure_class"] == "Error"
    assert payload["ui_reads_failed"] == 0 and payload["ui_reads_refused"] == 0
    assert not {"redirect_blocked", "unexpected_route"} & set(payload["reasons"])
    # The new fields name it: the browser cancelled the dashboard document,
    # and the page started a navigation to the report page meanwhile.
    assert payload["goto_error_category"] == "ns_binding_aborted"
    assert len(aborted_navigation_hints) == 1
    assert payload["goto_error_detach_hint"] is aborted_navigation_hints[0]
    _interrupted_dashboard_document(run)
    assert payload["goto_navigations"]["report"] >= 1
    assert payload["first_navigation_stop"] is None
    # Counted in the wait after the failed goto, then aborted: the report
    # document never reached the shop (review RRS3).
    assert run.ledger.report_documents == 0
    assert all(
        payload["guard_aborts"][branch]["navigation"] == 0 for branch in BRANCHES
    )


def test_interrupting_post_navigation_is_named_by_its_silent_branch(
    run_pilot, aborted_navigation_hints
) -> None:
    # Lead (b) by a form POST: the guard aborts it silently as non_get.
    run = run_pilot(dashboard_goto="interrupt_post", legacy_reuse=True)
    _dashboard_goto_failed(run)
    payload = run.payload
    assert payload["guard_failure_request"] is None
    assert run.ledger.dashboard_posts == 0
    assert payload["first_navigation_stop"] == "non_get"
    # The page resubmits its form while it stays; each POST is aborted.
    assert payload["guard_aborts"]["non_get"]["navigation"] >= 1
    assert payload["goto_error_category"] == "ns_binding_aborted"
    assert len(aborted_navigation_hints) == 1
    assert payload["goto_error_detach_hint"] is aborted_navigation_hints[0]
    _interrupted_dashboard_document(run)
    assert payload["goto_navigations"]["report"] == 0
