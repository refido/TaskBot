"""The prompts to update customer data: *Perbarui Data Pelanggan* and the NIB reminder.

`DashboardCustomerDataPrompts` detects both prompts, continues or closes them, and handles
the NIB reminder (*Segera Lengkapi NIB*). A mixin of `Dashboard` (`dashboard_page.py`),
split out of it in Phase R8 with no code change. The prechecks call these methods on the
dashboard object.
"""

import re
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING, Literal

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError, expect

from src.shared.logging_utils import log_print
from src.web_automation.pages.base_page import BasePage
from src.web_automation.pages.dashboard_texts import (
    _NIB_CONTINUE_ATTEMPTS,
    _NIB_CONTINUE_LATER_BUTTON,
    _NIB_POST_CLICK_POLL_MS,
    _NIB_POST_CLICK_TIMEOUT_MS,
    _NIB_TUTUP_BUTTON,
    _NIB_TUTUP_CLICK_ATTEMPTS,
    _PERBARUI_DATA_PELANGGAN_CANNOT_CONTINUE_REASON,
    _PERBARUI_DATA_PELANGGAN_CLOSED_REASON,
    PerbaruiDataPelangganAction,
)

if TYPE_CHECKING:
    from playwright.sync_api import Locator


class DashboardCustomerDataPrompts(BasePage):
    """Dashboard methods for the customer-data prompts; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the page object or its other mixins; declared for mypy only.
        perbarui_data_nib_pelanggan_lanjut_nanti: Locator
        perbarui_data_nib_pelanggan_modal: Locator
        perbarui_data_nib_pelanggan_tutup: Locator
        perbarui_data_pelanggan_modal: Locator
        perbarui_data_pelanggan_tutup: Locator

        def reset_nik_input_or_return_to_dashboard(
            self,
            *,
            reset_action_name: str,
            reset_log: str,
            dashboard_log: str,
        ) -> None: ...

        @staticmethod
        def _is_visible(locator: Locator) -> bool: ...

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

        def _debug_nib_button_collection(self, pattern: re.Pattern[str]) -> Locator: ...

    def detect_perbarui_data_pelanggan_if_needed(
        self, detect_timeout: int = 6000
    ) -> bool:
        try:
            self.perbarui_data_pelanggan_modal.wait_for(
                state="visible", timeout=detect_timeout
            )
            return True
        except TimeoutError:
            log_print("Perbarui Data Pelanggan modal not present; continuing.")
            return False

    def detect_perbarui_data_nib_pelanggan_if_needed(
        self, detect_timeout: int = 6000
    ) -> bool:
        try:
            self.perbarui_data_nib_pelanggan_modal.wait_for(
                state="visible", timeout=detect_timeout
            )
            return True
        except TimeoutError:
            log_print("Perbarui Data NIB Pelanggan modal not present; continuing.")
            return False

    def continue_perbarui_data_nib_pelanggan(self) -> None:
        """Continue past the distinct Usaha Mikro NIB reminder exactly once."""
        self.perbarui_data_nib_pelanggan_modal.wait_for(state="visible", timeout=5000)
        self._debug_interaction_checkpoint(
            "nib_modal_detected",
            target_name="NIB NANTI SAJA",
            target_locator_factory=lambda: self._debug_nib_button_collection(
                _NIB_CONTINUE_LATER_BUTTON
            ),
        )
        self._debug_pause("nib_modal_detected")
        self._debug_interaction_checkpoint(
            "nib_continue_later_before_click",
            target_name="NIB NANTI SAJA",
            target_locator_factory=lambda: self._debug_nib_button_collection(
                _NIB_CONTINUE_LATER_BUTTON
            ),
        )
        try:
            self.click_locator(
                self.perbarui_data_nib_pelanggan_lanjut_nanti,
                action_name="continuing past Perbarui Data NIB Pelanggan modal",
                timeout_ms=5000,
                load_state=None,
            )
        finally:
            self._debug_interaction_checkpoint(
                "nib_continue_later_after_click",
                target_name="NIB NANTI SAJA",
                target_locator_factory=lambda: self._debug_nib_button_collection(
                    _NIB_CONTINUE_LATER_BUTTON
                ),
            )
            self._debug_poll_interaction_states("nib_continue_later_post_click_20s")
        log_print(
            "Clicked 'NANTI SAJA, LANJUT PENJUALAN' on the NIB reminder; "
            "continuing state detection."
        )

    def attempt_continue_perbarui_data_nib_pelanggan(
        self,
    ) -> PerbaruiDataPelangganAction:
        """
        Resolve the visible 'Segera Lengkapi NIB' modal.

        The important server-side behavior is asynchronous:
        after NANTI SAJA is clicked, the modal may disappear (success) OR the
        action may later be replaced with Tutup (transaction cannot continue).

        Never return "continued" merely because click() returned successfully.
        At most three Tutup attempts are shared across this entire invocation.
        """

        if not self.detect_perbarui_data_nib_pelanggan_if_needed():
            return "not_present"

        log_print("Detected 'Segera Lengkapi NIB' modal.")
        self._debug_interaction_checkpoint(
            "nib_modal_detected",
            target_name="NIB NANTI SAJA",
            target_locator_factory=lambda: self._debug_nib_button_collection(
                _NIB_CONTINUE_LATER_BUTTON
            ),
        )
        self._debug_pause("nib_modal_detected")

        # All close paths consume the same budget; helper re-entry cannot reset it.
        close_attempts = iter(range(1, _NIB_TUTUP_CLICK_ATTEMPTS + 1))

        for attempt in range(1, _NIB_CONTINUE_ATTEMPTS + 1):
            # If the server has already changed the modal to the blocker state,
            # close it immediately.
            if self._is_visible(self.perbarui_data_nib_pelanggan_tutup):
                if self._dismiss_nib_tutup_with_confirmation(
                    close_attempts=close_attempts
                ):
                    return "close"
                return "cannot_continue"

            # The modal may have disappeared while we were checking.
            if not self._is_visible(self.perbarui_data_nib_pelanggan_modal):
                return "continued"

            if not self._is_visible(self.perbarui_data_nib_pelanggan_lanjut_nanti):
                log_print(
                    "NIB modal is visible but its action is still rendering; "
                    "waiting for NANTI SAJA or Tutup."
                )

                result = self._wait_for_nib_post_click_result(
                    timeout_ms=5000,
                    allow_modal_close=True,
                    close_attempts=close_attempts,
                )
                if result == "close":
                    return "close"
                if result == "continued":
                    return "continued"

                if attempt < _NIB_CONTINUE_ATTEMPTS:
                    continue
                return "cannot_continue"

            log_print(
                "Clicking NIB continue-later action "
                f"(attempt {attempt}/{_NIB_CONTINUE_ATTEMPTS})."
            )

            self._debug_interaction_checkpoint(
                "nib_continue_later_before_click",
                target_name="NIB NANTI SAJA",
                target_locator_factory=lambda: self._debug_nib_button_collection(
                    _NIB_CONTINUE_LATER_BUTTON
                ),
            )
            try:
                self.click_locator(
                    self.perbarui_data_nib_pelanggan_lanjut_nanti,
                    action_name=(
                        "continuing transaction past 'Segera Lengkapi NIB' modal"
                    ),
                    timeout_ms=10000,
                    load_state=None,
                )
            except (PlaywrightError, AssertionError, TimeoutError) as exc:
                log_print(
                    "NIB continue-later click raised; observing the server "
                    "result before deciding whether to retry.",
                    exc,
                )
            finally:
                self._debug_interaction_checkpoint(
                    "nib_continue_later_after_click",
                    target_name="NIB NANTI SAJA",
                    target_locator_factory=lambda: self._debug_nib_button_collection(
                        _NIB_CONTINUE_LATER_BUTTON
                    ),
                )
                self._debug_poll_interaction_states("nib_continue_later_post_click_20s")

            # CRITICAL: do not return here. The target can respond slowly and
            # replace NANTI SAJA with Tutup several seconds after the click.
            result = self._wait_for_nib_post_click_result(
                timeout_ms=_NIB_POST_CLICK_TIMEOUT_MS,
                allow_modal_close=True,
                close_attempts=close_attempts,
            )

            if result == "continued":
                log_print("NIB continue-later action confirmed: modal disappeared.")
                return "continued"

            if result == "close":
                log_print(
                    "NIB continue-later was rejected by the target application; "
                    "Tutup was detected and closed."
                )
                return "close"

            # No transition after a full observation window. Re-clicking is
            # allowed only because the same modal and same continue action are
            # still visibly active.
            if attempt < _NIB_CONTINUE_ATTEMPTS:
                log_print(
                    "NIB modal remained unchanged after the full post-click "
                    "wait; retrying the continue-later action once."
                )
                self.page.wait_for_timeout(500)

        # Final defensive check before giving up.
        if self._is_visible(
            self.perbarui_data_nib_pelanggan_tutup
        ) and self._dismiss_nib_tutup_with_confirmation(close_attempts=close_attempts):
            return "close"

        if not self._is_visible(self.perbarui_data_nib_pelanggan_modal):
            return "continued"

        log_print("'Segera Lengkapi NIB' remained unresolved after verified attempts.")
        return "cannot_continue"

    def _wait_for_nib_post_click_result(
        self,
        *,
        timeout_ms: int,
        allow_modal_close: bool,
        close_attempts: Iterator[int],
    ) -> Literal["continued", "close", "pending"]:
        """
        Poll the live NIB modal until the server exposes its real result.
        """

        elapsed = 0

        while elapsed < timeout_ms:
            if not self._is_visible(self.perbarui_data_nib_pelanggan_modal):
                return "continued"

            if self._is_visible(self.perbarui_data_nib_pelanggan_tutup):
                self._debug_interaction_checkpoint(
                    "nib_tutup_detected",
                    target_name="NIB Tutup",
                    target_locator_factory=lambda: self._debug_nib_button_collection(
                        _NIB_TUTUP_BUTTON
                    ),
                )
                self._debug_pause("nib_tutup_detected")
                if allow_modal_close and self._dismiss_nib_tutup_with_confirmation(
                    close_attempts=close_attempts,
                ):
                    return "close"
                return "pending"

            self.page.wait_for_timeout(_NIB_POST_CLICK_POLL_MS)
            elapsed += _NIB_POST_CLICK_POLL_MS

        return "pending"

    def _dismiss_nib_tutup_with_confirmation(
        self,
        *,
        close_attempts: Iterator[int],
    ) -> bool:
        """
        Click the NIB-specific Tutup button and verify that this exact modal
        actually disappears. Closing is safe to retry because it is not a
        transaction mutation.
        """

        while True:
            if not self._is_visible(self.perbarui_data_nib_pelanggan_modal):
                return True

            if not self._is_visible(self.perbarui_data_nib_pelanggan_tutup):
                return False

            # Consume before attempting close, including setup/click exceptions.
            attempt = next(close_attempts, None)
            if attempt is None:
                break

            log_print(
                "Clicking Tutup on 'Segera Lengkapi NIB' "
                f"(attempt {attempt}/{_NIB_TUTUP_CLICK_ATTEMPTS})."
            )

            self._debug_interaction_checkpoint(
                "nib_tutup_before_click",
                target_name="NIB Tutup",
                target_locator_factory=lambda: self._debug_nib_button_collection(
                    _NIB_TUTUP_BUTTON
                ),
            )
            try:
                # Re-resolve from the live visible modal each attempt.
                close_button = (
                    self.perbarui_data_nib_pelanggan_modal.locator("button")
                    .filter(has_text=_NIB_TUTUP_BUTTON)
                    .filter(visible=True)
                    .first
                )

                expect(close_button).to_be_visible(timeout=5000)
                expect(close_button).to_be_enabled(timeout=5000)

                self.click_locator(
                    close_button,
                    action_name="closing 'Segera Lengkapi NIB' blocker",
                    expected_text="Tutup",
                    timeout_ms=10000,
                    load_state=None,
                )
            except (PlaywrightError, AssertionError, TimeoutError) as exc:
                log_print(
                    "Tutup click on 'Segera Lengkapi NIB' did not complete "
                    "cleanly; verifying whether the modal closed anyway.",
                    exc,
                )
            finally:
                self._debug_interaction_checkpoint(
                    "nib_tutup_after_click",
                    target_name="NIB Tutup",
                    target_locator_factory=lambda: self._debug_nib_button_collection(
                        _NIB_TUTUP_BUTTON
                    ),
                )

            try:
                self.perbarui_data_nib_pelanggan_modal.wait_for(
                    state="hidden",
                    timeout=7000,
                )
                log_print("'Segera Lengkapi NIB' modal closed.")
                return True
            except TimeoutError:
                if attempt < _NIB_TUTUP_CLICK_ATTEMPTS:
                    log_print(
                        "'Segera Lengkapi NIB' is still visible after Tutup; "
                        "reacquiring the live button and retrying."
                    )
                    self.page.wait_for_timeout(500)

        return not self._is_visible(self.perbarui_data_nib_pelanggan_modal)

    def attempt_continue_perbarui_data_pelanggan(self) -> PerbaruiDataPelangganAction:
        """Compatibility alias for the NIB-only continue-later behavior."""
        return self.attempt_continue_perbarui_data_nib_pelanggan()

    def dismiss_perbarui_data_pelanggan_modal(self) -> None:
        self.click_locator(
            self.perbarui_data_pelanggan_tutup,
            action_name="closing Perbarui Data Pelanggan modal",
            timeout_ms=5000,
            load_state=None,
        )
        self.perbarui_data_pelanggan_modal.wait_for(state="hidden", timeout=7000)

    def close_perbarui_data_pelanggan_if_needed(
        self, detect_timeout: int = 6000
    ) -> str | None:
        if not self.detect_perbarui_data_pelanggan_if_needed(
            detect_timeout=detect_timeout
        ):
            return None

        # The old attempt_continue_* name now aliases the distinct NIB flow.
        # Keep this compatibility operation scoped to the customer-data modal.
        action = "close"
        try:
            self.click_locator(
                self.perbarui_data_pelanggan_modal.get_by_role(
                    "button",
                    name=re.compile(
                        r"^\s*nanti saja,\s*lanjut (?:penjualan|transaksi)\s*$",
                        re.IGNORECASE,
                    ),
                ),
                action_name="continuing past Perbarui Data Pelanggan modal",
                timeout_ms=2000,
                load_state=None,
            )
            self.perbarui_data_pelanggan_modal.wait_for(state="hidden", timeout=7000)
            log_print(
                "Clicked 'NANTI SAJA, LANJUT TRANSAKSI' on 'Perbarui Data Pelanggan'; continuing transaction."
            )
            return None
        except TimeoutError, AssertionError:
            log_print(
                "Continue-transaction button on 'Perbarui Data Pelanggan' was not usable; closing modal instead."
            )
        except Exception as exc:  # noqa: BLE001 - fall back to closing the modal.
            action = "cannot_continue"
            log_print(
                "Failed to continue past 'Perbarui Data Pelanggan'; closing modal instead.",
                exc,
            )

        self.dismiss_perbarui_data_pelanggan_modal()
        self.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after Perbarui Data Pelanggan modal",
            reset_log="Closed 'Perbarui Data Pelanggan'; NIK input reset.",
            dashboard_log="Closed 'Perbarui Data Pelanggan'; returned to dashboard.",
        )
        if action == "cannot_continue":
            return _PERBARUI_DATA_PELANGGAN_CANNOT_CONTINUE_REASON
        return _PERBARUI_DATA_PELANGGAN_CLOSED_REASON
