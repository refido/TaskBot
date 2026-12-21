"""Choose the customer type (*Jenis Pelanggan*) and continue: `DashboardCustomerType`.

A mixin of `Dashboard` (`dashboard_page.py`), split out of it in Phase R8 with no code
change. The prechecks call these methods on the dashboard object.
"""

from typing import TYPE_CHECKING

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, TimeoutError, expect

from src.shared.logging_utils import log_print
from src.web_automation.dialogs.customer_type_modal import (
    CustomerTypeModal,
)
from src.web_automation.pages.base_page import BasePage
from src.web_automation.pages.dashboard_texts import (
    _CUSTOMER_TYPE_CONSENT_MARKER,
    _CUSTOMER_TYPE_UPDATE_REQUIRED_MARKER,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from src.web_automation.pages.dashboard_texts import PrecheckModalName


class DashboardCustomerType(BasePage):
    """Dashboard methods for the customer type; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the page object or its other mixins; declared for mypy only.
        jenis_pelanggan_modal: Locator

        def is_transaction_form_ready(self, detect_timeout: int = 700) -> bool: ...

        @staticmethod
        def _is_visible(locator: Locator) -> bool: ...

        def get_visible_precheck_modal(self) -> PrecheckModalName | None: ...

        def _debug_interaction_checkpoint(
            self,
            label: str,
            *,
            target_name: str | None = None,
            target_locator: Locator | None = None,
            target_locator_factory: Callable[[], Locator] | None = None,
        ) -> None: ...

        def _debug_pause(self, label: str) -> None: ...

        def _debug_poll_interaction_states(self, label: str) -> None: ...

        def _debug_customer_type_continue_collection(self) -> Locator: ...

    def select_jenis_pelanggan_if_needed(
        self,
        detect_timeout: int = 5000,
    ) -> bool:
        try:
            self.jenis_pelanggan_modal.wait_for(
                state="visible",
                timeout=detect_timeout,
            )
        except TimeoutError:
            log_print("Jenis Pelanggan modal not present; skipping.")
            return False

        self.select_jenis_pelanggan()
        return True

    def select_jenis_pelanggan(self) -> None:
        """
        Select a usable customer type and continue.

        The target application is asynchronous. A successful Playwright click
        is therefore not treated as proof that the application accepted the
        action. Both the radio selection and the continue action are verified
        from the resulting UI state.
        """

        expect(self.jenis_pelanggan_modal).to_be_visible(timeout=15000)

        selection = self._find_customer_type_choice()
        if selection is None:
            raise RuntimeError(
                "Jenis Pelanggan modal is visible, but no usable "
                "customer-type option could be found."
            )

        option_name, choice = selection
        log_print(f"Jenis Pelanggan option selected for interaction: {option_name}")

        self._select_customer_type_with_confirmation(option_name, choice)
        self._debug_interaction_checkpoint("customer_type_radio_confirmed")
        self._debug_pause("customer_type_radio_confirmed_before_continue")

        # The button can be rendered before the backend/UI state is fully ready.
        # Wait and retry only when the SAME customer-type modal remains visible.
        self._continue_jenis_pelanggan_with_confirmation(option_name)

    def _find_customer_type_choice(
        self,
    ) -> tuple[str, Locator] | None:
        """
        Find a customer-type option without relying on generated CSS classes.

        Prefer the known business order:
        Rumah Tangga -> Usaha Mikro.

        If neither known label can be resolved, fall back to the first
        visible/enabled semantic radio control.
        """

        for option_name in (
            "Rumah Tangga",
            "Usaha Mikro",
        ):
            log_print(f"Inspecting Jenis Pelanggan option: {option_name}")

            choice = self._find_named_customer_type_choice(option_name)

            if choice is not None:
                return option_name, choice

            log_print(
                f"Jenis Pelanggan option '{option_name}' "
                "not usable; trying next option."
            )

        log_print(
            "Known Jenis Pelanggan options were not usable; "
            "trying generic radio fallback."
        )

        generic_choice = self._find_first_available_customer_type_choice()

        if generic_choice is not None:
            return "first visible/enabled customer type", generic_choice

        return None

    def _customer_type_modal_component(self) -> CustomerTypeModal:
        # Resolve current UI dependencies per call; do not cache Dashboard state.
        return CustomerTypeModal(
            page=self.page,
            modal=self.jenis_pelanggan_modal,
            is_visible=self._is_visible,
            first_usable_locator=self._first_usable_locator,
            followup_probe=self._get_customer_type_followup_state,
            checkpoint=self._debug_interaction_checkpoint,
            poll_states=self._debug_poll_interaction_states,
            continue_locator_factory=self._debug_customer_type_continue_collection,
            log=log_print,
            expect_locator=expect,
        )

    def _select_customer_type_with_confirmation(
        self,
        option_name: str,
        initial_choice: Locator,
    ) -> None:
        """
        Select the requested customer type and verify that the UI actually
        entered the checked state.

        Retrying selection is safe because the same radio option is used
        every time. We do not switch customer types merely because the
        frontend was slow to acknowledge the first click.
        """
        return self._customer_type_modal_component().select_with_confirmation(
            option_name, initial_choice
        )

    def _find_named_customer_type_choice(
        self,
        option_name: str,
    ) -> Locator | None:
        """
        Locate a customer-type option using the radio's stable value attribute.

        The wrapping label is the preferred click target because this application
        implements a custom styled radio component.
        """
        return self._customer_type_modal_component().find_named_choice(option_name)

    def _find_first_available_customer_type_choice(
        self,
    ) -> Locator | None:
        """
        Generic fallback when the known customer labels cannot be resolved.

        This allows the automation to survive markup changes while still
        avoiding generated CSS classes.
        """
        return self._customer_type_modal_component().find_first_available_choice()

    def _continue_jenis_pelanggan_with_confirmation(
        self,
        option_name: str,
    ) -> None:
        """
        Click LANJUTKAN PENJUALAN and confirm an actual state transition.

        A retry happens only when:
        - the same Jenis Pelanggan modal is still visible,
        - no known next modal/state has appeared, and
        - the previous click had a full post-click observation window.

        This avoids racing a slow target application while still recovering
        when a click was visually performed but not accepted by the app.
        """
        return self._customer_type_modal_component().continue_with_confirmation(
            option_name
        )

    def _get_customer_type_followup_state(self) -> str | None:
        """
        Detect a valid state that may appear after Jenis Pelanggan.

        Important:
        Mantine may keep the previous customer-type dialog visible briefly
        while the next modal/page is already active on top of it.
        """

        # Transaction form became available directly.
        if self.is_transaction_form_ready(detect_timeout=100):
            return "transaction_ready"

        # Optional consent page.
        consent_marker = self.page.get_by_text(
            _CUSTOMER_TYPE_CONSENT_MARKER,
        ).first

        if self._is_visible(consent_marker):
            return "consent"

        # Customer data update-required modal.
        update_required_marker = self.page.get_by_text(
            _CUSTOMER_TYPE_UPDATE_REQUIRED_MARKER,
        ).first

        if self._is_visible(update_required_marker):
            return "update_required"

        # Existing Dashboard-managed precheck modals:
        # NIB, not registered, unusual transaction, etc.
        next_modal = self.get_visible_precheck_modal()

        if next_modal is not None:
            return next_modal

        return None

    def _first_usable_locator(
        self,
        collection: Locator,
        *,
        require_enabled: bool = True,
    ) -> Locator | None:
        """
        Return the first visible/actionable locator from a collection.
        """

        try:
            count = collection.count()
        except PlaywrightError as exc:
            raise RuntimeError("Unable to inspect Jenis Pelanggan controls.") from exc

        for index in range(count):
            candidate = collection.nth(index)

            try:
                if not candidate.is_visible():
                    continue

                if require_enabled and not candidate.is_enabled():
                    continue

                return candidate

            except PlaywrightError:
                # DOM may have rerendered while inspecting.
                # Try the next current candidate.
                continue

        return None
