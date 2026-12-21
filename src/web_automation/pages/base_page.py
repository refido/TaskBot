"""Base class of the shop page objects: shared click, fill and wait helpers and the
expired-session check.

The login, dashboard, sales and sales check pages inherit from `BasePage`.
"""

from typing import Literal

from playwright.sync_api import Locator, Page, expect

from src.shared.logging_utils import log_print
from src.web_automation.browser_session.session_state import (
    SessionExpiredError,
    is_login_page,
)

LoadState = Literal["domcontentloaded", "load", "networkidle"]


class ClickNotSentError(RuntimeError):
    """A button was not ready, so no click was sent. `cause` is the original error."""

    def __init__(self, cause: Exception) -> None:
        super().__init__("The button was not ready; no click was sent")
        self.cause = cause


class BasePage:
    """Shared helpers for page objects."""

    _LOGIN_PAGE_CHECK_TIMEOUT_MS = 500

    def __init__(self, page: Page) -> None:
        self.page = page

    def click_locator(
        self,
        locator: Locator,
        *,
        action_name: str,
        expected_text: str | None = None,
        timeout_ms: int = 5000,
        load_state: LoadState | None = "networkidle",
        allow_login_page: bool = False,
    ) -> None:
        self._require_clickable(
            locator,
            action_name=action_name,
            expected_text=expected_text,
            timeout_ms=timeout_ms,
            allow_login_page=allow_login_page,
        )
        self._click_ready(
            locator,
            action_name=action_name,
            timeout_ms=timeout_ms,
            load_state=load_state,
            allow_login_page=allow_login_page,
        )

    def _require_clickable(
        self,
        locator: Locator,
        *,
        action_name: str,
        expected_text: str | None,
        timeout_ms: int,
        allow_login_page: bool,
    ) -> None:
        """Wait until the element can be clicked. Any error means nothing was clicked."""
        self._raise_if_session_expired(
            action_name=action_name,
            allow_login_page=allow_login_page,
        )

        try:
            expect(locator).to_be_visible(timeout=timeout_ms)
            if expected_text:
                expect(locator).to_contain_text(expected_text)

            text = self._safe_inner_text(locator)
            if text:
                log_print("Clicking element name:", text)

            expect(locator).to_be_enabled(timeout=timeout_ms)
        except Exception as exc:
            self._raise_if_session_expired(
                action_name=action_name,
                allow_login_page=allow_login_page,
                original_exception=exc,
            )
            raise

    def _click_ready(
        self,
        locator: Locator,
        *,
        action_name: str,
        timeout_ms: int,
        load_state: LoadState | None,
        allow_login_page: bool,
    ) -> None:
        """Click the element. After an error the click may still have reached the page."""
        try:
            locator.click(timeout=timeout_ms)
            if load_state:
                self.page.wait_for_load_state(load_state)
        except Exception as exc:
            self._raise_if_session_expired(
                action_name=action_name,
                allow_login_page=allow_login_page,
                original_exception=exc,
            )
            raise

        self._raise_if_session_expired(
            action_name=action_name,
            allow_login_page=allow_login_page,
        )

    def click_button_and_wait(
        self,
        button: Locator,
        expected_text: str,
        *,
        timeout_ms: int = 5000,
        load_state: LoadState = "networkidle",
        allow_login_page: bool = False,
    ) -> None:
        self.click_locator(
            button,
            action_name=f"clicking '{expected_text}'",
            expected_text=expected_text,
            timeout_ms=timeout_ms,
            load_state=load_state,
            allow_login_page=allow_login_page,
        )

    def fill_input(
        self,
        input_box: Locator,
        value: str,
        *,
        timeout_ms: int = 10000,
        action_name: str = "filling input",
        allow_login_page: bool = False,
    ) -> None:
        self._raise_if_session_expired(
            action_name=action_name,
            allow_login_page=allow_login_page,
        )

        try:
            expect(input_box).to_be_visible(timeout=timeout_ms)
            input_box.click(timeout=timeout_ms)
            input_box.fill("")
            if value:
                input_box.type(value, delay=20)
        except Exception as exc:
            self._raise_if_session_expired(
                action_name=action_name,
                allow_login_page=allow_login_page,
                original_exception=exc,
            )
            raise

        self._raise_if_session_expired(
            action_name=action_name,
            allow_login_page=allow_login_page,
        )

    def _raise_if_session_expired(
        self,
        *,
        action_name: str,
        allow_login_page: bool,
        original_exception: Exception | None = None,
    ) -> None:
        if allow_login_page:
            return

        if not is_login_page(self.page, timeout_ms=self._LOGIN_PAGE_CHECK_TIMEOUT_MS):
            return

        message = f"Session expired while {action_name}; app is on the login page."
        if original_exception is not None:
            raise SessionExpiredError(message) from original_exception
        raise SessionExpiredError(message)

    @staticmethod
    def _safe_inner_text(locator: Locator) -> str:
        try:
            return locator.inner_text().strip()
        except Exception:  # noqa: BLE001 - text lookup is best effort.
            return ""
