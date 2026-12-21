"""RS1 after pilot 1: the reader lets the shop UI's own GETs through (F650),
records the step that failed, and the pilot observer counts the sale receipt
route (F651)."""

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest

from src.business_workflow.operator_run import rekap_reader, rekap_run
from src.business_workflow.operator_run.rekap_matching import WIB, RekapError
from src.business_workflow.operator_run.rekap_reader import (
    DETAIL_API,
    REPORT_API,
    SUMMARY_API,
    BrowserReader,
)
from src.business_workflow.operator_run.rekap_run import ShadowRun
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.web_automation.pages.rekap_navigation import DASHBOARD, REPORT_TILE

SHOP = "http://127.0.0.1:8123"
HTTPS_SHOP = "https://shop.example.invalid"
API = "https://api.shop-api.test"
DAY = "startDate=2026-12-05&endDate=2026-12-05"
NUMBER = "3174000000001473"
PRODUCTS = "/general/products/v1/products/user"


@pytest.fixture(autouse=True)
def api_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTPS shops read data only from the configured API origin."""
    monkeypatch.setenv(rekap_reader.API_ORIGIN_SETTING, API)


class FakeResponse:
    def __init__(self, status: int) -> None:
        self.status = status
        self.ok = 200 <= status < 300
        self.read = False
        self.disposed = False

    def json(self) -> object:
        self.read = True
        return {}

    def dispose(self) -> None:
        self.disposed = True


class FakeRequest:
    def __init__(
        self,
        url: str,
        method: str = "GET",
        *,
        navigation: bool = False,
        frame: object = "main",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.url = url
        self.method = method
        self.headers = headers or {}
        self.redirected_from: object = None
        self.frame = frame
        self._navigation = navigation

    def is_navigation_request(self) -> bool:
        return self._navigation


class FakeRoute:
    def __init__(self, request: FakeRequest, status: int = 200) -> None:
        self.request = request
        self.calls: list[str] = []
        self.response = FakeResponse(status)
        self.fetch_options: dict[str, object] = {}

    def abort(self) -> None:
        self.calls.append("abort")

    def fetch(self, **kwargs: object) -> FakeResponse:
        self.calls.append("fetch")
        self.fetch_options = kwargs
        return self.response

    def fulfill(self, **kwargs: object) -> None:
        self.calls.append("fulfill")


def _reader(shop_url: str = SHOP) -> BrowserReader:
    page = SimpleNamespace(main_frame="main")
    return BrowserReader(page, shop_url, Settings())  # type: ignore[arg-type]


def _route(reader: BrowserReader, request: FakeRequest, status: int = 200) -> FakeRoute:
    route = FakeRoute(request, status)
    reader.route(route)  # type: ignore[arg-type]
    return route


# F650: the dashboard's own GETs (profile, notifications, products, manual-
# transaction status) and the report page's merchant GET, on either origin.
@pytest.mark.parametrize(
    "shop_url,url",
    [
        (SHOP, f"{SHOP}/general/fixture/v1/profile"),
        (SHOP, f"{SHOP}{PRODUCTS}"),
        (SHOP, f"{SHOP}/_next/data/build/merchant/app.json?tab=1"),
        (HTTPS_SHOP, f"{API}/general/v1/notifications?page=1"),
        (HTTPS_SHOP, f"{API}{PRODUCTS}"),
        # Real UI reads under the detail data path (review RRS1 correction).
        (HTTPS_SHOP, f"{API}/general/v1/transactions/manual/status"),
        (
            HTTPS_SHOP,
            f"{API}/general/v1/transactions/00000000-0000-4000-8000-0000000000aa",
        ),
        # Near misses of a Rekap data path are ordinary UI reads.
        (HTTPS_SHOP, f"{API}/general/v3/transactions/reports"),
        (HTTPS_SHOP, f"{API}/general/v1/transactionsummary"),
        (HTTPS_SHOP, f"{HTTPS_SHOP}/api/merchant"),
        (HTTPS_SHOP, f"{HTTPS_SHOP}/_next/static/chunk.js"),
    ],
)
def test_shop_ui_get_passes_untouched_and_unbudgeted(shop_url: str, url: str) -> None:
    reader = _reader(shop_url)
    route = _route(reader, FakeRequest(url))
    assert route.calls == ["fetch", "fulfill"]
    assert route.fetch_options["max_redirects"] == 0
    assert route.fetch_options["max_retries"] == 0
    assert not route.response.read and route.response.disposed
    assert not reader.pending and not reader.seen
    assert reader.budget.used == 0
    assert reader.failure is None


@pytest.mark.parametrize(
    "method", ["POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]
)
@pytest.mark.parametrize(
    "url",
    [
        f"{API}/general/v1/notifications",
        f"{HTTPS_SHOP}/api/merchant",
        f"{API}{PRODUCTS}",
    ],
)
def test_non_get_to_the_shop_or_api_is_still_aborted(method: str, url: str) -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(url, method))
    assert route.calls == ["abort"]
    assert reader.failure is None


@pytest.mark.parametrize(
    "url",
    [
        "https://cdn.example.invalid/font.woff2",
        f"{API}.invalid/general/v1/notifications",
        "http://api.shop-api.test/general/v1/notifications",
        "https://shop.example.invalid:8443/api/merchant",
        "http://shop.example.invalid/api/merchant",
    ],
)
def test_third_party_and_lookalike_hosts_are_still_aborted(url: str) -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(url))
    assert route.calls == ["abort"]
    assert reader.failure is None


def test_other_frames_and_redirected_gets_are_still_aborted() -> None:
    reader = _reader(HTTPS_SHOP)
    framed = _route(reader, FakeRequest(f"{API}{PRODUCTS}", frame="child"))
    request = FakeRequest(f"{API}{PRODUCTS}")
    request.redirected_from = FakeRequest(f"{API}/elsewhere")
    redirected = _route(reader, request)
    assert framed.calls == redirected.calls == ["abort"]


@pytest.mark.parametrize(
    "path,query",
    [
        # A search the reader is not waiting for is not a Rekap read.
        (REPORT_API, f"search={NUMBER}&sort=latest&{DAY}"),
        (REPORT_API, f"search=&sort=latest&{DAY}&page=2"),
        (REPORT_API + "/", f"search=&sort=latest&{DAY}"),
        (SUMMARY_API, f"{DAY}&startDate=2026-12-04"),
        (SUMMARY_API + "/", DAY),
        (DETAIL_API, f"{DAY}&customerReportId={'A' * 88}"),
        (DETAIL_API, DAY),
    ],
)
@pytest.mark.parametrize("origin", [API, HTTPS_SHOP])
def test_rekap_data_paths_are_never_passed_through(
    origin: str, path: str, query: str
) -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(f"{origin}{path}?{query}"))
    assert route.calls == ["abort"]
    assert not reader.pending


REPORT_QUERY = f"search=&sort=latest&{DAY}"
DATA_PATH_SPELLINGS = [
    "/GENERAL/V3/TRANSACTIONS/REPORT",
    "//general/v3//transactions/report",
    "/general/v3/transactions/%72eport",
    "/general/v3/transactions/%2572eport",
    "/general/v3/transactions/report;x=1",
    "/general/v3/transactions/report%3Bx=1",
    "/general;v=2/v3/transactions/report",
    "/general/v3/transactions/report.json",
    "/general/v3/transactions/report/export",
    "/api/general/v3/transactions/report",
    "/general/transactions/v1/summary;jsessionid=x",
    "/general/transactions/v1/summary/today",
    "/general/v1/transactions;jsessionid=x",
    "/general/v1/transactions/",
    "/general/v1/Transactions",
    "/general/v1/transactions.json",
    "/proxy/general/v1/transactions",
]


@pytest.mark.parametrize("path", DATA_PATH_SPELLINGS)
def test_rekap_data_path_spellings_are_recognized(path: str) -> None:
    assert rekap_reader.rekap_data_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "/general/v3/transactions/reports",
        "/general/v1/transactionsummary",
        "/general/v1/transactions/manual/status",
        "/GENERAL/V1/Transactions/manual/status",
        "/general/v1/transactions;x=1/manual/status",
        "/general/v1/transactions/00000000-0000-4000-8000-0000000000aa",
        "/general/fixture/v1/profile",
        PRODUCTS,
        "/",
        "",
    ],
)
def test_other_paths_are_not_rekap_data_paths(path: str) -> None:
    assert not rekap_reader.rekap_data_path(path)


@pytest.mark.parametrize("path", DATA_PATH_SPELLINGS)
@pytest.mark.parametrize("origin", [API, HTTPS_SHOP])
def test_rekap_data_path_spellings_are_never_passed_through(
    origin: str, path: str
) -> None:
    # Path parameters, suffixes, prefixes, case, slashes and percent-encoding
    # must not carry a Rekap read past the budget (review RRS1 findings 1-2).
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(f"{origin}{path}?{REPORT_QUERY}"))
    assert route.calls == ["abort"]
    assert not reader.pending


# Spellings that full normalization cannot settle (review RRS1b finding 1):
# a `%` left after the decode rounds, a `.` or `..` segment after decoding, or
# an encoded `/` or `;` that changes the segments. They fail closed.
AMBIGUOUS_SPELLINGS = [
    "/general/v3/transactions/%2525252572eport",
    "/general/v1/notifications%zz",
    "/general/v1/notifications%",
    "/x;%2Fgeneral/v3/transactions/report",
    "/general/v3/transactions/x%2F..%2Freport",
    "/general/v1/notifications%2Fx",
    "/general/v1/notifications%3Bx",
    "/general/v1/notifications%253Bx",
    "/general/v3/transactions/../transactions/report",
    "/general/v3/./transactions/report",
    "/general/v3/transactions/%2e%2e/transactions/report",
    "/general/v3/transactions/x/..;y/report",
    "/general/v1/notifications/.",
]


@pytest.mark.parametrize("path", AMBIGUOUS_SPELLINGS)
def test_ambiguous_spellings_fail_closed(path: str) -> None:
    assert rekap_reader.rekap_data_path(path)


@pytest.mark.parametrize("path", AMBIGUOUS_SPELLINGS)
@pytest.mark.parametrize("origin", [API, HTTPS_SHOP])
def test_ambiguous_spellings_are_never_passed_through(origin: str, path: str) -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(f"{origin}{path}?{REPORT_QUERY}"))
    assert route.calls == ["abort"]
    assert not reader.pending
    assert reader.failure is None


@pytest.mark.parametrize(
    "path",
    [
        # An encoded character that changes no segment is an ordinary UI read,
        # such as a Next.js chunk for a dynamic route.
        "/_next/static/chunks/pages/merchant/%5Bid%5D-0a1b.js",
        "/_next/static/chunks/x..y.js",
        "/general/v1/notifications%20",
    ],
)
def test_encoded_paths_that_change_no_segment_still_pass(path: str) -> None:
    assert not rekap_reader.rekap_data_path(path)
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(f"{HTTPS_SHOP}{path}"))
    assert route.calls == ["fetch", "fulfill"]


@pytest.mark.parametrize("header", sorted(rekap_reader.METHOD_OVERRIDE_HEADERS))
def test_method_override_header_on_a_qualified_rekap_read_is_aborted(
    header: str,
) -> None:
    # Review RRS1b finding 2: checked before read_key, so it is never queued.
    reader = _reader(HTTPS_SHOP)
    request = FakeRequest(f"{API}{SUMMARY_API}?{DAY}", headers={header: "DELETE"})
    route = _route(reader, request)
    assert route.calls == ["abort"]
    assert not reader.pending
    assert reader.budget.used == 0


def test_method_override_header_on_a_navigation_is_aborted() -> None:
    reader = _reader(HTTPS_SHOP)
    request = FakeRequest(
        f"{HTTPS_SHOP}{DASHBOARD}",
        navigation=True,
        headers={"x-http-method-override": "POST"},
    )
    route = _route(reader, request)
    assert route.calls == ["abort"]


@pytest.mark.parametrize(
    "header",
    [
        "x-http-method-override",
        "x-http-method",
        "x-method-override",
        "X-HTTP-Method-Override",
    ],
)
def test_method_override_header_on_a_ui_get_is_aborted(header: str) -> None:
    reader = _reader(HTTPS_SHOP)
    request = FakeRequest(f"{API}/general/v1/notifications", headers={header: "POST"})
    route = _route(reader, request)
    assert route.calls == ["abort"]
    assert reader.failure is None


@pytest.mark.parametrize("status", [401, 403])
def test_refused_ui_get_is_delivered_and_counted(status: int) -> None:
    # F659 resolution: a refused peripheral read must not end the comparison.
    reader = _reader(HTTPS_SHOP)
    first = _route(reader, FakeRequest(f"{API}/general/v1/notifications"), status)
    second = _route(reader, FakeRequest(f"{HTTPS_SHOP}/api/merchant"), status)
    assert first.calls == second.calls == ["fetch", "fulfill"]
    assert not first.response.read
    assert reader.failure is None
    assert reader.ui_reads_refused == 2


def test_throttled_ui_get_still_stops_the_reader() -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(f"{API}/general/v1/notifications"), 429)
    assert route.calls == ["fetch", "abort"]
    assert reader.failure == "shop_throttled"
    assert reader.ui_reads_refused == 0


@pytest.mark.parametrize("status", [401, 403])
def test_refused_navigation_still_means_session_lost(status: int) -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(
        reader, FakeRequest(f"{HTTPS_SHOP}{DASHBOARD}", navigation=True), status
    )
    assert route.calls == ["fetch", "abort"]
    assert reader.failure == "session_lost"
    assert reader.ui_reads_refused == 0


@pytest.mark.parametrize("status", [401, 403])
def test_refused_rekap_read_still_means_session_lost(status: int) -> None:
    reader = _reader(HTTPS_SHOP)
    url = f"{API}{SUMMARY_API}?{DAY}"
    key = rekap_reader.read_key(url, reader.api_origin)
    assert key is not None
    route = FakeRoute(FakeRequest(url), status)
    reader._send(route, key)  # type: ignore[arg-type]
    assert route.calls == ["fetch", "abort"]
    assert reader.failure == "session_lost"
    assert reader.ui_reads_refused == 0


def test_qualified_rekap_read_is_still_queued_and_budgeted() -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(f"{API}{SUMMARY_API}?{DAY}"))
    assert route.calls == []
    assert len(reader.pending) == 1


def test_unexpected_document_is_still_refused() -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(
        reader, FakeRequest(f"{HTTPS_SHOP}/merchant/app/profile", navigation=True)
    )
    assert route.calls == ["abort"]
    assert reader.failure == "unexpected_route"


@pytest.mark.parametrize("status", [301, 302, 307, 308])
def test_redirect_on_a_shop_ui_get_is_blocked(status: int) -> None:
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(f"{API}/general/v1/notifications"), status)
    assert route.calls == ["fetch", "abort"]
    assert reader.failure == "redirect_blocked"


def test_not_modified_shop_ui_get_is_delivered() -> None:
    # The capture also delivers a 304; the browser revalidates cached reads.
    reader = _reader(HTTPS_SHOP)
    route = _route(reader, FakeRequest(f"{API}/general/v1/notifications"), 304)
    assert route.calls == ["fetch", "fulfill"]
    assert reader.failure is None


def test_after_finish_every_request_is_aborted() -> None:
    reader = _reader(HTTPS_SHOP)
    reader.finish()
    route = _route(reader, FakeRequest(f"{API}{PRODUCTS}"))
    assert route.calls == ["abort"]


# F650: record which reader step failed, from a fixed vocabulary.
class Control:
    def __init__(self, visible: bool) -> None:
        self.visible = visible
        self.clicks = 0

    def is_visible(self, timeout: float | None = None) -> bool:
        return self.visible

    def click(self, timeout: float | None = None) -> None:
        self.clicks += 1

    def wait_for(self, timeout: float | None = None) -> None:
        if not self.visible:
            raise TimeoutError("synthetic wait timeout")

    def and_(self, other: object) -> Control:
        return self


class FakePage:
    """A dashboard whose named controls are visible unless listed as hidden."""

    def __init__(self, hidden: set[str]) -> None:
        self.hidden = hidden
        self.main_frame = "main"
        self.url = SHOP + DASHBOARD
        self.context = SimpleNamespace(
            service_workers=[],
            route=Mock(),
            route_web_socket=Mock(),
            new_page=self.new_page,
        )

    on = Mock()
    close = Mock()

    def new_page(self):
        return FakePage(self.hidden)

    def is_closed(self) -> bool:
        return False

    def goto(self, url: str, **kwargs: object) -> None:
        self.url = url

    def wait_for_timeout(self, milliseconds: float) -> None:
        pass

    def get_by_role(
        self, role: str, name: object = None, exact: bool = False
    ) -> Control:
        if isinstance(name, re.Pattern) and name.search("MASUK"):
            return Control(False)  # Not the login page.
        return Control(str(name) not in self.hidden)

    def get_by_test_id(self, test_id: str) -> Control:
        return Control(test_id not in self.hidden)

    def locator(self, selector: str) -> Control:
        return Control(False)


@pytest.fixture
def fast_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]

    def tick() -> float:
        clock[0] += 0.25
        return clock[0]

    monkeypatch.setattr(rekap_reader, "monotonic", tick)


def _snapshot_failure(hidden: set[str]) -> tuple[BrowserReader, str]:
    page = FakePage(hidden)
    reader = BrowserReader(page, SHOP, Settings())  # type: ignore[arg-type]
    reader.install()
    with pytest.raises(RekapError) as error:
        reader.snapshot(datetime.now(WIB).date())
    return reader, str(error.value)


@pytest.mark.usefixtures("fast_clock")
def test_missing_report_tile_records_its_step() -> None:
    reader, reason = _snapshot_failure({REPORT_TILE})
    assert reason == "navigation_control_missing"
    assert reader.failed_step == "report_tile"
    assert reader.failed_step in rekap_reader.FAILED_STEPS


@pytest.mark.usefixtures("fast_clock")
def test_missing_summary_read_records_its_step() -> None:
    reader, reason = _snapshot_failure(set())
    assert reason == "expected_read_missing"
    assert reader.failed_step == "summary_read"


def test_first_failed_step_is_kept_and_success_records_none() -> None:
    # A per-attempt search failure is caught and the comparison goes on; a
    # later failure must not hide the first one.
    reader = _reader()
    with reader._step("report_tile"):
        pass
    assert reader.failed_step is None
    for step in ("search_read", "detail_row"):
        with pytest.raises(RekapError), reader._step(step):
            raise RekapError("expected_read_missing")
    assert reader.failed_step == "search_read"


def test_failed_step_starts_empty_and_vocabulary_is_fixed() -> None:
    assert _reader().failed_step is None
    assert rekap_reader.FAILED_STEPS >= {
        "dashboard",
        "report_tile",
        "summary_read",
        "recap_button",
        "day_range",
        "month",
        "year",
        "month_short",
        "day",
        "range_shown",
        "detail_tab",
        "report_read",
        "search_field",
        "search_read",
        "detail_row",
        "detail_read",
    }
    assert all(re.fullmatch(r"[a-z_]+", step) for step in rekap_reader.FAILED_STEPS)


class Logger:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def bind(self, **kwargs: Any) -> Logger:
        self.events.append(kwargs)
        return self

    def info(self, *args: object, **kwargs: object) -> None:
        pass


def _shadow_with_attempt(tmp_path: Path, logger: Logger) -> ShadowRun:
    now = datetime.now(WIB)
    row = SimpleNamespace(
        status="completed",
        error_label="",
        nik=NUMBER,
        nama_pengguna="Synthetic Shopper",
        jenis_pengguna="Rumah Tangga",
        started_at=(now - timedelta(seconds=20)).isoformat(timespec="seconds"),
        finished_at=(now - timedelta(seconds=10)).isoformat(timespec="seconds"),
    )
    reporter = SimpleNamespace(rows=[row], run_dir=str(tmp_path))
    return ShadowRun(reporter, SimpleNamespace(), logger)


@pytest.mark.usefixtures("fast_clock")
def test_failed_step_reaches_the_artifact_and_the_log(tmp_path: Path) -> None:
    logger = Logger()
    shadow = _shadow_with_attempt(tmp_path, logger)
    page = FakePage({REPORT_TILE})
    session = SimpleNamespace(
        prepare_rekap_shadow=lambda: True, require_page=lambda: page
    )
    shadow.run(session, SHOP)
    raw = (tmp_path / "rekap-shadow.json").read_text(encoding="utf-8")
    payload = json.loads(raw)
    assert payload["failed_step"] == "report_tile"
    assert "navigation_control_missing" in payload["reasons"]
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    assert event["failed_step"] == "report_tile"
    assert NUMBER not in raw and "Synthetic Shopper" not in raw


def test_refused_ui_reads_reach_the_artifact_and_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused_then_missing(self: BrowserReader, day: object) -> list[object]:
        self.ui_reads_refused = 2
        raise RekapError("navigation_control_missing")

    monkeypatch.setattr(BrowserReader, "snapshot", refused_then_missing)
    logger = Logger()
    shadow = _shadow_with_attempt(tmp_path, logger)
    page = FakePage(set())
    session = SimpleNamespace(
        prepare_rekap_shadow=lambda: True, require_page=lambda: page
    )
    shadow.run(session, SHOP)
    payload = json.loads((tmp_path / "rekap-shadow.json").read_text(encoding="utf-8"))
    assert payload["ui_reads_refused"] == 2
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    assert event["ui_reads_refused"] == 2


def test_skipped_comparison_records_no_failed_step(tmp_path: Path) -> None:
    logger = Logger()
    shadow = _shadow_with_attempt(tmp_path, logger)
    shadow.skip("no_session")
    payload = json.loads((tmp_path / "rekap-shadow.json").read_text(encoding="utf-8"))
    assert payload["failed_step"] is None
    assert payload["ui_reads_refused"] == 0
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    assert event["failed_step"] is None
    assert event["ui_reads_refused"] == 0


# F651: the sale receipt route.
STRUK = f"{SHOP}/merchant/app/sale/struk"
DETAIL = f"{SHOP}/merchant/app/transaction-detail"
TRANSACTION = "00000000-0000-4000-8000-000000000001"


@pytest.mark.parametrize(
    "url,kind",
    [
        (f"{STRUK}?transactionId={TRANSACTION}", "sale_struk"),
        (f"{STRUK}?transactionId={TRANSACTION}#top", "sale_struk"),
        (f"{DETAIL}?receipt=true&transactionId={TRANSACTION}", "detail_receipt"),
        (f"{STRUK}", None),
        (f"{STRUK}?id={TRANSACTION}", None),
        (f"{STRUK}/?transactionId={TRANSACTION}", None),
        (f"{STRUK}/print?transactionId={TRANSACTION}", None),
        (f"{SHOP}/merchant/app/sale?transactionId={TRANSACTION}", None),
        (
            f"http://127.0.0.1:8124/merchant/app/sale/struk?transactionId={TRANSACTION}",
            None,
        ),
        (
            f"https://127.0.0.1:8123/merchant/app/sale/struk?transactionId={TRANSACTION}",
            None,
        ),
        (f"{DETAIL}?transactionId={TRANSACTION}", None),
    ],
)
def test_receipt_kind_accepts_the_sale_and_history_routes_only(
    url: str, kind: str | None
) -> None:
    assert rekap_run.receipt_kind(url, ("http", "127.0.0.1:8123")) == kind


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
        self.urls: tuple[str, ...] = ()
        self.main = True
        self.processor = SimpleNamespace(process_single_nik=self._process)
        self.shadow.observe_attempts(self.processor)

    def _process(self, _nik: str) -> None:
        self.shadow.pilot_submitted = True
        callbacks = dict(call.args for call in self.page.on.call_args_list)
        for url in self.urls:
            frame = self.page.main_frame if self.main else Mock()
            frame.url = url
            callbacks["framenavigated"](frame)
        self.rows.append(SimpleNamespace(status="completed", error_label=""))

    def sale(self, *urls: str, main: bool = True) -> None:
        self.urls, self.main = urls, main
        self.processor.process_single_nik("synthetic")


@pytest.fixture(autouse=True)
def no_debug(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DEBUG", "PWDEBUG", "TASKBOT_INTERACTION_DEBUG"):
        monkeypatch.delenv(name, raising=False)


def test_sale_receipt_route_counts_and_kinds_are_kept_apart() -> None:
    run = PilotHarness()
    struk = f"{STRUK}?transactionId={TRANSACTION}"
    run.sale(struk, struk)  # A router replace on the same receipt page.
    run.sale(f"{DETAIL}?receipt=true&transactionId={TRANSACTION}")
    run.sale(f"{STRUK}?id={TRANSACTION}")
    run.sale(struk, main=False)
    run.shadow._finish_pilot()
    evidence = run.shadow.pilot_evidence
    assert evidence is not None
    assert evidence["receipts"]["by_attempt"] == {"1": 2, "2": 1, "3": 0, "4": 0}
    assert evidence["receipt_attempts"] == 2
    assert evidence["receipt_kinds"] == {
        "sale_struk": {"attempts": 1, "navigations": 2},
        "detail_receipt": {"attempts": 1, "navigations": 1},
    }
    assert evidence["receipts"]["matches_confirmed"] is False  # 4 confirmed, 2 seen
    assert TRANSACTION not in json.dumps(evidence)


def test_both_receipt_kinds_together_match_the_confirmed_sales() -> None:
    run = PilotHarness()
    run.sale(f"{STRUK}?transactionId={TRANSACTION}")
    run.sale(f"{DETAIL}?receipt=true&transactionId={TRANSACTION}")
    run.shadow._finish_pilot()
    evidence = run.shadow.pilot_evidence
    assert evidence is not None
    assert evidence["receipts"]["matches_confirmed"] is True


def test_no_observer_records_empty_receipt_kinds(tmp_path: Path) -> None:
    shadow = ShadowRun(
        SimpleNamespace(rows=[], run_dir=str(tmp_path)), SimpleNamespace(), Mock()
    )
    shadow._finish_pilot()
    assert shadow.pilot_evidence is not None
    assert shadow.pilot_evidence["receipt_kinds"] == {
        "sale_struk": {"attempts": 0, "navigations": 0},
        "detail_receipt": {"attempts": 0, "navigations": 0},
    }
