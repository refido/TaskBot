"""Read the shop UI's Rekap requests under a temporary, fail-closed guard."""

import re
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import date
from os import getenv
from time import monotonic
from typing import Literal, NamedTuple, get_args
from urllib.parse import parse_qs, parse_qsl, unquote, urljoin, urlsplit

from playwright.sync_api import (
    APIResponse,
    Error,
    Frame,
    Locator,
    Page,
    Request,
    Route,
    WebSocketRoute,
)
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from src.business_workflow.operator_run.rekap_matching import (
    RekapError,
    RekapRow,
    SaleNotSelectable,
    complete,
    report,
)
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.shared.transaction_outcome import SALE_PAGE_PATH, SALE_RECEIPT_PATH
from src.web_automation.browser_session.session_state import is_login_page
from src.web_automation.pages.rekap_navigation import (
    DASHBOARD,
    DETAIL,
    DETAIL_TAB,
    REPORT,
    REPORT_TILE,
    is_report_route,
)

REPORT_API = "/general/v3/transactions/report"
SUMMARY_API = "/general/transactions/v1/summary"
DETAIL_API = "/general/v1/transactions"
# The shop serves its data API from a host of its own. Rekap reads data only from
# this exact HTTPS origin, which the operator configures; the code names no host.
API_ORIGIN_SETTING = "TASKBOT_REKAP_API_ORIGIN"
# One canonical form only: lowercase DNS labels, at least two, an alphabetic
# top-level label and an optional non-default port. No userinfo, path, query,
# fragment, trailing dot, IP literal or surrounding whitespace.
_API_ORIGIN = re.compile(
    r"https://(?P<host>(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63})"
    r"(?::(?P<port>[1-9][0-9]{0,4}))?"
)
# Documentation, invalid and local-only names (RFC 2606, RFC 6761) never serve
# the live shop, so a copied placeholder is refused. `.test` stays usable for
# synthetic tests.
_PLACEHOLDER_NAMES = frozenset({"example.com", "example.net", "example.org"})
_PLACEHOLDER_SUFFIXES = (
    ".example",
    ".invalid",
    ".localhost",
    ".example.com",
    ".example.net",
    ".example.org",
)
DATA_PATHS = {REPORT_API, SUMMARY_API, DETAIL_API}
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
FULL_MONTHS = [
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
]
SHORT_MONTHS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
]
# The reader step that failed first, recorded as the run-level `failed_step` in
# rekap-shadow.json and the account.rekap_shadow log event (F650). Fixed codes
# only, never page text.
Step = Literal[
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
    "reread_wait",
]
FAILED_STEPS: frozenset[str] = frozenset(get_args(Step))
# The class of the exception that ended a comparison (F670), from a fixed
# allowlist. Never the message, a URL or page text.
FailureClass = Literal["TimeoutError", "TargetClosedError", "Error", "other"]
FAILURE_CLASS_NAMES: tuple[FailureClass, ...] = get_args(FailureClass)
FAILURE_CLASSES: frozenset[str] = frozenset(FAILURE_CLASS_NAMES)
# The kind of request that set BrowserReader.failure (review RRS2). Fixed
# values only, never a URL.
GuardRequest = Literal["navigation", "ui_read", "rekap_read", "other"]
GUARD_REQUEST_NAMES: tuple[GuardRequest, ...] = get_args(GuardRequest)
GUARD_REQUESTS: frozenset[str] = frozenset(GUARD_REQUEST_NAMES)
# The codes BrowserReader.failure can take. Only these become run reasons.
ReaderFailure = Literal[
    "guarded_request_failed",
    "reader_tab_refused",
    "unexpected_route",
    "redirect_blocked",
    "session_lost",
    "shop_throttled",
]
READER_FAILURES: frozenset[str] = frozenset(get_args(ReaderFailure))
# A stray page or a request lost in the browser, after which `restart` may open a blank
# tab. Every other failure is the shop's own refusal and stays final.
RESTARTABLE_FAILURES: frozenset[ReaderFailure | None] = frozenset(
    {None, "unexpected_route", "guarded_request_failed"}
)
# The guard branches that abort a request without setting `failure`
# (DEC-074, F693), in the order the guard tests them. Fixed keys only.
AbortBranch = Literal[
    "blocked",
    "after_failure",
    "non_get",
    "method_override",
    "redirected",
    "subframe",
    "not_allowed",
]
ABORT_BRANCHES: tuple[AbortBranch, ...] = get_args(AbortBranch)
# How the first main-frame navigation the guard did not let through ended: a
# silent abort branch, or the failure code it set.
NavigationStop = AbortBranch | ReaderFailure
NAVIGATION_STOPS: frozenset[str] = frozenset(ABORT_BRANCHES) | READER_FAILURES
# An allow-listed category of a goto error message (DEC-074), never the
# message. Chromium names network errors `net::ERR_*`; Firefox, which TaskBot
# drives, names them `NS_ERROR_*` or `NS_BINDING_*`.
GotoError = Literal[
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
]
GOTO_ERRORS: frozenset[str] = frozenset(get_args(GotoError))
# Playwright starts a goto error with the API name, as in `Page.goto: `.
GOTO_PREFIX = re.compile(r"^[A-Za-z]+\.goto: ")
# Tried in order, each anchored at the start of the first line after that
# prefix. The call log below the first line holds URLs, and so can the rest of
# the first line (`... at <url>`, the interruption text), so a code counts
# only where Playwright puts it (review RRS3).
GOTO_PATTERNS: tuple[tuple[re.Pattern[str], GotoError], ...] = (
    (
        re.compile(r'Navigation to ".*" is interrupted by another navigation to "'),
        "interrupted_by_navigation",
    ),
    (re.compile(r"net::ERR_ABORTED\b"), "net_aborted"),
    (re.compile(r"net::ERR_FAILED\b"), "net_failed"),
    (re.compile(r"net::ERR_BLOCKED_BY_CLIENT\b"), "net_blocked_by_client"),
    (re.compile(r"net::ERR_[A-Z0-9_]+"), "net_other"),
    (re.compile(r"NS_BINDING_ABORTED\b"), "ns_binding_aborted"),
    (re.compile(r"NS_ERROR_FAILURE\b"), "ns_error_failure"),
    (re.compile(r"NS_ERROR_ABORT\b"), "ns_error_abort"),
    (re.compile(r"NS_(?:ERROR|BINDING)_[A-Z0-9_]+"), "ns_other"),
    (
        re.compile(r"(?:Navigating )?[Ff]rame (?:was|has been) detached\b"),
        "frame_detached",
    ),
    (
        re.compile(r"Target (?:page, context or browser )?(?:has been |is )?closed\b"),
        "target_closed",
    ),
)
# Playwright adds this to a navigation error when the browser cancelled the
# frame's pending document request (frames.js `requestFailed`), right after
# the browser's error code.
DETACH_HINT = "; maybe frame was detached?"
DETACH_HINT_PATTERN = re.compile(
    r"(?:net::ERR|NS_(?:ERROR|BINDING))_[A-Z0-9_]+" + re.escape(DETACH_HINT)
)
# The status class of the reader's dashboard document response.
StatusClass = Literal["2xx", "3xx", "4xx", "5xx", "other"]
STATUS_CLASSES: frozenset[str] = frozenset(get_args(StatusClass))
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
RequestSource = Literal[
    "operator_main_frame",
    "operator_subframe",
    "reader_main_frame",
    "reader_subframe",
    "unknown",
]
REQUEST_SOURCES: tuple[RequestSource, ...] = get_args(RequestSource)
NavigationPhase = Literal["before_goto", "in_goto", "drain"]
NAVIGATION_PHASES: frozenset[str] = frozenset(get_args(NavigationPhase))
NavigationClass = Literal[
    "shop_login_auth",
    "dashboard_variant",
    "sale_workflow",
    "sale_receipt",
    "report_variant",
    "detail_variant",
    "same_origin_other",
    "api_origin",
    "other_http_origin",
    "about:blank",
    "other_non_http",
    "unclassifiable",
]
NAVIGATION_CLASSES: frozenset[str] = frozenset(get_args(NavigationClass))
SHOP_LOGIN_PATHS = frozenset(
    {"/login", "/auth", "/auth/login", "/merchant/login", "/merchant-login"}
)
MAIN_FRAME_SOURCES = frozenset({"operator_main_frame", "reader_main_frame"})
REFUSED_NAVIGATION_SOURCES = MAIN_FRAME_SOURCES | {"unknown"}
# The allowed documents a navigation during the reader's goto went to.
DocumentKind = Literal["dashboard", "report", "detail"]
DOCUMENT_KINDS: tuple[DocumentKind, ...] = get_args(DocumentKind)
# How long a failed goto waits before it re-raises. Sync Playwright runs route
# callbacks only during a call, so a navigation that interrupted the goto
# reaches the guard, and is counted, only if the reader waits (RS3 fake shop).
# The guard aborts everything routed in that wait. The fake shop needs one
# pump; 500 ms is an allowance for real-shop latency (review RRS3).
GOTO_DRAIN_MS = 500


def failure_class(error: BaseException) -> FailureClass:
    """Name a Playwright exception by its class; anything else is ``other``.

    Playwright does not export ``TargetClosedError`` publicly, so it is matched
    by class name, and only inside Playwright's own ``Error`` (review RRS2).
    """
    if not isinstance(error, Error):
        return "other"
    if any(cls.__name__ == "TargetClosedError" for cls in type(error).__mro__):
        return "TargetClosedError"
    if isinstance(error, PlaywrightTimeoutError):
        return "TimeoutError"
    return "Error"


def _first_line(error: BaseException) -> str:
    """The message's first line, without Playwright's `X.goto: ` prefix."""
    try:
        line = str(error).split("\n", 1)[0]
    except Exception:  # noqa: BLE001 - an unprintable message has no category.
        return ""
    return GOTO_PREFIX.sub("", line, count=1)


def goto_error_category(error: BaseException) -> GotoError:
    """Name a goto error by fixed patterns; anything unmatched is ``other``.

    Only a Playwright ``Error`` is read, and only the first line of its
    message. The result is a fixed code, never message text.
    """
    if not isinstance(error, Error):
        return "other"
    kind = failure_class(error)
    if kind == "TimeoutError":
        return "timeout"
    if kind == "TargetClosedError":
        return "target_closed"
    line = _first_line(error)
    for pattern, category in GOTO_PATTERNS:
        if pattern.match(line):
            return category
    return "other"


def goto_error_detach_hint(error: BaseException) -> bool:
    """Whether Playwright marked the goto error as a cancelled pending document."""
    return isinstance(error, Error) and bool(
        DETACH_HINT_PATTERN.match(_first_line(error))
    )


def status_class(status: int) -> StatusClass:
    classes: dict[int, StatusClass] = {2: "2xx", 3: "3xx", 4: "4xx", 5: "5xx"}
    return classes.get(status // 100, "other") if status >= 0 else "other"


DAY_RANGE = re.compile(
    r"^[0-9]{1,2} [A-Za-z]{3} [0-9]{4}\s*[-–]\s*[0-9]{1,2} [A-Za-z]{3} [0-9]{4}$"
)


class ReadKey(NamedTuple):
    path: str
    start: date
    end: date
    selector: str = ""


# Headers some backends read as the real method of a GET (review RRS1).
METHOD_OVERRIDE_HEADERS = frozenset(
    {"x-http-method-override", "x-http-method", "x-method-override"}
)


# Report and summary have no sub-resources the UI reads, so a path below them
# is still a Rekap read. The detail path has real UI reads below it: the
# dashboard's /manual/status and the detail page's /<id> (review RRS1).
SLASH_PREFIXED = frozenset({REPORT_API, SUMMARY_API})


def _without_parameters(path: str) -> str:
    """Drop ``;`` path parameters from every segment."""
    return "/".join(segment.split(";", 1)[0] for segment in path.split("/"))


DECODE_ROUNDS = 4
DOT_SEGMENTS = frozenset({".", ".."})


def _decoded(path: str) -> str:
    for _ in range(DECODE_ROUNDS):
        once = unquote(path)
        if once == path:
            break
        path = once
    return path


def _normalized(path: str) -> str:
    decoded = _decoded(_without_parameters(path))
    collapsed = re.sub(r"/+", "/", _without_parameters(decoded)).rstrip("/")
    return collapsed.lower()


def _ambiguous(path: str) -> bool:
    """Whether a server could read the path differently from ``_normalized``.

    A ``%`` left after the decode rounds, a ``.`` or ``..`` segment after
    decoding, or an encoded ``/`` or ``;`` (one that adds a segment or a path
    parameter) cannot be settled here, so such a path fails closed (review
    RRS1b). Decoding only adds characters, so a count that grew was encoded.
    """
    decoded = _decoded(path)
    if "%" in decoded:
        return True
    if any(decoded.count(mark) != path.count(mark) for mark in "/;"):
        return True
    segments = decoded.split("/") + _without_parameters(decoded).split("/")
    return not DOT_SEGMENTS.isdisjoint(segments)


def _matches(normal: str) -> bool:
    return any(
        normal == data
        or normal.startswith(data + ".")
        or normal.endswith(data)
        or (data in SLASH_PREFIXED and normal.startswith(data + "/"))
        for data in DATA_PATHS
    )


def rekap_data_path(path: str) -> bool:
    """Whether a request path may reach a Rekap data endpoint in any spelling.

    ``;`` path parameters are dropped from every segment before and after
    percent-decoding, which repeats until stable. Repeated slashes collapse and
    case is ignored. The path then counts when it equals a data path, continues
    one with ``.``, ends with one (any prefix), or, for the report and summary
    paths only, continues one with ``/``. A path ``_ambiguous`` flags also
    counts. Such a request is a qualified, budgeted read or it is aborted; it
    never passes as a UI read.
    """
    return _ambiguous(path) or _matches(_normalized(path))


def read_key(url: str, api_origin: tuple[str, str]) -> ReadKey | None:
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc) != api_origin or parsed.path not in DATA_PATHS:
        return None
    if parsed.fragment:
        return None
    pairs = parse_qsl(parsed.query, keep_blank_values=True)
    params = dict(pairs)
    expected = {"startDate", "endDate"}
    if parsed.path == REPORT_API:
        expected.update(("search", "sort"))
    elif parsed.path == DETAIL_API:
        expected.add("customerReportId")
    if len(pairs) != len(expected) or params.keys() != expected:
        return None
    start = params["startDate"]
    end = params["endDate"]
    if not ISO_DATE.fullmatch(start) or not ISO_DATE.fullmatch(end):
        return None
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError:
        return None
    if first > last:
        return None
    selector = ""
    if parsed.path == REPORT_API:
        selector = params["search"]
        if params["sort"] != "latest" or (
            selector and not re.fullmatch(r"[0-9]{16}", selector)
        ):
            return None
    elif parsed.path == DETAIL_API:
        selector = params["customerReportId"]
        if not re.fullmatch(r"[A-Za-z0-9+/=_-]{88}", selector):
            return None
    return ReadKey(parsed.path, first, last, selector)


def leave_unconnected(socket: WebSocketRoute) -> None:
    """Keep a socket away from the server without blocking the operator thread.

    Calling ``close()`` inside a ``route_web_socket`` handler on a socket that was
    never connected blocks sync Playwright indefinitely. Not connecting is enough.
    """
    del socket


class Budget:
    def __init__(self, settings: Settings) -> None:
        self.deadline = monotonic() + settings.seconds
        self.cap = settings.requests
        self.interval = settings.interval_ms / 1000
        self.used = 0
        self.next_request = 0.0

    def milliseconds(self, cap: int = 8000) -> int:
        remaining = int((self.deadline - monotonic()) * 1000)
        if remaining <= 0:
            raise RekapError("time_budget_exhausted")
        return min(cap, remaining)

    def consume(self) -> None:
        if self.used >= self.cap:
            raise RekapError("request_budget_exhausted")
        self.used += 1
        self.next_request = monotonic() + self.interval


def configured_api_origin() -> tuple[str, str]:
    """The shop's data-API origin from `TASKBOT_REKAP_API_ORIGIN`.

    Raises `RekapError("unsupported_origin")` when the value is missing, is not
    one exact HTTPS origin in canonical form, or names a placeholder domain. The
    error never carries the value.
    """
    match = _API_ORIGIN.fullmatch(getenv(API_ORIGIN_SETTING, ""))
    if match is None:
        raise RekapError("unsupported_origin")
    host, port = match["host"], match["port"]
    if (
        len(host) > 253
        or "xn--" in host
        or host in _PLACEHOLDER_NAMES
        or host.endswith(_PLACEHOLDER_SUFFIXES)
        or (port is not None and (int(port) > 65535 or port == "443"))
    ):
        raise RekapError("unsupported_origin")
    return "https", host if port is None else f"{host}:{port}"


def _shop_origin(shop_url: str) -> tuple[tuple[str, str], bool]:
    parsed = urlsplit(shop_url)
    local = parsed.scheme == "http" and parsed.hostname == "127.0.0.1"
    if parsed.username or not (local or parsed.scheme == "https"):
        raise RekapError("unsupported_origin")
    return (parsed.scheme, parsed.netloc), local


def shop_origin(shop_url: str) -> tuple[str, str]:
    """The shop's own origin. Needs no data-API configuration."""
    return _shop_origin(shop_url)[0]


def shop_origins(shop_url: str) -> tuple[tuple[str, str], tuple[str, str]]:
    """The shop origin and the only origin data is read from.

    The loopback dummy shop serves both itself. Any HTTPS shop needs
    `TASKBOT_REKAP_API_ORIGIN`; without a valid value this fails closed before
    any request.
    """
    origin, local = _shop_origin(shop_url)
    return origin, origin if local else configured_api_origin()


def navigation_class(
    url: str, shop: tuple[str, str], api: tuple[str, str], *, frame_signal: bool = False
) -> NavigationClass:
    """Classify a destination without retaining any of its components."""
    try:
        parsed = urlsplit(url)
        if (
            not parsed.scheme
            or parsed.username is not None
            or parsed.password is not None
        ):
            return "unclassifiable"
        if parsed.scheme not in {"http", "https"}:
            if url == "about:blank":
                return "about:blank" if frame_signal else "unclassifiable"
            return "other_non_http"
        if not parsed.hostname:
            return "unclassifiable"
    except ValueError:
        return "unclassifiable"
    origin = (parsed.scheme, parsed.netloc)
    # The loopback fixture serves both origins. Shop routes win there.
    if origin != shop:
        return "api_origin" if origin == api else "other_http_origin"
    path = parsed.path.removesuffix("/")
    if path in SHOP_LOGIN_PATHS:
        return "shop_login_auth"
    if path == SALE_RECEIPT_PATH:
        return "sale_receipt"
    if path == SALE_PAGE_PATH:
        return "sale_workflow"
    if path == DETAIL:
        query = parse_qs(parsed.query, keep_blank_values=True)
        if query.get("receipt") == ["true"] and "transactionId" in query:
            return "sale_receipt"
        return "detail_variant"
    if path == REPORT:
        return "report_variant"
    if path == DASHBOARD:
        return "dashboard_variant"
    if origin == api and path in DATA_PATHS:
        return "api_origin"
    return "same_origin_other"


class BrowserReader:
    def __init__(self, page: Page, shop_url: str, settings: Settings) -> None:
        self.origin, self.api_origin = shop_origins(shop_url)
        self.page = page
        self.operator_page: Page | None = None
        self.budget = Budget(settings)
        self.pending: deque[tuple[ReadKey, Route]] = deque()
        self.expecting: ReadKey | None = None
        self.seen: deque[tuple[ReadKey, object]] = deque(maxlen=12)
        self.failure: ReaderFailure | None = None
        # The failure that `restart` cleared, kept for the run's evidence.
        self.restarted_after: ReaderFailure | None = None
        # Time with at least one request in flight (`_sending`).
        self.sends = 0
        self.send_started = 0.0
        self.send_seconds = 0.0
        self.on_recap = False
        self.current_day: date | None = None
        self.blocked = False
        self.failed_step: Step | None = None
        # UI reads answered 401 or 403 and delivered to the page (F659).
        self.ui_reads_refused = 0
        # UI reads whose fetch or delivery failed, e.g. when a navigation
        # cancelled them; each was ended alone (F670).
        self.ui_reads_failed = 0
        # The same reads by exception class (review RRS2).
        self.ui_reads_failed_by_class: dict[FailureClass, int] = dict.fromkeys(
            FAILURE_CLASS_NAMES, 0
        )
        # The class of the first exception that stopped the guard (F670).
        self.failure_class: FailureClass | None = None
        # The kind of request that set `failure` (review RRS2).
        self.guard_failure_request: GuardRequest | None = None
        # Requests the guard aborted without setting `failure`, by branch and
        # kind (DEC-074, F693).
        self.guard_aborts: dict[AbortBranch, dict[GuardRequest, int]] = {
            branch: dict.fromkeys(GUARD_REQUEST_NAMES, 0) for branch in ABORT_BRANCHES
        }
        # How the first main-frame navigation the guard stopped was stopped.
        self.first_navigation_stop: NavigationStop | None = None
        self.guard_aborts_by_source: dict[RequestSource, int] = dict.fromkeys(
            REQUEST_SOURCES, 0
        )
        self.first_refused_navigation_class: NavigationClass | None = None
        self.first_refused_navigation_source: RequestSource | None = None
        self.first_refused_navigation_phase: NavigationPhase | None = None
        self.first_refused_reader_navigation_class: NavigationClass | None = None
        self.first_refused_reader_navigation_source: RequestSource | None = None
        self.first_refused_reader_navigation_phase: NavigationPhase | None = None
        self.intended_dashboard_seen = False
        self.intended_dashboard_status_class: StatusClass | None = None
        self._goto_is_dashboard = False
        # The category of the first goto error, and Playwright's detach hint.
        self.goto_error_category: GotoError | None = None
        self.goto_error_detach_hint: bool | None = None
        # The last reader goto: its dashboard document's response, if one
        # came through `_send`, and the allowed documents sent while it ran.
        self.dashboard_status_class: StatusClass | None = None
        self.dashboard_redirect: bool | None = None
        self.goto_navigations: dict[DocumentKind, int] = dict.fromkeys(
            DOCUMENT_KINDS, 0
        )
        self.in_goto = False
        # A used tab would not close; the context teardown closes what is left.
        self.tab_close_failed = False
        # Set during the wait after a failed goto: the guard counts each
        # request as usual, then aborts it; nothing reaches the shop (RRS3).
        self.draining = False

    @contextmanager
    def _step(self, name: Step) -> Iterator[None]:
        """Name the first step whose control or expected read was missing."""
        try:
            yield
        except Exception:
            if self.failed_step is None:
                self.failed_step = name
            raise

    def install(self) -> None:
        if self.page.is_closed() or is_login_page(self.page):
            raise RekapError("session_lost")
        if self.page.context.service_workers:
            raise RekapError("unsafe_browser_context")
        context = self.page.context
        self.operator_page = self.page
        context.route("**/*", self.route)
        context.route_web_socket("**/*", leave_unconnected)
        try:
            self.page = context.new_page()
        except Exception:  # noqa: BLE001 - a failed tab creation is unavailable.
            raise RekapError("reader_tab_open_failed") from None
        self.page.on("framenavigated", self._navigation_signal)

    def document_allowed(self, url: str) -> bool:
        parsed = urlsplit(url)
        if (parsed.scheme, parsed.netloc) != self.origin:
            return False
        return (
            is_report_route(url, self.origin)
            or parsed.path == DETAIL
            or (parsed.path == DASHBOARD and not parsed.query and not parsed.fragment)
        )

    def ui_read(self, url: str) -> bool:
        """Whether a GET is one the shop UI makes for itself (F650).

        Before it shows the report tile, the dashboard reads the profile,
        notifications, products and the manual-transaction status; the report
        page reads the merchant. Like the owner's capture, such GETs on the shop
        and API origins pass unread and outside the request budget. A Rekap data
        path is never one of them: it is a queued read or it stays blocked.
        """
        parsed = urlsplit(url)
        if rekap_data_path(parsed.path):
            return False
        return (parsed.scheme, parsed.netloc) in {self.origin, self.api_origin}

    def route(self, route: Route) -> None:
        """Only enqueue Rekap reads here. The UI wait loop issues them serially."""
        try:
            self._route(route)
        except Exception as error:  # noqa: BLE001 - Playwright prints uncaught callback errors.
            self._guard_failed(route, error)
            self._refuse(route, "guarded_request_failed")

    def _guard_failed(self, route: Route, error: Exception) -> None:
        if self.failure is None and self._source(route.request) == "reader_main_frame":
            self.failure = "guarded_request_failed"
            self.failure_class = failure_class(error)
            self.guard_failure_request = self._request_kind(route)
            self._navigation_stopped(route, "guarded_request_failed")

    def _source(self, request: Request) -> RequestSource:
        try:
            frame = request.frame
            if self.page is not self.operator_page and frame == self.page.main_frame:
                return "reader_main_frame"
            if (
                self.operator_page is not None
                and frame == self.operator_page.main_frame
            ):
                return "operator_main_frame"
            if self.operator_page is not None and frame.page == self.operator_page:
                return "operator_subframe"
            if self.page is not self.operator_page and frame.page == self.page:
                return "reader_subframe"
        except Exception:  # noqa: BLE001 - ownership can disappear during navigation.
            # A popup's first request may arrive before Firefox exposes its frame.
            return "unknown"
        return "unknown"

    def _main_frame_navigation(self, route: Route) -> bool:
        try:
            request = route.request
            return bool(
                request.is_navigation_request()
                and self._source(request) == "reader_main_frame"
            )
        except Exception:  # noqa: BLE001 - an unreadable request is not one.
            return False

    def _navigation_stopped(self, route: Route, stop: NavigationStop) -> None:
        """Keep how the first main-frame navigation was stopped (DEC-074)."""
        if self.first_navigation_stop is None and self._main_frame_navigation(route):
            self.first_navigation_stop = stop

    def _remember_refusal(
        self, category: NavigationClass, source: RequestSource
    ) -> None:
        phase: NavigationPhase = (
            "drain" if self.draining else "in_goto" if self.in_goto else "before_goto"
        )
        if self.first_refused_navigation_class is None:
            self.first_refused_navigation_class = category
            self.first_refused_navigation_source = source
            self.first_refused_navigation_phase = phase
        if (
            source == "reader_main_frame"
            and self.first_refused_reader_navigation_class is None
        ):
            self.first_refused_reader_navigation_class = category
            self.first_refused_reader_navigation_source = source
            self.first_refused_reader_navigation_phase = phase

    def _navigation_signal(self, frame: Frame) -> None:
        # Local documents can commit without an HTTP route callback. A signal from
        # the reader's main frame is evidence; the starting blank tab is expected.
        if not self.blocked and frame == self.page.main_frame:
            category = navigation_class(
                frame.url, self.origin, self.api_origin, frame_signal=True
            )
            if category in {"about:blank", "other_non_http"}:
                self._remember_refusal(category, "reader_main_frame")
                if self.failure is None:
                    self.failure = "unexpected_route"
                    self.guard_failure_request = "navigation"

    def _refuse(self, route: Route, stop: NavigationStop | None = None) -> None:
        with suppress(Exception):
            request = route.request
            source = self._source(request)
            self.guard_aborts_by_source[source] += 1
            if (
                (
                    self.first_refused_navigation_class is None
                    or (
                        source == "reader_main_frame"
                        and self.first_refused_reader_navigation_class is None
                    )
                )
                and request.is_navigation_request()
                and (
                    source in MAIN_FRAME_SOURCES
                    or (source == "unknown" and request.frame.parent_frame is None)
                )
            ):
                self._remember_refusal(
                    navigation_class(request.url, self.origin, self.api_origin), source
                )
            if stop is not None:
                self._navigation_stopped(route, stop)
        try:
            route.abort()
        except Exception as error:  # noqa: BLE001 - no raw callback failures.
            self._guard_failed(route, error)
            with suppress(Exception):
                route.abort()

    def _silent_branch(self, request: Request) -> AbortBranch | None:
        """The guard's silent abort branches, tested in the guard's own order."""
        if self.blocked:
            return "blocked"
        if self.failure:
            return "after_failure"
        if request.method != "GET":
            return "non_get"
        # A GET that names another method in a header is not a GET (RRS1b). It
        # is aborted before read_key, so even a qualified read is never queued.
        if not METHOD_OVERRIDE_HEADERS.isdisjoint(
            name.lower() for name in request.headers
        ):
            return "method_override"
        if request.redirected_from:
            return "redirected"
        source = self._source(request)
        if source != "reader_main_frame":
            return "subframe" if source == "reader_subframe" else "not_allowed"
        return None

    def _abort_silently(self, route: Route, branch: AbortBranch) -> None:
        """Abort without a failure code, but count the branch (DEC-074)."""
        self.guard_aborts[branch][self._request_kind(route)] += 1
        self._refuse(route, branch)

    def _request_kind(self, route: Route) -> GuardRequest:
        """Classify a request by the guard's own rules; never keep its URL."""
        try:
            request = route.request
            if request.is_navigation_request():
                return "navigation"
            if request.method == "GET":
                if read_key(request.url, self.api_origin) is not None:
                    return "rekap_read"
                if self.ui_read(request.url):
                    return "ui_read"
        except Exception:  # noqa: BLE001, S110 - an unreadable request is "other".
            pass
        return "other"

    def _route(self, route: Route) -> None:
        request = route.request
        intended_dashboard = (
            self._goto_is_dashboard
            and not self.intended_dashboard_seen
            and self._main_frame_navigation(route)
            and request.url == "://".join(self.origin) + DASHBOARD
        )
        if intended_dashboard:
            self.intended_dashboard_seen = True
        branch = self._silent_branch(request)
        if branch is not None:
            self._abort_silently(route, branch)
            return
        if request.is_navigation_request():
            if not self.document_allowed(request.url):
                stop: ReaderFailure = (
                    "session_lost"
                    if navigation_class(request.url, self.origin, self.api_origin)
                    == "shop_login_auth"
                    else "unexpected_route"
                )
                self.failure = stop
                self.guard_failure_request = "navigation"
                self._refuse(route, stop)
                return
            if self.in_goto:
                self._count_goto_navigation(request.url)
            if self.draining:
                self._refuse(route)
            else:
                self._send(route, intended_dashboard=intended_dashboard)
            return
        key = read_key(request.url, self.api_origin)
        if key is not None and (not key.selector or key == self.expecting):
            if self.draining:
                self._refuse(route)
                return
            if len(self.pending) >= self.budget.cap:
                raise RekapError("request_budget_exhausted")
            self.pending.append((key, route))
            return
        if self.ui_read(request.url):
            if self.draining:
                self._refuse(route)
            else:
                self._send(route, ui=True)
        else:
            self._abort_silently(route, "not_allowed")

    def _count_goto_navigation(self, url: str) -> None:
        """Count an allowed document sent during the reader's goto, by kind."""
        if is_report_route(url, self.origin):
            self.goto_navigations["report"] += 1
        elif urlsplit(url).path == DETAIL:
            self.goto_navigations["detail"] += 1
        else:
            self.goto_navigations["dashboard"] += 1

    def _ui_read_failed(self, route: Route, error: Error) -> None:
        """End only this UI read; the comparison goes on (F670).

        The shop UI's own GET can be cancelled while it is in flight, for
        example by the reader's dashboard goto. Its fetch or its delivery then
        fails. Nothing was read from it and the page that wanted it is gone or
        retries, so only the count is kept.
        """
        self.ui_reads_failed += 1
        self.ui_reads_failed_by_class[failure_class(error)] += 1
        self._refuse(route)

    def _fulfill(self, route: Route, response: APIResponse, *, ui: bool) -> None:
        if not ui:
            route.fulfill(response=response)
            return
        try:
            route.fulfill(response=response)
        except Error as error:
            self._ui_read_failed(route, error)

    @contextmanager
    def _sending(self) -> Iterator[None]:
        """Measure how long requests keep the shop page waiting; they can overlap."""
        if self.sends == 0:
            self.send_started = monotonic()
        self.sends += 1
        try:
            yield
        finally:
            self.sends -= 1
            if self.sends == 0:
                self.send_seconds += monotonic() - self.send_started

    def _busy_seconds(self) -> float:
        running = monotonic() - self.send_started if self.sends else 0.0
        return self.send_seconds + running

    def _send(
        self,
        route: Route,
        key: ReadKey | None = None,
        *,
        ui: bool = False,
        intended_dashboard: bool = False,
    ) -> None:
        with self._sending():
            self._fetch(route, key, ui=ui, intended_dashboard=intended_dashboard)

    def _fetch(
        self,
        route: Route,
        key: ReadKey | None = None,
        *,
        ui: bool = False,
        intended_dashboard: bool = False,
    ) -> None:
        """Fetch one hop. ``ui`` marks a non-navigation UI read (F650, F659).

        Only a UI read may fail alone (F670). A navigation or a Rekap read that
        fails still stops the reader.
        """
        timeout = self.budget.milliseconds()
        try:
            response = route.fetch(timeout=timeout, max_redirects=0, max_retries=0)
        except Error as error:
            if not ui:
                raise
            self._ui_read_failed(route, error)
            return
        kind: GuardRequest = (
            "rekap_read" if key is not None else "ui_read" if ui else "navigation"
        )
        try:
            status = response.status
            if kind == "navigation":
                self._dashboard_response(route, status)
                if intended_dashboard:
                    self.intended_dashboard_status_class = status_class(status)
            # The capture also delivers a 304 for a browser revalidation.
            if 300 <= status < 400 and not (status == 304 and key is None):
                self.failure = "redirect_blocked"
                if kind == "navigation":
                    location = response.headers.get("location", "")
                    with suppress(ValueError):
                        target = urljoin(route.request.url, location)
                        if (
                            navigation_class(target, self.origin, self.api_origin)
                            == "shop_login_auth"
                        ):
                            self.failure = "session_lost"
                self.guard_failure_request = kind
                self._refuse(route, self.failure)
            elif status in {401, 403} and ui:
                # A refused peripheral read must not end the comparison. A real
                # session loss still shows on navigations, the login check and
                # the Rekap reads, which stay fail-closed (F659).
                self.ui_reads_refused += 1
                self._fulfill(route, response, ui=ui)
            elif status in {401, 403, 429}:
                # The literal stays on `self.failure` for the reason-code scan.
                self.failure = "shop_throttled" if status == 429 else "session_lost"
                self.guard_failure_request = kind
                self._refuse(
                    route, "shop_throttled" if status == 429 else "session_lost"
                )
            elif kind == "navigation" and 400 <= status < 500:
                self.failure = "reader_tab_refused"
                self.guard_failure_request = kind
                self._refuse(route, "reader_tab_refused")
            elif key is not None:
                if not response.ok:
                    raise RekapError("read_http_error")
                try:
                    body = response.json()
                except ValueError:
                    raise RekapError("invalid_response_json") from None
                self.seen.append((key, body))
                route.fulfill(response=response)
            else:
                self._fulfill(route, response, ui=ui)
        finally:
            response.dispose()

    def _dashboard_response(self, route: Route, status: int) -> None:
        """Keep the class of the reader goto's dashboard document response.

        Only the status class and whether it redirected; never the Location.
        """
        if self.in_goto and urlsplit(route.request.url).path == DASHBOARD:
            self.dashboard_status_class = status_class(status)
            self.dashboard_redirect = status in REDIRECT_STATUSES

    def _pump(self) -> None:
        if self.failure is not None:
            raise RekapError(self.failure)
        if self.page.is_closed() or is_login_page(self.page):
            raise RekapError("session_lost")
        if not self.document_allowed(self.page.url):
            raise RekapError("unexpected_route")
        if self.pending and monotonic() >= self.budget.next_request:
            self.budget.consume()
            key, route = self.pending.popleft()
            try:
                self._send(route, key)
            except Exception:
                self._refuse(route)
                raise
        else:
            self.page.wait_for_timeout(self.budget.milliseconds(40))

    def _response(self, path: str, day: date, selector: str = "") -> object:
        key = ReadKey(path, day, day, selector)
        # A slow answer to another request is not this read missing (F807): only time
        # with nothing in flight counts, up to three times the limit in all. The run's
        # budget still ends every wait.
        limit = self.budget.milliseconds() / 1000
        started, busy = monotonic(), self._busy_seconds()
        while True:
            if self.failure:
                raise RekapError(self.failure)
            while self.seen:
                seen, body = self.seen.popleft()
                if seen == key:
                    return body
            waited = monotonic() - started
            idle = waited - (self._busy_seconds() - busy)
            if idle >= limit or waited >= 3 * limit:
                raise RekapError("expected_read_missing")
            self._pump()

    def wait(self, seconds: int) -> None:
        until = monotonic() + seconds
        with self._step("reread_wait"):
            while monotonic() < until:
                self._pump()

    def _wait_visible(self, locator: Locator) -> None:
        deadline = monotonic() + self.budget.milliseconds() / 1000
        while not locator.is_visible():
            if monotonic() >= deadline:
                raise RekapError("navigation_control_missing")
            self._pump()

    def _click(self, locator: Locator) -> None:
        self._wait_visible(locator)
        locator.click(timeout=self.budget.milliseconds())
        self._pump()

    def _button(self, name: str | re.Pattern[str]) -> Locator:
        return self.page.get_by_role("button", name=name, exact=True)

    def _select_day(self, day: date) -> bool:
        field = self._button(DAY_RANGE)
        target_month = f"{FULL_MONTHS[day.month - 1]} {day.year}"
        short = SHORT_MONTHS[day.month - 1]
        shown = self._button(
            re.compile(
                rf"^0?{day.day} {short} {day.year}\s*[-–]\s*0?{day.day} {short} {day.year}$"
            )
        )
        if shown.is_visible():
            return False
        with self._step("day_range"):
            self._click(field)
        month = self._button(re.compile(rf"^(?:{'|'.join(FULL_MONTHS)}) [0-9]{{4}}$"))
        with self._step("month"):
            month.wait_for(timeout=self.budget.milliseconds())
            current = month.inner_text(timeout=self.budget.milliseconds()).strip()
        if current != target_month:
            with self._step("month"):
                _, year = current.split()
                self._click(month)
            if year != str(day.year):
                with self._step("year"):
                    self._click(self._button(year))
                    self._click(self._button(str(day.year)))
            with self._step("month_short"):
                self._click(self._button(short))
        selected = self._button(f"{day.day} {target_month}")
        with self._step("day"):
            self._click(selected)
            self._click(selected)
        with self._step("range_shown"):
            shown.wait_for(timeout=self.budget.milliseconds())
        return True

    def _goto(self, url: str) -> None:
        """Open a document and keep only fixed facts about how it went (DEC-074)."""
        timeout = self.budget.milliseconds()
        self.dashboard_status_class = None
        self.dashboard_redirect = None
        self.goto_navigations = dict.fromkeys(DOCUMENT_KINDS, 0)
        self.in_goto = True
        self._goto_is_dashboard = url == "://".join(self.origin) + DASHBOARD
        try:
            self.page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception as error:
            if self.goto_error_category is None:
                self.goto_error_category = goto_error_category(error)
                self.goto_error_detach_hint = goto_error_detach_hint(error)
            # The goto already failed. The wait only lets the guard count the
            # navigation that interrupted it; every request routed meanwhile
            # is aborted, never sent (review RRS3). A closed page or a spent
            # time budget only skips the wait.
            self.draining = True
            with suppress(Exception):
                self.page.wait_for_timeout(self.budget.milliseconds(GOTO_DRAIN_MS))
            raise
        finally:
            self.in_goto = False
            self.draining = False
            self._goto_is_dashboard = False

    def _leave_used_tab(self) -> None:
        """Replace a reader tab that already opened the shop with a blank one.

        Leaving a live report page lets it start its own navigation, which cancels
        the reader's goto (pilot 5). A blank tab has nothing to interrupt, and the
        first read from one worked in the shop. The old tab closes without running
        its unload handlers; there is never a second login or context.
        """
        if (
            self.operator_page not in (None, self.page)
            and self.page.url != "about:blank"
        ):
            self._open_blank_tab()

    def _open_blank_tab(self) -> None:
        old = self.page
        try:
            fresh = old.context.new_page()
        except Exception:  # noqa: BLE001 - a failed tab creation is unavailable.
            raise RekapError("reader_tab_open_failed") from None
        # From here the guard refuses the old tab's requests as not the reader's.
        self.page = fresh
        fresh.on("framenavigated", self._navigation_signal)
        while self.pending:
            self._refuse(self.pending.popleft()[1])
        if not self.tab_close_failed:
            try:
                old.close(run_before_unload=False)
            except Error:
                # The read can go on: the guard refuses the old tab, and the
                # account's context teardown closes it. `finish` reports this.
                self.tab_close_failed = True

    def restart(self) -> bool:
        """Start again from a blank tab after a read that failed in passing (F807).

        False when the shop signed out, throttled or refused the reader, or when no
        time is left. The session, guard and budget stay the same: there is no login, and
        the new tab may read exactly what the old one could.
        """
        if (
            self.blocked
            or self.operator_page in (None, self.page)
            or self.failure not in RESTARTABLE_FAILURES
            or (not self.page.is_closed() and is_login_page(self.page))
        ):
            return False
        try:
            self.budget.milliseconds()
            self._open_blank_tab()
        except RekapError:
            return False
        self.restarted_after = self.failure
        self.failure = None
        self.expecting = None
        self.seen.clear()
        self.on_recap = False
        self.current_day = None
        return True

    def _open_report(self, day: date) -> object:
        self.on_recap = False
        self.seen.clear()
        url = "://".join(self.origin) + DASHBOARD
        with self._step("dashboard"):
            self._leave_used_tab()
            self._goto(url)
            if self.page.is_closed() or is_login_page(self.page):
                raise RekapError("session_lost")
        with self._step("report_tile"):
            self._click(self._button(REPORT_TILE))
        self._select_day(day)
        with self._step("summary_read"):
            return self._response(SUMMARY_API, day)

    def _open_recap(self, day: date) -> object:
        self.seen.clear()
        with self._step("recap_button"):
            self._click(self.page.get_by_test_id("btnSaleRecap"))
        self._select_day(day)
        tab = self.page.get_by_role("tab", name=DETAIL_TAB, exact=True)
        with self._step("detail_tab"):
            if not tab.and_(self.page.locator('[aria-selected="true"]')).is_visible():
                self._click(tab)
            if not is_report_route(self.page.url, self.origin):
                raise RekapError("unexpected_route")
        with self._step("report_read"):
            result = self._response(REPORT_API, day)
        self.on_recap = True
        self.current_day = day
        return result

    def day_payloads(self, day: date) -> tuple[object, object, object]:
        """Read summary, report and summary again for one day, unvalidated."""
        first = self._open_report(day)
        listing = self._open_recap(day)
        last = self._open_report(day)
        return first, listing, last

    def snapshot(self, day: date) -> list[RekapRow]:
        return complete(*self.day_payloads(day), day)

    def search(self, day: date, number: str) -> list[RekapRow]:
        if not self.on_recap or self.current_day != day:
            self._open_report(day)
            self._open_recap(day)
        field = self.page.get_by_test_id("searchbar-component")
        field = field.and_(self.page.locator("input")).or_(field.locator("input"))
        self.expecting = ReadKey(REPORT_API, day, day, number)
        self.seen.clear()
        try:
            with self._step("search_field"):
                # Clearing first ensures two checks for the same customer each trigger a read.
                field.fill("", timeout=self.budget.milliseconds())
                field.fill(number, timeout=self.budget.milliseconds())
            with self._step("search_read"):
                body = self._response(REPORT_API, day, number)
            return report(body, day)[1]
        finally:
            self.expecting = None

    def detail(self, day: date, row: RekapRow) -> object:
        prefix, suffix = row.mask[:3], row.mask[-3:]
        mask = re.compile(rf"(?<![0-9]){prefix}[^0-9\s]{{10}}{suffix}(?![0-9])")
        name = re.compile(r"\s+".join(map(re.escape, row.name.split())), re.IGNORECASE)
        listed = (
            self.page.locator('[data-testid^="btnDetail"]')
            .filter(has_text=mask, visible=True)
            .filter(has_text=name)
        )
        self.expecting = ReadKey(DETAIL_API, day, day, row.report_id)
        self.seen.clear()
        self.on_recap = False
        try:
            with self._step("detail_row"):
                self._wait_visible(listed.first)
            if listed.count() > 1:
                # No known part of a listed row says which sale it is.
                raise SaleNotSelectable("search_attribution_ambiguous")
            with self._step("detail_row"):
                self._click(listed.locator("button"))
            with self._step("detail_read"):
                return self._response(DETAIL_API, day, row.report_id)
        finally:
            self.expecting = None

    def finish(self) -> None:
        # Leave the read-only route installed until AccountRunner closes its context.
        self.blocked = True
        self.expecting = None
        self.seen.clear()
        while self.pending:
            _, route = self.pending.popleft()
            self._refuse(route, "blocked")
        if self.tab_close_failed:
            raise RekapError("reader_tab_close_failed")
        if self.operator_page is not None and self.page is not self.operator_page:
            try:
                self.page.close(run_before_unload=False)
            except Error:
                raise RekapError("reader_tab_close_failed") from None
