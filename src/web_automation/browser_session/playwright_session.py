"""Start and stop the Playwright browser and log in: `PlaywrightSession` (alias `BrowserSession`).

`main.py` gives `BrowserSession` to the account runner, which opens one session per
account.
"""

from collections.abc import Callable
from contextlib import suppress
from os import getenv
from types import TracebackType
from typing import Literal, Self

from playwright.sync_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    WebSocketRoute,
    sync_playwright,
)

from src.shared.config import Config
from src.shared.logging_utils import logger
from src.shared.wait_times import LOGIN_STOCK, waits_of
from src.web_automation.page_observation.interaction_diagnostics import (
    InteractionDiagnostics,
    interaction_debug_enabled,
    interaction_pause_enabled,
)
from src.web_automation.pages.dashboard_page import Dashboard
from src.web_automation.pages.login_page import Login

# Firefox stops drawing a window that another one covers, and clicks then time out (F769).
# This keeps a covered window working. It does not help a minimized one (API Q27).
_VISIBLE_WINDOW_PREFS: dict[str, str | float | bool] = {
    "widget.windows.window_occlusion_tracking.enabled": False
}
# Firefox writes what somebody typed into its temporary profile: every 15 seconds with the
# open pages, after a form was sent, and as an address in its cache and its history. After a
# crash those files stay. The addresses and titles of the open pages are still written, as no
# setting is against that. Firefox's private mode writes nothing, but it also hides the
# cookies from Playwright, and the capture's check for leaks needs those.
_PRIVATE_INPUT_PREFS: dict[str, str | float | bool] = {
    "browser.sessionstore.privacy_level": 2,  # No typed text and no cookies of any page.
    "browser.formfill.enable": False,
    "browser.cache.disk.enable": False,
    "places.history.enabled": False,
}

_SocketPair = tuple[WebSocketRoute, WebSocketRoute]


def _when_closed(socket: WebSocketRoute, callback: Callable[..., None]) -> bool:
    """Call back once either side of a proxied socket has closed, without changing it.

    Playwright's own listeners forward a close to the other side. ``on_close`` would
    replace that forwarding, so this only listens next to it, on the route's channel
    (Playwright 1.57 internals, pinned by ``uv.lock``). False when the channel is not
    there; the caller then keeps the pair as before (F747).
    """
    channel = getattr(getattr(socket, "_impl_obj", None), "_channel", None)
    listen = getattr(channel, "on", None)
    if not callable(listen):
        return False
    listen("closePage", callback)
    listen("closeServer", callback)
    return True


class PlaywrightSession:
    """Manage the Playwright browser lifecycle and login bootstrap."""

    def __init__(
        self,
        config: Config,
        *,
        service_workers: Literal["allow", "block"] = "allow",
        accept_downloads: bool = True,
        rekap_shadow: bool = False,
        private_input: bool = False,
    ) -> None:
        self.config = config
        self._private_input = private_input
        self.service_workers = service_workers
        self.accept_downloads = accept_downloads
        self.playwright: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        # The shop's profile name at login, in memory only. A later login in the same
        # run must show the same one (DEC-094).
        self.profile_name: str | None = None
        self.interaction_diagnostics: InteractionDiagnostics | None = None
        self._interaction_debug_enabled = interaction_debug_enabled()
        # Only the account runner asks for the shadow environment. Other users of
        # this session, such as the owner capture tool, never get it.
        self._rekap_shadow_enabled = rekap_shadow
        self._rekap_read_only = False
        self._rekap_socket_guard = False
        # Proxied shop sockets that are still open. Playwright itself keeps every
        # route until the context closes; this list must not keep closed ones (F747).
        self._shop_sockets: list[_SocketPair] = []
        self._interaction_pause_enabled = interaction_pause_enabled()
        if self._interaction_pause_enabled and not self._interaction_debug_enabled:
            raise ValueError(
                "TASKBOT_INTERACTION_PAUSE requires TASKBOT_INTERACTION_DEBUG=1."
            )
        if self._interaction_pause_enabled and self.config.headless:
            raise ValueError("TASKBOT_INTERACTION_PAUSE requires HEADLESS=FALSE.")

    def __enter__(self) -> Self:
        try:
            self.playwright = sync_playwright().start()
            prefs = {
                **({} if self.config.headless else _VISIBLE_WINDOW_PREFS),
                **(_PRIVATE_INPUT_PREFS if self._private_input else {}),
            }
            firefox = self.playwright.firefox
            self.browser = (
                firefox.launch(
                    headless=bool(self.config.headless), firefox_user_prefs=prefs
                )
                if prefs
                else firefox.launch(headless=True)
            )
            service_workers = (
                "block" if self._rekap_shadow_enabled else self.service_workers
            )
            self.context = (
                self.browser.new_context(
                    service_workers=service_workers,
                    accept_downloads=self.accept_downloads,
                )
                if service_workers == "block" or not self.accept_downloads
                else self.browser.new_context()
            )
            if self._rekap_shadow_enabled:
                with suppress(Exception):
                    self.context.route_web_socket("**/*", self._route_shop_socket)
                    self._rekap_socket_guard = True
            self.page = self.context.new_page()
        except BaseException:  # __exit__ is not called when startup fails.
            self._cleanup(context_manager_failed=True)
            raise
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self._cleanup(context_manager_failed=exc_type is not None)

    def _cleanup(self, *, context_manager_failed: bool) -> None:
        # Detach each owned resource before teardown so repeated cleanup cannot retry it.
        diagnostics, self.interaction_diagnostics = self.interaction_diagnostics, None
        try:
            if diagnostics is not None:
                diagnostics.stop(context_manager_failed=context_manager_failed)
        except Exception as exc:  # noqa: BLE001 - cleanup must not mask the original failure.
            with suppress(Exception):  # Cleanup error reporting is best-effort.
                logger.bind(
                    event="browser.session.cleanup_failed",
                    resource="interaction_diagnostics",
                    error_type=type(exc).__name__,
                ).debug("Failed to stop interaction diagnostics")
        # The context owns its pages; closing it handles page teardown as before.
        self.page = None
        # Closing the context ends the proxied sockets; never close them one by one here.
        self._shop_sockets.clear()
        context, self.context = self.context, None
        try:
            if context is not None:
                context.close()
        except Exception as exc:  # noqa: BLE001 - cleanup must not mask the original failure.
            with suppress(Exception):  # Cleanup error reporting is best-effort.
                logger.bind(
                    event="browser.session.cleanup_failed",
                    resource="context",
                    error_type=type(exc).__name__,
                ).debug("Failed to close browser context")

        browser, self.browser = self.browser, None
        try:
            if browser is not None:
                browser.close()
        except Exception as exc:  # noqa: BLE001 - cleanup must not mask the original failure.
            with suppress(Exception):  # Cleanup error reporting is best-effort.
                logger.bind(
                    event="browser.session.cleanup_failed",
                    resource="browser",
                    error_type=type(exc).__name__,
                ).debug("Failed to close browser")

        playwright, self.playwright = self.playwright, None
        try:
            if playwright is not None:
                playwright.stop()
        except Exception as exc:  # noqa: BLE001 - cleanup must not mask the original failure.
            with suppress(Exception):  # Cleanup error reporting is best-effort.
                logger.bind(
                    event="browser.session.cleanup_failed",
                    resource="playwright",
                    error_type=type(exc).__name__,
                ).debug("Failed to stop Playwright")

    def require_page(self) -> Page:
        if not self.page:
            raise RuntimeError(
                "BrowserSession.page is not initialized. Use BrowserSession as a context manager."
            )
        return self.page

    def _route_shop_socket(self, socket: WebSocketRoute) -> None:
        """Proxy shop sockets during the sale; leave them unconnected while reading.

        Never call ``close()`` here: on a socket that was not connected it blocks
        the sync Playwright thread. A handler that does not connect already keeps
        the socket away from the server. Errors are swallowed so Playwright never
        prints the socket URL.
        """
        if self._rekap_read_only:
            return
        with suppress(Exception):
            pair = (socket, socket.connect_to_server())
            self._shop_sockets.append(pair)
            _when_closed(socket, lambda *_: self._forget_socket(pair))

    def _forget_socket(self, pair: _SocketPair) -> None:
        # Already gone: the read mode, the teardown or the other side forgot it first.
        with suppress(ValueError):
            self._shop_sockets.remove(pair)

    def prepare_rekap_shadow(self) -> bool:
        """Detach existing sockets and skip the private read when tracing is enabled."""
        if (
            not self._rekap_shadow_enabled
            or not self._rekap_socket_guard
            or self._interaction_debug_enabled
            or getenv("DEBUG")
            or getenv("PWDEBUG")
        ):
            return False
        self._rekap_read_only = True
        # Closing one socket can report others closed meanwhile: work on a copy.
        pairs, self._shop_sockets = self._shop_sockets, []
        for pair in pairs:
            for endpoint in pair:
                with suppress(Exception):
                    endpoint.close()
        return True

    def initialize_session(self) -> None:
        page = self.require_page()
        page.goto(self.config.url_application)

        login = Login(page)
        operator_id = getattr(self.config, "operator_id", "operator_01")
        logger.bind(
            event="operator.login.started",
            operator_id=operator_id,
        ).info("Operator login started")
        try:
            login.login(self.config.email_user, self.config.pin_user)
        except Exception:
            logger.bind(
                event="operator.login.failed",
                operator_id=operator_id,
            ).exception("Operator login failed")
            raise
        page.wait_for_load_state("load")

        dashboard = Dashboard(page)
        profile_name = dashboard.get_profile_name()
        if profile_name is not None:
            dashboard.assert_profile_name_is(profile_name)
        self.profile_name = profile_name
        stock_ms = waits_of(self.config).ms(LOGIN_STOCK)
        if stock_ms is None:
            dashboard.get_current_stock()
        else:
            dashboard.get_current_stock(timeout_ms=stock_ms)
        self._start_interaction_diagnostics()
        logger.bind(
            event="operator.login.success",
            operator_id=operator_id,
        ).info("Operator login succeeded")

    def _start_interaction_diagnostics(self) -> None:
        if not self._interaction_debug_enabled or self.interaction_diagnostics:
            return
        if self.context is None or self.page is None:
            logger.bind(
                event="playwright.interaction.diagnostic_failed",
                operation="diagnostic_start",
                error_type="RuntimeError",
            ).warning("Interaction diagnostics could not start without a page context")
            return

        run_context = getattr(self.config, "run_context", None)
        run_dir = getattr(run_context, "run_dir", None)
        if run_dir is None:
            logger.bind(
                event="playwright.interaction.diagnostic_failed",
                operation="diagnostic_start",
                error_type="MissingRunDirectory",
            ).warning("Interaction diagnostics could not resolve the run directory")
            return

        try:
            diagnostics = InteractionDiagnostics(
                page=self.page,
                context=self.context,
                run_dir=run_dir,
                operator_id=getattr(self.config, "operator_id", "operator_01"),
                pause_enabled=self._interaction_pause_enabled,
            )
            self.interaction_diagnostics = diagnostics
            diagnostics.start()
        except Exception as exc:  # noqa: BLE001 - diagnostics must not alter the workflow.
            logger.bind(
                event="playwright.interaction.diagnostic_failed",
                operation="diagnostic_start",
                error_type=type(exc).__name__,
            ).warning("Interaction diagnostics failed to start")


BrowserSession = PlaywrightSession

__all__ = ["BrowserSession", "PlaywrightSession"]
