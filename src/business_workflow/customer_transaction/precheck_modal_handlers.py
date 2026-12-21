"""What to do with each precheck pop-up on the dashboard: `PrecheckModalHandlers`.

For the NIK-mismatch, cannot-transact, fraud, under-17, not-registered, registration-limit,
NIB-reminder, invalid-NIK, cannot-transact-at-base and unusual-transaction pop-ups it records
the outcome and returns the precheck action. A mixin of `TransactionPrechecksService`
(`transaction_prechecks.py`), split out of it in Phase R8 with no code change.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import Error as PlaywrightError

from src.shared.customer_workflow import (
    CustomerState,
    PrecheckAction,
    UnexpectedCustomerStateError,
)
from src.web_automation.browser_session.session_state import SessionExpiredError

if TYPE_CHECKING:
    from collections.abc import Callable

    from playwright.sync_api import Page

    from src.business_workflow.pacing.rate_limiter import SkipRateLimiter
    from src.reporting.transaction_report_coordinator import TransactionReporter
    from src.web_automation.pages.dashboard_page import Dashboard


class PrecheckModalHandlers:
    """Prechecks methods for the dashboard pop-ups; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        dashboard: Dashboard
        limiter: SkipRateLimiter
        log_func: Callable[..., None]
        page: Page
        post_skip_cooldown_ms: int
        reporter: TransactionReporter

        def _get_visible_precheck_modal(self) -> str | None: ...

        def _is_login_page_visible(self) -> bool: ...

        def _log_customer_action(
            self, nik: str, state: CustomerState, action: str
        ) -> None: ...

        def _record_workflow_event(
            self, nik: str, event: str, *, reason: str = ""
        ) -> None: ...

        def _record_skip_and_cooldown(
            self,
            *,
            nik: str,
            started_at: str,
            skip_callback: Callable[[], None],
            message: str,
        ) -> None: ...

    def _handle_registration_request_limit_if_present(
        self, nik: str, started_at: str
    ) -> bool:
        if self._get_visible_precheck_modal() != "registration_request_limited":
            return False
        return self._handle_registration_request_limited(nik, started_at)

    def _handle_precheck_modal(
        self, modal_name: str, nik: str, started_at: str
    ) -> bool:
        if modal_name == "not_registered":
            return self._handle_not_registered(nik, started_at)
        if modal_name == "invalid_registered_nik":
            return self._handle_invalid_registered_nik(nik, started_at)
        if modal_name == "cannot_transact_at_base":
            return self._handle_cannot_transact_at_base(nik, started_at)
        if modal_name == "unusual_transaction":
            return self._handle_unusual_transaction(nik, started_at)
        return False

    def _handle_nik_mismatch(self, nik: str, started_at: str) -> PrecheckAction:
        self._record_workflow_event(nik, "mismatch_detected")
        self._log_customer_action(nik, CustomerState.NIK_MISMATCH, "continue_sale")
        if self.dashboard.attempt_continue_nik_mismatch():
            self._record_workflow_event(nik, "mismatch_proceeded")
            return PrecheckAction.CONTINUE

        reason = "NIK mismatch - unable to proceed with sale"
        failure_url = self.page.url
        try:
            self.dashboard.dismiss_nik_mismatch_modal()
            self.page.wait_for_timeout(self.post_skip_cooldown_ms)
        except (PlaywrightError, AssertionError, SessionExpiredError) as exc:
            self._record_workflow_event(
                nik, "mismatch_skip_cleanup_failed", reason=str(exc)
            )
        self.limiter.record_skip()
        self.reporter.skip(
            nik, started_at, "nik_mismatch", url=failure_url, reason=reason
        )
        self._record_workflow_event(nik, "mismatch_skipped", reason=reason)
        # Restore the dashboard outside the transaction retry boundary, so a
        # recovery failure cannot replace this terminal skip or replay the NIK.
        return PrecheckAction.SKIP_REQUIRES_RECOVERY

    def _handle_cannot_transact(self, nik: str, started_at: str) -> PrecheckAction:
        reason = (
            self.dashboard.read_cannot_transact_reason_if_present(detect_timeout=500)
            or "Tidak Dapat Melakukan Transaksi"
        )
        self._record_workflow_event(nik, "cannot_transact_detected", reason=reason)
        self._log_customer_action(nik, CustomerState.CANNOT_TRANSACT, "close_and_skip")
        # Persist the terminal skip before closing the modal can fail.
        self.limiter.record_skip()
        self.reporter.skip(
            nik, started_at, "cannot_transact", url=self.page.url, reason=reason
        )
        self._record_workflow_event(nik, "cannot_transact_skipped", reason=reason)
        try:
            self.dashboard.dismiss_cannot_transact_modal()
            self.page.wait_for_timeout(self.post_skip_cooldown_ms)
        except Exception as exc:  # noqa: BLE001 - cleanup cannot undo a recorded skip.
            self._record_workflow_event(
                nik, "cannot_transact_skip_cleanup_failed", reason=str(exc)
            )
        return PrecheckAction.SKIP_REQUIRES_RECOVERY

    def _handle_fraud(self, nik: str, started_at: str) -> PrecheckAction:
        reason = (
            self.dashboard.read_fraud_reason_if_present(detect_timeout=500)
            or "NIK pelanggan diblokir karena pelanggan terindikasi fraud"
        )
        self._record_workflow_event(nik, "fraud_detected", reason=reason)
        self._log_customer_action(nik, CustomerState.FRAUD, "close_and_skip")
        # Persist the terminal skip before closing the modal can fail.
        self.limiter.record_skip()
        self.reporter.skip(nik, started_at, "fraud", url=self.page.url, reason=reason)
        self._record_workflow_event(nik, "fraud_skipped", reason=reason)
        try:
            self.dashboard.dismiss_fraud_modal()
            self.page.wait_for_timeout(self.post_skip_cooldown_ms)
        except Exception as exc:  # noqa: BLE001 - cleanup cannot undo a recorded skip.
            self._record_workflow_event(
                nik, "fraud_skip_cleanup_failed", reason=str(exc)
            )
        return PrecheckAction.SKIP_REQUIRES_RECOVERY

    def _handle_under_17(self, nik: str, started_at: str) -> bool:
        under_17_reason = self.dashboard.read_under_17_validation_if_present(
            detect_timeout=500
        )
        if not under_17_reason:
            return False

        self.dashboard.reset_nik_input_or_return_to_dashboard(
            reset_action_name="clearing NIK input after under-17 validation",
            reset_log="Cleared NIK input after under-17 validation message.",
            dashboard_log="Under-17 validation handled; returned to dashboard.",
        )
        self._record_skip_and_cooldown(
            nik=nik,
            started_at=started_at,
            skip_callback=lambda: self.reporter.skip_under_17(
                nik,
                started_at,
                url=self.page.url,
            ),
            message=f"Skipping NIK {nik} ({under_17_reason}).",
        )
        return True

    def _handle_not_registered(self, nik: str, started_at: str) -> bool:
        not_registered_reason = (
            self.dashboard.read_pelanggan_tidak_terdaftar_reason_if_present(
                detect_timeout=500
            )
        )
        if not not_registered_reason:
            return False

        self.dashboard.dismiss_pelanggan_tidak_terdaftar_modal()
        self.dashboard.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after pelanggan modal",
            reset_log="Closed 'Pelanggan Tidak Terdaftar'; NIK input reset.",
            dashboard_log="Closed 'Pelanggan Tidak Terdaftar'; returned to dashboard.",
        )
        self._record_skip_and_cooldown(
            nik=nik,
            started_at=started_at,
            skip_callback=lambda: self.reporter.skip_not_registered(
                nik,
                started_at,
                url=self.page.url,
                reason=not_registered_reason,
            ),
            message=f"Skipping NIK {nik} ({not_registered_reason}).",
        )
        return True

    def _handle_registration_request_limited(self, nik: str, started_at: str) -> bool:
        reason = self.dashboard.read_registration_request_limited_reason_if_present(
            detect_timeout=500
        )
        if not reason:
            return False

        self._record_workflow_event(
            nik,
            "customer_registration_request_limited",
            reason=reason,
        )
        self.dashboard.dismiss_registration_request_limited_modal()
        self._record_workflow_event(
            nik,
            "customer_registration_request_limit_closed",
            reason=reason,
        )
        self.dashboard.reset_nik_input_or_return_to_dashboard(
            reset_action_name=(
                "resetting NIK input after customer registration request limit"
            ),
            reset_log=(
                "Closed customer registration request-limit modal; NIK input reset."
            ),
            dashboard_log=(
                "Closed customer registration request-limit modal; returned to dashboard."
            ),
        )
        self._record_skip_and_cooldown(
            nik=nik,
            started_at=started_at,
            skip_callback=lambda: self.reporter.skip(
                nik,
                started_at,
                "registration_request_limited",
                url=self.page.url,
                reason=reason,
            ),
            message=(
                f"Skipping NIK {nik} because its customer registration request "
                f"limit was reached ({reason})."
            ),
        )
        return True

    def _handle_nib_reminder(
        self,
        nik: str,
        started_at: str,
    ) -> bool:
        """
        Resolve the asynchronous Segera Lengkapi NIB modal.

        Returns:
            False:
                transaction may continue.

            True:
                transaction must be skipped.
        """

        try:
            action = self.dashboard.attempt_continue_perbarui_data_nib_pelanggan()

        except SessionExpiredError:
            raise

        except Exception as exc:
            if self._handle_registration_request_limit_if_present(
                nik,
                started_at,
            ):
                return True

            if self._is_login_page_visible():
                raise SessionExpiredError(
                    "Session expired while resolving NIB reminder"
                ) from exc

            raise

        self.log_func(
            "NIB reminder result:",
            action,
            event="customer.precheck.nib_result",
            nik=nik,
            action=action,
            url=self.page.url,
        )

        if action in {"not_present", "continued"}:
            return False

        if action == "close":
            reason = (
                "Segera Lengkapi NIB blocked the transaction; "
                "Tutup was clicked and the transaction was skipped."
            )

            self._record_workflow_event(
                nik,
                "customer_nib_reminder_closed",
                reason=reason,
            )

            # IMPORTANT:
            # attempt_continue_perbarui_data_nib_pelanggan()
            # already clicked the NIB-specific Tutup button.
            #
            # Do NOT call dismiss_perbarui_data_pelanggan_modal()
            # here because that is a different modal.
            self.dashboard.reset_nik_input_or_return_to_dashboard(
                reset_action_name=("resetting NIK input after NIB blocker"),
                reset_log=("Closed NIB blocker; NIK input reset."),
                dashboard_log=("Closed NIB blocker; returned to dashboard."),
            )

            self._record_skip_and_cooldown(
                nik=nik,
                started_at=started_at,
                skip_callback=lambda: self.reporter.skip_needs_update(
                    nik,
                    started_at,
                    url=self.page.url,
                    reason=reason,
                ),
                message=f"Skipping NIK {nik} ({reason})",
            )

            return True

        if action == "cannot_continue":
            raise UnexpectedCustomerStateError(
                "Segera Lengkapi NIB could not be resolved safely."
            )

        raise UnexpectedCustomerStateError(
            f"Unexpected NIB reminder result: {action!r}"
        )

    def _handle_invalid_registered_nik(self, nik: str, started_at: str) -> bool:
        invalid_registered_nik_reason = (
            self.dashboard.read_invalid_registered_nik_reason_if_present(
                detect_timeout=500
            )
        )
        if not invalid_registered_nik_reason:
            return False

        self.dashboard.dismiss_invalid_registered_nik_modal()
        self.dashboard.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after warning modal",
            reset_log="Closed invalid registered-customer NIK modal; NIK input reset.",
            dashboard_log="Closed invalid registered-customer NIK modal; returned to dashboard.",
        )
        self._record_skip_and_cooldown(
            nik=nik,
            started_at=started_at,
            skip_callback=lambda: self.reporter.skip_invalid_registered_nik(
                nik,
                started_at,
                url=self.page.url,
            ),
            message=f"Skipping NIK {nik} ({invalid_registered_nik_reason}).",
        )
        return True

    def _handle_cannot_transact_at_base(self, nik: str, started_at: str) -> bool:
        cannot_transact_at_base_reason = (
            self.dashboard.read_cannot_transact_at_base_reason_if_present(
                detect_timeout=500
            )
        )
        if not cannot_transact_at_base_reason:
            return False

        self.dashboard.dismiss_cannot_transact_at_base_modal()
        self.dashboard.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after warning modal",
            reset_log="Closed base-restriction modal; NIK input reset.",
            dashboard_log="Closed base-restriction modal; returned to dashboard.",
        )
        self._record_skip_and_cooldown(
            nik=nik,
            started_at=started_at,
            skip_callback=lambda: self.reporter.skip_cannot_transact_at_base(
                nik,
                started_at,
                url=self.page.url,
            ),
            message=f"Skipping NIK {nik} ({cannot_transact_at_base_reason}).",
        )
        return True

    def _handle_unusual_transaction(self, nik: str, started_at: str) -> bool:
        unusual_transaction_reason = (
            self.dashboard.read_unusual_transaction_reason_if_present(
                detect_timeout=500
            )
        )
        if not unusual_transaction_reason:
            return False

        self.dashboard.dismiss_unusual_transaction_modal()
        self.dashboard.reset_nik_input_or_return_to_dashboard(
            reset_action_name="resetting NIK input after warning modal",
            reset_log="Closed unusual-transaction modal; NIK input reset.",
            dashboard_log="Closed unusual-transaction modal; returned to dashboard.",
        )
        self._record_skip_and_cooldown(
            nik=nik,
            started_at=started_at,
            skip_callback=lambda: self.reporter.skip_unusual_transaction_at_other_base(
                nik,
                started_at,
                url=self.page.url,
            ),
            message=f"Skipping NIK {nik} ({unusual_transaction_reason}).",
        )
        return True
