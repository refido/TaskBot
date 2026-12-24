"""Sticky health evidence from the browser session which submitted a sale."""

import re
from collections.abc import Callable
from contextlib import suppress
from functools import partial
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Frame, Page, Response

from src.web_automation.browser_session.session_state import is_login_page
from src.web_automation.pages.dashboard_page import Dashboard

_ERROR_HEADING = re.compile(
    r"^\s*(?:internal server error|service unavailable|bad gateway|gateway timeout|"
    r"something went wrong|terjadi kesalahan)\s*$",
    re.IGNORECASE,
)
_THROTTLE_TEXT = re.compile(
    r"^\s*(?:terlalu banyak permintaan|too many requests)\s*$", re.IGNORECASE
)


def _origin(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    return parts.scheme, parts.netloc


def _is_login_url(url: str) -> bool:
    return "login" in urlsplit(url).path.lower()


class SaleSessionHealth:
    def __init__(self, page: Page, dashboard: Dashboard, shop_url: str) -> None:
        self.page = page
        self.dashboard = dashboard
        self._origin = _origin(shop_url)
        self._context = page.context
        self._browser = self._context.browser
        self._remove: list[Callable[[], None]] = []
        self.reason: str | None = None
        # The first problem other than a sign-out. A new login cannot mend it.
        self._other_problem: str | None = None

    def start(self) -> None:
        self._remove.extend(
            (
                partial(self.page.remove_listener, "close", self._page_closed),
                partial(self.page.remove_listener, "crash", self._page_crashed),
                partial(self.page.remove_listener, "response", self._response),
                partial(self.page.remove_listener, "framenavigated", self._navigation),
            )
        )
        self.page.on("close", self._page_closed)
        self.page.on("crash", self._page_crashed)
        self.page.on("response", self._response)
        self.page.on("framenavigated", self._navigation)
        if self._browser is None:
            self._veto("shop_health_unavailable")
        else:
            browser = self._browser
            browser.on("disconnected", self._disconnected)
            self._remove.append(
                lambda: browser.remove_listener("disconnected", self._disconnected)
            )

    def close(self) -> None:
        for remove in reversed(self._remove):
            with suppress(KeyError, PlaywrightError):
                remove()
        self._remove.clear()

    def inspect(self) -> str | None:
        """Read the current document and preserve the earliest negative signal."""
        if self.reason is None:
            self._read_document(signed_out_known=False)
        return self.reason

    def problem_besides_sign_out(self) -> str | None:
        """The first problem that a new login cannot mend, or None."""
        if self._other_problem is None:
            self._read_document(signed_out_known=True)
        return self._other_problem

    def _read_document(self, *, signed_out_known: bool) -> None:
        try:
            if self.page.is_closed():
                self._veto("shop_page_closed")
            elif self._browser is None or not self._browser.is_connected():
                self._veto("shop_browser_disconnected")
            elif self.page.context is not self._context:
                self._veto("shop_health_unavailable")
            elif _origin(self.page.url) != self._origin and not (
                signed_out_known and _is_login_url(self.page.url)
            ):
                self._veto("shop_error_page")
            elif not signed_out_known and is_login_page(self.page):
                self._veto("shop_signed_out")
            elif self.page.get_by_role(
                "heading", name=_ERROR_HEADING
            ).first.is_visible():
                self._veto("shop_error_page")
            elif (
                self.dashboard.registration_request_limited_modal.is_visible()
                or self.page.get_by_text(_THROTTLE_TEXT).first.is_visible()
            ):
                self._veto("shop_throttled")
            elif self.dashboard.zero_stock_modal.is_visible():
                self._veto("out_of_stock")
            elif self.page.evaluate("document.readyState") not in (
                "loading",
                "interactive",
                "complete",
            ):
                self._veto("shop_health_unavailable")
        except PlaywrightError, ValueError:
            self._veto("shop_health_unavailable")

    def _veto(self, reason: str) -> None:
        if self._other_problem is None and reason != "shop_signed_out":
            self._other_problem = reason
        if self.reason is None:
            self.reason = reason

    def _page_closed(self, _: Page) -> None:
        self._veto("shop_page_closed")

    def _page_crashed(self, _: Page) -> None:
        self._veto("shop_page_crashed")

    def _disconnected(self, _: object) -> None:
        self._veto("shop_browser_disconnected")

    def _navigation(self, frame: Frame) -> None:
        if frame != self.page.main_frame:
            return
        if _is_login_url(frame.url):
            self._veto("shop_signed_out")
        elif _origin(frame.url) != self._origin:
            self._veto("shop_error_page")

    def _response(self, response: Response) -> None:
        if response.request.resource_type not in {"document", "xhr", "fetch"}:
            return
        if _origin(response.url) != self._origin:
            return
        if response.status in (401, 403):
            self._veto("shop_signed_out")
        elif response.status == 429:
            self._veto("shop_throttled")
        elif response.status >= 500:
            self._veto("shop_error_page")
