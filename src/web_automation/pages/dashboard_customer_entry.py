"""Enter a customer number and wait for what the shop shows next: `DashboardCustomerEntry`.

Holds `catat_penjualan` (open *Catat Penjualan*, the sale page, and type the customer
number) and the waits for the sale form or a precheck pop-up. A mixin of `Dashboard`
(`dashboard_page.py`), split out of it in Phase R8 with no code change. The customer loop
and the prechecks call these methods on the dashboard object.
"""

from typing import TYPE_CHECKING

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, TimeoutError, expect

from src.shared.logging_utils import log_print
from src.web_automation.pages.base_page import BasePage
from src.web_automation.pages.dashboard_texts import (
    _ZERO_STOCK_CONFIRM_ATTEMPTS,
    _ZERO_STOCK_RETRY_DELAY_MS,
    CatatPenjualanOutcome,
    CustomerEntryOutcome,
    PostCustomerEntryOutcome,
    PrecheckModalName,
)


class DashboardCustomerEntry(BasePage):
    """Dashboard methods for the customer entry; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the page object or its other mixins; declared for mypy only.
        catat_penjualan_tile: Locator
        cek_pesanan_button: Locator
        jenis_pelanggan_modal: Locator
        lanjutkan_penjualan_button: Locator
        nik_input: Locator
        nik_under_17_validation: Locator
        registration_request_limited_modal: Locator
        transaction_blocker_alert: Locator
        zero_stock_modal: Locator

        def dismiss_zero_stock_modal(self) -> None: ...

        @staticmethod
        def _is_visible(locator: Locator) -> bool: ...

        def _has_visible_dialog(self) -> bool: ...

        def _has_visible_blocking_transaction_dialog(self) -> bool: ...

        def get_visible_precheck_modal(self) -> PrecheckModalName | None: ...

        def _precheck_modal_locator(self) -> Locator: ...

    def catat_penjualan(self, nik: str) -> CatatPenjualanOutcome:
        if self._is_visible(self.registration_request_limited_modal):
            log_print(
                "Customer registration request-limit modal is already visible; "
                "deferring to customer prechecks."
            )
            return "registration_request_limited"

        already_on_form = False

        try:
            self.nik_input.wait_for(
                state="visible",
                timeout=800,
            )
            already_on_form = True
            log_print("NIK input already visible; skipping tile click")
        except TimeoutError:
            pass

        if not already_on_form:
            for attempt in range(1, _ZERO_STOCK_CONFIRM_ATTEMPTS + 1):
                log_print(
                    f"Opening Catat Penjualan "
                    f"(attempt {attempt}/{_ZERO_STOCK_CONFIRM_ATTEMPTS})"
                )

                self.click_locator(
                    self.catat_penjualan_tile,
                    action_name="opening Catat Penjualan",
                    expected_text="Catat Penjualan",
                    timeout_ms=5000,
                    load_state=None,
                )

                try:
                    self.nik_input.or_(self.zero_stock_modal).first.wait_for(
                        state="visible",
                        timeout=5000,
                    )
                except TimeoutError as exc:
                    raise RuntimeError(
                        "Neither NIK input nor 'Stok Tabung Kosong' modal "
                        "appeared after clicking Catat Penjualan."
                    ) from exc

                # Normal transaction form appeared.
                if self._is_visible(self.nik_input):
                    log_print("NIK input appeared; Catat Penjualan is ready.")
                    break

                # Zero-stock modal appeared.
                if self._is_visible(self.zero_stock_modal):
                    log_print(
                        f"Stok Tabung Kosong detected "
                        f"(confirmation {attempt}/"
                        f"{_ZERO_STOCK_CONFIRM_ATTEMPTS})"
                    )

                    self.dismiss_zero_stock_modal()

                    # Do NOT immediately treat the first modal as real zero stock.
                    if attempt < _ZERO_STOCK_CONFIRM_ATTEMPTS:
                        # Before the final attempt, reload the dashboard once
                        # to avoid relying on stale frontend stock state.
                        if attempt == _ZERO_STOCK_CONFIRM_ATTEMPTS - 1:
                            log_print(
                                "Zero stock detected repeatedly; "
                                "refreshing dashboard before final confirmation."
                            )

                            self.page.reload(
                                wait_until="load",
                                timeout=10000,
                            )

                            expect(self.catat_penjualan_tile).to_be_visible(
                                timeout=8000
                            )

                        log_print(
                            f"Waiting {_ZERO_STOCK_RETRY_DELAY_MS}ms "
                            "before checking stock again."
                        )

                        self.page.wait_for_timeout(_ZERO_STOCK_RETRY_DELAY_MS)

                        continue

                    # Zero-stock was confirmed multiple times.
                    log_print(
                        "Stok Tabung Kosong confirmed after "
                        f"{_ZERO_STOCK_CONFIRM_ATTEMPTS} attempts."
                    )

                    return "zero_stock"

            else:
                # Defensive fallback. Normally the loop either breaks
                # because the NIK form appears or returns zero_stock.
                raise RuntimeError("Unable to determine Catat Penjualan state.")

            expect(self.nik_input).to_be_visible(timeout=3000)

        try:
            self.fill_input(
                self.nik_input,
                str(nik),
                action_name=f"filling NIK {nik}",
            )
        except PlaywrightError, AssertionError:
            if self._is_visible(self.registration_request_limited_modal):
                log_print(
                    "Customer registration request-limit modal interrupted NIK fill; "
                    "deferring to customer prechecks."
                )
                return "registration_request_limited"
            raise
        log_print("NIK input filled with:", nik)

        if self._is_visible(self.registration_request_limited_modal):
            log_print(
                "Customer registration request-limit modal appeared during NIK "
                "fill; deferring to customer prechecks."
            )
            return "registration_request_limited"

        # Mantine renders matching NIKs in a portal below this combobox. On a
        # same-NIK restart that suggestion can cover LANJUTKAN PENJUALAN even
        # though Playwright correctly reports the button as visible/enabled.
        # Dismiss the popup instead of force-clicking through a real overlay.
        try:
            self.nik_input.press("Escape")
        except PlaywrightError:
            if self._is_visible(self.registration_request_limited_modal):
                return "registration_request_limited"
            raise
        log_print("NIK autocomplete dismissed before continuing sale")

        if self._is_visible(self.registration_request_limited_modal):
            log_print(
                "Customer registration request-limit modal appeared before sale "
                "continuation; deferring to customer prechecks."
            )
            return "registration_request_limited"

        try:
            self.click_locator(
                self.lanjutkan_penjualan_button,
                action_name=f"continuing sale for NIK {nik}",
                expected_text="LANJUTKAN PENJUALAN",
                timeout_ms=5000,
                load_state=None,
            )
        except PlaywrightError, AssertionError:
            if self._is_visible(self.registration_request_limited_modal):
                log_print(
                    "Customer registration request-limit modal interrupted sale "
                    "continuation; deferring to customer prechecks."
                )
                return "registration_request_limited"
            raise

        log_print("Lanjutkan Penjualan button clicked")

        return "ready"

    def resolve_customer_entry(
        self, detect_timeout: int = 4000
    ) -> CustomerEntryOutcome:
        try:
            self._customer_entry_outcome_locator().first.wait_for(
                state="visible", timeout=detect_timeout
            )
        except TimeoutError:
            log_print("No customer-entry outcome detected yet; continuing checks.")
            return "unknown"

        return self.get_visible_customer_entry()

    def get_visible_customer_entry(self) -> CustomerEntryOutcome:
        """Return a non-waiting snapshot of the current customer-entry UI."""
        if self._is_visible(self.nik_under_17_validation):
            return "under_17"

        if self.get_visible_precheck_modal() is not None:
            return "precheck_modal"

        if self._is_visible(self.jenis_pelanggan_modal):
            return "customer_type"

        if self._is_visible(self.transaction_blocker_alert):
            return "transaction_blocked"

        if self._is_visible(self.cek_pesanan_button) and not self._has_visible_dialog():
            return "transaction_ready"

        return "unknown"

    def is_transaction_form_ready(self, detect_timeout: int = 700) -> bool:
        try:
            self.cek_pesanan_button.wait_for(state="visible", timeout=detect_timeout)
        except TimeoutError:
            log_print("Transaction form not ready yet; checking blocking modals.")
            return False

        if self._has_visible_blocking_transaction_dialog():
            log_print(
                "Transaction form is visible with a blocking dialog; resolving modal first."
            )
            return False

        log_print("Transaction form ready; skipping rare pre-check modal scan.")
        return True

    def wait_for_transaction_form_or_precheck_modal(
        self, detect_timeout: int = 6000
    ) -> PostCustomerEntryOutcome:
        try:
            self.cek_pesanan_button.or_(self._precheck_modal_locator()).first.wait_for(
                state="visible", timeout=detect_timeout
            )
        except TimeoutError:
            log_print("No transaction form or known pre-check modal became visible.")
            return "unknown"

        if self.is_transaction_form_ready(detect_timeout=100):
            return "transaction_ready"
        if self.get_visible_precheck_modal() is not None:
            return "precheck_modal"
        return "unknown"

    def _customer_entry_outcome_locator(self) -> Locator:
        return (
            self.nik_under_17_validation.or_(self.jenis_pelanggan_modal)
            .or_(self.cek_pesanan_button)
            .or_(self.transaction_blocker_alert)
            .or_(self._precheck_modal_locator())
        )
