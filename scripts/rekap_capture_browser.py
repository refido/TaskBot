"""Constrained browser navigation and in-memory evidence for the Rekap capture CLI."""

import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import suppress
from datetime import date
from enum import StrEnum
from http.cookies import CookieError, SimpleCookie
from ipaddress import ip_address
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from typing import TypedDict, cast
from urllib.parse import parse_qsl, urlsplit

from playwright.sync_api import (
    Cookie,
    Error,
    Frame,
    Locator,
    Page,
    Request,
    Route,
    WebSocketRoute,
)

from scripts.rekap_capture_privacy import (
    ATTRIBUTES,
    ENUMS,
    FULL_MONTHS,
    HEADERS,
    KEYS,
    LABELS,
    MASKED_NIK,
    PAGINATION,
    PRIVATE_HEADER_MARKERS,
    PRIVATE_HEADERS,
    SHOP_MINUTE,
    SHOP_RANGE,
    SHORT_MONTHS,
    STRUCTURAL_HEADER_PREFIXES,
    STRUCTURAL_HEADERS,
    TAGS,
    LeakScan,
    canonical,
    epoch_counts,
    sanitized_path,
    sanitized_test_id,
    schema,
    shape,
    shop_day,
    structural_name,
)
from src.web_automation.pages.dashboard_page import Dashboard
from src.web_automation.pages.rekap_navigation import (
    DASHBOARD,
    DETAIL,
    DETAIL_TAB,
    RECAP_QUERY,
    REPORT,
    REPORT_TILE,
    is_report_route,
)

TYPE_TAB = "JENIS PELANGGAN"
HISTORY_LABEL = "Riwayat Transaksi"
IDENTITY_LABEL = "Identitas Pelanggan"
SUMMARY_LABEL = "Total Tabung LPG 3 Kg Terjual"
TRANSACTION_MARKER = "KEMBALI KE HALAMAN UTAMA"
TIMEOUT_MS = 8000
NAVIGATION_TIMEOUT_MS = 20_000
QUIET_SECONDS = 0.6
MAX_SCROLLS = 12
TWO_LEVEL_ID_SUFFIXES = frozenset(
    {
        "co.id",
        "go.id",
        "web.id",
        "or.id",
        "ac.id",
        "my.id",
        "biz.id",
        "net.id",
        "sch.id",
        "mil.id",
    }
)
TABUNG_CHIP = re.compile(r"(?<![\d.,])([0-9]+(?:[.,][0-9]{3})*)\s+Tabung\b")
HTTP_METHODS = frozenset(
    {
        "get",
        "head",
        "post",
        "put",
        "patch",
        "delete",
        "options",
        "trace",
        "connect",
    }
)
ENUM_ATTRIBUTES = frozenset(
    {
        "role",
        "type",
        "aria-hidden",
        "aria-checked",
        "aria-expanded",
        "aria-selected",
        "aria-pressed",
        "aria-current",
        "aria-disabled",
        "aria-busy",
        "aria-haspopup",
        "aria-live",
        "aria-atomic",
        "aria-required",
        "aria-modal",
        "data-state",
        "data-active",
        "data-disabled",
        "data-selected",
        "data-checked",
        "data-position",
        "data-orientation",
        "data-mantine-color-scheme",
        "data-with-icon",
        "data-focus-ring",
    }
)
README = """Rekap Penjualan capture

capture.json contains request and response shapes, visited DOM structures,
load measurements, scroll observations, and date and minute match counts.
Unknown structural names and unapproved values are represented by shape tokens.
An incomplete stage shows where the capture stopped and may identify a failed
selector and approved visible controls. Blocked shop requests can mark possible
dependencies when content is missing. Review those dependencies with the owner.
Blocked third-party requests are listed separately.

Review both files for sensitive or identifying information before sharing.
"""

# Browser-side collection uses DOM semantics and the supplied row text patterns.
# No script content, HTML, href, input value or event handler is copied to output.
DOM_SCRIPT = """() => {
    const tags = ['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE'];
    function snapshot(element) {
        const attributes = Array.from(element.attributes)
            .filter(({name}) => ['id', 'class', 'role', 'type'].includes(name) ||
                name.startsWith('aria-') || name.startsWith('data-'))
            .map(({name, value}) => [name, value]);
        const children = tags.includes(element.tagName) ? [] :
            Array.from(element.childNodes).flatMap(node => {
                if (node.nodeType === Node.ELEMENT_NODE) return [snapshot(node)];
                if (node.nodeType === Node.TEXT_NODE && node.textContent.trim())
                    return [node.textContent.trim()];
                return [];
            });
        return {tag: element.localName, attributes, children};
    }
    return snapshot(document.documentElement);
}"""
ROW_SCRIPT = """(pattern) => {
    const matches = (text) => Array.from(text.matchAll(new RegExp(pattern, 'g')));
    const rowBoundary = 'article, tr, li, [role="row"], [role="listitem"]';
    const control = 'button, [role="button"], [data-testid^="btnDetail"]';
    const textCache = new WeakMap();
    const textNodes = element => Array.from(element.childNodes)
        .filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent);
    function visibleText(element) {
        if (textCache.has(element)) return textCache.get(element);
        if (!element.getClientRects().length ||
            ['SCRIPT', 'STYLE', 'TEMPLATE'].includes(element.tagName)) return '';
        const text = Array.from(element.childNodes, node => {
            if (node.nodeType === Node.ELEMENT_NODE) return visibleText(node);
            return node.nodeType === Node.TEXT_NODE ? node.textContent : '';
        }).join(' ');
        textCache.set(element, text);
        return text;
    }
    const rows = [];
    for (const element of document.querySelectorAll('body *')) {
        if (!element.getClientRects().length) continue;
        const ownMatch = matches(textNodes(element).join(' ')).length;
        if (!ownMatch && (!matches(visibleText(element)).length ||
            Array.from(element.children).some(child => matches(visibleText(child)).length)))
            continue;
        let row = element;
        const semantic = element.closest(rowBoundary);
        if (semantic && matches(visibleText(semantic)).length === 1) {
            row = semantic;
        } else {
            for (let parent = row.parentElement; parent && parent !== document.body;
                 parent = parent.parentElement) {
                if (matches(visibleText(parent)).length !== 1 || parent.querySelector(
                    'h1, h2, h3, h4, h5, h6, [role="heading"], [data-testid="backBtn"], [data-testid="btnBack"]'
                )) break;
                row = parent;
                if (row.querySelector(control)) break;
            }
        }
        if (!rows.some(previous => previous.row === row)) rows.push({row, text: visibleText(row)});
    }
    return rows;
}"""
READ_ROWS = f"""pattern => ({ROW_SCRIPT})(pattern).map(({{text}}) => text)"""
FIRST_HISTORY_ROW = f"""pattern => {{
    let row = ({ROW_SCRIPT})(pattern)[0]?.row;
    if (!row) return null;
    const path = [];
    while (row !== document.documentElement) {{
        const index = Array.prototype.indexOf.call(row.parentElement.children, row);
        path.unshift(':nth-child(' + (index + 1) + ')');
        row = row.parentElement;
    }}
    return ':root > ' + path.join(' > ');
}}"""
SCROLL_ROWS = f"""pattern => {{
    const rows = ({ROW_SCRIPT})(pattern);
    for (let node = rows.at(-1)?.row; node; node = node.parentElement) {{
        if (node.scrollHeight > node.clientHeight) node.scrollTop = node.scrollHeight;
    }}
    window.scrollTo(0, document.documentElement.scrollHeight);
}}"""


class StopReason(StrEnum):
    NONE = "none"
    SELECTOR_NOT_FOUND = "selector_not_found"
    EXPECTED_PAGE_NOT_REACHED = "expected_page_not_reached"
    UNEXPECTED_ROUTE = "unexpected_route"
    DATE_RANGE_NOT_VERIFIED = "date_range_not_verified"
    INVALID_SEARCH = "invalid_search"
    BROWSER_ERROR = "browser_error"
    UNREAD_RESPONSES = "unread_responses"


class SelectorStep(StrEnum):
    REPORT_TILE = "report_tile"
    RECAP_CARD = "recap_card"
    RECAP_TAB = "recap_tab"
    CUSTOMER_TYPES_TAB = "customer_types_tab"
    SALES_HEADING = "sales_heading"
    DATE_RANGE = "date_range"
    CALENDAR_MONTH = "calendar_month"
    CALENDAR_YEAR = "calendar_year"
    CALENDAR_DECADE = "calendar_decade"
    CALENDAR_DAY = "calendar_day"
    SELECTED_RANGE = "selected_range"
    CUSTOMER_ROW = "customer_row"
    CUSTOMER_IDENTITY = "customer_identity"
    HISTORY_HEADING = "history_heading"
    HISTORY_ROW = "history_row"
    TRANSACTION_MARKER = "transaction_marker"
    RETURN_HOME = "return_home"
    SEARCH_FIELD = "search_field"


class ClickFailureDetail(StrEnum):
    NOT_VISIBLE = "not_visible"
    FORBIDDEN_NAME = "forbidden_name"
    NOT_ALLOWED = "not_allowed"
    CLICK_ERROR = "click_error"
    CLICK_ERROR_AFTER_ROUTE_CHANGE = "click_error_after_route_change"


class CaptureStop(Exception):
    def __init__(
        self,
        reason: StopReason,
        selector: SelectorStep | None = None,
        *,
        click_failure_detail: ClickFailureDetail | None = None,
    ) -> None:
        self.reason = reason
        self.selector = selector
        self.click_failure_detail = click_failure_detail


class RawDOM(TypedDict):
    tag: str
    attributes: list[tuple[str, str]]
    children: list[str | RawDOM]


def elapsed(start: float) -> int:
    return round((monotonic() - start) * 1000)


def tabung_count(text: str) -> int | None:
    matches = TABUNG_CHIP.findall(text)
    return int(re.sub(r"[.,]", "", matches[0])) if len(matches) == 1 else None


class Capture:
    def __init__(self, page: Page, login_url: str, api_host: str | None = None) -> None:
        self.page = page
        parsed = urlsplit(login_url)
        self.origin = (parsed.scheme, parsed.netloc)
        self.host = parsed.hostname
        # The exact host of the configured data-API origin. It counts as the
        # shop's own; its siblings do not. None leaves only the shop's domain.
        self.api_host = api_host
        self.scan = LeakScan()
        self.document_target: tuple[str, str | None] | None = None
        self.unexpected_path: str | None = None
        self.route_stop: dict[str, object] | None = None
        self.report_routes: list[dict[str, object]] = []
        self.read_only = False
        self.signing_in = False
        self.stage = "login"
        self.stopped_reason = StopReason.NONE
        self.failed_selector: SelectorStep | None = None
        self.click_failure_detail: ClickFailureDetail | None = None
        self.visible_controls: dict[str, object] | None = None
        self.capture_error = False
        self.last_activity = monotonic()
        self.pending: dict[Request, dict[str, object]] = {}
        self.requests: list[dict[str, object]] = []
        self.blocked: list[dict[str, object]] = []
        self.blocked_stages: set[str] = set()
        self.possible_dependencies: set[str] = set()
        self.rejected_documents = 0
        self.rejected_redirects = 0
        self.other_requests: Counter[tuple[str, str]] = Counter()
        self.other_aborts: Counter[tuple[str, str]] = Counter()
        self.login_websockets: list[tuple[WebSocketRoute, WebSocketRoute]] = []
        self.blocked_websockets = 0
        self.visited: list[dict[str, object]] = []
        self.scrolls: list[dict[str, object]] = []
        self.measurements: dict[str, object] = {}
        page.context.route("**/*", self.route)
        page.context.route_web_socket("**/*", self.on_websocket)
        page.on("framenavigated", self.on_navigation)
        page.context.on("request", self.on_request)
        page.context.on("requestfinished", self.on_finished)
        page.context.on("requestfailed", self.on_failed)

    def same_origin(self, url: str) -> bool:
        parsed = urlsplit(url)
        return (parsed.scheme, parsed.netloc) == self.origin and parsed.username is None

    def check_login_origin(self) -> None:
        if not self.same_origin(self.page.url):
            raise CaptureStop(StopReason.UNEXPECTED_ROUTE)

    @property
    def stopped(self) -> bool:
        return self.stopped_reason != StopReason.NONE

    def matches_route(self, url: str, path: str, query: str | None = "") -> bool:
        if path == REPORT and query == RECAP_QUERY:
            return is_report_route(url, self.origin)
        parsed = urlsplit(url)
        return (
            self.same_origin(url)
            and parsed.path == path
            and not parsed.fragment
            and (query is None or parsed.query == query)
        )

    def arrived(self, url: str, path: str, query: str | None = "") -> bool:
        """Arrival at the recap stage needs mode=saleRecap.

        After arrival, ``matches_route`` still accepts tab-driven query changes.
        """
        if path == REPORT and query == RECAP_QUERY:
            modes = [
                value
                for key, value in parse_qsl(urlsplit(url).query, keep_blank_values=True)
                if key == "mode"
            ]
            return is_report_route(url, self.origin) and modes == ["saleRecap"]
        return self.matches_route(url, path, query)

    def allowed_route(self, url: str) -> bool:
        return any(
            self.matches_route(url, path, query)
            for path, query in (
                (DASHBOARD, ""),
                (REPORT, ""),
                (REPORT, RECAP_QUERY),
                (DETAIL, None),
            )
        )

    def reject_path(self, url: str) -> None:
        if self.unexpected_path is None:
            self.unexpected_path = sanitized_path(urlsplit(url).path, self.scan)
            self.route_stop = self.route_shape(url)

    def route_shape(self, url: str) -> dict[str, object]:
        parsed = urlsplit(url)
        keys = []
        modes: list[str | int] = []
        for key, value in parse_qsl(parsed.query, keep_blank_values=True):
            keys.append(structural_name(key, KEYS))
            if key == "mode":
                modes.append(value if value == "saleRecap" else len(value))
        return {
            "query_keys": keys,
            "mode": modes,
            "has_fragment": bool(parsed.fragment),
            "has_trailing_slash": parsed.path.endswith("/"),
        }

    def check_route(self) -> None:
        if self.unexpected_path is not None:
            raise CaptureStop(StopReason.UNEXPECTED_ROUTE)
        if not self.allowed_route(self.page.url):
            self.reject_path(self.page.url)
            raise CaptureStop(StopReason.UNEXPECTED_ROUTE)

    def on_navigation(self, frame: Frame) -> None:
        try:
            if frame != self.page.main_frame:
                return
            url = frame.url
            if (
                self.signing_in
                and not self.read_only
                and self.same_origin(url)
                and urlsplit(url).path == DASHBOARD
            ):
                self.stage = "dashboard"
                self.enable_read_only()
            if self.read_only and not self.allowed_route(url):
                self.reject_path(url)
            if self.read_only and is_report_route(url, self.origin):
                self.report_routes.append(self.route_shape(url))
        except Exception:  # noqa: BLE001 - Playwright logs uncaught callback errors.
            self.capture_error = True

    def own_domain(self, host: str) -> bool:
        if self.host is None or re.fullmatch(r"[a-z0-9.-]+", host) is None:
            return host == self.host
        if host in {self.host, self.api_host}:
            return True
        for value in (host, self.host):
            try:
                ip_address(value)
            except ValueError:
                continue
            return False
        shop_labels = self.host.rstrip(".").split(".")
        labels = host.rstrip(".").split(".")
        count = 3 if ".".join(shop_labels[-2:]) in TWO_LEVEL_ID_SUFFIXES else 2
        return len(shop_labels) >= count and labels[-count:] == shop_labels[-count:]

    def count_other_request(
        self, url: str, method: str, *, aborted: bool = False
    ) -> None:
        host = urlsplit(url).hostname
        if host and not self.same_origin(url):
            counts = self.other_aborts if aborted else self.other_requests
            counts[host, method] += 1

    def on_request(self, request: Request) -> None:
        try:
            self.count_other_request(
                request.url, structural_name(request.method, HTTP_METHODS)
            )
            if request.resource_type in {"xhr", "fetch"}:
                self.record_request(request)
        except Exception:  # noqa: BLE001 - Playwright logs uncaught callback errors.
            self.capture_error = True

    def on_websocket(self, socket: WebSocketRoute) -> None:
        try:
            # Compare websocket origins using their corresponding HTTP scheme.
            url = "http" + socket.url.removeprefix("ws")
            self.count_other_request(url, "WEBSOCKET")
            if self.read_only:
                # Not connecting keeps the socket from the server. Calling close()
                # inside this handler on an unconnected socket blocks sync Playwright.
                self.blocked_websockets += 1
                self.count_other_request(url, "WEBSOCKET", aborted=True)
            else:
                self.login_websockets.append((socket, socket.connect_to_server()))
        except Exception:  # noqa: BLE001 - Playwright logs uncaught callback errors.
            self.capture_error = True

    def enable_read_only(self) -> None:
        if not self.read_only:
            self.read_only = True
            for socket, server in self.login_websockets:
                for endpoint in (socket, server):
                    try:
                        endpoint.close()
                    except Exception:  # noqa: BLE001 - a failed close is a capture error.
                        self.capture_error = True
            self.login_websockets.clear()

    def route(self, route: Route) -> None:
        try:
            self.route_request(route)
        except Exception:  # noqa: BLE001 - Playwright logs uncaught callback errors.
            self.capture_error = True
            with suppress(Exception):
                self.abort_request(route)

    def abort_request(self, route: Route) -> None:
        request = route.request
        route.abort()
        self.count_other_request(
            request.url, structural_name(request.method, HTTP_METHODS), aborted=True
        )

    def route_request(self, route: Route) -> None:
        request = route.request
        # Start read-only early when the dashboard transition is already visible.
        navigation = request.is_navigation_request()
        parsed = urlsplit(request.url)
        entering_dashboard = (
            self.signing_in
            and navigation
            and self.same_origin(request.url)
            and parsed.path == DASHBOARD
            and not self.read_only
        )
        if entering_dashboard:
            self.stage = "dashboard"
            self.enable_read_only()
        if not self.read_only:
            route.continue_()
            return

        if request.method != "GET":
            self.blocked_stages.add(self.stage)
            self.blocked.append(
                {
                    "method": structural_name(request.method, HTTP_METHODS),
                    "host": parsed.hostname,
                    "path": sanitized_path(parsed.path, self.scan),
                    "stage": self.stage,
                    "next_stage_failed": False,
                }
            )
            self.abort_request(route)
            return
        if entering_dashboard and not self.allowed_route(request.url):
            self.reject_path(request.url)
        if navigation and (
            self.unexpected_path is not None
            or (not entering_dashboard and not self.document_allowed(request))
        ):
            self.rejected_documents += 1
            with suppress(Error):
                if request.frame == self.page.main_frame:
                    self.reject_path(request.url)
            self.abort_request(route)
            return
        if self.unexpected_path is not None:
            self.abort_request(route)
            return

        # Playwright routes the first hop of a redirect. Fetch one hop here so a
        # browser redirect cannot escape the guard or replay a request.
        try:
            response = route.fetch(timeout=TIMEOUT_MS, max_redirects=0, max_retries=0)
        except Error:
            self.capture_error = True
            self.abort_request(route)
            return
        try:
            if 300 <= response.status < 400 and response.status != 304:
                self.rejected_redirects += 1
                if (metadata := self.pending.get(request)) is not None:
                    metadata["status"] = response.status
                    if metadata["stage"] != "login":
                        metadata["response_header_names"] = self.header_names(
                            response.headers
                        )
                self.abort_request(route)
            else:
                route.fulfill(response=response)
        finally:
            response.dispose()

    def document_allowed(self, request: Request) -> bool:
        return (
            self.document_target is not None
            and self.matches_route(request.url, *self.document_target)
            and request.frame == self.page.main_frame
        )

    def header_names(self, headers: dict[str, str]) -> list[str]:
        names = []
        for name, value in sorted(headers.items()):
            lower = name.casefold()
            has_private_marker = any(
                marker in lower for marker in PRIVATE_HEADER_MARKERS
            )
            private = lower in PRIVATE_HEADERS or (
                has_private_marker and len(value.strip()) >= 8
            )
            if (
                private
                or has_private_marker
                or (
                    lower not in STRUCTURAL_HEADERS
                    and not lower.startswith(STRUCTURAL_HEADER_PREFIXES)
                )
            ):
                self.scan.remember(value, private=private, header=lower)
            if lower == "authorization":
                self.scan.remember(
                    value.partition(" ")[2],
                    private=True,
                    header=lower,
                )
            elif lower in {"cookie", "set-cookie"}:
                with suppress(CookieError):
                    for line in value.splitlines():
                        for cookie in SimpleCookie(line).values():
                            self.scan.remember(cookie.value, private=True, header=lower)
            safe = structural_name(name, HEADERS)
            if safe != name:
                self.scan.remember(name, source="header_name")
            names.append(safe)
        return names

    def record_request(self, request: Request) -> None:
        parsed = urlsplit(request.url)
        metadata: dict[str, object] = {
            "stage": self.stage,
            "host": parsed.hostname,
            "method": structural_name(request.method, HTTP_METHODS),
            "path": sanitized_path(parsed.path, self.scan),
            "status": None,
        }
        if self.stage != "login":
            self.record_request_schema(request, metadata, parsed.query)
        self.requests.append(metadata)
        self.pending[request] = metadata
        self.last_activity = monotonic()

    def record_request_schema(
        self, request: Request, metadata: dict[str, object], query: str
    ) -> None:
        query_keys = []
        hints = set()
        for key, value in parse_qsl(query, keep_blank_values=True):
            self.scan.remember(
                value,
                private=key.casefold() in {"nik", "search", "token", "cursor"},
                source="query_value",
            )
            safe = structural_name(key, KEYS)
            if safe != key:
                self.scan.remember(key, source="query_key")
            if key.casefold() in PAGINATION:
                hints.add(safe)
            query_keys.append(safe)
        metadata.update(
            {
                "query_keys": sorted(query_keys),
                "query_pagination_hints": sorted(hints),
                "request_header_names": [],
                "response_header_names": [],
                "body_schema": None,
                "request_body_schema": None,
            }
        )
        body = request.post_data_buffer
        if isinstance(body, bytes):
            metadata["request_body_schema"] = self.body_schema(body, set())

    def body_schema(self, raw: bytes, hints: set[str]) -> object:
        try:
            body: object = json.loads(raw)
        except ValueError, UnicodeError:
            self.scan.remember(
                raw.decode("utf-8", errors="replace"), source="body_text"
            )
            return {"type": "non-json", "length_bytes": len(raw)}
        return schema(body, self.scan, hints)

    def on_failed(self, request: Request) -> None:
        try:
            metadata = self.pending.pop(request, None)
            if metadata is not None:
                self.last_activity = monotonic()
                if metadata["stage"] != "login":
                    metadata["failed"] = True
                    metadata["request_header_names"] = self.header_names(
                        request.all_headers()
                    )
        except Exception:  # noqa: BLE001 - Playwright logs uncaught callback errors.
            self.capture_error = True

    def on_finished(self, request: Request) -> None:
        try:
            metadata = self.pending.pop(request, None)
            if metadata is None:
                return
            self.last_activity = monotonic()
            response = request.response()
            if response is None:
                self.capture_error = True
                return
            metadata["status"] = response.status
            if metadata["stage"] == "login":
                return
            metadata["request_header_names"] = self.header_names(request.all_headers())
            metadata["response_header_names"] = self.header_names(
                response.all_headers()
            )
            hints: set[str] = set()
            metadata["body_schema"] = self.body_schema(response.body(), hints)
            metadata["response_pagination_hints"] = sorted(hints)
        except Exception:  # noqa: BLE001 - Playwright logs uncaught callback errors.
            self.capture_error = True

    def settle(self, quiet: float = QUIET_SECONDS) -> bool:
        start = monotonic()
        while elapsed(start) < TIMEOUT_MS:
            self.check_route()
            if (
                not self.pending
                and monotonic() - max(start, self.last_activity) >= quiet
            ):
                return True
            # Pump synchronous Playwright event callbacks while watching in-flight XHR.
            self.page.wait_for_timeout(50)
        return False

    def dom(self, raw: RawDOM) -> dict[str, object]:
        attributes = []
        for name, value in raw["attributes"]:
            safe_name = structural_name(name, ATTRIBUTES)
            if name != safe_name:
                self.scan.remember(name, source="dom_attr")
            if name == "data-testid":
                safe_value = sanitized_test_id(value, self.scan)
            elif (
                name in {"aria-label", "aria-roledescription"}
                and value in LABELS
                or (name in ENUM_ATTRIBUTES and value in ENUMS)
            ):
                safe_value = value
            else:
                self.scan.remember(value, source="dom_attr")
                safe_value = shape(value)
            attributes.append({"name": safe_name, "value": safe_value})
        tag = structural_name(raw["tag"], TAGS)
        if tag != raw["tag"]:
            self.scan.remember(raw["tag"], source="dom_tag")
        children: list[object] = []
        for child in raw["children"]:
            if isinstance(child, dict):
                children.append(self.dom(child))
            else:
                normalized = " ".join(child.split())
                if normalized not in LABELS:
                    self.scan.remember(normalized, source="dom_text")
                children.append(
                    normalized if normalized in LABELS else shape(normalized)
                )
        return {"tag": tag, "attributes": attributes, "children": children}

    def rows(self, pattern: re.Pattern[str]) -> list[str]:
        rows = cast("list[str]", self.page.evaluate(READ_ROWS, pattern.pattern))
        for row in rows:
            for match in pattern.finditer(row):
                self.scan.remember(match[0], private=True, source="dom_text")
        return rows

    def snapshot(
        self, start: float, *, list_pattern: re.Pattern[str] | None = None
    ) -> None:
        settled = self.settle()
        input_values, storage_values = cast(
            "tuple[list[str], list[str]]",
            self.page.evaluate(
                """() => [
                Array.from(document.querySelectorAll('input, textarea'), el => el.value),
                [...Object.values(localStorage), ...Object.values(sessionStorage)],
            ]"""
            ),
        )
        for value in input_values:
            self.scan.remember(value, source="dom_attr")
        for value in storage_values:
            self.scan.remember(value, source="storage")
            with suppress(ValueError, RecursionError):
                schema(json.loads(value), self.scan, set(), source="storage")
        dom = self.dom(cast("RawDOM", self.page.evaluate(DOM_SCRIPT)))
        entry: dict[str, object] = {
            "stage": self.stage,
            "dom": dom,
            "network_settled": settled,
        }
        if list_pattern is not None:
            entry["list_load_ms"] = elapsed(start)
            entry["rows"] = len(self.rows(list_pattern))
        self.visited.append(entry)

    def button(self, label: str | re.Pattern[str]) -> Locator:
        return self.page.get_by_role("button", name=label, exact=True)

    def visible(
        self,
        target: Locator,
        reason: StopReason,
        selector: SelectorStep,
        *,
        timeout: int = TIMEOUT_MS,
        click_failure_detail: ClickFailureDetail | None = None,
    ) -> None:
        self.check_route()
        try:
            target.wait_for(timeout=timeout)
        except Error:
            self.check_route()
            raise CaptureStop(
                reason, selector, click_failure_detail=click_failure_detail
            ) from None
        self.check_route()

    def click(self, target: Locator, selector: SelectorStep) -> None:
        self.visible(
            target,
            StopReason.SELECTOR_NOT_FOUND,
            selector,
            click_failure_detail=ClickFailureDetail.NOT_VISIBLE,
        )
        # Allow fixed test IDs and roles only when they do not activate a form
        # submit or follow an anchor. Login uses its existing page object.
        names = ["Catat Penjualan", "KELUAR"]
        # The real receipt view has no back control, so the return-home step on
        # the detail route is the only place its home button may be pressed.
        if selector != SelectorStep.RETURN_HOME or not self.matches_route(
            self.page.url, DETAIL, None
        ):
            names.append(TRANSACTION_MARKER)
        forbidden_button = self.button(
            re.compile(rf"(?:^|\s)(?:{'|'.join(names)})$", re.IGNORECASE)
        )
        if (
            target.and_(forbidden_button).count()
            or target.filter(has=forbidden_button).count()
        ):
            raise CaptureStop(
                StopReason.SELECTOR_NOT_FOUND,
                selector,
                click_failure_detail=ClickFailureDetail.FORBIDDEN_NAME,
            )
        allowed = target.evaluate(
            """el => {
                const control = el.closest('button, input, a, [formaction]') || el;
                const forbidden = 'a[href], [formaction], [type="submit" i], [type="image" i]';
                return !control.matches(forbidden) &&
                    !(control.form && control.type !== 'button') &&
                    !el.querySelector(forbidden);
            }""",
            timeout=TIMEOUT_MS,
        )
        if not allowed:
            raise CaptureStop(
                StopReason.SELECTOR_NOT_FOUND,
                selector,
                click_failure_detail=ClickFailureDetail.NOT_ALLOWED,
            )
        before_click = self.page.url
        try:
            target.click(timeout=TIMEOUT_MS)
        except Error:
            self.check_route()
            after_click = self.page.url
            detail = ClickFailureDetail.CLICK_ERROR
            if (
                self.document_target is not None
                and after_click != before_click
                and self.arrived(after_click, *self.document_target)
            ):
                detail = ClickFailureDetail.CLICK_ERROR_AFTER_ROUTE_CHANGE
            raise CaptureStop(
                StopReason.SELECTOR_NOT_FOUND, selector, click_failure_detail=detail
            ) from None
        self.check_route()

    def targets_shop(self, entry: dict[str, object]) -> bool:
        host = entry["host"]
        return isinstance(host, str) and self.own_domain(host)

    def note_dependency(self, start: int, label: str) -> bool:
        blocked = [entry for entry in self.blocked[start:] if self.targets_shop(entry)]
        if blocked:
            self.possible_dependencies.add(label)
            for entry in blocked:
                entry["next_stage_failed"] = True
        return bool(blocked)

    def expect(
        self,
        marker: Locator,
        blocked_start: int,
        selector: SelectorStep,
        reason: StopReason = StopReason.EXPECTED_PAGE_NOT_REACHED,
        *,
        timeout: int = TIMEOUT_MS,
    ) -> None:
        try:
            self.visible(marker, reason, selector, timeout=timeout)
        except CaptureStop as error:
            if error.reason == reason:
                self.note_dependency(blocked_start, self.stage)
            raise

    def navigate(
        self,
        target: Locator,
        path: str,
        marker: Locator,
        *,
        click_step: SelectorStep,
        marker_step: SelectorStep,
        query: str | None = "",
    ) -> int:
        blocked_start = len(self.blocked)
        start = monotonic()
        self.document_target = (path, query)
        try:
            try:
                self.click(target, click_step)
            except CaptureStop as error:
                if (
                    error.click_failure_detail
                    != ClickFailureDetail.CLICK_ERROR_AFTER_ROUTE_CHANGE
                ):
                    raise
                self.click_failure_detail = error.click_failure_detail
            try:
                self.page.wait_for_url(
                    lambda url: self.arrived(url, path, query),
                    wait_until="domcontentloaded",
                    timeout=NAVIGATION_TIMEOUT_MS,
                )
            except Error:
                self.check_route()
                self.note_dependency(blocked_start, self.stage)
                raise CaptureStop(StopReason.EXPECTED_PAGE_NOT_REACHED) from None
            self.expect(
                marker, blocked_start, marker_step, timeout=NAVIGATION_TIMEOUT_MS
            )
        finally:
            self.document_target = None
        return elapsed(start)

    def tab(self, label: str, *, selected: bool = False) -> Locator:
        target = self.page.get_by_role("tab", name=label, exact=True)
        return (
            target.and_(self.page.locator('[aria-selected="true"]'))
            if selected
            else target
        )

    def click_tab(self, label: str) -> None:
        blocked_start = len(self.blocked)
        step = (
            SelectorStep.RECAP_TAB
            if label == DETAIL_TAB
            else SelectorStep.CUSTOMER_TYPES_TAB
        )
        self.click(self.tab(label), step)
        self.expect(self.tab(label, selected=True), blocked_start, step)

    def range_button(self) -> Locator:
        return self.button(re.compile(rf"^{SHOP_RANGE.pattern}$"))

    def read_range(self) -> tuple[date, date] | None:
        control = self.range_button()
        if control.count() != 1:
            return None
        match = SHOP_RANGE.fullmatch(control.inner_text().strip())
        if match is not None:
            try:
                return shop_day(match[1]), shop_day(match[2])
            except KeyError, ValueError:
                return None
        return None

    def apply_date(self, day: date | None) -> tuple[date, date] | None:
        selected = self.read_range()
        if day is None or selected == (day, day):
            return selected
        if selected is None:
            raise CaptureStop(StopReason.SELECTOR_NOT_FOUND, SelectorStep.DATE_RANGE)

        blocked_start = len(self.blocked)
        self.click(self.range_button(), SelectorStep.DATE_RANGE)
        month = FULL_MONTHS[day.month - 1]
        month_header = self.button(
            re.compile(rf"^(?:{'|'.join(FULL_MONTHS)}) [0-9]{{4}}$")
        )
        self.expect(month_header, blocked_start, SelectorStep.CALENDAR_MONTH)
        current = month_header.inner_text().strip()
        target_month = f"{month} {day.year}"
        if current != target_month:
            _, year = current.split()
            self.click(month_header, SelectorStep.CALENDAR_MONTH)
            year_header = self.button(year)
            self.expect(year_header, blocked_start, SelectorStep.CALENDAR_YEAR)
            if year != str(day.year):
                self.click(year_header, SelectorStep.CALENDAR_YEAR)
                decade = self.button(re.compile(r"^[0-9]{4}\s*[-–]\s*[0-9]{4}$"))
                self.expect(decade, blocked_start, SelectorStep.CALENDAR_DECADE)
                self.click(self.button(str(day.year)), SelectorStep.CALENDAR_YEAR)
            short_month = self.button(SHORT_MONTHS[day.month - 1])
            self.expect(short_month, blocked_start, SelectorStep.CALENDAR_MONTH)
            self.click(short_month, SelectorStep.CALENDAR_MONTH)
            self.expect(
                self.button(target_month), blocked_start, SelectorStep.CALENDAR_MONTH
            )

        date_button = self.button(f"{day.day} {target_month}")
        self.expect(date_button, blocked_start, SelectorStep.CALENDAR_DAY)
        self.click(date_button, SelectorStep.CALENDAR_DAY)
        self.click(date_button, SelectorStep.CALENDAR_DAY)
        short = SHORT_MONTHS[day.month - 1]
        displayed = self.button(
            re.compile(
                rf"^0?{day.day} {short} {day.year}\s*[-–]\s*0?{day.day} {short} {day.year}$"
            )
        )
        try:
            self.visible(
                displayed,
                StopReason.DATE_RANGE_NOT_VERIFIED,
                SelectorStep.SELECTED_RANGE,
            )
        except CaptureStop as error:
            if error.reason == StopReason.DATE_RANGE_NOT_VERIFIED:
                self.note_dependency(blocked_start, self.stage)
            raise
        return day, day

    def total(self) -> int | None:
        label = self.page.get_by_text(SUMMARY_LABEL, exact=True)
        if label.count() != 1:
            return None
        raw = cast("str", label.evaluate("el => el.parentElement.innerText"))
        return tabung_count(raw)

    def scroll_list(self) -> None:
        for _ in range(MAX_SCROLLS):
            before = len(self.rows(MASKED_NIK))
            request_start = len(self.requests)
            start = monotonic()
            self.page.evaluate(SCROLL_ROWS, MASKED_NIK.pattern)
            settled = self.settle()
            after = len(self.rows(MASKED_NIK))
            requests = list(range(request_start, len(self.requests)))
            self.scrolls.append(
                {
                    "before": before,
                    "after": after,
                    "request_indices": requests,
                    "load_ms": elapsed(start),
                    "network_settled": settled,
                }
            )
            if not settled or (after <= before and not requests):
                break

    def mark_page(
        self,
        start: float,
        load_ms: int | None,
        *,
        list_pattern: re.Pattern[str] | None = None,
    ) -> None:
        self.snapshot(start, list_pattern=list_pattern)
        self.visited[-1]["page_load_ms"] = load_ms

    def search(self, prompt: Callable[[], str]) -> None:
        searchbar = self.page.get_by_test_id("searchbar-component")
        field = searchbar.and_(self.page.locator("input")).or_(
            searchbar.locator("input")
        )
        self.visible(field, StopReason.SELECTOR_NOT_FOUND, SelectorStep.SEARCH_FIELD)
        nik = prompt()
        if re.fullmatch(r"[0-9]{16}", nik) is None:
            raise CaptureStop(StopReason.INVALID_SEARCH)
        self.scan.remember(nik, private=True, source="search_input")
        first = len(self.requests)
        blocked_start = len(self.blocked)
        before = len(self.rows(MASKED_NIK))
        start = monotonic()
        try:
            field.fill(nik, timeout=TIMEOUT_MS)
        except Error:
            self.check_route()
            raise CaptureStop(
                StopReason.SELECTOR_NOT_FOUND, SelectorStep.SEARCH_FIELD
            ) from None
        settled = self.settle(1.5)
        result_rows = (
            len(self.rows(MASKED_NIK))
            if settled and not any(map(self.targets_shop, self.blocked[blocked_start:]))
            else None
        )
        self.measurements["search"] = {
            "rows_before": before,
            "result_rows": result_rows,
            "request_indices": list(range(first, len(self.requests))),
            "load_ms": elapsed(start),
            "network_settled": settled,
        }
        if not result_rows:
            self.note_dependency(blocked_start, self.stage)

    def run(self, day: date | None, search: Callable[[], str] | None) -> None:
        self.stage = "dashboard"
        self.check_route()
        profile = Dashboard(self.page).profile_name
        if profile.count() and profile.is_visible():
            self.scan.remember(profile.inner_text(), private=True, source="dom_text")
        start = monotonic()
        self.page.wait_for_load_state("load", timeout=TIMEOUT_MS)
        dashboard_ms = cast(
            "int | float | None",
            self.page.evaluate(
                """() => performance.getEntriesByType('navigation')[0]?.loadEventEnd || null"""
            ),
        )
        report_tile = self.button(REPORT_TILE)
        self.expect(
            report_tile, 0, SelectorStep.REPORT_TILE, StopReason.SELECTOR_NOT_FOUND
        )
        self.mark_page(start, round(dashboard_ms) if dashboard_ms is not None else None)

        self.stage = "report"
        start = monotonic()
        report_blocked = len(self.blocked)
        recap_button = self.page.get_by_test_id("btnSaleRecap")
        load_ms = self.navigate(
            report_tile,
            REPORT,
            recap_button,
            click_step=SelectorStep.REPORT_TILE,
            marker_step=SelectorStep.RECAP_CARD,
        )
        self.mark_page(start, load_ms)
        self.stage = "report_range"
        selected = self.apply_date(day)
        self.settle()
        self.measurements["summary_total_tabung"] = self.total()
        if self.measurements["summary_total_tabung"] is None:
            self.note_dependency(report_blocked, "report_summary")

        self.stage = "recap"
        start = monotonic()
        recap_blocked = len(self.blocked)
        load_ms = self.navigate(
            recap_button,
            REPORT,
            self.tab(DETAIL_TAB),
            query=RECAP_QUERY,
            click_step=SelectorStep.RECAP_CARD,
            marker_step=SelectorStep.RECAP_TAB,
        )
        self.mark_page(start, load_ms)
        self.stage = "recap_range"
        recap_range = self.apply_date(day)
        self.measurements["range_verified"] = recap_range is not None
        self.measurements["summary_range_matches_list"] = (
            selected is not None and recap_range is not None and selected == recap_range
        )

        self.stage = "rincian_penjualan"
        start = monotonic()
        self.click_tab(DETAIL_TAB)
        sales_heading = self.page.get_by_role("heading", name="Penjualan", exact=True)
        self.expect(sales_heading, recap_blocked, SelectorStep.SALES_HEADING)
        self.mark_page(start, None, list_pattern=MASKED_NIK)
        self.scroll_list()
        rows = self.rows(MASKED_NIK)
        quantities = [
            quantity for row in rows if (quantity := tabung_count(row)) is not None
        ]
        self.measurements["recap_rows_after_scroll"] = len(rows)
        self.measurements["recap_tabung_after_scroll"] = sum(quantities)
        self.measurements["recap_rows_with_tabung"] = len(quantities)
        if not rows and self.note_dependency(recap_blocked, "recap_list"):
            raise CaptureStop(StopReason.EXPECTED_PAGE_NOT_REACHED)
        self.snapshot(start)

        self.stage = "jenis_pelanggan"
        start = monotonic()
        self.click_tab(TYPE_TAB)
        self.mark_page(start, None)
        self.stage = "rincian_penjualan_return"
        self.click_tab(DETAIL_TAB)
        self.settle()

        self.details(recap_range)
        if search is not None:
            self.reopen_recap()
            self.stage = "search_range"
            self.apply_date(day)
            self.stage = "search"
            self.search(search)
        self.stage = "complete"

    def details(self, recap_range: tuple[date, date] | None) -> None:
        self.stage = "customer_detail"
        start = monotonic()
        blocked_start = len(self.blocked)
        detail_button = (
            self.page.locator('[data-testid^="btnDetail"]')
            .filter(visible=True)
            .first.locator("button")
        )
        identity = self.page.get_by_role("heading", name=IDENTITY_LABEL, exact=True)
        history_heading = self.page.get_by_role(
            "heading", name=HISTORY_LABEL, exact=True
        )
        load_ms = self.navigate(
            detail_button,
            DETAIL,
            identity,
            query=None,
            click_step=SelectorStep.CUSTOMER_ROW,
            marker_step=SelectorStep.CUSTOMER_IDENTITY,
        )
        self.expect(history_heading, blocked_start, SelectorStep.HISTORY_HEADING)
        self.mark_page(start, load_ms, list_pattern=SHOP_MINUTE)
        history = self.rows(SHOP_MINUTE)
        self.measurements["epoch"] = epoch_counts(history, recap_range)
        if not history:
            self.note_dependency(blocked_start, self.stage)
            raise CaptureStop(StopReason.EXPECTED_PAGE_NOT_REACHED)

        self.stage = "transaction_detail"
        start = monotonic()
        selector = cast(
            "str | None", self.page.evaluate(FIRST_HISTORY_ROW, SHOP_MINUTE.pattern)
        )
        if selector is None:
            raise CaptureStop(StopReason.SELECTOR_NOT_FOUND, SelectorStep.HISTORY_ROW)
        row = self.page.locator(selector).filter(has_text=SHOP_MINUTE, visible=True)
        button = self.page.get_by_role("button")
        transaction = row.get_by_role("button").or_(row.and_(button))
        # The recording supplies a page marker but no further transaction path.
        # Stay within the known detail path until a different exact path is evidenced.
        load_ms = self.navigate(
            transaction,
            DETAIL,
            self.button(TRANSACTION_MARKER),
            query=None,
            click_step=SelectorStep.HISTORY_ROW,
            marker_step=SelectorStep.TRANSACTION_MARKER,
        )
        self.mark_page(start, load_ms)

        # The owner's capture on 9be3361 showed that the real receipt view has
        # no back control. Its home button leads to the dashboard.
        self.stage = "return_home"
        start = monotonic()
        load_ms = self.navigate(
            self.button(TRANSACTION_MARKER),
            DASHBOARD,
            self.button(REPORT_TILE),
            click_step=SelectorStep.RETURN_HOME,
            marker_step=SelectorStep.REPORT_TILE,
        )
        self.mark_page(start, load_ms)

    def reopen_recap(self) -> None:
        self.stage = "return_to_report"
        recap_button = self.page.get_by_test_id("btnSaleRecap")
        self.navigate(
            self.button(REPORT_TILE),
            REPORT,
            recap_button,
            click_step=SelectorStep.REPORT_TILE,
            marker_step=SelectorStep.RECAP_CARD,
        )
        self.stage = "return_to_recap"
        self.navigate(
            recap_button,
            REPORT,
            self.tab(DETAIL_TAB),
            query=RECAP_QUERY,
            click_step=SelectorStep.RECAP_CARD,
            marker_step=SelectorStep.RECAP_TAB,
        )
        self.settle()

    def collect_visible_controls(self) -> dict[str, object]:
        # Resolve names with Playwright's accessibility matching. Only matched
        # allowlist literals leave the browser and unknown names are counted.
        redacted = 0
        result: dict[str, object] = {}
        for role in ("button", "tab"):
            total = self.page.get_by_role(role).filter(visible=True).count()
            labels = []
            matched = 0
            if total:
                for label in sorted(LABELS):
                    if canonical(label) in self.scan.private or label.startswith(
                        "icon-"
                    ):
                        continue
                    pattern = re.compile(rf"^(?:icon-\S+\s+)?{re.escape(label)}$")
                    count = (
                        self.page.get_by_role(role, name=pattern)
                        .filter(visible=True)
                        .count()
                    )
                    if count:
                        labels.append(label)
                        matched += count
            result[f"{role}s"] = labels
            redacted += max(0, total - matched)
        ids = cast(
            "list[str]",
            self.page.locator("[data-testid]")
            .filter(visible=True)
            .evaluate_all(
                "elements => elements.map(el => el.getAttribute('data-testid'))"
            ),
        )
        safe_ids = set()
        for value in ids:
            if (
                sanitized_test_id(value, self.scan) == value
                and canonical(value) not in self.scan.private
            ):
                safe_ids.add(value)
            else:
                redacted += 1
        result["test_ids"] = sorted(safe_ids)
        result["unreported_count"] = redacted
        return result

    def record_stop(
        self,
        reason: StopReason,
        selector: SelectorStep | None = None,
        *,
        click_failure_detail: ClickFailureDetail | None = None,
    ) -> None:
        self.stopped_reason = (
            StopReason.UNEXPECTED_ROUTE if self.unexpected_path is not None else reason
        )
        self.failed_selector = selector
        if click_failure_detail is not None:
            self.click_failure_detail = click_failure_detail
        if (
            self.read_only
            and self.unexpected_path is None
            and self.allowed_route(self.page.url)
        ):
            with suppress(Error, CaptureStop):
                self.snapshot(monotonic())
            with suppress(Error, CaptureStop):
                self.check_route()
                controls = self.collect_visible_controls()
                self.check_route()
                self.visible_controls = controls

    def finish(self, cookies: Sequence[Cookie]) -> None:
        for cookie in cookies:
            self.scan.remember(cookie["value"], private=True, source="cookie")
        if self.unexpected_path is not None:
            self.stopped_reason = StopReason.UNEXPECTED_ROUTE
        elif (self.capture_error or self.pending) and not self.stopped:
            self.stopped_reason = StopReason.UNREAD_RESPONSES

    def summary(self) -> dict[str, int | str]:
        result: dict[str, int | str] = {
            "pages": len(self.visited),
            "requests": len(self.requests),
            "blocked_non_get": len(self.blocked),
            "incomplete": int(self.stopped),
            "stopped_reason": self.stopped_reason,
        }
        if self.click_failure_detail is not None:
            result["click_failure_detail"] = self.click_failure_detail
        return result

    def other_hosts(self) -> dict[str, object]:
        own: dict[str, list[dict[str, object]]] = {}
        third_party: dict[str, list[dict[str, object]]] = {}
        third_party_requests = third_party_aborts = 0
        for (host, method), requests in sorted(self.other_requests.items()):
            aborted = self.other_aborts[host, method]
            group = own if self.own_domain(host) else third_party
            group.setdefault(host, []).append(
                {"method": method, "requests": requests, "aborted": aborted}
            )
            if group is third_party:
                third_party_requests += requests
                third_party_aborts += aborted
        return {
            "shop_domain": own,
            "third_party": third_party,
            "third_party_host_count": len(third_party),
            "third_party_request_count": third_party_requests,
            "third_party_aborted_count": third_party_aborts,
        }

    def serialize(
        self, *, diagnostics: list[str] | None = None
    ) -> tuple[str, dict[str, int]]:
        result = {
            "stage": self.stage,
            "incomplete": self.stopped,
            "stopped_reason": self.stopped_reason,
            "failed_selector": self.failed_selector,
            "visible_controls": self.visible_controls,
            "unexpected_path": self.unexpected_path,
            "route_stop": self.route_stop,
            "report_routes": self.report_routes,
            "pages": self.visited,
            "network": self.requests,
            "blocked_non_get": [
                entry for entry in self.blocked if self.targets_shop(entry)
            ],
            "blocked_third_party": [
                entry for entry in self.blocked if not self.targets_shop(entry)
            ],
            "blocked_websockets": self.blocked_websockets,
            "other_hosts": self.other_hosts(),
            "possible_blocked_load_dependency": bool(self.possible_dependencies),
            "possible_dependency_stages": sorted(self.possible_dependencies),
            "stages_with_blocked_requests": sorted(self.blocked_stages),
            "rejected_document_requests": self.rejected_documents,
            "rejected_redirects": self.rejected_redirects,
            "unread_responses": self.capture_error or bool(self.pending),
            "measurements": self.measurements,
            "scrolls": self.scrolls,
        }
        if self.click_failure_detail is not None:
            result["click_failure_detail"] = self.click_failure_detail
        payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
        return payload, self.scan.hits(payload, README, diagnostics=diagnostics)

    def publish(
        self, target: Path, *, diagnostics: list[str] | None = None
    ) -> dict[str, int]:
        payload, hits = self.serialize(diagnostics=diagnostics)
        if any(hits.values()):
            return hits
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as staging:
            source = Path(staging) / "capture"
            source.mkdir()
            (source / "capture.json").write_text(payload, encoding="utf-8")
            (source / "README.txt").write_text(README, encoding="utf-8")
            source.rename(target)
        return hits
