"""RS2 after pilot 2: a failed page GET ends only that request, a failed
comparison records the reader's failure code and a safe exception class
(F670), and confirmed sales without a receipt route are counted by puzzle
attempts (F671)."""

import builtins
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from playwright._impl._errors import TargetClosedError
from playwright.sync_api import Error, TimeoutError

from src.business_workflow.operator_run import rekap_reader
from src.business_workflow.operator_run.rekap_matching import WIB, RekapError
from src.business_workflow.operator_run.rekap_reader import (
    REPORT_API,
    BrowserReader,
    ReadKey,
)
from src.business_workflow.operator_run.rekap_run import ShadowRun
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.shared.rekap_shadow_summary import REASON_CODES
from src.web_automation.pages.rekap_navigation import DASHBOARD

SHOP = "http://127.0.0.1:8123"
HTTPS_SHOP = "https://shop.example.invalid"
API = "https://api.shop-api.test"
NUMBER = "3174000000001473"
SALE_READ = f"{API}/general/v1/sale/status"
READER_FAILURES = {
    "guarded_request_failed",
    "unexpected_route",
    "redirect_blocked",
    "session_lost",
    "shop_throttled",
}
DAY = date(2026, 12, 22)
SECRET = "http://127.0.0.1:8123/merchant/app?token=synthetic-secret"


@pytest.fixture(autouse=True)
def api_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTPS shops read data only from the configured API origin."""
    monkeypatch.setenv(rekap_reader.API_ORIGIN_SETTING, API)


class FakeResponse:
    def __init__(self, status: int) -> None:
        self.status = status
        self.headers: dict[str, str] = {}
        self.ok = 200 <= status < 300
        self.disposed = False

    def json(self) -> object:
        return {}

    def dispose(self) -> None:
        self.disposed = True


class FakeRequest:
    def __init__(self, url: str, *, navigation: bool = False) -> None:
        self.url = url
        self.method = "GET"
        self.headers: dict[str, str] = {}
        self.redirected_from: object = None
        self.frame = "main"
        self._navigation = navigation

    def is_navigation_request(self) -> bool:
        return self._navigation


class FakeRoute:
    """A route whose fetch or fulfill can raise, as on a cancelled request."""

    def __init__(
        self,
        request: FakeRequest,
        *,
        status: int = 200,
        fetch_error: BaseException | None = None,
        fulfill_error: BaseException | None = None,
    ) -> None:
        self.request = request
        self.calls: list[str] = []
        self.response = FakeResponse(status)
        self.fetch_error = fetch_error
        self.fulfill_error = fulfill_error

    def abort(self) -> None:
        self.calls.append("abort")

    def fetch(self, **kwargs: object) -> FakeResponse:
        self.calls.append("fetch")
        if self.fetch_error is not None:
            raise self.fetch_error
        return self.response

    def fulfill(self, **kwargs: object) -> None:
        self.calls.append("fulfill")
        if self.fulfill_error is not None:
            raise self.fulfill_error


def _reader(shop_url: str = HTTPS_SHOP) -> BrowserReader:
    page = SimpleNamespace(main_frame="main")
    return BrowserReader(page, shop_url, Settings())  # type: ignore[arg-type]


def _route(reader: BrowserReader, route: FakeRoute) -> FakeRoute:
    reader.route(route)  # type: ignore[arg-type]
    return route


PLAYWRIGHT_ERRORS = [
    Error("Route.fetch: socket hang up"),
    TimeoutError("Route.fetch: Timeout 8000ms exceeded."),
    TargetClosedError("Target page, context or browser has been closed"),
]


# F670: a page GET let through whose fetch fails or is cancelled.
@pytest.mark.parametrize("error", PLAYWRIGHT_ERRORS, ids=type)
def test_failed_ui_get_fetch_ends_only_that_request(error: Error) -> None:
    reader = _reader()
    route = _route(reader, FakeRoute(FakeRequest(SALE_READ), fetch_error=error))
    assert route.calls == ["fetch", "abort"]
    assert reader.failure is None
    assert reader.failure_class is None
    assert reader.ui_reads_failed == 1


def test_failed_ui_get_fulfill_ends_only_that_request() -> None:
    reader = _reader()
    route = FakeRoute(FakeRequest(SALE_READ), fulfill_error=Error("cancelled"))
    _route(reader, route)
    assert route.calls == ["fetch", "fulfill", "abort"]
    assert route.response.disposed
    assert reader.failure is None
    assert reader.ui_reads_failed == 1


def test_refused_ui_get_whose_delivery_fails_is_counted_once_each() -> None:
    reader = _reader()
    route = FakeRoute(
        FakeRequest(SALE_READ), status=403, fulfill_error=Error("cancelled")
    )
    _route(reader, route)
    assert route.calls == ["fetch", "fulfill", "abort"]
    assert reader.failure is None
    assert (reader.ui_reads_refused, reader.ui_reads_failed) == (1, 1)


def test_dashboard_navigation_after_a_failed_ui_get_is_still_sent() -> None:
    # Pilot 2: a page GET failed, then the reader's own dashboard goto came.
    reader = _reader()
    _route(reader, FakeRoute(FakeRequest(SALE_READ), fetch_error=Error("hang up")))
    document = FakeRequest(HTTPS_SHOP + DASHBOARD, navigation=True)
    route = _route(reader, FakeRoute(document))
    assert route.calls == ["fetch", "fulfill"]
    later = _route(reader, FakeRoute(FakeRequest(f"{API}/general/v1/profile")))
    assert later.calls == ["fetch", "fulfill"]
    assert reader.failure is None
    assert reader.ui_reads_failed == 1


@pytest.mark.parametrize("error", PLAYWRIGHT_ERRORS, ids=type)
def test_failed_navigation_fetch_still_fails_closed_and_records_its_class(
    error: Error,
) -> None:
    reader = _reader()
    document = FakeRequest(HTTPS_SHOP + DASHBOARD, navigation=True)
    route = _route(reader, FakeRoute(document, fetch_error=error))
    assert route.calls == ["fetch", "abort"]
    assert reader.failure == "guarded_request_failed"
    assert reader.failure_class == type(error).__name__
    assert reader.ui_reads_failed == 0
    # Every later request is aborted, as before.
    later = _route(reader, FakeRoute(FakeRequest(SALE_READ)))
    assert later.calls == ["abort"]


def test_first_guard_failure_class_is_kept() -> None:
    reader = _reader()
    document = FakeRequest(HTTPS_SHOP + DASHBOARD, navigation=True)
    _route(reader, FakeRoute(document, fetch_error=TimeoutError("slow")))

    class AbortFails(FakeRoute):
        def abort(self) -> None:
            super().abort()
            raise TargetClosedError("closed")

    later = _route(reader, AbortFails(FakeRequest(SALE_READ)))
    assert later.calls == ["abort", "abort"]
    assert reader.failure == "guarded_request_failed"
    assert reader.failure_class == "TimeoutError"


def test_failed_rekap_data_read_still_fails_closed() -> None:
    reader = _reader()
    key = ReadKey(
        REPORT_API, datetime(2026, 12, 8).date(), datetime(2026, 12, 8).date()
    )
    url = (
        f"{API}{REPORT_API}?startDate=2026-12-08&endDate=2026-12-08&search=&sort=latest"
    )
    route = FakeRoute(FakeRequest(url), fetch_error=Error("hang up"))
    with pytest.raises(Error):
        reader._send(route, key)  # type: ignore[arg-type]
    assert reader.ui_reads_failed == 0
    assert "abort" not in route.calls  # _pump aborts it and stops the reader.


def test_exhausted_budget_on_a_ui_get_still_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reader = _reader()

    def exhausted(cap: int = 8000) -> int:
        raise RekapError("time_budget_exhausted")

    monkeypatch.setattr(reader.budget, "milliseconds", exhausted)
    route = _route(reader, FakeRoute(FakeRequest(SALE_READ)))
    assert route.calls == ["abort"]
    assert reader.failure == "guarded_request_failed"
    assert reader.ui_reads_failed == 0


@pytest.mark.parametrize("status", [301, 302, 307, 429])
def test_rs1_status_rules_still_stop_on_a_ui_get(status: int) -> None:
    reader = _reader()
    _route(reader, FakeRoute(FakeRequest(SALE_READ), status=status))
    assert reader.failure == ("shop_throttled" if status == 429 else "redirect_blocked")
    assert reader.ui_reads_failed == 0


@pytest.mark.parametrize(
    "error,name",
    [
        (Error("x"), "Error"),
        (TimeoutError("x"), "TimeoutError"),
        (TargetClosedError("x"), "TargetClosedError"),
        (ValueError(SECRET), "other"),
        (KeyError(NUMBER), "other"),
        (RuntimeError("x"), "other"),
        (OSError("x"), "other"),
        # Python's own TimeoutError is not Playwright's.
        (builtins.TimeoutError("x"), "other"),
    ],
)
def test_failure_class_is_a_fixed_allowlist(error: BaseException, name: str) -> None:
    assert rekap_reader.failure_class(error) == name
    assert name in rekap_reader.FAILURE_CLASSES


def test_failure_classes_are_fixed() -> None:
    assert rekap_reader.FAILURE_CLASSES == frozenset(
        {"Error", "TimeoutError", "TargetClosedError", "other"}
    )


# F670: what a failed comparison records.
class Logger:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def bind(self, **kwargs: Any) -> Logger:
        self.events.append(kwargs)
        return self

    def info(self, *args: object, **kwargs: object) -> None:
        pass


class Page:
    main_frame = "main"
    url = SHOP + DASHBOARD

    def __init__(self) -> None:
        self.context = SimpleNamespace(
            service_workers=[],
            route=Mock(),
            route_web_socket=Mock(),
            new_page=self.new_page,
        )

    on = Mock()
    close = Mock()

    def new_page(self):
        return Page()

    def is_closed(self) -> bool:
        return False


def _shadow(tmp_path: Path, logger: Logger) -> ShadowRun:
    now = datetime.now(WIB)
    row = SimpleNamespace(
        status="completed",
        error_label="",
        nik=NUMBER,
        nama_pengguna="Synthetic Shopper",
        jenis_pengguna="Rumah Tangga",
        started_at=(now - timedelta(seconds=20)).isoformat(timespec="seconds"),
        finished_at=(now - timedelta(seconds=10)).isoformat(timespec="seconds"),
        puzzle_attempts=1,
    )
    reporter = SimpleNamespace(rows=[row], run_dir=str(tmp_path))
    return ShadowRun(reporter, SimpleNamespace(), logger)


def _compare(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    snapshot: Any,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    monkeypatch.setattr(BrowserReader, "snapshot", snapshot)
    monkeypatch.setattr(rekap_reader, "is_login_page", lambda page: False)
    logger = Logger()
    shadow = _shadow(tmp_path, logger)
    page = Page()
    session = SimpleNamespace(
        prepare_rekap_shadow=lambda: True, require_page=lambda: page
    )
    shadow.run(session, SHOP)
    raw = (tmp_path / "rekap-shadow.json").read_text(encoding="utf-8")
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    return json.loads(raw), event, raw + json.dumps(event, default=str)


def test_pilot_2_failure_records_reader_code_and_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The pilot 2 shape: the guard stopped, then goto raised a Playwright error.
    def guard_then_goto(self: BrowserReader, day: object) -> list[object]:
        self.failure = "guarded_request_failed"
        self.failure_class = "TimeoutError"
        with self._step("dashboard"):
            raise Error(f"Page.goto: NS_ERROR_FAILURE at {SECRET}")

    payload, event, text = _compare(tmp_path, monkeypatch, guard_then_goto)
    assert {"guarded_request_failed", "shadow_failed"} <= set(payload["reasons"])
    assert payload["failure_class"] == "TimeoutError"
    assert payload["failed_step"] == "dashboard"
    assert event["reasons"] == payload["reasons"]
    assert event["failure_class"] == "TimeoutError"
    assert "NS_ERROR" not in text and "synthetic-secret" not in text
    assert NUMBER not in text and "Synthetic Shopper" not in text


@pytest.mark.parametrize(
    "error,name",
    [
        (Error(f"Page.goto: interrupted by {SECRET}"), "Error"),
        (
            TimeoutError(f"Timeout 8000ms exceeded navigating to {SECRET}"),
            "TimeoutError",
        ),
        (TargetClosedError("Target page has been closed"), "TargetClosedError"),
        (ValueError(f"unexpected {SECRET} {NUMBER}"), "other"),
    ],
)
def test_comparison_exception_class_is_recorded_without_its_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
    name: str,
) -> None:
    def fail(self: BrowserReader, day: object) -> list[object]:
        raise error

    payload, event, text = _compare(tmp_path, monkeypatch, fail)
    assert payload["failure_class"] == name
    assert event["failure_class"] == name
    assert "shadow_failed" in payload["reasons"]
    assert not READER_FAILURES & set(payload["reasons"])
    assert "synthetic-secret" not in text and NUMBER not in text
    assert "interrupted" not in text and "Timeout 8000ms" not in text


@pytest.mark.parametrize(
    "code",
    ["unexpected_route", "redirect_blocked", "session_lost", "shop_throttled"],
)
def test_reader_failure_code_is_a_run_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str
) -> None:
    def stopped(self: BrowserReader, day: object) -> list[object]:
        self.failure = code  # type: ignore[assignment]
        raise Error("Page.goto: NS_BINDING_ABORTED")

    payload, event, _ = _compare(tmp_path, monkeypatch, stopped)
    assert code in payload["reasons"] and code in event["reasons"]
    assert payload["failure_class"] == "Error"


def test_unknown_reader_failure_text_is_not_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def stopped(self: BrowserReader, day: object) -> list[object]:
        self.failure = f"page text {NUMBER}"  # type: ignore[assignment]
        raise Error("x")

    payload, event, text = _compare(tmp_path, monkeypatch, stopped)
    assert "shadow_failed" in payload["reasons"]
    assert set(payload["reasons"]) <= REASON_CODES
    assert event["reasons"] == payload["reasons"]
    assert payload["failure_class"] == "Error"
    assert NUMBER not in text


def test_rekap_error_records_its_code_and_no_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(self: BrowserReader, day: object) -> list[object]:
        raise RekapError("navigation_control_missing")

    payload, event, _ = _compare(tmp_path, monkeypatch, missing)
    assert "navigation_control_missing" in payload["reasons"]
    assert "shadow_failed" not in payload["reasons"]
    assert payload["failure_class"] is None and event["failure_class"] is None


def test_failed_ui_reads_reach_the_artifact_and_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failed_then_missing(self: BrowserReader, day: object) -> list[object]:
        self.ui_reads_failed = 3
        raise RekapError("navigation_control_missing")

    payload, event, _ = _compare(tmp_path, monkeypatch, failed_then_missing)
    assert payload["ui_reads_failed"] == 3
    assert event["ui_reads_failed"] == 3


def test_skipped_comparison_records_no_class_and_no_failed_reads(
    tmp_path: Path,
) -> None:
    logger = Logger()
    shadow = _shadow(tmp_path, logger)
    shadow.skip("no_session")
    payload = json.loads((tmp_path / "rekap-shadow.json").read_text(encoding="utf-8"))
    assert payload["failure_class"] is None
    assert payload["ui_reads_failed"] == 0
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    assert event["failure_class"] is None
    assert event["ui_reads_failed"] == 0


# F671: confirmed sales without a receipt route, by puzzle attempts.
STRUK = (
    f"{SHOP}/merchant/app/sale/struk?transactionId=00000000-0000-4000-8000-000000000001"
)


class PilotHarness:
    def __init__(self) -> None:
        self.page = Mock()
        self.rows: list[SimpleNamespace] = []
        self.shadow = ShadowRun(
            SimpleNamespace(rows=self.rows, run_dir="."), SimpleNamespace(), Mock()
        )
        self.shadow.observe_session(
            SimpleNamespace(require_page=lambda: self.page), SHOP
        )
        self.next: tuple[tuple[str, ...], SimpleNamespace] = ((), SimpleNamespace())
        self.processor = SimpleNamespace(process_single_nik=self._process)
        self.shadow.observe_attempts(self.processor)

    def _process(self, _nik: str) -> None:
        urls, row = self.next
        self.shadow.pilot_submitted = row.status != "skipped"
        callbacks = dict(call.args for call in self.page.on.call_args_list)
        for url in urls:
            frame = self.page.main_frame
            frame.url = url
            callbacks["framenavigated"](frame)
        self.rows.append(row)

    def attempt(self, *urls: str, status: str = "completed", **fields: Any) -> None:
        row = SimpleNamespace(status=status, error_label=fields.pop("label", ""))
        for key, value in fields.items():
            setattr(row, key, value)
        self.next = (urls, row)
        self.processor.process_single_nik("synthetic")

    def evidence(self) -> dict[str, Any]:
        self.shadow._finish_pilot()
        assert self.shadow.pilot_evidence is not None
        return self.shadow.pilot_evidence


@pytest.fixture(autouse=True)
def no_debug(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DEBUG", "PWDEBUG", "TASKBOT_INTERACTION_DEBUG"):
        monkeypatch.delenv(name, raising=False)


def test_missing_receipts_after_puzzle_retries_are_counted_by_attempts() -> None:
    run = PilotHarness()
    run.attempt(STRUK, puzzle_attempts=1)
    run.attempt(puzzle_attempts=2)
    run.attempt(STRUK, puzzle_attempts=2)
    run.attempt(puzzle_attempts=3)
    run.attempt(puzzle_attempts=2)
    evidence = run.evidence()
    assert evidence["receipts"]["matches_confirmed"] is False  # unchanged rule
    assert evidence["receipts_missing"] == {
        "by_puzzle_attempts": {"1": 0, "2": 2, "3+": 1, "unknown": 0},
        "missing_only_after_retry": True,
    }


def test_missing_receipt_on_a_first_attempt_sale_is_evidence_of_a_gap() -> None:
    run = PilotHarness()
    run.attempt(puzzle_attempts=1)
    run.attempt(puzzle_attempts=2)
    evidence = run.evidence()
    assert evidence["receipts_missing"] == {
        "by_puzzle_attempts": {"1": 1, "2": 1, "3+": 0, "unknown": 0},
        "missing_only_after_retry": False,
    }


@pytest.mark.parametrize("attempts", [None, 0, -1, "2", True, 2.0])
def test_unreadable_puzzle_attempts_count_as_unknown(attempts: object) -> None:
    run = PilotHarness()
    if attempts is None:
        run.attempt()  # The row has no puzzle_attempts at all.
    else:
        run.attempt(puzzle_attempts=attempts)
    evidence = run.evidence()
    assert evidence["receipts_missing"] == {
        "by_puzzle_attempts": {"1": 0, "2": 0, "3+": 0, "unknown": 1},
        "missing_only_after_retry": False,
    }


def test_every_receipt_seen_means_nothing_missing() -> None:
    run = PilotHarness()
    run.attempt(STRUK, puzzle_attempts=1)
    run.attempt(STRUK, puzzle_attempts=2)
    evidence = run.evidence()
    assert evidence["receipts"]["matches_confirmed"] is True
    assert evidence["receipts_missing"] == {
        "by_puzzle_attempts": {"1": 0, "2": 0, "3+": 0, "unknown": 0},
        "missing_only_after_retry": True,
    }


def test_only_confirmed_sales_are_counted_as_missing_a_receipt() -> None:
    run = PilotHarness()
    run.attempt(status="skipped", puzzle_attempts=0)
    run.attempt(status="error", label="sale_unconfirmed", puzzle_attempts=2)
    run.attempt(status="failed_puzzle_solve", puzzle_attempts=5)
    run.attempt(STRUK, puzzle_attempts=1)
    evidence = run.evidence()
    assert evidence["receipts_missing"]["by_puzzle_attempts"] == {
        "1": 0,
        "2": 0,
        "3+": 0,
        "unknown": 0,
    }
    assert evidence["receipts_missing"]["missing_only_after_retry"] is True


def test_incomplete_observation_gives_no_receipt_gap_verdict() -> None:
    run = PilotHarness()
    run.attempt(puzzle_attempts=2)
    run.shadow.pilot_unclassified = 1
    evidence = run.evidence()
    assert evidence["receipts"]["matches_confirmed"] is None
    assert evidence["receipts_missing"]["by_puzzle_attempts"]["2"] == 1
    assert evidence["receipts_missing"]["missing_only_after_retry"] is None


def test_no_observer_records_empty_receipt_gaps(tmp_path: Path) -> None:
    shadow = ShadowRun(
        SimpleNamespace(rows=[], run_dir=str(tmp_path)), SimpleNamespace(), Mock()
    )
    shadow._finish_pilot()
    assert shadow.pilot_evidence is not None
    assert shadow.pilot_evidence["receipts_missing"] == {
        "by_puzzle_attempts": {"1": 0, "2": 0, "3+": 0, "unknown": 0},
        "missing_only_after_retry": None,
    }


def test_receipt_gaps_reach_the_log_as_counts(tmp_path: Path) -> None:
    run = PilotHarness()
    run.shadow.reporter.run_dir = str(tmp_path)
    logger = Logger()
    run.shadow.logger = logger
    run.attempt(STRUK, puzzle_attempts=1)
    run.attempt(puzzle_attempts=2)
    run.shadow.skip("no_session")
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    assert event["pilot"]["receipts_missing"] == {"1": 0, "2": 1, "3+": 0, "unknown": 0}
    assert event["pilot"]["receipt_missing_only_after_retry"] is True
    assert "transactionId" not in json.dumps(event, default=str)


# Review RRS2 S1: a navigation whose delivery fails still stops the reader.
def test_failed_navigation_fulfill_still_fails_closed() -> None:
    reader = _reader()
    document = FakeRequest(HTTPS_SHOP + DASHBOARD, navigation=True)
    route = _route(reader, FakeRoute(document, fulfill_error=Error("cancelled")))
    assert route.calls == ["fetch", "fulfill", "abort"]
    assert route.response.disposed
    assert reader.failure == "guarded_request_failed"
    assert reader.failure_class == "Error"
    assert reader.guard_failure_request == "navigation"
    assert reader.ui_reads_failed == 0


# Review RRS2 S2: name what failed, from fixed allowlists only.
ZERO_CLASSES = {"TimeoutError": 0, "TargetClosedError": 0, "Error": 0, "other": 0}


def test_failed_ui_reads_are_counted_by_class() -> None:
    reader = _reader()
    assert reader.ui_reads_failed_by_class == ZERO_CLASSES
    for error in PLAYWRIGHT_ERRORS:
        _route(reader, FakeRoute(FakeRequest(SALE_READ), fetch_error=error))
    _route(reader, FakeRoute(FakeRequest(SALE_READ), fulfill_error=Error("gone")))
    assert reader.ui_reads_failed_by_class == {
        "TimeoutError": 1,
        "TargetClosedError": 1,
        "Error": 2,
        "other": 0,
    }
    assert reader.ui_reads_failed == 4
    assert reader.failure is None and reader.guard_failure_request is None


def test_guard_requests_are_fixed() -> None:
    assert rekap_reader.GUARD_REQUESTS == frozenset(
        {"navigation", "ui_read", "rekap_read", "other"}
    )
    assert _reader().guard_failure_request is None


REPORT_READ = (
    f"{API}{REPORT_API}?startDate=2026-12-08&endDate=2026-12-08&search=&sort=latest"
)


def _exhausted(reader: BrowserReader, monkeypatch: pytest.MonkeyPatch) -> None:
    def exhausted(cap: int = 8000) -> int:
        raise RekapError("time_budget_exhausted")

    monkeypatch.setattr(reader.budget, "milliseconds", exhausted)


class AbortFails(FakeRoute):
    def abort(self) -> None:
        super().abort()
        raise Error("abort failed")


@pytest.mark.parametrize(
    "case,failure,kind",
    [
        ("navigation_fetch", "guarded_request_failed", "navigation"),
        ("navigation_refused", "unexpected_route", "navigation"),
        ("navigation_redirect", "redirect_blocked", "navigation"),
        ("ui_budget", "guarded_request_failed", "ui_read"),
        ("ui_redirect", "redirect_blocked", "ui_read"),
        ("ui_throttled", "shop_throttled", "ui_read"),
        ("rekap_queue_full", "guarded_request_failed", "rekap_read"),
        ("other_host_abort_fails", "guarded_request_failed", "other"),
        # A non-GET on a UI or Rekap path is never classed as a read.
        ("post_abort_fails", "guarded_request_failed", "other"),
        ("rekap_post_abort_fails", "guarded_request_failed", "other"),
    ],
)
def test_guard_failure_request_names_the_request_kind(
    monkeypatch: pytest.MonkeyPatch, case: str, failure: str, kind: str
) -> None:
    reader = _reader()
    document = FakeRequest(HTTPS_SHOP + DASHBOARD, navigation=True)
    if case == "navigation_fetch":
        _route(reader, FakeRoute(document, fetch_error=TimeoutError("slow")))
    elif case == "navigation_refused":
        _route(reader, FakeRoute(FakeRequest(f"{HTTPS_SHOP}/unknown", navigation=True)))
    elif case == "navigation_redirect":
        _route(reader, FakeRoute(document, status=302))
    elif case == "ui_budget":
        _exhausted(reader, monkeypatch)
        _route(reader, FakeRoute(FakeRequest(SALE_READ)))
    elif case == "ui_redirect":
        _route(reader, FakeRoute(FakeRequest(SALE_READ), status=302))
    elif case == "ui_throttled":
        _route(reader, FakeRoute(FakeRequest(SALE_READ), status=429))
    elif case == "rekap_queue_full":
        reader.budget.cap = 0
        _route(reader, FakeRoute(FakeRequest(REPORT_READ)))
    elif case in {"post_abort_fails", "rekap_post_abort_fails"}:
        request = FakeRequest(SALE_READ if case == "post_abort_fails" else REPORT_READ)
        request.method = "POST"
        _route(reader, AbortFails(request))
    else:
        _route(reader, AbortFails(FakeRequest("https://elsewhere.example.invalid/x")))
    assert reader.failure == failure
    assert reader.guard_failure_request == kind
    assert kind in rekap_reader.GUARD_REQUESTS


def test_first_guard_failure_request_is_kept() -> None:
    reader = _reader()
    document = FakeRequest(HTTPS_SHOP + DASHBOARD, navigation=True)
    _route(reader, FakeRoute(document, fetch_error=Error("hang up")))
    _route(reader, AbortFails(FakeRequest(SALE_READ)))
    assert reader.guard_failure_request == "navigation"


class PumpPage:
    main_frame = "main"
    url = HTTPS_SHOP + DASHBOARD

    def is_closed(self) -> bool:
        return False

    def wait_for_timeout(self, milliseconds: float) -> None:
        pass


@pytest.mark.parametrize(
    "status,failure",
    [(401, "session_lost"), (302, "redirect_blocked"), (429, "shop_throttled")],
)
def test_rekap_read_answer_that_stops_the_reader_is_named(
    monkeypatch: pytest.MonkeyPatch, status: int, failure: str
) -> None:
    monkeypatch.setattr(rekap_reader, "is_login_page", lambda page: False)
    reader = BrowserReader(PumpPage(), HTTPS_SHOP, Settings())  # type: ignore[arg-type]
    route = _route(reader, FakeRoute(FakeRequest(REPORT_READ), status=status))
    assert route.calls == [] and len(reader.pending) == 1
    reader._pump()
    assert reader.failure == failure
    assert reader.guard_failure_request == "rekap_read"


def test_failed_rekap_read_fetch_sets_no_guard_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(rekap_reader, "is_login_page", lambda page: False)
    reader = BrowserReader(PumpPage(), HTTPS_SHOP, Settings())  # type: ignore[arg-type]
    _route(reader, FakeRoute(FakeRequest(REPORT_READ), fetch_error=Error("hang up")))
    with pytest.raises(Error):
        reader._pump()
    # The exception itself ends the comparison and becomes step_failure_class.
    assert reader.failure is None and reader.guard_failure_request is None


# Review RRS2 N1: no private import; Playwright's class is matched by name.
def test_target_closed_is_matched_by_name_inside_playwright_errors() -> None:
    class TargetClosedErrorMoved(Error):
        pass

    TargetClosedErrorMoved.__name__ = "TargetClosedError"

    class NotPlaywright(Exception):
        pass

    NotPlaywright.__name__ = "TargetClosedError"
    assert (
        rekap_reader.failure_class(TargetClosedErrorMoved("x")) == "TargetClosedError"
    )
    assert rekap_reader.failure_class(NotPlaywright("x")) == "other"


def test_reader_does_not_import_playwright_internals() -> None:
    source = Path(rekap_reader.__file__).read_text(encoding="utf-8")
    assert "playwright._impl" not in source


# Review RRS2 S2: the run records all three apart.
def test_step_failure_class_is_kept_apart_from_the_guard_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def guard_then_goto(self: BrowserReader, day: object) -> list[object]:
        self.failure = "guarded_request_failed"
        self.failure_class = "TimeoutError"
        self.guard_failure_request = "navigation"
        self.ui_reads_failed_by_class["Error"] = 2
        self.ui_reads_failed = 2
        with self._step("dashboard"):
            raise TargetClosedError(f"Page.goto: closed at {SECRET}")

    payload, event, text = _compare(tmp_path, monkeypatch, guard_then_goto)
    expected = {
        "failure_class": "TimeoutError",
        "step_failure_class": "TargetClosedError",
        "guard_failure_request": "navigation",
        "ui_reads_failed_by_class": {**ZERO_CLASSES, "Error": 2},
    }
    for key, value in expected.items():
        assert payload[key] == value, key
        assert event[key] == value, key
    assert "synthetic-secret" not in text and "Page.goto" not in text


def test_step_failure_class_without_a_guard_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def goto_times_out(self: BrowserReader, day: object) -> list[object]:
        with self._step("dashboard"):
            raise TimeoutError(f"Timeout 8000ms exceeded navigating to {SECRET}")

    payload, event, _ = _compare(tmp_path, monkeypatch, goto_times_out)
    assert payload["step_failure_class"] == "TimeoutError"
    assert payload["failure_class"] == "TimeoutError"
    assert payload["guard_failure_request"] is None
    assert event["step_failure_class"] == "TimeoutError"


def test_rekap_error_has_no_step_failure_class(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(self: BrowserReader, day: object) -> list[object]:
        raise RekapError("navigation_control_missing")

    payload, event, _ = _compare(tmp_path, monkeypatch, missing)
    assert payload["step_failure_class"] is None
    assert event["step_failure_class"] is None


def test_values_outside_the_allowlists_are_not_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def tampered(self: BrowserReader, day: object) -> list[object]:
        self.guard_failure_request = SECRET  # type: ignore[assignment]
        self.ui_reads_failed_by_class[SECRET] = 1  # type: ignore[index]
        self.ui_reads_failed_by_class["Error"] = True  # bool is an int to mypy
        raise RekapError("navigation_control_missing")

    payload, event, text = _compare(tmp_path, monkeypatch, tampered)
    assert payload["guard_failure_request"] is None
    assert payload["ui_reads_failed_by_class"] == ZERO_CLASSES
    assert event["ui_reads_failed_by_class"] == ZERO_CLASSES
    assert "synthetic-secret" not in text


def test_skipped_comparison_records_empty_failure_details(tmp_path: Path) -> None:
    logger = Logger()
    shadow = _shadow(tmp_path, logger)
    shadow.skip("no_session")
    payload = json.loads((tmp_path / "rekap-shadow.json").read_text(encoding="utf-8"))
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    for record in (payload, event):
        assert record["step_failure_class"] is None
        assert record["guard_failure_request"] is None
        assert record["ui_reads_failed_by_class"] == ZERO_CLASSES


# --- F807: a read that failed in passing ---------------------------------------


class _Tab(SimpleNamespace):
    """A reader or operator tab with only what `restart` and the wait loop use."""

    def __init__(self, context: Any = None, url: str = HTTPS_SHOP + DASHBOARD) -> None:
        super().__init__(
            main_frame=object(), context=context, url=url, closed=False, listeners=[]
        )

    def is_closed(self) -> bool:
        return bool(self.closed)

    def on(self, event: str, _: object) -> None:
        self.listeners.append(event)

    def close(self, *, run_before_unload: bool) -> None:
        assert run_before_unload is False
        self.closed = True


def _tabbed_reader(monkeypatch: pytest.MonkeyPatch) -> tuple[BrowserReader, _Tab, _Tab]:
    monkeypatch.setattr(rekap_reader, "is_login_page", lambda page: "login" in page.url)
    fresh = _Tab(url="about:blank")
    context = SimpleNamespace(new_page=lambda: fresh)
    old = _Tab(context)
    reader = BrowserReader(old, HTTPS_SHOP, Settings())  # type: ignore[arg-type]
    reader.operator_page = _Tab(context)  # type: ignore[assignment]
    return reader, old, fresh


@pytest.mark.parametrize(
    "failure", [None, "unexpected_route", "guarded_request_failed"]
)
def test_restart_opens_a_blank_guarded_tab_and_keeps_the_evidence(
    monkeypatch, failure
) -> None:
    reader, old, fresh = _tabbed_reader(monkeypatch)
    budget = reader.budget
    waiting = FakeRoute(FakeRequest(API + REPORT_API))
    reader.pending.append((Mock(), waiting))  # type: ignore[arg-type]
    reader.failure, reader.on_recap = failure, True
    assert reader.restart() is True
    assert (reader.page, old.closed, fresh.closed) == (fresh, True, False)
    assert fresh.listeners == ["framenavigated"]
    assert waiting.calls == ["abort"] and not reader.pending
    assert (reader.failure, reader.restarted_after) == (None, failure)
    assert reader.on_recap is False and reader.budget is budget


@pytest.mark.parametrize(
    "failure",
    ["redirect_blocked", "session_lost", "shop_throttled", "reader_tab_refused"],
)
def test_restart_never_overrules_the_shop(monkeypatch, failure) -> None:
    reader, old, _ = _tabbed_reader(monkeypatch)
    reader.failure = failure
    assert reader.restart() is False
    assert reader.page is old and reader.failure == failure and not old.closed


@pytest.mark.parametrize("case", ["login", "finished", "no_time", "no_tab"])
def test_restart_needs_a_live_session_time_and_its_own_tab(monkeypatch, case) -> None:
    reader, old, _ = _tabbed_reader(monkeypatch)
    if case == "login":
        old.url = HTTPS_SHOP + "/merchant/auth/login"
    elif case == "finished":
        reader.blocked = True
    elif case == "no_time":
        reader.budget.deadline = 0.0
    else:
        reader.operator_page = reader.page
    assert reader.restart() is False
    assert reader.page is old and not old.closed


@pytest.mark.parametrize(
    ("in_flight", "answered_at", "found"),
    [
        (False, 7.0, True),
        (False, 9.0, False),
        (True, 20.0, True),
        (True, 30.0, False),
    ],
)
def test_a_wait_counts_only_time_with_nothing_in_flight(
    monkeypatch, in_flight, answered_at, found
) -> None:
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(rekap_reader, "monotonic", lambda: clock.now)
    reader = _reader()
    key = ReadKey(REPORT_API, DAY, DAY, NUMBER)
    if in_flight:
        reader.sends, reader.send_started = 1, clock.now

    def pump() -> None:
        clock.now += 1.0
        if clock.now >= 1000.0 + answered_at:
            reader.seen.append((key, {"answer": 1}))

    monkeypatch.setattr(reader, "_pump", pump)
    if found:
        assert reader._response(REPORT_API, DAY, NUMBER) == {"answer": 1}
    else:
        with pytest.raises(RekapError, match="expected_read_missing"):
            reader._response(REPORT_API, DAY, NUMBER)


def test_an_answer_that_arrives_with_the_deadline_is_used(monkeypatch) -> None:
    """The reader's own fetch took the whole limit and did deliver the body."""
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(rekap_reader, "monotonic", lambda: clock.now)
    reader = _reader()
    key = ReadKey(REPORT_API, DAY, DAY, NUMBER)

    def pump() -> None:
        with reader._sending():
            clock.now += 8.5
            reader.seen.append((key, {"answer": 1}))

    monkeypatch.setattr(reader, "_pump", pump)
    assert reader._response(REPORT_API, DAY, NUMBER) == {"answer": 1}
    assert reader.send_seconds == 8.5


@pytest.mark.parametrize("in_flight", [False, True])
def test_a_long_wait_never_outlasts_the_read_budget(monkeypatch, in_flight) -> None:
    clock = SimpleNamespace(now=1000.0)
    monkeypatch.setattr(rekap_reader, "monotonic", lambda: clock.now)
    reader, page, _ = _tabbed_reader(monkeypatch)

    def wait(milliseconds: float) -> None:
        clock.now += milliseconds / 1000

    page.wait_for_timeout = wait
    reader.budget.deadline = clock.now + 12.0
    if in_flight:
        reader.sends, reader.send_started = 1, clock.now
    with pytest.raises(RekapError) as caught:
        reader._response(REPORT_API, DAY, NUMBER)
    assert str(caught.value) == (
        "time_budget_exhausted" if in_flight else "expected_read_missing"
    )
    assert clock.now <= 1012.0 + 0.001
    assert reader.restart() is not in_flight
