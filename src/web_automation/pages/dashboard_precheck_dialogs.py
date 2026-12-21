"""The pop-ups that can block a customer before the sale: `DashboardPrecheckDialogs`.

Reads and closes the not-registered, registration-limit, under-17, failed-puzzle,
invalid-NIK, unusual-transaction, cannot-transact, fraud and NIK-mismatch pop-ups. A mixin
of `Dashboard` (`dashboard_page.py`), split out of it in Phase R8 with no code change. The
prechecks call these methods on the dashboard object.
"""

import re
from typing import TYPE_CHECKING

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, TimeoutError

from src.shared.logging_utils import log_print
from src.web_automation.dialogs.simple_warning_modal import SimpleWarningModal
from src.web_automation.pages.base_page import BasePage
from src.web_automation.pages.dashboard_texts import (
    _CANNOT_TRANSACT_AT_BASE_TITLE,
    _CANNOT_TRANSACT_MODAL_TITLE,
    _FAILED_PUZZLE_MODAL_TITLE,
    _FRAUD_MODAL_TITLE,
    _INVALID_REGISTERED_NIK_MESSAGE,
    _NIK_UNDER_17_VALIDATION_TEXT,
    _REGISTRATION_REQUEST_LIMITED_MESSAGE_TEXT,
    _REGISTRATION_REQUEST_LIMITED_MODAL_TITLE_TEXT,
    _UNUSUAL_TRANSACTION_MESSAGE,
    _UNUSUAL_TRANSACTION_MODAL_TITLE,
    PrecheckModalName,
)


class DashboardPrecheckDialogs(BasePage):
    """Dashboard methods for the precheck pop-ups; see the module docstring."""

    if TYPE_CHECKING:
        # Set in Dashboard.__init__ or defined on Dashboard; declared for mypy only.
        cannot_transact_at_base_modal: Locator
        cannot_transact_at_base_modal_title: Locator
        cannot_transact_at_base_modal_tutup: Locator
        cannot_transact_modal: Locator
        cannot_transact_modal_tutup: Locator
        failed_puzzle_modal: Locator
        failed_puzzle_modal_title: Locator
        fraud_modal: Locator
        fraud_modal_tutup: Locator
        invalid_registered_nik_modal: Locator
        invalid_registered_nik_modal_message: Locator
        invalid_registered_nik_modal_title: Locator
        invalid_registered_nik_modal_tutup: Locator
        nik_mismatch_continue: Locator
        nik_mismatch_modal: Locator
        nik_mismatch_tutup: Locator
        nik_under_17_validation: Locator
        pelanggan_tidak_terdaftar_modal: Locator
        pelanggan_tidak_terdaftar_title: Locator
        pelanggan_tidak_terdaftar_tutup: Locator
        perbarui_data_nib_pelanggan_modal: Locator
        perbarui_data_pelanggan_modal: Locator
        registration_request_limited_message: Locator
        registration_request_limited_modal: Locator
        registration_request_limited_title: Locator
        registration_request_limited_tutup: Locator
        unusual_transaction_modal: Locator
        unusual_transaction_modal_message: Locator
        unusual_transaction_modal_title: Locator
        unusual_transaction_modal_tutup: Locator

        def reset_nik_input_or_return_to_dashboard(
            self,
            *,
            reset_action_name: str,
            reset_log: str,
            dashboard_log: str,
        ) -> None: ...

        def _read_simple_warning_modal_reason_if_present(
            self,
            *,
            modal: Locator,
            detect_timeout: int,
            missing_log: str,
            title_locator: Locator | None = None,
            title_fallback: str = "",
            title_detect_log: str = "Detected modal title",
            message_locator: Locator | None = None,
            message_fallback: str = "",
            message_detect_log: str = "Detected modal message",
            missing_content_log: str = "Warning modal became visible without the expected title or message.",
        ) -> str | None: ...

        @staticmethod
        def _is_visible(locator: Locator) -> bool: ...

    def wait_for_precheck_modal(
        self, detect_timeout: int = 6000
    ) -> PrecheckModalName | None:
        try:
            self._precheck_modal_locator().first.wait_for(
                state="visible", timeout=detect_timeout
            )
        except TimeoutError:
            log_print("No known pre-check modal present; continuing transaction.")
            return None

        modal_name = self.get_visible_precheck_modal()
        if modal_name is None:
            log_print("A pre-check modal appeared but did not match known handlers.")
            return None

        log_print(f"Detected pre-check modal: {modal_name}")
        return modal_name

    def get_visible_precheck_modal(self) -> PrecheckModalName | None:
        modals: list[tuple[PrecheckModalName, Locator]] = [
            ("not_registered", self.pelanggan_tidak_terdaftar_modal),
            (
                "registration_request_limited",
                self.registration_request_limited_modal,
            ),
            ("invalid_registered_nik", self.invalid_registered_nik_modal),
            ("cannot_transact", self.cannot_transact_modal),
            ("fraud", self.fraud_modal),
            ("cannot_transact_at_base", self.cannot_transact_at_base_modal),
            ("unusual_transaction", self.unusual_transaction_modal),
            ("nik_mismatch", self.nik_mismatch_modal),
            ("nib_reminder", self.perbarui_data_nib_pelanggan_modal),
            ("perbarui", self.perbarui_data_pelanggan_modal),
        ]
        for modal_name, modal in modals:
            if self._is_visible(modal):
                return modal_name
        return None

    def attempt_continue_nik_mismatch(self) -> bool:
        try:
            self.click_locator(
                self.nik_mismatch_continue,
                action_name="continuing sale after NIK mismatch",
                expected_text="LANJUTKAN Penjualan",
                timeout_ms=5000,
                load_state=None,
            )
            self.nik_mismatch_modal.wait_for(state="hidden", timeout=7000)
        except (PlaywrightError, AssertionError) as exc:
            log_print(
                "NIK mismatch sale continuation unavailable:",
                str(exc),
                event="nik.mismatch.proceed_unavailable",
                reason=str(exc),
            )
            return False
        return True

    def dismiss_nik_mismatch_modal(self) -> None:
        self._dismiss_simple_warning_modal(
            modal=self.nik_mismatch_modal,
            close_button=self.nik_mismatch_tutup,
        )

    def read_cannot_transact_reason_if_present(
        self, detect_timeout: int = 6000
    ) -> str | None:
        modal = self.cannot_transact_modal
        status_message = modal.get_by_text(
            re.compile(r"^NIK\s+teridentifikasi\s+dengan\s+status\b", re.IGNORECASE)
        )
        # The simple dialog has just a warning. In the detailed dialog the
        # first text belongs to the customer information, ahead of the warning.
        simple_message = (
            modal.filter(
                has_not=self.page.get_by_text(
                    re.compile(r"^(Nama Pelanggan|NIK)$", re.IGNORECASE)
                )
            )
            .locator("div.mantine-Text-root")
            .filter(visible=True)
            .first
        )
        return self._read_simple_warning_modal_reason_if_present(
            modal=modal,
            detect_timeout=detect_timeout,
            missing_log="Tidak Dapat Melakukan Transaksi modal not present.",
            title_fallback=_CANNOT_TRANSACT_MODAL_TITLE,
            message_locator=status_message.or_(simple_message)
            .filter(visible=True)
            .first,
        )

    def dismiss_cannot_transact_modal(self) -> None:
        self._dismiss_simple_warning_modal(
            modal=self.cannot_transact_modal,
            close_button=self.cannot_transact_modal_tutup,
        )

    def read_fraud_reason_if_present(self, detect_timeout: int = 6000) -> str | None:
        return self._read_simple_warning_modal_reason_if_present(
            modal=self.fraud_modal,
            detect_timeout=detect_timeout,
            missing_log="Fraud modal not present.",
            title_locator=self.fraud_modal.get_by_text(_FRAUD_MODAL_TITLE, exact=True)
            .filter(visible=True)
            .first,
            title_fallback=_FRAUD_MODAL_TITLE,
        )

    def dismiss_fraud_modal(self) -> None:
        self._dismiss_simple_warning_modal(
            modal=self.fraud_modal,
            close_button=self.fraud_modal_tutup,
        )

    def read_pelanggan_tidak_terdaftar_reason_if_present(
        self, detect_timeout: int = 6000
    ) -> str | None:
        try:
            self.pelanggan_tidak_terdaftar_title.wait_for(
                state="visible", timeout=detect_timeout
            )
        except TimeoutError:
            log_print("Pelanggan Tidak Terdaftar modal not present; continuing.")
            return None

        modal_text = self.pelanggan_tidak_terdaftar_title.inner_text().strip()
        log_print(f"Detected pelanggan modal title: {modal_text}")
        self.pelanggan_tidak_terdaftar_modal.wait_for(state="visible", timeout=3000)
        return modal_text

    def dismiss_pelanggan_tidak_terdaftar_modal(self) -> None:
        self.click_locator(
            self.pelanggan_tidak_terdaftar_tutup,
            action_name="closing pelanggan tidak terdaftar modal",
            timeout_ms=5000,
            load_state=None,
        )
        try:
            self.pelanggan_tidak_terdaftar_modal.wait_for(state="hidden", timeout=3000)
        except TimeoutError:
            log_print(
                "Pelanggan Tidak Terdaftar modal stayed visible after click; continuing with recovery checks."
            )

    def read_registration_request_limited_reason_if_present(
        self, detect_timeout: int = 6000
    ) -> str | None:
        return self._read_simple_warning_modal_reason_if_present(
            modal=self.registration_request_limited_modal,
            detect_timeout=detect_timeout,
            missing_log=(
                "Customer registration request-limit modal not present; continuing."
            ),
            title_locator=self.registration_request_limited_title,
            title_fallback=_REGISTRATION_REQUEST_LIMITED_MODAL_TITLE_TEXT,
            title_detect_log="Detected customer registration request-limit title",
            message_locator=self.registration_request_limited_message,
            message_fallback=_REGISTRATION_REQUEST_LIMITED_MESSAGE_TEXT,
            message_detect_log="Detected customer registration request limit",
            missing_content_log=(
                "Customer registration request-limit modal became visible without "
                "the expected message."
            ),
        )

    def dismiss_registration_request_limited_modal(self) -> None:
        self.click_locator(
            self.registration_request_limited_tutup,
            action_name="closing customer registration request-limit modal",
            expected_text="Tutup",
            timeout_ms=5000,
            load_state=None,
        )
        try:
            self.registration_request_limited_modal.wait_for(
                state="hidden", timeout=7000
            )
        except TimeoutError:
            # The click is one-shot. A slow stale portal is resolved by the
            # central state machine; never click the server-limit action twice.
            log_print(
                "Customer registration request-limit modal remained visible "
                "after Tutup was clicked."
            )

    def read_under_17_validation_if_present(
        self, detect_timeout: int = 2000
    ) -> str | None:
        try:
            self.nik_under_17_validation.wait_for(
                state="visible", timeout=detect_timeout
            )
        except TimeoutError:
            log_print("Under-17 NIK validation message not present; continuing.")
            return None

        validation_text = self.nik_under_17_validation.inner_text().strip()
        if not validation_text:
            validation_text = _NIK_UNDER_17_VALIDATION_TEXT
        log_print(f"Detected NIK validation message: {validation_text}")
        return validation_text

    def read_failed_puzzle_modal_title_if_present(
        self, detect_timeout: int = 2500
    ) -> str | None:
        try:
            self.failed_puzzle_modal.wait_for(state="visible", timeout=detect_timeout)
        except TimeoutError:
            log_print("Failed puzzle modal not present; retry will not run.")
            return None

        modal_title = _FAILED_PUZZLE_MODAL_TITLE
        try:
            self.failed_puzzle_modal_title.wait_for(state="visible", timeout=1000)
            detected_title = self.failed_puzzle_modal_title.inner_text().strip()
            if detected_title:
                modal_title = detected_title
        except TimeoutError:
            pass

        log_print(f"Detected failed puzzle modal title: {modal_title}")
        return modal_title

    def read_invalid_registered_nik_reason_if_present(
        self, detect_timeout: int = 6000
    ) -> str | None:
        return self._read_simple_warning_modal_reason_if_present(
            modal=self.invalid_registered_nik_modal,
            detect_timeout=detect_timeout,
            missing_log="Invalid registered-customer NIK modal not present; continuing.",
            title_locator=self.invalid_registered_nik_modal_title,
            title_fallback=_CANNOT_TRANSACT_MODAL_TITLE,
            title_detect_log="Detected invalid NIK modal title",
            message_locator=self.invalid_registered_nik_modal_message,
            message_fallback=_INVALID_REGISTERED_NIK_MESSAGE,
            message_detect_log="Detected invalid NIK modal message",
            missing_content_log="Invalid registered-customer NIK modal became visible without the expected title or message.",
        )

    def dismiss_invalid_registered_nik_modal(self) -> None:
        self._dismiss_simple_warning_modal(
            modal=self.invalid_registered_nik_modal,
            close_button=self.invalid_registered_nik_modal_tutup,
        )

    def read_unusual_transaction_reason_if_present(
        self, detect_timeout: int = 6000
    ) -> str | None:
        return self._read_simple_warning_modal_reason_if_present(
            modal=self.unusual_transaction_modal,
            detect_timeout=detect_timeout,
            missing_log="Unusual-transaction modal not present; continuing.",
            title_locator=self.unusual_transaction_modal_title,
            title_fallback=_UNUSUAL_TRANSACTION_MODAL_TITLE,
            title_detect_log="Detected unusual-transaction modal title",
            message_locator=self.unusual_transaction_modal_message,
            message_fallback=_UNUSUAL_TRANSACTION_MESSAGE,
            message_detect_log="Detected unusual-transaction modal message",
            missing_content_log="Unusual-transaction modal became visible without the expected title or message.",
        )

    def dismiss_unusual_transaction_modal(self) -> None:
        self._dismiss_simple_warning_modal(
            modal=self.unusual_transaction_modal,
            close_button=self.unusual_transaction_modal_tutup,
        )

    def read_cannot_transact_at_base_reason_if_present(
        self, detect_timeout: int = 6000
    ) -> str | None:
        return self._read_simple_warning_modal_reason_if_present(
            modal=self.cannot_transact_at_base_modal,
            detect_timeout=detect_timeout,
            missing_log="Base-restriction modal not present; continuing.",
            title_locator=self.cannot_transact_at_base_modal_title,
            title_fallback=_CANNOT_TRANSACT_AT_BASE_TITLE,
            title_detect_log="Detected base-restriction modal title",
            missing_content_log="Base-restriction modal became visible without the expected title.",
        )

    def dismiss_cannot_transact_at_base_modal(self) -> None:
        self._dismiss_simple_warning_modal(
            modal=self.cannot_transact_at_base_modal,
            close_button=self.cannot_transact_at_base_modal_tutup,
        )

    def _dismiss_simple_warning_modal(
        self, *, modal: Locator, close_button: Locator
    ) -> None:
        SimpleWarningModal(modal).dismiss(
            close_button=close_button,
            click_locator=self.click_locator,
        )

    def _precheck_modal_locator(self) -> Locator:
        return (
            self.pelanggan_tidak_terdaftar_modal.or_(
                self.registration_request_limited_modal
            )
            .or_(self.perbarui_data_nib_pelanggan_modal)
            .or_(self.perbarui_data_pelanggan_modal)
            .or_(self.invalid_registered_nik_modal)
            .or_(self.cannot_transact_modal)
            .or_(self.fraud_modal)
            .or_(self.cannot_transact_at_base_modal)
            .or_(self.unusual_transaction_modal)
            .or_(self.nik_mismatch_modal)
        )

    # Temporary compatibility wrappers for older callers.
    def close_pelanggan_tidak_terdaftar_if_needed(
        self, detect_timeout: int = 6000
    ) -> str | None:
        reason = self.read_pelanggan_tidak_terdaftar_reason_if_present(
            detect_timeout=detect_timeout
        )
        if not reason:
            return None

        self.dismiss_pelanggan_tidak_terdaftar_modal()
        self.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after pelanggan modal",
            reset_log="Closed 'Pelanggan Tidak Terdaftar'; NIK input reset.",
            dashboard_log="Closed 'Pelanggan Tidak Terdaftar'; returned to dashboard.",
        )
        return reason

    def detect_under_17_nik_if_needed(self, detect_timeout: int = 2000) -> str | None:
        reason = self.read_under_17_validation_if_present(detect_timeout=detect_timeout)
        if not reason:
            return None

        self.reset_nik_input_or_return_to_dashboard(
            reset_action_name="clearing NIK input after under-17 validation",
            reset_log="Cleared NIK input after under-17 validation message.",
            dashboard_log="Under-17 validation handled; returned to dashboard.",
        )
        return reason

    def detect_failed_puzzle_modal_if_needed(
        self, detect_timeout: int = 2500
    ) -> str | None:
        return self.read_failed_puzzle_modal_title_if_present(
            detect_timeout=detect_timeout
        )

    def close_invalid_registered_nik_if_needed(
        self, detect_timeout: int = 6000
    ) -> str | None:
        reason = self.read_invalid_registered_nik_reason_if_present(
            detect_timeout=detect_timeout
        )
        if not reason:
            return None

        self.dismiss_invalid_registered_nik_modal()
        self.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after warning modal",
            reset_log="Closed invalid registered-customer NIK modal; NIK input reset.",
            dashboard_log="Closed invalid registered-customer NIK modal; returned to dashboard.",
        )
        return reason

    def close_unusual_transaction_if_needed(
        self, detect_timeout: int = 6000
    ) -> str | None:
        reason = self.read_unusual_transaction_reason_if_present(
            detect_timeout=detect_timeout
        )
        if not reason:
            return None

        self.dismiss_unusual_transaction_modal()
        self.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after warning modal",
            reset_log="Closed unusual-transaction modal; NIK input reset.",
            dashboard_log="Closed unusual-transaction modal; returned to dashboard.",
        )
        return reason

    def close_cannot_transact_at_base_if_needed(
        self, detect_timeout: int = 6000
    ) -> str | None:
        reason = self.read_cannot_transact_at_base_reason_if_present(
            detect_timeout=detect_timeout
        )
        if not reason:
            return None

        self.dismiss_cannot_transact_at_base_modal()
        self.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after warning modal",
            reset_log="Closed base-restriction modal; NIK input reset.",
            dashboard_log="Closed base-restriction modal; returned to dashboard.",
        )
        return reason
