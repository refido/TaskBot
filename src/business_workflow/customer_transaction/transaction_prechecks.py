"""Prechecks for one customer: read the dashboard and pop-ups, and decide whether to sell,
skip, update the customer first or recover the session (`TransactionPrechecksService`).

The customer loop (`transaction_processor.py`) builds it once and calls it for each
customer before the sale. What to do with each dashboard pop-up is in the mixin
`precheck_modal_handlers.py`, and the stock and quota checks are in
`transaction_blocker_checks.py` (split in Phase R8).
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING, Any, Protocol

from src.shared.customer_workflow import (
    CustomerState,
    CustomerUpdateFailedError,
    CustomerUpdateLoopError,
    PrecheckAction,
    UnexpectedCustomerStateError,
    customer_update_data_from_nik,
)
from src.shared.logging_utils import log_print
from src.shared.nik_parser import NIKValidationError, parse_nik
from src.web_automation.browser_session.session_state import (
    SessionExpiredError,
    is_login_page,
)
from src.web_automation.dialogs.update_confirmation_modal import (
    UpdateConfirmationModal,
)
from src.web_automation.dialogs.update_required_modal import (
    UpdateRequiredModal,
)
from src.web_automation.dialogs.update_success_modal import (
    UpdateSuccessModal,
)
from src.web_automation.page_observation.precheck_observer import (
    BrowserPrecheckObserver,
)
from src.web_automation.pages.consent_page import ConsentPage
from src.web_automation.pages.customer_update_page import (
    CustomerUpdatePage,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from src.business_workflow.pacing.rate_limiter import SkipRateLimiter
    from src.reporting.transaction_report_coordinator import TransactionReporter
    from src.shared.nik_parser import NIKResult
    from src.web_automation.pages.dashboard_page import Dashboard


class PrecheckObserver(Protocol):
    """On-demand UI facts; callers retain probe order and state interpretation.

    Dependencies are supplied per call so replacing a page object or detector
    does not leave the observer holding an outdated reference.
    """

    def customer_entry(self, dashboard: Any, *, timeout_ms: int) -> str | None: ...

    def precheck_modal(self, dashboard: Any) -> str | None: ...

    def login_visible(
        self,
        page: Any,
        detector: Callable[..., bool],
        *,
        timeout_ms: int,
    ) -> bool: ...

    def component_visible(self, component: Any) -> bool: ...


from src.business_workflow.customer_transaction.precheck_modal_handlers import (
    PrecheckModalHandlers,
)
from src.business_workflow.customer_transaction.transaction_blocker_checks import (
    TransactionBlockerChecks,
)


class TransactionPrechecksService(PrecheckModalHandlers, TransactionBlockerChecks):
    """Encapsulates skip-or-stop checks before and during a transaction."""

    MAX_CUSTOMER_PRECHECK_TRANSITIONS = 10
    CUSTOMER_STATE_WAIT_TIMEOUT_MS = 10_000
    CUSTOMER_STATE_POLL_INTERVAL_MS = 100
    CUSTOMER_STATE_PROBE_TIMEOUT_MS = 100
    _INTERRUPT_STATES = frozenset(
        {
            CustomerState.SESSION_EXPIRED,
            CustomerState.UNDER_17,
            CustomerState.NOT_REGISTERED,
            CustomerState.REGISTRATION_REQUEST_LIMITED,
            CustomerState.INVALID_REGISTERED_NIK,
            CustomerState.NIK_MISMATCH,
            CustomerState.CANNOT_TRANSACT,
            CustomerState.FRAUD,
            CustomerState.CANNOT_TRANSACT_AT_BASE,
            CustomerState.UNUSUAL_TRANSACTION,
        }
    )
    _AFTER_UPDATE_REQUIRED_STATES = _INTERRUPT_STATES | {CustomerState.UPDATE_FORM}
    _AFTER_UPDATE_FORM_STATES = _INTERRUPT_STATES | {CustomerState.UPDATE_CONFIRMATION}
    _AFTER_UPDATE_CONFIRMATION_STATES = _INTERRUPT_STATES | {
        CustomerState.UPDATE_SUCCESS
    }

    def __init__(
        self,
        *,
        page: Page,
        dashboard: Dashboard,
        reporter: TransactionReporter,
        limiter: SkipRateLimiter,
        post_skip_cooldown_ms: int,
        max_kuota_timeout_ms: int,
        zero_stock_timeout_ms: int,
        log_func: Callable[..., None] = log_print,
        consent_page: ConsentPage | None = None,
        customer_update_page: CustomerUpdatePage | None = None,
        update_required_modal: UpdateRequiredModal | None = None,
        update_confirmation_modal: UpdateConfirmationModal | None = None,
        update_success_modal: UpdateSuccessModal | None = None,
        parse_nik_func: Callable[[str], NIKResult] = parse_nik,
        login_page_detector: Callable[..., bool] = is_login_page,
        observer: PrecheckObserver | None = None,
    ) -> None:
        self.page = page
        self.dashboard = dashboard
        self.reporter = reporter
        self.limiter = limiter
        self.post_skip_cooldown_ms = post_skip_cooldown_ms
        self.max_kuota_timeout_ms = max_kuota_timeout_ms
        self.zero_stock_timeout_ms = zero_stock_timeout_ms
        self.log_func = log_func
        self.consent_page = consent_page or ConsentPage(page)
        self.customer_update_page = customer_update_page or CustomerUpdatePage(page)
        self.update_required_modal = update_required_modal or UpdateRequiredModal(page)
        self.update_confirmation_modal = (
            update_confirmation_modal or UpdateConfirmationModal(page)
        )
        self.update_success_modal = update_success_modal or UpdateSuccessModal(page)
        self.parse_nik = parse_nik_func
        self.login_page_detector = login_page_detector
        self.observer = observer if observer is not None else BrowserPrecheckObserver()

    def handle_pre_checks(
        self,
        nik: str,
        started_at: str,
        *,
        allow_customer_update: bool = True,
    ) -> PrecheckAction:
        """Resolve and process optional customer states until a terminal action."""
        update_form_submitted = False
        update_confirmed = False
        handled_states: set[CustomerState] = set()
        self.log_func(
            "Customer precheck started",
            event="customer.precheck.started",
            nik=nik,
            url=self.page.url,
        )
        state = self._wait_for_customer_state()

        for transition in range(1, self.MAX_CUSTOMER_PRECHECK_TRANSITIONS + 1):
            self.log_func(
                "Resolved customer precheck state:",
                state.value,
                event="customer.precheck.state",
                transition=transition,
                nik=nik,
                state=state.value,
                url=self.page.url,
            )

            if state is CustomerState.SESSION_EXPIRED:
                raise SessionExpiredError(
                    "Session expired while resolving customer prechecks"
                )
            if state is CustomerState.TRANSACTION_READY:
                return PrecheckAction.CONTINUE
            if state is CustomerState.CANNOT_TRANSACT:
                return self._handle_cannot_transact(nik, started_at)
            if state is CustomerState.FRAUD:
                return self._handle_fraud(nik, started_at)
            if state is CustomerState.NIK_MISMATCH:
                self._raise_if_repeated(state, handled_states)
                action = self._handle_nik_mismatch(nik, started_at)
                if action is not PrecheckAction.CONTINUE:
                    return action
                handled_states.add(state)
                state = self._resolve_after_action(nik, state)
                continue
            if state is CustomerState.CUSTOMER_TYPE:
                self._raise_if_repeated(state, handled_states)
                self._record_workflow_event(nik, "customer_type_detected")
                self._log_customer_action(nik, state, "select_customer_type")
                if getattr(
                    self, "_customer_type_action_pending", False
                ) and self._run_customer_step(
                    self.dashboard.select_jenis_pelanggan,
                    nik=nik,
                    started_at=started_at,
                ):
                    return PrecheckAction.SKIP
                self._record_workflow_event(nik, "customer_type_selected")
                handled_states.add(state)
                state = self._resolve_after_action(nik, state)
                continue
            if state is CustomerState.NIB_REMINDER:
                self._raise_if_repeated(state, handled_states)
                self._record_workflow_event(
                    nik,
                    "customer_nib_reminder_detected",
                )
                self._log_customer_action(
                    nik,
                    state,
                    "resolve_nib_reminder",
                )

                if self._handle_nib_reminder(nik, started_at):
                    return PrecheckAction.SKIP

                self._record_workflow_event(
                    nik,
                    "customer_nib_reminder_continued",
                )

                handled_states.add(state)
                state = self._resolve_after_action(nik, state)
                continue
            if state is CustomerState.CONSENT:
                self._raise_if_repeated(state, handled_states)
                self._record_workflow_event(nik, "consent_detected")
                self._log_customer_action(nik, state, "continue_consent")
                if self._run_customer_step(
                    self.consent_page.continue_,
                    nik=nik,
                    started_at=started_at,
                ):
                    return PrecheckAction.SKIP
                self._record_workflow_event(nik, "consent_continued")
                handled_states.add(state)
                state = self._resolve_after_action(nik, state)
                continue
            if state is CustomerState.UPDATE_REQUIRED:
                self._raise_if_repeated(state, handled_states)
                self._record_workflow_event(nik, "customer_update_required")
                self._raise_if_update_disallowed(nik, allow_customer_update)
                self._log_customer_action(nik, state, "open_update_form")
                self._wait_before_update_action("open_update_form")
                if self._run_update_step(
                    self.update_required_modal.open_update_form,
                    "Customer update form could not be opened",
                    nik=nik,
                    started_at=started_at,
                ):
                    return PrecheckAction.SKIP
                self._record_workflow_event(nik, "customer_update_form_opened")
                handled_states.add(state)
                state = self._resolve_after_action(
                    nik,
                    state,
                    allowed_states=self._AFTER_UPDATE_REQUIRED_STATES,
                    update_failure_message=(
                        "Customer update form did not become the current visible state"
                    ),
                )
                continue
            if state is CustomerState.UPDATE_FORM:
                self._raise_if_repeated(state, handled_states)
                self._raise_if_update_disallowed(nik, allow_customer_update)
                self._log_customer_action(nik, state, "submit_update_form")
                try:
                    customer = customer_update_data_from_nik(self.parse_nik(nik))
                except NIKValidationError as exc:
                    return self._skip_nik_parsing_failure(nik, started_at, exc)
                except Exception as exc:
                    raise CustomerUpdateFailedError(
                        "Customer update data could not be prepared from the current NIK"
                    ) from exc
                self._wait_before_update_action("submit_update_form")
                if self._run_update_step(
                    partial(self.customer_update_page.fill_and_submit, customer),
                    "Customer update form could not be submitted",
                    nik=nik,
                    started_at=started_at,
                ):
                    return PrecheckAction.SKIP
                update_form_submitted = True
                self._record_workflow_event(nik, "customer_update_submitted")
                handled_states.add(state)
                state = self._resolve_after_action(
                    nik,
                    state,
                    allowed_states=self._AFTER_UPDATE_FORM_STATES,
                    update_failure_message=(
                        "Customer update confirmation did not appear after submission"
                    ),
                )
                continue
            if state is CustomerState.UPDATE_CONFIRMATION:
                self._raise_if_repeated(state, handled_states)
                self._record_workflow_event(
                    nik, "customer_update_confirmation_detected"
                )
                if not update_form_submitted:
                    raise CustomerUpdateFailedError(
                        "Refusing to confirm an update not submitted by this workflow"
                    )
                self._log_customer_action(nik, state, "confirm_update")
                self._wait_before_update_action("confirm_update")
                if self._run_update_step(
                    self.update_confirmation_modal.confirm_once,
                    "Customer update confirmation failed",
                    nik=nik,
                    started_at=started_at,
                ):
                    return PrecheckAction.SKIP
                update_confirmed = True
                self._record_workflow_event(nik, "customer_update_confirmed")
                handled_states.add(state)
                state = self._resolve_after_action(
                    nik,
                    state,
                    allowed_states=self._AFTER_UPDATE_CONFIRMATION_STATES,
                    update_failure_message=(
                        "Customer update success did not appear after confirmation"
                    ),
                )
                continue
            if state is CustomerState.UPDATE_SUCCESS:
                if not update_confirmed:
                    raise CustomerUpdateFailedError(
                        "Customer update success appeared before workflow confirmation"
                    )
                self._record_workflow_event(nik, "customer_update_success")
                self._log_customer_action(nik, state, "return_home")
                if self._run_update_step(
                    self.update_success_modal.return_home,
                    "Dashboard could not be restored after customer update",
                    nik=nik,
                    started_at=started_at,
                ):
                    return PrecheckAction.SKIP
                if self._handle_registration_request_limit_if_present(nik, started_at):
                    return PrecheckAction.SKIP
                if self._run_update_step(
                    partial(
                        self.dashboard.ensure_on_dashboard,
                        preserve_registration_limit=True,
                    ),
                    "Dashboard could not be restored after customer update",
                    nik=nik,
                    started_at=started_at,
                ):
                    return PrecheckAction.SKIP
                if self._handle_registration_request_limit_if_present(nik, started_at):
                    return PrecheckAction.SKIP
                self._log_customer_transition(
                    nik,
                    previous_state=state.value,
                    new_state="dashboard_ready",
                )
                return PrecheckAction.RESTART_AFTER_UPDATE
            if state is CustomerState.UNDER_17:
                if self._handle_under_17(nik, started_at):
                    return PrecheckAction.SKIP
                state = self._resolve_after_action(nik, state)
                continue
            if state is CustomerState.REGISTRATION_REQUEST_LIMITED:
                if self._handle_registration_request_limited(nik, started_at):
                    return PrecheckAction.SKIP
                state = self._resolve_after_action(nik, state)
                continue
            if state in {
                CustomerState.NOT_REGISTERED,
                CustomerState.INVALID_REGISTERED_NIK,
                CustomerState.CANNOT_TRANSACT_AT_BASE,
                CustomerState.UNUSUAL_TRANSACTION,
            }:
                if self._handle_precheck_modal(state.value, nik, started_at):
                    return PrecheckAction.SKIP
                state = self._resolve_after_action(nik, state)
                continue
            raise UnexpectedCustomerStateError(
                f"Unable to resolve customer state after NIK submission: {state.value}"
            )

        raise UnexpectedCustomerStateError(
            "Customer precheck exceeded the maximum of "
            f"{self.MAX_CUSTOMER_PRECHECK_TRANSITIONS} transitions"
        )

    def resolve_customer_state(
        self, *, after_state: CustomerState | None = None
    ) -> CustomerState:
        """Return the highest-priority current visible state without waiting."""
        self._customer_type_action_pending = False

        if self._is_login_page_visible():
            return CustomerState.SESSION_EXPIRED

        entry_outcome = self._get_visible_customer_entry()
        modal_name = self._get_visible_precheck_modal()

        # Existing terminal blockers always beat stale customer workflow pages.
        if entry_outcome == "under_17":
            return CustomerState.UNDER_17
        if modal_name and modal_name not in {"nib_reminder", "perbarui"}:
            return CustomerState(modal_name)

        for state, component in (
            (CustomerState.UPDATE_SUCCESS, self.update_success_modal),
            (CustomerState.UPDATE_CONFIRMATION, self.update_confirmation_modal),
            (CustomerState.UPDATE_FORM, self.customer_update_page),
            (CustomerState.UPDATE_REQUIRED, self.update_required_modal),
            (CustomerState.CONSENT, self.consent_page),
        ):
            if state is after_state:
                continue
            if self.observer.component_visible(component):
                return state

        if (
            modal_name == "nib_reminder"
            and after_state is not CustomerState.NIB_REMINDER
        ):
            return CustomerState.NIB_REMINDER

        if (
            modal_name == "perbarui"
            and after_state is not CustomerState.UPDATE_REQUIRED
        ):
            return CustomerState.UPDATE_REQUIRED

        if (
            entry_outcome == "customer_type"
            and after_state is not CustomerState.CUSTOMER_TYPE
        ):
            self._customer_type_action_pending = True
            return CustomerState.CUSTOMER_TYPE
        if (
            entry_outcome == "customer_type_selected"
            and after_state is not CustomerState.CUSTOMER_TYPE
        ):
            return CustomerState.CUSTOMER_TYPE
        if entry_outcome in {"transaction_ready", "transaction_blocked"}:
            return CustomerState.TRANSACTION_READY
        return CustomerState.UNKNOWN

    def _wait_for_customer_state(
        self,
        *,
        after_state: CustomerState | None = None,
        allowed_states: frozenset[CustomerState] | set[CustomerState] | None = None,
    ) -> CustomerState:
        """Wait a bounded time for any known state other than the prior state."""
        poll_ms = max(1, self.CUSTOMER_STATE_POLL_INTERVAL_MS)
        attempts = max(1, self.CUSTOMER_STATE_WAIT_TIMEOUT_MS // poll_ms)

        for attempt in range(attempts + 1):
            state = self.resolve_customer_state(after_state=after_state)
            known_next_state = (
                state is not CustomerState.UNKNOWN and state is not after_state
            )
            if known_next_state and (allowed_states is None or state in allowed_states):
                return state
            if attempt < attempts:
                self.page.wait_for_timeout(poll_ms)

        prior = after_state.value if after_state is not None else "NIK submission"
        raise UnexpectedCustomerStateError(
            "No known customer state became visible after "
            f"{prior} within {self.CUSTOMER_STATE_WAIT_TIMEOUT_MS}ms"
        )

    def _resolve_after_action(
        self,
        nik: str,
        previous_state: CustomerState,
        *,
        allowed_states: frozenset[CustomerState] | set[CustomerState] | None = None,
        update_failure_message: str | None = None,
    ) -> CustomerState:
        try:
            state = self._wait_for_customer_state(
                after_state=previous_state,
                allowed_states=allowed_states,
            )
        except UnexpectedCustomerStateError as exc:
            if update_failure_message is not None:
                raise CustomerUpdateFailedError(update_failure_message) from exc
            raise
        self._log_customer_transition(
            nik,
            previous_state=previous_state.value,
            new_state=state.value,
        )
        return state

    def _get_visible_customer_entry(self) -> str | None:
        return self.observer.customer_entry(
            self.dashboard,
            timeout_ms=self.CUSTOMER_STATE_PROBE_TIMEOUT_MS,
        )

    def _get_visible_precheck_modal(self) -> str | None:
        return self.observer.precheck_modal(self.dashboard)

    def _is_login_page_visible(self) -> bool:
        return self.observer.login_visible(
            self.page,
            self.login_page_detector,
            timeout_ms=self.CUSTOMER_STATE_PROBE_TIMEOUT_MS,
        )

    def _log_customer_action(self, nik: str, state: CustomerState, action: str) -> None:
        self.log_func(
            "Customer precheck action:",
            action,
            event="customer.precheck.action",
            nik=nik,
            state=state.value,
            action=action,
            url=self.page.url,
        )

    def _log_customer_transition(
        self, nik: str, *, previous_state: str, new_state: str
    ) -> None:
        self.log_func(
            "Customer precheck transition:",
            previous_state,
            "->",
            new_state,
            event="customer.precheck.transition",
            nik=nik,
            previous_state=previous_state,
            state=new_state,
            url=self.page.url,
        )

    def _record_workflow_event(self, nik: str, event: str, *, reason: str = "") -> None:
        callback = getattr(self.reporter, "record_workflow_event", None)
        if callback is not None:
            callback(
                nik,
                event=event,
                stage="precheck",
                url=self.page.url,
                reason=reason,
            )

    def _run_update_step(
        self,
        action: Callable[[], None],
        message: str,
        *,
        nik: str,
        started_at: str,
    ) -> bool:
        try:
            action()
        except SessionExpiredError:
            raise
        except Exception as exc:
            if self._handle_registration_request_limit_if_present(nik, started_at):
                return True
            if self._is_login_page_visible():
                raise SessionExpiredError(
                    "Session expired during the customer-update workflow"
                ) from exc
            raise CustomerUpdateFailedError(message) from exc
        return False

    def _wait_before_update_action(self, action: str) -> None:
        """Pace update work when the injected limiter supports it."""
        wait = getattr(self.limiter, "wait_before_update_action", None)
        if callable(wait):
            wait(self.page, action)

    def _run_customer_step(
        self,
        action: Callable[[], None],
        *,
        nik: str,
        started_at: str,
    ) -> bool:
        try:
            action()
        except SessionExpiredError:
            raise
        except Exception as exc:
            if self._handle_registration_request_limit_if_present(nik, started_at):
                return True
            if self._is_login_page_visible():
                raise SessionExpiredError(
                    "Session expired during customer precheck action"
                ) from exc
            raise
        return False

    def _raise_if_update_disallowed(
        self, nik: str, allow_customer_update: bool
    ) -> None:
        if allow_customer_update:
            return
        self._record_workflow_event(nik, "customer_update_required_again")
        raise CustomerUpdateLoopError(
            "Customer data was updated successfully but the same NIK "
            "requested another update"
        )

    @staticmethod
    def _raise_if_repeated(
        state: CustomerState, handled_states: set[CustomerState]
    ) -> None:
        if state in handled_states:
            raise UnexpectedCustomerStateError(
                f"Customer state repeated after its action completed: {state.value}"
            )

    def _skip_nik_parsing_failure(
        self, nik: str, started_at: str, exc: NIKValidationError
    ) -> PrecheckAction:
        reason = exc.reason
        self._record_workflow_event(nik, "nik_parsing_failed", reason=reason)
        failure_url = self.page.url
        # Persist the terminal outcome before any browser cleanup can fail.
        self.limiter.record_skip()
        self.reporter.skip_nik_parsing_failed(nik, started_at, exc=exc, url=failure_url)
        self.log_func(f"Skipping NIK {nik} ({reason}).")
        try:
            self.dashboard.ensure_on_dashboard()
            self.page.wait_for_timeout(self.post_skip_cooldown_ms)
        except Exception as cleanup_exc:  # noqa: BLE001 - cleanup cannot undo a recorded skip.
            self._record_workflow_event(
                nik,
                "nik_parsing_skip_cleanup_failed",
                reason=f"Pemulihan halaman setelah skip gagal: {cleanup_exc}",
            )
            return PrecheckAction.SKIP_REQUIRES_RECOVERY
        return PrecheckAction.SKIP
