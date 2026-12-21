"""RS3 after pilot 3 (DEC-074, F693): the reader records which silent abort
branch of its request guard fired, an allow-listed category of a goto error,
and the dashboard document's response facts, never a URL or a message."""

import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from playwright._impl._errors import TargetClosedError
from playwright.sync_api import Error, TimeoutError

from src.business_workflow.operator_run import rekap_reader
from src.business_workflow.operator_run.rekap_matching import WIB, RekapError
from src.business_workflow.operator_run.rekap_reader import BrowserReader
from src.business_workflow.operator_run.rekap_run import ShadowRun
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.web_automation.pages.rekap_navigation import DASHBOARD, DETAIL, REPORT

SHOP = "https://shop.example.invalid"
LOCAL = "http://127.0.0.1:8123"
API = "https://api.shop-api.test"
NUMBER = "3174000000001473"
SECRET = "https://shop.example.invalid/merchant/app?token=synthetic-secret"


@pytest.fixture(autouse=True)
def api_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """HTTPS shops read data only from the configured API origin."""
    monkeypatch.setenv(rekap_reader.API_ORIGIN_SETTING, API)


UI_READ = f"{API}/general/v1/sale/status"
REPORT_READ = (
    f"{API}/general/v3/transactions/report"
    "?startDate=2026-12-09&endDate=2026-12-09&search=&sort=latest"
)
SEARCH_READ = (
    f"{API}/general/v3/transactions/report"
    f"?startDate=2026-12-09&endDate=2026-12-09&search={NUMBER}&sort=latest"
)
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
ZERO_ABORTS = {branch: dict.fromkeys(KINDS, 0) for branch in BRANCHES}
ZERO_DOCUMENTS = {"dashboard": 0, "report": 0, "detail": 0}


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
    def __init__(
        self, url: str, *, navigation: bool = False, method: str = "GET"
    ) -> None:
        self.url = url
        self.method = method
        self.headers: dict[str, str] = {}
        self.redirected_from: object = None
        self.frame: str | SimpleNamespace = "main"
        self._navigation = navigation

    def is_navigation_request(self) -> bool:
        return self._navigation


class FakeRoute:
    def __init__(
        self,
        request: FakeRequest,
        *,
        status: int = 200,
        fetch_error: BaseException | None = None,
    ) -> None:
        self.request = request
        self.calls: list[str] = []
        self.response = FakeResponse(status)
        self.fetch_error = fetch_error

    def abort(self) -> None:
        self.calls.append("abort")

    def fetch(self, **kwargs: object) -> FakeResponse:
        self.calls.append("fetch")
        if self.fetch_error is not None:
            raise self.fetch_error
        return self.response

    def fulfill(self, **kwargs: object) -> None:
        self.calls.append("fulfill")


class GotoPage:
    """A page whose goto routes the given requests, then fails or returns."""

    main_frame = "main"

    def __init__(self) -> None:
        self.reader: BrowserReader | None = None
        self.routes: list[FakeRoute] = []
        # Routed only when the reader waits after the goto, as Playwright
        # dispatches route callbacks only during a call.
        self.late: list[FakeRoute] = []
        self.error: BaseException | None = None
        self.gotos = 0
        self.waits: list[float] = []

    def goto(self, url: str, **kwargs: object) -> None:
        self.gotos += 1
        assert self.reader is not None
        for route in self.routes:
            self.reader.route(route)  # type: ignore[arg-type]
        self.routes = []
        if self.error is not None:
            raise self.error

    def wait_for_timeout(self, timeout: float) -> None:
        self.waits.append(timeout)
        assert self.reader is not None
        for route in self.late:
            self.reader.route(route)  # type: ignore[arg-type]
        self.late = []


def _reader(shop_url: str = SHOP) -> tuple[BrowserReader, GotoPage]:
    page = GotoPage()
    reader = BrowserReader(page, shop_url, Settings())  # type: ignore[arg-type]
    page.reader = reader
    return reader, page


def _route(reader: BrowserReader, route: FakeRoute) -> FakeRoute:
    reader.route(route)  # type: ignore[arg-type]
    return route


def _document(path: str = DASHBOARD, *, method: str = "GET") -> FakeRequest:
    return FakeRequest(SHOP + path, navigation=True, method=method)


def _expect(branch: str, kind: str) -> dict[str, dict[str, int]]:
    expected = {name: dict(kinds) for name, kinds in ZERO_ABORTS.items()}
    expected[branch][kind] = 1
    return expected


# 1. Silent-abort counters, by branch and request kind.
def _silent_case(reader: BrowserReader, case: str) -> FakeRoute:
    if case == "blocked_ui_read":
        reader.blocked = True
        return _route(reader, FakeRoute(FakeRequest(UI_READ)))
    if case == "after_failure_navigation":
        reader.failure = "unexpected_route"
        return _route(reader, FakeRoute(_document()))
    if case == "non_get_navigation":
        return _route(reader, FakeRoute(_document(method="POST")))
    if case == "non_get_other":
        return _route(reader, FakeRoute(FakeRequest(UI_READ, method="POST")))
    if case == "method_override_rekap_read":
        request = FakeRequest(REPORT_READ)
        request.headers["X-HTTP-Method-Override"] = "DELETE"
        return _route(reader, FakeRoute(request))
    if case == "redirected_navigation":
        request = _document()
        request.redirected_from = object()
        return _route(reader, FakeRoute(request))
    if case == "subframe_navigation":
        request = _document()
        request.frame = SimpleNamespace(page=reader.page)
        return _route(reader, FakeRoute(request))
    if case == "subframe_ui_read":
        request = FakeRequest(UI_READ)
        request.frame = SimpleNamespace(page=reader.page)
        return _route(reader, FakeRoute(request))
    if case == "not_allowed_other":
        return _route(reader, FakeRoute(FakeRequest("https://elsewhere.invalid/x.js")))
    if case == "not_allowed_rekap_read":
        # A search read nobody expects is aborted, not queued.
        return _route(reader, FakeRoute(FakeRequest(SEARCH_READ)))
    raise AssertionError(case)


SILENT_CASES = [
    ("blocked_ui_read", "blocked", "ui_read", None),
    ("after_failure_navigation", "after_failure", "navigation", "after_failure"),
    ("non_get_navigation", "non_get", "navigation", "non_get"),
    ("non_get_other", "non_get", "other", None),
    ("method_override_rekap_read", "method_override", "rekap_read", None),
    ("redirected_navigation", "redirected", "navigation", "redirected"),
    # A child frame's navigation cannot stop the reader's own goto.
    ("subframe_navigation", "subframe", "navigation", None),
    ("subframe_ui_read", "subframe", "ui_read", None),
    ("not_allowed_other", "not_allowed", "other", None),
    ("not_allowed_rekap_read", "not_allowed", "rekap_read", None),
]


@pytest.mark.parametrize("case,branch,kind,stop", SILENT_CASES)
def test_each_silent_abort_is_counted_under_its_branch_and_kind(
    case: str, branch: str, kind: str, stop: str | None
) -> None:
    reader, _ = _reader()
    failure = "unexpected_route" if case == "after_failure_navigation" else None
    route = _silent_case(reader, case)
    # The guard's behavior is unchanged: aborted, nothing recorded as a failure.
    assert route.calls == ["abort"]
    assert reader.failure == failure
    assert reader.guard_failure_request is None
    assert reader.guard_aborts == _expect(branch, kind)
    assert reader.first_navigation_stop == stop


def test_one_request_counts_under_one_branch_in_guard_order() -> None:
    reader, _ = _reader()
    reader.blocked = True
    reader.failure = "unexpected_route"
    request = _document(method="POST")
    request.frame = "child"
    request.redirected_from = object()
    route = _route(reader, FakeRoute(request))
    assert route.calls == ["abort"]
    assert reader.guard_aborts == _expect("blocked", "navigation")


def test_guard_order_after_blocked() -> None:
    reader, _ = _reader()
    reader.failure = "unexpected_route"
    _route(reader, FakeRoute(FakeRequest(UI_READ, method="POST")))
    assert reader.guard_aborts == _expect("after_failure", "other")
    reader, _ = _reader()
    request = FakeRequest(UI_READ, method="POST")
    request.headers["X-HTTP-Method"] = "GET"
    _route(reader, FakeRoute(request))
    assert reader.guard_aborts == _expect("non_get", "other")
    reader, _ = _reader()
    request = FakeRequest(UI_READ)
    request.headers["x-method-override"] = "PUT"
    request.redirected_from = object()
    _route(reader, FakeRoute(request))
    assert reader.guard_aborts == _expect("method_override", "ui_read")
    reader, _ = _reader()
    request = FakeRequest(UI_READ)
    request.redirected_from = object()
    request.frame = "child"
    _route(reader, FakeRoute(request))
    assert reader.guard_aborts == _expect("redirected", "ui_read")


def test_passed_requests_are_not_counted() -> None:
    reader, _ = _reader()
    _route(reader, FakeRoute(FakeRequest(UI_READ)))
    _route(reader, FakeRoute(_document()))
    _route(reader, FakeRoute(FakeRequest(REPORT_READ)))
    assert reader.guard_aborts == ZERO_ABORTS
    assert reader.first_navigation_stop is None
    assert len(reader.pending) == 1


def test_refusal_seen_only_in_drain_keeps_fixed_class_and_phase() -> None:
    reader, page = _reader()
    page.error = Error("Page.goto: NS_BINDING_ABORTED")
    late = FakeRoute(_document(DASHBOARD + "?token=synthetic-secret#fragment"))
    page.late = [late]

    with pytest.raises(Error):
        reader._goto(SHOP + DASHBOARD)

    assert late.calls == ["abort"]
    assert reader.guard_aborts_by_source["reader_main_frame"] == 1
    assert reader.first_refused_navigation_class == "dashboard_variant"
    assert reader.first_refused_navigation_source == "reader_main_frame"
    assert reader.first_refused_navigation_phase == "drain"
    assert reader.intended_dashboard_seen is False


@pytest.mark.parametrize(
    "url,expected",
    [
        (SHOP + "/login?next=synthetic-secret", "shop_login_auth"),
        (SHOP + "/merchant-login?next=synthetic-secret", "shop_login_auth"),
        (SHOP + "/auth/login/", "shop_login_auth"),
        (SHOP + DASHBOARD + "/?token=synthetic-secret", "dashboard_variant"),
        (SHOP + "/merchant/app/sale/", "sale_workflow"),
        (SHOP + "/merchant/app/sale/struk?token=synthetic-secret", "sale_receipt"),
        (SHOP + REPORT + "/?mode=synthetic-secret", "report_variant"),
        (
            SHOP + DETAIL + "?receipt=true&transactionId=synthetic-secret",
            "sale_receipt",
        ),
        (SHOP + DETAIL + "?receipt=false", "detail_variant"),
        (SHOP + REPORT + "/extra", "same_origin_other"),
        (SHOP + "/login-trick", "same_origin_other"),
        (API + "/login", "api_origin"),
        ("https://elsewhere.invalid" + REPORT, "other_http_origin"),
        ("about:blank", "unclassifiable"),
        ("data:text/plain,synthetic-secret", "other_non_http"),
        ("http://[bad", "unclassifiable"),
    ],
)
def test_navigation_class_uses_exact_route_and_origin(url: str, expected: str) -> None:
    shop, api = rekap_reader.shop_origins(SHOP)
    assert rekap_reader.navigation_class(url, shop, api) == expected


def test_browser_signal_and_overlapping_origins_have_fixed_classes() -> None:
    shop, api = rekap_reader.shop_origins(LOCAL)
    assert shop == api
    assert (
        rekap_reader.navigation_class(LOCAL + "/auth", shop, api) == "shop_login_auth"
    )
    assert (
        rekap_reader.navigation_class(LOCAL + rekap_reader.REPORT_API, shop, api)
        == "api_origin"
    )
    assert (
        rekap_reader.navigation_class(LOCAL + "/unlisted", shop, api)
        == "same_origin_other"
    )
    assert (
        rekap_reader.navigation_class("about:blank", shop, api, frame_signal=True)
        == "about:blank"
    )


def test_first_popup_navigation_uses_unknown_tab_source() -> None:
    reader, _ = _reader()
    popup = FakeRequest(SHOP + DASHBOARD, navigation=True)
    popup.frame = SimpleNamespace(page=object(), parent_frame=None)
    assert _route(reader, FakeRoute(popup)).calls == ["abort"]
    assert reader.guard_aborts_by_source["unknown"] == 1
    assert reader.first_refused_navigation_source == "unknown"
    assert reader.first_refused_navigation_class == "dashboard_variant"


def test_abort_branches_and_stops_are_fixed() -> None:
    assert rekap_reader.ABORT_BRANCHES == BRANCHES
    assert rekap_reader.NAVIGATION_STOPS == frozenset(BRANCHES) | {
        "guarded_request_failed",
        "reader_tab_refused",
        "unexpected_route",
        "redirect_blocked",
        "session_lost",
        "shop_throttled",
    }


# The first navigation the reader aborts or fails, including recorded branches.
@pytest.mark.parametrize(
    "case,stop",
    [
        ("refused_document", "unexpected_route"),
        ("redirect", "redirect_blocked"),
        ("unauthorized", "session_lost"),
        ("throttled", "shop_throttled"),
        ("fetch_failed", "guarded_request_failed"),
    ],
)
def test_recorded_navigation_stops_are_named(case: str, stop: str) -> None:
    reader, _ = _reader()
    if case == "refused_document":
        route = FakeRoute(FakeRequest(f"{SHOP}/unknown", navigation=True))
    elif case == "fetch_failed":
        route = FakeRoute(_document(), fetch_error=Error("Route.fetch: hang up"))
    else:
        status = {"redirect": 302, "unauthorized": 401, "throttled": 429}[case]
        route = FakeRoute(_document(), status=status)
    _route(reader, route)
    assert reader.first_navigation_stop == stop
    assert reader.guard_failure_request == "navigation"
    # Later aborts never replace the first stop.
    _route(reader, FakeRoute(_document(method="POST")))
    assert reader.first_navigation_stop == stop
    assert reader.guard_aborts["after_failure"]["navigation"] == 1


def test_ui_read_stop_is_not_a_navigation_stop() -> None:
    reader, _ = _reader()
    _route(reader, FakeRoute(FakeRequest(UI_READ), status=302))
    assert reader.failure == "redirect_blocked"
    assert reader.first_navigation_stop is None
    _route(reader, FakeRoute(_document()))
    assert reader.first_navigation_stop == "after_failure"


def test_first_navigation_stop_is_kept() -> None:
    reader, _ = _reader()
    _route(reader, FakeRoute(_document(method="POST")))
    _route(reader, FakeRoute(FakeRequest(f"{SHOP}/unknown", navigation=True)))
    assert reader.first_navigation_stop == "non_get"
    assert reader.failure == "unexpected_route"


# 2. Goto error category: fixed patterns, never the message.
@pytest.mark.parametrize(
    "error,category,hint",
    [
        (Error(f"Page.goto: net::ERR_ABORTED at {SECRET}"), "net_aborted", False),
        (
            Error("Page.goto: net::ERR_FAILED; maybe frame was detached?"),
            "net_failed",
            True,
        ),
        (
            Error("Page.goto: net::ERR_BLOCKED_BY_CLIENT"),
            "net_blocked_by_client",
            False,
        ),
        (Error("Page.goto: net::ERR_CONNECTION_RESET"), "net_other", False),
        (Error("Page.goto: net::ERR_FAILED_X"), "net_other", False),
        (Error("Page.goto: NS_BINDING_ABORTED"), "ns_binding_aborted", False),
        (
            Error("Page.goto: NS_BINDING_ABORTED; maybe frame was detached?"),
            "ns_binding_aborted",
            True,
        ),
        (Error("Page.goto: NS_ERROR_FAILURE"), "ns_error_failure", False),
        (Error("Page.goto: NS_ERROR_ABORT"), "ns_error_abort", False),
        (Error("Page.goto: NS_ERROR_NET_RESET"), "ns_other", False),
        (Error("Page.goto: NS_ERROR_ABORTED_X"), "ns_other", False),
        (
            Error(
                f'Page.goto: Navigation to "{SECRET}" is interrupted by another'
                f' navigation to "{SECRET}&x=net::ERR_FAILED"'
            ),
            "interrupted_by_navigation",
            False,
        ),
        (Error("Page.goto: Frame was detached"), "frame_detached", False),
        (Error("Page.goto: frame has been detached"), "frame_detached", False),
        (TargetClosedError(f"Target page closed at {SECRET}"), "target_closed", False),
        (
            Error("Page.goto: Target page, context or browser has been closed"),
            "target_closed",
            False,
        ),
        (
            TimeoutError(f"Timeout 8000ms exceeded navigating to {SECRET}"),
            "timeout",
            False,
        ),
        (Error(f"Page.goto: something new at {SECRET} {NUMBER}"), "other", False),
        # Only the first line counts; the call log below it holds URLs.
        (
            Error(f"Page.goto: odd\nCall log:\n  - net::ERR_FAILED at {SECRET}"),
            "other",
            False,
        ),
        (Error("Page.goto: odd\nmaybe frame was detached?"), "other", False),
        (ValueError("net::ERR_ABORTED"), "other", False),
        (Error(""), "other", False),
        # Review RRS3: codes count only right after the `X.goto: ` prefix, so
        # a URL in the first line cannot pick a category or the hint.
        (
            Error("Page.goto: odd at https://x.invalid/NS_BINDING_ABORTED"),
            "other",
            False,
        ),
        (Error("Page.goto: odd at https://x.invalid/net::ERR_ABORTED"), "other", False),
        (
            Error("Page.goto: net::ERR_ABORTED at https://x.invalid/NS_ERROR_FAILURE"),
            "net_aborted",
            False,
        ),
        (
            Error(
                'Page.goto: Navigation to "https://x.invalid/NS_ERROR_FAILURE" is'
                ' interrupted by another navigation to "https://x.invalid/"'
            ),
            "interrupted_by_navigation",
            False,
        ),
        (
            Error(
                "Page.goto: odd at https://x.invalid/is interrupted by another navigation"
            ),
            "other",
            False,
        ),
        (
            Error("Page.goto: odd at https://x.invalid/a; maybe frame was detached?"),
            "other",
            False,
        ),
        (
            Error("Page.goto: odd at https://x.invalid/Frame was detached"),
            "other",
            False,
        ),
        (Error("Page.goto: odd at https://x.invalid/Target closed"), "other", False),
        (Error("Page.goto: Navigating frame was detached!"), "frame_detached", False),
        (Error("Frame.goto: NS_ERROR_FAILURE"), "ns_error_failure", False),
        (
            Error("NS_BINDING_ABORTED; maybe frame was detached?"),
            "ns_binding_aborted",
            True,
        ),
    ],
)
def test_goto_error_category_uses_fixed_patterns(
    error: BaseException, category: str, hint: bool
) -> None:
    assert rekap_reader.goto_error_category(error) == category
    assert rekap_reader.goto_error_detach_hint(error) is hint
    assert category in rekap_reader.GOTO_ERRORS


def test_goto_error_categories_are_fixed() -> None:
    assert rekap_reader.GOTO_ERRORS == frozenset(
        {
            "net_aborted",
            "net_failed",
            "net_blocked_by_client",
            "net_other",
            "ns_binding_aborted",
            "ns_error_failure",
            "ns_error_abort",
            "ns_other",
            "interrupted_by_navigation",
            "frame_detached",
            "target_closed",
            "timeout",
            "other",
        }
    )


def test_unreadable_error_message_is_other() -> None:
    class Unprintable(Error):
        def __str__(self) -> str:
            raise RuntimeError(NUMBER)

    error = Unprintable("x")
    assert rekap_reader.goto_error_category(error) == "other"
    assert rekap_reader.goto_error_detach_hint(error) is False


def test_dashboard_goto_failure_records_category_and_reraises() -> None:
    reader, page = _reader()
    page.error = Error(f"Page.goto: NS_BINDING_ABORTED at {SECRET}")
    with pytest.raises(Error):
        reader._open_report(datetime(2026, 12, 9).date())
    assert reader.failed_step == "dashboard"
    assert reader.goto_error_category == "ns_binding_aborted"
    assert reader.goto_error_detach_hint is False
    # The first goto error is kept.
    page.error = TimeoutError("Timeout 8000ms exceeded.")
    with pytest.raises(Error):
        reader._open_report(datetime(2026, 12, 9).date())
    assert reader.goto_error_category == "ns_binding_aborted"


def test_goto_budget_error_is_not_a_goto_error(monkeypatch: pytest.MonkeyPatch) -> None:
    reader, page = _reader()

    def exhausted(cap: int = 8000) -> int:
        raise RekapError("time_budget_exhausted")

    monkeypatch.setattr(reader.budget, "milliseconds", exhausted)
    with pytest.raises(RekapError):
        reader._open_report(datetime(2026, 12, 9).date())
    assert page.gotos == 0
    assert reader.goto_error_category is None
    assert reader.goto_error_detach_hint is None


def test_no_goto_error_leaves_category_unset() -> None:
    reader, _ = _reader()
    reader._goto(SHOP + DASHBOARD)
    assert reader.goto_error_category is None
    assert reader.goto_error_detach_hint is None


# 3. Dashboard response facts: status class and redirect, never the Location.
@pytest.mark.parametrize(
    "status,status_class,redirect",
    [
        (200, "2xx", False),
        (204, "2xx", False),
        (301, "3xx", True),
        (302, "3xx", True),
        (303, "3xx", True),
        (307, "3xx", True),
        (308, "3xx", True),
        (304, "3xx", False),
        (300, "3xx", False),
        (401, "4xx", False),
        (404, "4xx", False),
        (429, "4xx", False),
        (503, "5xx", False),
        (101, "other", False),
        (600, "other", False),
    ],
)
def test_dashboard_document_response_is_classed(
    status: int, status_class: str, redirect: bool
) -> None:
    reader, page = _reader()
    page.routes = [FakeRoute(_document(), status=status)]
    reader._goto(SHOP + DASHBOARD)
    assert reader.dashboard_status_class == status_class
    assert reader.dashboard_redirect is redirect
    assert status_class in rekap_reader.STATUS_CLASSES


def test_redirected_dashboard_goto_names_every_field() -> None:
    reader, page = _reader()
    page.routes = [FakeRoute(_document(), status=302)]
    page.error = Error("Page.goto: NS_ERROR_FAILURE")
    with pytest.raises(Error):
        reader._open_report(datetime(2026, 12, 9).date())
    assert reader.failure == "redirect_blocked"
    assert reader.first_navigation_stop == "redirect_blocked"
    assert reader.dashboard_status_class == "3xx"
    assert reader.dashboard_redirect is True
    assert reader.goto_error_category == "ns_error_failure"
    assert reader.goto_navigations == {**ZERO_DOCUMENTS, "dashboard": 1}


def test_interrupting_navigation_is_counted_by_document_kind() -> None:
    reader, page = _reader()
    page.routes = [
        FakeRoute(_document(REPORT)),
        FakeRoute(_document(DETAIL)),
        FakeRoute(_document(REPORT + "?mode=saleRecap")),
    ]
    page.error = Error("Page.goto: NS_BINDING_ABORTED")
    with pytest.raises(Error):
        reader._open_report(datetime(2026, 12, 9).date())
    assert reader.failure is None
    assert reader.first_navigation_stop is None
    assert reader.dashboard_status_class is None
    assert reader.dashboard_redirect is None
    assert reader.goto_navigations == {"dashboard": 0, "report": 2, "detail": 1}
    assert reader.goto_error_category == "ns_binding_aborted"


def test_navigation_routed_after_a_failed_goto_is_still_counted() -> None:
    # Fake shop: the interrupting navigation reaches the route only after the
    # goto raised. The reader waits briefly so the guard sees it.
    reader, page = _reader()
    page.routes = [FakeRoute(_document(), status=200)]
    page.late = [FakeRoute(_document(REPORT)), FakeRoute(_document(method="POST"))]
    page.error = Error("Page.goto: NS_BINDING_ABORTED; maybe frame was detached?")
    with pytest.raises(Error) as raised:
        reader._open_report(datetime(2026, 12, 9).date())
    assert raised.value is page.error
    assert page.waits == [rekap_reader.GOTO_DRAIN_MS]
    assert reader.goto_navigations == {"dashboard": 1, "report": 1, "detail": 0}
    assert reader.first_navigation_stop == "non_get"
    assert reader.dashboard_status_class == "2xx"
    assert not reader.in_goto


def test_drain_counts_every_request_and_sends_none_to_the_shop() -> None:
    # Review RRS3: the wait after a failed goto only counts. An allowed
    # document, a UI read or a Rekap read routed in it is aborted, never
    # fetched or queued, so nothing reaches the shop outside the budget.
    reader, page = _reader()
    page.routes = [FakeRoute(_document(), status=200)]
    late = [
        FakeRoute(_document(REPORT)),
        FakeRoute(_document(DETAIL)),
        FakeRoute(_document()),
        FakeRoute(FakeRequest(UI_READ)),
        FakeRoute(FakeRequest(SHOP + "/merchant/app/profile")),
        FakeRoute(FakeRequest(REPORT_READ)),
    ]
    silent = FakeRoute(_document(method="POST"))
    page.late = [*late, silent]
    page.error = Error("Page.goto: NS_BINDING_ABORTED; maybe frame was detached?")
    with pytest.raises(Error):
        reader._open_report(datetime(2026, 12, 9).date())
    for route in [*late, silent]:
        assert route.calls == ["abort"], route.request.url
    # Counted as before: allowed documents by kind, silent branches by kind.
    assert reader.goto_navigations == {"dashboard": 2, "report": 1, "detail": 1}
    assert reader.guard_aborts == _expect("non_get", "navigation")
    assert reader.first_navigation_stop == "non_get"
    # The goto's own dashboard document answered before the drain.
    assert reader.dashboard_status_class == "2xx"
    assert reader.failure is None
    assert reader.ui_reads_failed == 0 and reader.ui_reads_refused == 0
    assert not reader.pending
    assert reader.budget.used == 0


def test_dashboard_document_routed_only_in_the_drain_has_no_status() -> None:
    # The page's navigation started before the goto's own document was routed.
    reader, page = _reader()
    dashboard = FakeRoute(_document(), status=200)
    page.late = [dashboard]
    page.error = Error("Page.goto: NS_BINDING_ABORTED; maybe frame was detached?")
    with pytest.raises(Error):
        reader._goto(SHOP + DASHBOARD)
    assert dashboard.calls == ["abort"]
    assert reader.goto_navigations == {**ZERO_DOCUMENTS, "dashboard": 1}
    assert reader.dashboard_status_class is None
    assert reader.dashboard_redirect is None


def test_unlisted_navigation_in_the_drain_is_still_refused() -> None:
    reader, page = _reader()
    elsewhere = FakeRoute(_document("/elsewhere"))
    page.late = [elsewhere]
    page.error = Error("Page.goto: NS_BINDING_ABORTED")
    with pytest.raises(Error):
        reader._goto(SHOP + DASHBOARD)
    assert elsewhere.calls == ["abort"]
    assert reader.failure == "unexpected_route"
    assert reader.guard_failure_request == "navigation"
    assert reader.first_navigation_stop == "unexpected_route"


@pytest.mark.parametrize("wait", ["returns", "raises"])
def test_requests_after_the_drain_are_guarded_as_before(
    monkeypatch: pytest.MonkeyPatch, wait: str
) -> None:
    reader, page = _reader()
    page.error = Error("Page.goto: NS_BINDING_ABORTED")
    if wait == "raises":

        def closed(timeout: float) -> None:
            raise TargetClosedError("closed")

        monkeypatch.setattr(page, "wait_for_timeout", closed)
    with pytest.raises(Error):
        reader._goto(SHOP + DASHBOARD)
    report = _route(reader, FakeRoute(_document(REPORT)))
    ui = _route(reader, FakeRoute(FakeRequest(UI_READ)))
    assert report.calls == ["fetch", "fulfill"]
    assert ui.calls == ["fetch", "fulfill"]


def test_drain_waits_500_ms() -> None:
    # 500 ms is an allowance for real-shop latency. The fake shop's
    # interrupting navigation is routed within the first wait (RRS3 nit).
    reader, page = _reader()
    page.error = Error("Page.goto: NS_BINDING_ABORTED")
    with pytest.raises(Error):
        reader._goto(SHOP + DASHBOARD)
    assert rekap_reader.GOTO_DRAIN_MS == 500
    assert page.waits == [500]


def test_no_wait_after_a_goto_that_succeeds() -> None:
    reader, page = _reader()
    reader._goto(SHOP + DASHBOARD)
    assert page.waits == []


@pytest.mark.parametrize("failure", ["wait", "budget"])
def test_failed_wait_after_a_goto_keeps_the_goto_error(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    reader, page = _reader()
    page.error = TargetClosedError("Target page, context or browser has been closed")
    if failure == "wait":

        def closed(timeout: float) -> None:
            raise TargetClosedError("closed")

        monkeypatch.setattr(page, "wait_for_timeout", closed)
    else:
        calls = iter([8000])

        def budget(cap: int = 8000) -> int:
            try:
                return next(calls)
            except StopIteration:
                raise RekapError("time_budget_exhausted") from None

        monkeypatch.setattr(reader.budget, "milliseconds", budget)
    with pytest.raises(TargetClosedError) as raised:
        reader._goto(SHOP + DASHBOARD)
    assert raised.value is page.error
    assert reader.goto_error_category == "target_closed"
    assert page.waits == []


def test_response_facts_are_only_for_the_reader_goto() -> None:
    reader, page = _reader()
    # A dashboard document outside a goto, or a non-dashboard one inside.
    _route(reader, FakeRoute(_document(), status=304))
    page.routes = [FakeRoute(_document(REPORT), status=200)]
    reader._goto(SHOP + DASHBOARD)
    assert reader.dashboard_status_class is None
    assert reader.dashboard_redirect is None
    assert reader.goto_navigations == {**ZERO_DOCUMENTS, "report": 1}
    # A UI read during the goto is not the document.
    page.routes = [FakeRoute(FakeRequest(SHOP + DASHBOARD), status=302)]
    reader._goto(SHOP + DASHBOARD)
    assert reader.dashboard_status_class is None
    assert reader.goto_navigations == ZERO_DOCUMENTS


def test_each_goto_starts_with_fresh_response_facts() -> None:
    reader, page = _reader()
    page.routes = [FakeRoute(_document(), status=200)]
    reader._goto(SHOP + DASHBOARD)
    assert reader.dashboard_status_class == "2xx"
    assert reader.goto_navigations == {**ZERO_DOCUMENTS, "dashboard": 1}
    reader._goto(SHOP + DASHBOARD)
    assert reader.dashboard_status_class is None
    assert reader.dashboard_redirect is None
    assert reader.goto_navigations == ZERO_DOCUMENTS


def test_failed_dashboard_fetch_records_no_response() -> None:
    reader, page = _reader()
    page.routes = [FakeRoute(_document(), fetch_error=Error("Route.fetch: reset"))]
    reader._goto(SHOP + DASHBOARD)
    assert reader.failure == "guarded_request_failed"
    assert reader.first_navigation_stop == "guarded_request_failed"
    assert reader.dashboard_status_class is None
    assert reader.goto_navigations == {**ZERO_DOCUMENTS, "dashboard": 1}


def test_local_shop_dashboard_is_recognized() -> None:
    reader, page = _reader(LOCAL)
    page.routes = [
        FakeRoute(FakeRequest(LOCAL + DASHBOARD, navigation=True), status=302)
    ]
    reader._goto(LOCAL + DASHBOARD)
    assert reader.dashboard_status_class == "3xx"
    assert reader.first_navigation_stop == "redirect_blocked"


# 4. The new fields in rekap-shadow.json and the account.rekap_shadow event.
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
    url = LOCAL + DASHBOARD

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
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, snapshot: Any
) -> tuple[dict[str, Any], dict[str, Any], str]:
    monkeypatch.setattr(BrowserReader, "snapshot", snapshot)
    monkeypatch.setattr(rekap_reader, "is_login_page", lambda page: False)
    logger = Logger()
    shadow = _shadow(tmp_path, logger)
    page = Page()
    session = SimpleNamespace(
        prepare_rekap_shadow=lambda: True, require_page=lambda: page
    )
    shadow.run(session, LOCAL)
    raw = (tmp_path / "rekap-shadow.json").read_text(encoding="utf-8")
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    return json.loads(raw), event, raw + json.dumps(event, default=str)


NEW_FIELDS = (
    "guard_aborts",
    "first_navigation_stop",
    "goto_error_category",
    "goto_error_detach_hint",
    "dashboard_status_class",
    "dashboard_redirect",
    "goto_navigations",
)


def test_refused_direct_login_navigation_makes_comparison_unavailable(
    tmp_path, monkeypatch
):
    sentinel = "private-login-query"

    def snapshot(reader, _day):
        login = _route(
            reader,
            FakeRoute(FakeRequest(f"{LOCAL}/login?next={sentinel}", navigation=True)),
        )
        assert login.calls == ["abort"]
        assert reader.failure == "session_lost"
        raise RekapError(reader.failure)

    payload, event, published = _compare(tmp_path, monkeypatch, snapshot)
    for record in (payload, event):
        assert record["first_navigation_stop"] == "session_lost"
        assert record["first_refused_navigation_class"] == "shop_login_auth"
        assert record["comparison_status"] == "unavailable"
        assert "session_lost" in record["reasons"]
    assert sentinel not in published


@pytest.mark.parametrize(
    "url,category",
    [
        ("about:blank", "about:blank"),
        ("data:text/plain,private-frame-data", "other_non_http"),
    ],
)
def test_reader_frame_signal_records_local_document_before_finish(
    monkeypatch, url, category
):
    reader, page = _reader()
    frame = SimpleNamespace(url=url)
    monkeypatch.setattr(page, "main_frame", frame)

    reader._navigation_signal(frame)

    assert reader.failure == "unexpected_route"
    assert reader.guard_failure_request == "navigation"
    assert reader.first_refused_navigation_class == category
    assert reader.first_refused_navigation_source == "reader_main_frame"
    assert reader.first_refused_navigation_phase == "before_goto"
    assert reader.first_refused_reader_navigation_class == category
    assert reader.first_refused_reader_navigation_source == "reader_main_frame"
    assert reader.first_refused_reader_navigation_phase == "before_goto"


def test_frame_signal_ignores_operator_and_finished_reader(monkeypatch):
    reader, page = _reader()
    operator = SimpleNamespace(main_frame=Mock(url="about:blank"))
    frame = SimpleNamespace(url="about:blank")
    monkeypatch.setattr(page, "main_frame", frame)
    monkeypatch.setattr(reader, "operator_page", operator)

    reader._navigation_signal(operator.main_frame)
    assert reader.first_refused_navigation_class is None
    # finish() closes a reader tab; the fixture does not need a real close.
    monkeypatch.setattr(page, "close", Mock(), raising=False)
    reader.finish()
    reader._navigation_signal(frame)

    assert reader.failure is None
    assert reader.first_refused_navigation_class is None


def test_reader_refusal_is_retained_after_operator_refusal(
    tmp_path, monkeypatch, capsys
):
    from scripts.rekap_shadow_evidence import print_goto_facts

    sentinel = "private-reader-path?next=private-reader-query#private-reader-fragment"

    def snapshot(reader, _day):
        monkeypatch.setattr(reader.operator_page, "main_frame", "operator")
        operator = FakeRequest(LOCAL + "/merchant/app/sale", navigation=True)
        operator.frame = "operator"
        assert _route(reader, FakeRoute(operator)).calls == ["abort"]
        reader.in_goto = True
        refused = FakeRequest(f"{LOCAL}/login/{sentinel}", navigation=True)
        assert _route(reader, FakeRoute(refused)).calls == ["abort"]
        assert _route(
            reader, FakeRoute(FakeRequest(LOCAL + "/login", navigation=True))
        ).calls == ["abort"]
        raise RekapError("unexpected_route")

    payload, event, published = _compare(tmp_path, monkeypatch, snapshot)
    print_goto_facts(payload)
    printed = capsys.readouterr().out
    for key, value in {
        "first_refused_navigation_class": "sale_workflow",
        "first_refused_navigation_source": "operator_main_frame",
        "first_refused_navigation_phase": "before_goto",
        "first_refused_reader_navigation_class": "same_origin_other",
        "first_refused_reader_navigation_source": "reader_main_frame",
        "first_refused_reader_navigation_phase": "in_goto",
    }.items():
        assert payload[key] == event[key] == value
        assert f"{key}: {value}" in printed
    assert all(
        part not in published + printed
        for part in (
            "private-reader-path",
            "private-reader-query",
            "private-reader-fragment",
        )
    )


@pytest.mark.parametrize("field", ["class", "source", "phase"])
def test_reader_refusal_writer_rejects_private_fields(tmp_path, monkeypatch, field):
    def snapshot(reader, _day):
        reader.first_refused_reader_navigation_class = "same_origin_other"
        reader.first_refused_reader_navigation_source = "reader_main_frame"
        reader.first_refused_reader_navigation_phase = "in_goto"
        setattr(reader, f"first_refused_reader_navigation_{field}", SECRET)
        raise RekapError("unexpected_route")

    payload, event, published = _compare(tmp_path, monkeypatch, snapshot)
    for record in (payload, event):
        assert record["first_refused_reader_navigation_class"] is None
        assert record["first_refused_reader_navigation_source"] is None
        assert record["first_refused_reader_navigation_phase"] is None
    assert "synthetic-secret" not in published


def test_pilot_3_shape_names_the_interrupting_navigation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pilot 3: goto raised a plain Error and the guard recorded nothing.
    def interrupted(self: BrowserReader, day: object) -> list[object]:
        self.guard_aborts["non_get"]["navigation"] = 1
        self.first_navigation_stop = "non_get"
        self.goto_navigations["report"] = 1
        with self._step("dashboard"):
            error = Error(
                f"Page.goto: NS_BINDING_ABORTED; maybe frame was detached? {SECRET}"
            )
            self.goto_error_category = rekap_reader.goto_error_category(error)
            self.goto_error_detach_hint = rekap_reader.goto_error_detach_hint(error)
            raise error

    payload, event, text = _compare(tmp_path, monkeypatch, interrupted)
    expected = {
        "guard_aborts": _expect("non_get", "navigation"),
        "first_navigation_stop": "non_get",
        "goto_error_category": "ns_binding_aborted",
        "goto_error_detach_hint": True,
        "dashboard_status_class": None,
        "dashboard_redirect": None,
        "goto_navigations": {**ZERO_DOCUMENTS, "report": 1},
    }
    for key, value in expected.items():
        assert payload[key] == value, key
        assert event[key] == value, key
    assert payload["failed_step"] == "dashboard"
    assert payload["step_failure_class"] == "Error"
    assert payload["guard_failure_request"] is None
    assert "NS_BINDING" not in text and "synthetic-secret" not in text
    assert "maybe frame" not in text and NUMBER not in text


def test_redirect_response_facts_reach_the_artifact_and_the_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def redirected(self: BrowserReader, day: object) -> list[object]:
        self.dashboard_status_class = "3xx"
        self.dashboard_redirect = True
        self.goto_navigations["dashboard"] = 1
        raise RekapError("navigation_control_missing")

    payload, event, _ = _compare(tmp_path, monkeypatch, redirected)
    for record in (payload, event):
        assert record["dashboard_status_class"] == "3xx"
        assert record["dashboard_redirect"] is True
        assert record["goto_navigations"] == {**ZERO_DOCUMENTS, "dashboard": 1}


def test_aborts_after_the_reader_finishes_are_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def ok(self: BrowserReader, day: object) -> list[object]:
        raise RekapError("navigation_control_missing")

    original = BrowserReader.finish

    def finish(self: BrowserReader) -> None:
        original(self)
        # On the loopback shop, the API origin is the shop origin.
        late = FakeRequest(LOCAL + "/general/v1/sale/status")
        self.route(FakeRoute(late))  # type: ignore[arg-type]

    monkeypatch.setattr(BrowserReader, "finish", finish)
    payload, event, _ = _compare(tmp_path, monkeypatch, ok)
    assert payload["guard_aborts"] == _expect("blocked", "ui_read")
    assert event["guard_aborts"] == _expect("blocked", "ui_read")


def test_new_values_outside_the_allowlists_are_not_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def tampered(self: BrowserReader, day: object) -> list[object]:
        self.guard_aborts[SECRET] = {"navigation": 1}  # type: ignore[index]
        self.guard_aborts["non_get"][SECRET] = 1  # type: ignore[index]
        self.guard_aborts["non_get"]["navigation"] = True  # bool is an int to mypy
        self.guard_aborts["subframe"]["other"] = -1
        self.guard_aborts["redirected"] = SECRET  # type: ignore[assignment]
        self.first_navigation_stop = SECRET  # type: ignore[assignment]
        self.goto_error_category = f"Page.goto: {SECRET}"  # type: ignore[assignment]
        self.goto_error_detach_hint = SECRET  # type: ignore[assignment]
        self.dashboard_status_class = SECRET  # type: ignore[assignment]
        self.dashboard_redirect = 1  # type: ignore[assignment]
        self.goto_navigations[SECRET] = 1  # type: ignore[index]
        self.goto_navigations["report"] = 2.5  # type: ignore[assignment]
        self.guard_aborts_by_source[SECRET] = 1  # type: ignore[index]
        self.guard_aborts_by_source["operator_main_frame"] = True
        self.guard_aborts_by_source["reader_main_frame"] = -1
        self.first_refused_navigation_class = SECRET  # type: ignore[assignment]
        self.first_refused_navigation_source = SECRET  # type: ignore[assignment]
        self.first_refused_navigation_phase = SECRET  # type: ignore[assignment]
        self.intended_dashboard_seen = SECRET  # type: ignore[assignment]
        self.intended_dashboard_status_class = SECRET  # type: ignore[assignment]
        raise RekapError("navigation_control_missing")

    payload, event, text = _compare(tmp_path, monkeypatch, tampered)
    for record in (payload, event):
        assert record["guard_aborts"] == ZERO_ABORTS
        assert record["first_navigation_stop"] is None
        assert record["goto_error_category"] is None
        assert record["goto_error_detach_hint"] is None
        assert record["dashboard_status_class"] is None
        assert record["dashboard_redirect"] is None
        assert record["goto_navigations"] == ZERO_DOCUMENTS
        assert record["guard_aborts_by_source"] == dict.fromkeys(
            rekap_reader.REQUEST_SOURCES, 0
        )
        assert record["first_refused_navigation_class"] is None
        assert record["first_refused_navigation_source"] is None
        assert record["first_refused_navigation_phase"] is None
        assert record["intended_dashboard_seen"] is False
        assert record["intended_dashboard_status_class"] is None
    assert "synthetic-secret" not in text and "Page.goto" not in text


@pytest.mark.parametrize("key", ["class", "source", "phase"])
def test_writer_checks_each_refusal_value_even_when_others_are_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    def tampered(reader: BrowserReader, day: object) -> list[object]:
        reader.first_refused_navigation_class = "same_origin_other"
        reader.first_refused_navigation_source = "reader_main_frame"
        reader.first_refused_navigation_phase = "in_goto"
        setattr(reader, f"first_refused_navigation_{key}", SECRET)
        reader.intended_dashboard_seen = True
        reader.intended_dashboard_status_class = SECRET  # type: ignore[assignment]
        raise RekapError("navigation_control_missing")

    payload, event, text = _compare(tmp_path, monkeypatch, tampered)
    for record in (payload, event):
        assert record["first_refused_navigation_class"] is None
        assert record["first_refused_navigation_source"] is None
        assert record["first_refused_navigation_phase"] is None
        assert record["intended_dashboard_seen"] is True
        assert record["intended_dashboard_status_class"] is None
    assert "synthetic-secret" not in text


def test_unreadable_reader_fields_do_not_stop_the_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(self: BrowserReader, day: object) -> list[object]:
        self.guard_aborts = None  # type: ignore[assignment]
        self.goto_navigations = [SECRET]  # type: ignore[assignment]
        raise RekapError("navigation_control_missing")

    payload, _, text = _compare(tmp_path, monkeypatch, broken)
    assert payload["guard_aborts"] == ZERO_ABORTS
    assert payload["goto_navigations"] == ZERO_DOCUMENTS
    assert "navigation_control_missing" in payload["reasons"]
    assert "synthetic-secret" not in text


def test_skipped_comparison_records_empty_rs3_fields(tmp_path: Path) -> None:
    logger = Logger()
    shadow = _shadow(tmp_path, logger)
    shadow.skip("no_session")
    payload = json.loads((tmp_path / "rekap-shadow.json").read_text(encoding="utf-8"))
    (event,) = [e for e in logger.events if e.get("event") == "account.rekap_shadow"]
    for record in (payload, event):
        assert record["guard_aborts"] == ZERO_ABORTS
        assert record["goto_navigations"] == ZERO_DOCUMENTS
        for key in NEW_FIELDS:
            if key not in {"guard_aborts", "goto_navigations"}:
                assert record[key] is None, key


def test_real_guard_counts_reach_the_artifact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Counted by the reader's own route, not set by hand.
    def routed(self: BrowserReader, day: object) -> list[object]:
        self.route(FakeRoute(_document(method="POST")))  # type: ignore[arg-type]
        self.route(FakeRoute(FakeRequest("https://elsewhere.invalid/x")))  # type: ignore[arg-type]
        raise RekapError("navigation_control_missing")

    payload, event, text = _compare(tmp_path, monkeypatch, routed)
    expected = _expect("non_get", "navigation")
    expected["not_allowed"]["other"] = 1
    assert payload["guard_aborts"] == expected
    assert event["guard_aborts"] == expected
    assert payload["first_navigation_stop"] == "non_get"
    assert "elsewhere" not in text and "merchant" not in text
