"""Optional interaction debug probes of the dashboard: `DashboardInteractionDebug`.

A mixin of `Dashboard` (`dashboard_page.py`), split out of it in Phase R8 with no code
change. The probes do nothing unless the interaction diagnostics are switched on.
"""

import re
from collections.abc import Callable
from typing import TYPE_CHECKING

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator

from src.web_automation.page_observation.interaction_diagnostics import (
    get_page_diagnostics,
)
from src.web_automation.pages.base_page import BasePage
from src.web_automation.pages.dashboard_texts import (
    _NIB_CONTINUE_LATER_BUTTON,
    _NIB_REMINDER_TITLE,
    _NIB_TUTUP_BUTTON,
)


class DashboardInteractionDebug(BasePage):
    """Dashboard methods that record interaction diagnostics; see the module docstring."""

    if TYPE_CHECKING:
        # Set in Dashboard.__init__ or defined on Dashboard; declared for mypy only.
        cannot_transact_at_base_modal: Locator
        cannot_transact_modal: Locator
        cek_pesanan_button: Locator
        fraud_modal: Locator
        invalid_registered_nik_modal: Locator
        pelanggan_tidak_terdaftar_modal: Locator
        perbarui_data_pelanggan_modal: Locator
        registration_request_limited_modal: Locator
        unusual_transaction_modal: Locator

        @staticmethod
        def _is_visible(locator: Locator) -> bool: ...

    def debug_interaction_state(self, label: str) -> None:
        """Capture a best-effort DOM snapshot when interaction debugging is enabled."""
        diagnostics = get_page_diagnostics(getattr(self, "page", object()))
        if diagnostics is not None:
            diagnostics.debug_interaction_state(label)

    def _debug_interaction_checkpoint(
        self,
        label: str,
        *,
        target_name: str | None = None,
        target_locator: Locator | None = None,
        target_locator_factory: Callable[[], Locator] | None = None,
    ) -> None:
        diagnostics = get_page_diagnostics(getattr(self, "page", object()))
        if diagnostics is None:
            return
        self.debug_interaction_state(label)
        if target_locator is None and target_locator_factory is not None:
            try:
                target_locator = target_locator_factory()
            except Exception:  # noqa: BLE001 - diagnostic lookup must not alter workflow.
                target_locator = None
        if target_name is not None and target_locator is not None:
            diagnostics.debug_target_locator(label, target_name, target_locator)
        diagnostics.screenshot(label)

    def _debug_pause(self, label: str) -> None:
        diagnostics = get_page_diagnostics(getattr(self, "page", object()))
        if diagnostics is not None:
            diagnostics.pause(label)

    def _debug_poll_interaction_states(self, label: str) -> None:
        diagnostics = get_page_diagnostics(getattr(self, "page", object()))
        if diagnostics is None:
            return
        diagnostics.poll_state_changes(
            label,
            self._debug_interaction_state_probes(),
            duration_ms=20_000,
            interval_ms=250,
            on_change=self._debug_state_changed,
        )

    def _debug_state_changed(
        self,
        state_name: str,
        previous: bool | None,
        current: bool,
        elapsed_ms: int,
    ) -> None:
        del elapsed_ms
        if state_name != "nib_tutup_visible" or not current or previous is True:
            return
        self._debug_interaction_checkpoint(
            "nib_tutup_detected",
            target_name="NIB Tutup",
            target_locator_factory=lambda: self._debug_nib_button_collection(
                _NIB_TUTUP_BUTTON
            ),
        )
        self._debug_pause("nib_tutup_detected")

    def _debug_interaction_state_probes(self) -> dict[str, Callable[[], bool]]:
        return {
            "customer_type_modal_visible": lambda: self._debug_any_visible(
                self._debug_customer_type_modal_collection()
            ),
            "continue_button_visible": lambda: self._debug_any_visible(
                self._debug_customer_type_continue_collection()
            ),
            "nib_modal_visible": lambda: self._debug_any_visible(
                self._debug_nib_modal_collection()
            ),
            "nib_continue_visible": lambda: self._debug_any_visible(
                self._debug_nib_button_collection(_NIB_CONTINUE_LATER_BUTTON)
            ),
            "nib_tutup_visible": lambda: self._debug_any_visible(
                self._debug_nib_button_collection(_NIB_TUTUP_BUTTON)
            ),
            "transaction_form_visible": lambda: self._is_visible(
                self.cek_pesanan_button
            ),
            "other_precheck_modal_visible": self._debug_other_precheck_visible,
        }

    def _debug_customer_type_modal_collection(self) -> Locator:
        marker = re.compile(
            r"Jenis\s+Pelanggan|"
            r"Pelanggan\s+Terdaftar|"
            r"pilihan\s+jenis\s+pelanggan",
            re.IGNORECASE,
        )
        return self.page.locator("section").filter(has_text=marker)

    def _debug_customer_type_continue_collection(self) -> Locator:
        button_pattern = re.compile(
            r"^\s*LANJUTKAN\s+PENJUALAN\s*$",
            re.IGNORECASE,
        )
        return (
            self._debug_customer_type_modal_collection()
            .locator("button")
            .filter(has_text=button_pattern)
        )

    def _debug_nib_modal_collection(self) -> Locator:
        titles = self.page.locator("div.mantine-Text-root").filter(
            has_text=_NIB_REMINDER_TITLE
        )
        return self.page.locator("section").filter(has=titles)

    def _debug_nib_button_collection(self, pattern: re.Pattern[str]) -> Locator:
        return (
            self._debug_nib_modal_collection()
            .locator("button")
            .filter(has_text=pattern)
        )

    @staticmethod
    def _debug_any_visible(collection: Locator) -> bool:
        try:
            count = collection.count()
        except PlaywrightError:
            return False
        for index in range(count):
            try:
                if collection.nth(index).is_visible():
                    return True
            except PlaywrightError:
                continue
        return False

    def _debug_other_precheck_visible(self) -> bool:
        return any(
            self._is_visible(locator)
            for locator in (
                self.pelanggan_tidak_terdaftar_modal,
                self.registration_request_limited_modal,
                self.perbarui_data_pelanggan_modal,
                self.invalid_registered_nik_modal,
                self.cannot_transact_modal,
                self.fraud_modal,
                self.cannot_transact_at_base_modal,
                self.unusual_transaction_modal,
            )
        )
