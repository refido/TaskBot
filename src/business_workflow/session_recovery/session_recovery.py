"""Recover an expired shop session during a run: `SessionRecoveryService`.

The customer loop (`customer_transaction/transaction_processor.py`) builds and uses it.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from playwright.sync_api import Error as PlaywrightError

from src.business_workflow.pacing.rate_limiter import LoginRetryRateLimiter
from src.shared.logging_utils import logger
from src.web_automation.browser_session.session_state import (
    SessionExpiredError,
    is_login_page,
)
from src.web_automation.pages.dashboard_page import DashboardUnavailableError


class DashboardRecoveryError(RuntimeError):
    """Hard navigation did not restore access to the dashboard."""


class SessionRecoveryService:
    """Owns session probes and recovery for the transaction workflow."""

    def __init__(
        self,
        *,
        # Any: the unit tests pass duck-typed fakes, and Page.wait_for_load_state needs a
        # narrower type than load_state: str. Precise types need a test or signature change.
        page: Any,
        config: Any,
        dashboard: Any,
        login: Any,
        load_state: str,
        logged_out_check_timeout_ms: int,
        session_probe_interval_ms: int,
        login_page_detector: Callable[..., bool] = is_login_page,
        login_retry_rate_limiter: LoginRetryRateLimiter | None = None,
    ) -> None:
        self.page = page
        self.config = config
        self.dashboard = dashboard
        self.login = login
        self.load_state = load_state
        self.logged_out_check_timeout_ms = logged_out_check_timeout_ms
        self.session_probe_interval_ms = session_probe_interval_ms
        self.login_page_detector = login_page_detector
        self.login_retry_rate_limiter = (
            login_retry_rate_limiter
            if login_retry_rate_limiter is not None
            else LoginRetryRateLimiter()
        )
        self._last_session_probe_at = time.monotonic()

    def handle_session_recovery(self) -> None:
        self._recover_dashboard(allow_login=True)

    def recover_dashboard_without_login(self) -> None:
        """Restore the existing page without issuing credentials after a possible sale."""
        self._recover_dashboard(allow_login=False)

    def _recover_dashboard(self, *, allow_login: bool) -> None:
        self.reset_probe()
        if self.check_if_logged_out():
            if not allow_login:
                raise SessionExpiredError(
                    "Shop sign-in is required to recover the dashboard"
                )
            self.restore_logged_out_session()
            return

        try:
            self.dashboard.ensure_on_dashboard()
            return
        except Exception:  # noqa: BLE001 - hard navigation is the recovery fallback.
            logger.bind(event="session.dashboard.hard_navigation").debug(
                "Dashboard recovery requires hard navigation"
            )

        try:
            self.page.goto(self.config.url_application)
            self.page.wait_for_load_state(self.load_state)
        except PlaywrightError as exc:
            raise DashboardRecoveryError("Could not reload the shop dashboard") from exc

        try:
            if self.check_if_logged_out():
                if not allow_login:
                    raise SessionExpiredError(
                        "Shop sign-in is required to recover the dashboard"
                    )
                self.restore_logged_out_session()
                return
            self.dashboard.ensure_on_dashboard()
        except DashboardUnavailableError as exc:
            raise DashboardRecoveryError(
                "Shop dashboard still unusable after hard navigation"
            ) from exc

    def restore_logged_out_session(self) -> None:
        self.login_retry_rate_limiter.wait_before_retry(self.page, self._account_key())
        self._open_shop()
        self._login()

    def login_after_hold(self, should_stop: Callable[[], bool] | None = None) -> bool:
        """Log in again after a held sale; False when the owner stopped it first.

        The same paced login as `restore_logged_out_session`, on the same page and with
        the same account. It asks for a stop during the wait and just before the login.
        """
        if not self.login_retry_rate_limiter.wait_before_retry(
            self.page, self._account_key(), should_stop=should_stop or (lambda: False)
        ):
            return False
        self._open_shop()
        if should_stop is not None and should_stop():
            return False
        self._login()
        return True

    def _account_key(self) -> str:
        return str(
            getattr(self.config, "operator_id", None)
            or getattr(self.config, "email_user", "operator_01")
        )

    def _open_shop(self) -> None:
        self.page.goto(self.config.url_application)
        self.page.wait_for_load_state(self.load_state)

    def _login(self) -> None:
        self.login.login(self.config.email_user, self.config.pin_user)
        self.page.wait_for_load_state(self.load_state)
        self.dashboard.ensure_on_dashboard()
        self.reset_probe()

    def check_if_logged_out(self) -> bool:
        return self.login_page_detector(
            self.page,
            timeout_ms=self.logged_out_check_timeout_ms,
        )

    def probe_if_due(self, *, reason: str, force: bool = False) -> None:
        now = time.monotonic()
        elapsed_ms = (now - self._last_session_probe_at) * 1000

        if not force and elapsed_ms < self.session_probe_interval_ms:
            return

        self._last_session_probe_at = now
        if not self.check_if_logged_out():
            return

        logger.bind(
            event="transaction.session_probe.login_detected",
            operator_id=getattr(self.config, "operator_id", "operator_01"),
            reason=reason,
            elapsed_ms=int(elapsed_ms),
        ).warning("Login page detected during periodic session probe")
        self.restore_logged_out_session()

    def reset_probe(self) -> None:
        self._last_session_probe_at = time.monotonic()
