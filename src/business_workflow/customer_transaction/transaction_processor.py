"""The customer loop: `TransactionProcessor` works through the configured customers on one
page, runs the prechecks, the sale and the puzzle step, and records each outcome.

The account runner builds one per account through the factory that `main.py` passes in.

Since Phase R8 the logging and recording helpers live in the mixin `TransactionRecords`
(`transaction_records.py`) and the calls into the services in `TransactionServiceSteps`
(`transaction_service_steps.py`). This module keeps the loop, the two errors and every
method that builds a page object or service, because tests replace those names here.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import Enum
from functools import partial
from pathlib import Path
from typing import Final, NoReturn

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from src.business_workflow.customer_transaction.transaction_prechecks import (
    TransactionPrechecksService,
)
from src.business_workflow.pacing.rate_limiter import SkipRateLimiter
from src.business_workflow.session_recovery.sale_session_health import SaleSessionHealth
from src.business_workflow.session_recovery.session_recovery import (
    DashboardRecoveryError,
    SessionRecoveryService,
)
from src.puzzle_solving.image_matching.puzzle_solver import PuzzleSolver
from src.puzzle_solving.puzzle_solving_service import PuzzleService, PuzzleSolveOutcome
from src.puzzle_solving.slider_movement import solve_slider_with_puzzle
from src.reporting.transaction_report_coordinator import TransactionReporter
from src.shared.config import Config
from src.shared.customer_workflow import (
    CustomerUpdateFailedError,
    CustomerUpdateLoopError,
    PrecheckAction,
    UnexpectedCustomerStateError,
)
from src.shared.logging_utils import log_print, logger
from src.shared.transaction_outcome import (
    COMPLETED_OFF_RECEIPT_ROUTE,
    DASHBOARD_UNUSABLE,
    STOPPED_BY_OWNER,
    CustomerFenceError,
    TransactionConfirmationError,
    TransactionOutcome,
    UnconfirmedSaleRequiresReview,
    requires_receipt_review,
)
from src.shared.wait_times import (
    PUZZLE_IMAGE,
    PUZZLE_RESULT,
    SALE_RESULT,
    waits_of,
)
from src.web_automation.browser_session.session_state import (
    SessionExpiredError,
    is_login_page,
)
from src.web_automation.pages.base_page import ClickNotSentError
from src.web_automation.pages.dashboard_page import Dashboard
from src.web_automation.pages.login_page import Login
from src.web_automation.pages.sales_check_page import CekPenjualan
from src.web_automation.pages.sales_page import (
    CustomerInformation,
    Penjualan,
)
from src.web_automation.puzzle_capture.puzzle_image_capture import PuzzleImageCapture


class OutOfSellableStockError(RuntimeError):
    """Raised when the site reports that sellable stock is empty."""

    def __init__(self, message: str, *, reported: bool = False) -> None:
        super().__init__(message)
        self.reported = reported


class PuzzleSolveFailedError(RuntimeError):
    """Raised when the puzzle challenge could not be solved."""


class _CustomerDashboardRecoveryFailed(RuntimeError):
    """A pre-sale failure was reported and hard recovery failed."""


@dataclass(slots=True)
class _CustomerRun:
    """What `process_single_nik` knows about one customer while it runs.

    The current attempt, the three retry budgets, the customer's name and type as read
    from the sale page (kept across attempts), and the puzzle result of the current
    attempt, which `start_attempt` resets.
    """

    nik: str
    started_at: str
    attempt_number: int = 1
    session_retries_used: int = 0
    general_error_retries_used: int = 0
    update_rechecks_used: int = 0
    customer_information: CustomerInformation = field(
        default_factory=CustomerInformation
    )
    puzzle_solved: bool | None = None
    puzzle_attempts: int = 0
    puzzle_retry_count: int = 0
    puzzle_retry_process: str = ""
    navigation_failed: bool = False
    sale_submission_started: bool = False
    sale_health: SaleSessionHealth | None = None

    def start_attempt(self) -> None:
        """Forget the previous attempt's puzzle result; each attempt reports its own."""
        self.puzzle_solved = None
        self.puzzle_attempts = 0
        self.puzzle_retry_count = 0
        self.puzzle_retry_process = ""
        self.navigation_failed = False


class _AttemptEnd(Enum):
    """How an attempt of `process_single_nik` ended without a submitted sale."""

    SKIPPED = "skipped"  # A skip row is written; nothing more to do.
    RECOVER_AFTER_SKIP = (
        "recover_after_skip"  # A skip row is written; recover the session.
    )
    RESTART = "restart"  # A customer update succeeded; run the same customer again.
    # The Rekap fence held the customer just before the sale: no click, no row.
    FENCED = "fenced"


@dataclass(frozen=True, slots=True)
class _SubmittedSale:
    """A sale whose puzzle was solved: the sale page to read its result from, and the puzzle."""

    sale_page: CekPenjualan
    puzzle: PuzzleSolveOutcome


@dataclass(frozen=True, slots=True)
class _SignedOutHold:
    """A stored hold whose shop session is gone; no login has followed it yet."""

    error: SessionExpiredError
    # Whether to log in even when no customer follows. The off-receipt and interrupted
    # sales did so before DEC-094, so that the Rekap check after the run could read.
    login_without_next: bool


# The mixins are imported after every other import so that the modules they import for
# their annotations load in the same order as before the Phase R8 split.
from src.business_workflow.customer_transaction.transaction_records import (
    TransactionRecords,
)
from src.business_workflow.customer_transaction.transaction_service_steps import (
    TransactionServiceSteps,
)


class TransactionProcessor(TransactionRecords, TransactionServiceSteps):
    """Handles processing of transactions with error handling and recovery."""

    _LOAD_STATE: Final = "load"
    _MAX_KUOTA_TIMEOUT_MS: int = 1500
    _ZERO_STOCK_TIMEOUT_MS: int = 1500
    _PRE_CEK_PESANAN_BLOCKER_TIMEOUT_MS: int = 300
    _LOGGED_OUT_CHECK_TIMEOUT_MS: int = 800
    _POST_SKIP_COOLDOWN_MS: int = 300
    _MAX_WAIT_SUCCESS_MS: int = 3500
    _MAX_PUZZLE_ATTEMPTS: int = 5
    _PUZZLE_RETRY_MODAL_TIMEOUT_MS: int = 2500
    _PUZZLE_REFRESH_TIMEOUT_MS: int = 5000
    # Optional in-memory Rekap shadow evidence, set only when TASKBOT_REKAP_SHADOW=1.
    # A class default keeps processors built without __init__ on the plain sale path.
    rekap_pre_click: Callable[[str, str, CustomerInformation], None] | None = None
    # Optional private receipt recorder, set only when TASKBOT_REKAP_RECEIPT_CAPTURE=1
    # (`operator_run/rekap_receipt.py`). It reads the receipt URL before returning home.
    rekap_receipt: Callable[[str, TransactionOutcome, CekPenjualan], None] | None = None
    # Optional Rekap settlement fence, set by the API worker only with
    # TASKBOT_REKAP_SETTLEMENT=1 (DEC-091): True when another sale of the customer is
    # still being decided or was written since the run started. Asked before the
    # customer's first page step and again in every attempt just before the sale
    # (`_submit_sale`). A read error stops the run before that customer's sale
    # (`CustomerFenceError`).
    customer_fence: Callable[[str], bool] | None = None
    # Customers the fence skipped, in queue order. No sale and no report row.
    _fenced_niks: tuple[str, ...] = ()
    _PUZZLE_RETRY_PROCESS: str = "proses_penjualan"
    _PUZZLE_SOLVE_FAILED_REASON: str = "CAPTCHA solving failed"
    _SESSION_PROBE_INTERVAL_MS: int = 10 * 60 * 1000
    _MAX_SESSION_RECOVERY_RETRIES_PER_NIK: int = 1
    _MAX_GENERAL_ERROR_RETRIES_PER_NIK: int = 2
    _MAX_UPDATE_RECHECKS_PER_NIK: int = 1
    _MAX_CONSECUTIVE_DASHBOARD_FAILURES: Final = 3
    # DEC-073 with DEC-060's limit: held sales in a row that stop the operator.
    _MAX_CONSECUTIVE_REVIEW_HOLDS: Final = 2
    _MAX_TOTAL_REVIEW_HOLDS: Final = 3
    # Customers held for review whose quota event was deferred (DEC-073 mode 1).
    # A tuple class default keeps processors built without __init__ working.
    _review_hold_niks: tuple[str, ...] = ()
    _definitive_result = False
    review_stop_cause: str | None = None
    # DEC-094: at most one login per run after a possible sale, only once its hold is
    # stored, on the same page and only for the account that was signed in at the start.
    shop_profile_name: str | None = None
    _signed_out_hold: _SignedOutHold | None = None
    _hold_login_used = False
    _RETRY_PROCESS: str = "process_single_nik"

    def __init__(
        self,
        config: Config,
        page: Page,
        reporter: TransactionReporter,
        limiter: SkipRateLimiter,
    ) -> None:
        self.config = config
        self.operator_id = getattr(config, "operator_id", "operator_01")
        self.page = page
        self.reporter = reporter
        self.limiter = limiter

        self.dashboard = Dashboard(page)
        self.login = Login(page)
        self._precheck_service: TransactionPrechecksService | None = None
        self._puzzle_service: PuzzleService | None = None
        self._session_recovery_service: SessionRecoveryService | None = None
        # Execution-local invariant: a confirmed NIK must never be submitted again.
        self._confirmed_success_niks: set[str] = set()
        self._unconfirmed_transaction_niks: set[str] = set()

    def process_all_niks(
        self, *, should_stop: Callable[[], bool] | None = None
    ) -> str | None:
        """Process the queue, honoring an owner stop at the next customer boundary.

        A possible sale takes precedence over every other stop: once the current
        customer's sale is unconfirmed, any later error (out of stock, an unusable
        dashboard, session expiry, a crash or a failed report write) ends the
        operator with `UnconfirmedSaleRequiresReview`, never with another stop.
        """
        consecutive_dashboard_failures = 0
        consecutive_review_holds = 0
        for nik in self.config.nik:
            if should_stop is not None and should_stop():
                return STOPPED_BY_OWNER
            if self._fence_holds(str(nik)):
                self._note_fenced(str(nik), stage="before_customer")
                continue
            if (
                self._signed_out_hold is not None
                and not self._already_handled(nik)
                and not self._login_after_hold(should_stop)
            ):
                return STOPPED_BY_OWNER
            holds_before = len(self._review_hold_niks)
            self._definitive_result = False
            try:
                self.process_single_nik(nik)
            except CustomerFenceError:
                # Raised before this customer's click, with its journal item closed.
                raise
            except _CustomerDashboardRecoveryFailed as exc:
                # Raised only before a sale is submitted; the guard keeps the order safe.
                self._require_review_if_unconfirmed(nik, exc)
                consecutive_dashboard_failures += 1
                if (
                    consecutive_dashboard_failures
                    >= self._MAX_CONSECUTIVE_DASHBOARD_FAILURES
                ):
                    return self._stop_for_unusable_dashboard(
                        exc, consecutive_dashboard_failures
                    )
            except OutOfSellableStockError as exc:
                self._require_review_if_unconfirmed(nik, exc)
                logger.bind(
                    event="transaction.out_of_stock",
                    operator_id=self.operator_id,
                    nik=str(nik),
                ).warning(str(exc))
                self.review_stop_cause = "out_of_stock"
                break
            except DashboardRecoveryError as exc:
                # Recovery after an unconfirmed sale fails exactly when the page is
                # broken: the possible sale must still stop the run for review.
                self._require_review_if_unconfirmed(nik, exc)
                # Recovery already failed for a customer outside the pre-sale
                # error handler. Never reopen a customer to try to restore the page.
                return self._stop_for_unusable_dashboard(exc, 1)
            except Exception as exc:  # noqa: BLE001 - isolate failures between configured NIKs.
                self._require_review_if_unconfirmed(nik, exc)
                # Preserve current behavior: continue processing other NIKs.
                logger.bind(
                    event="transaction.unhandled_error",
                    operator_id=self.operator_id,
                    nik=str(nik),
                ).exception("Unhandled error while processing NIK")
                try:
                    self._handle_session_recovery()
                except DashboardRecoveryError as exc:
                    return self._stop_for_unusable_dashboard(exc, 1)
                consecutive_dashboard_failures = 0
            else:
                consecutive_dashboard_failures = 0
            self._require_review_if_unconfirmed(nik)
            if len(self._review_hold_niks) > holds_before:
                consecutive_review_holds += 1
                if consecutive_review_holds >= self._MAX_CONSECUTIVE_REVIEW_HOLDS:
                    self._stop_at_hold_limit("consecutive_holds_limit", should_stop)
                if len(self._review_hold_niks) >= self._MAX_TOTAL_REVIEW_HOLDS:
                    self._stop_at_hold_limit("total_holds_limit", should_stop)
            elif self._definitive_result:
                consecutive_review_holds = 0
        if (lost := self._end_signed_out(should_stop)) is not None:
            self._stop_signed_out(lost)
        return None

    def _stop_at_hold_limit(
        self, cause: str, should_stop: Callable[[], bool] | None
    ) -> NoReturn:
        lost = self._end_signed_out(should_stop)
        self.review_stop_cause = cause
        raise UnconfirmedSaleRequiresReview from lost

    def _end_signed_out(
        self, should_stop: Callable[[], bool] | None
    ) -> SessionExpiredError | None:
        """No customer follows: return the sign-out that still ends the run, if any."""
        hold = self._signed_out_hold
        if hold is not None and hold.login_without_next and not self._hold_login_used:
            self._login_after_hold(should_stop)
            hold = self._signed_out_hold
        return None if hold is None else hold.error

    def _stop_signed_out(
        self, error: SessionExpiredError, cause: str = "shop_signed_out"
    ) -> NoReturn:
        """Stop for review; the cause tells the Rekap check that the session is gone."""
        self.review_stop_cause = cause
        self._log_review_stop()
        raise UnconfirmedSaleRequiresReview from error

    def _login_after_hold(self, should_stop: Callable[[], bool] | None) -> bool:
        """Use the run's one login after a stored hold (DEC-094); False on an owner stop.

        Every failure, a second sign-out and another account end the operator for
        review, as every sign-out did before. The held sale is never repeated.
        """
        hold = self._signed_out_hold
        if hold is None:
            return True
        if self._hold_login_used:
            self._stop_signed_out(hold.error)
        self._hold_login_used = True
        self._log_hold_login("started")
        try:
            if not self._get_session_recovery_service().login_after_hold(should_stop):
                self._log_hold_login("stopped_by_owner")
                return False
            same_account = self._same_shop_account()
            problem = SaleSessionHealth(
                self.page, self.dashboard, self.config.url_application
            ).inspect()
        except Exception as exc:  # noqa: BLE001 - one login only; any failure stops for review.
            self._log_hold_login("failed", error_type=type(exc).__name__)
            self._stop_signed_out(hold.error)
        if not same_account:
            self._log_hold_login("account_unverified")
            self._stop_signed_out(hold.error, "shop_health_unavailable")
        if problem is not None:
            self._log_hold_login("shop_unfit")
            self._stop_signed_out(hold.error, problem)
        self._signed_out_hold = None
        self.review_stop_cause = None
        self._log_hold_login("succeeded")
        # Logging in takes a while, so ask once more before the next customer.
        return should_stop is None or not should_stop()

    def _same_shop_account(self) -> bool:
        """Whether the shop shows the profile name of the run's first login.

        A name that could not be read at either login proves nothing, so it is False.
        """
        expected = self.shop_profile_name
        if not isinstance(expected, str):
            return False
        name = self.dashboard.get_profile_name()
        return name is not None and name.split() == expected.split()

    def _log_hold_login(self, result: str, **fields: str) -> None:
        logger.bind(
            event="transaction.hold_login",
            operator_id=self.operator_id,
            result=result,
            **fields,
        ).info("Login after a held sale")

    def _log_review_stop(self) -> None:
        # The log names why the operator stops here; the report rows cannot.
        logger.bind(
            event="transaction.review_stop",
            operator_id=self.operator_id,
            stop_cause=self.review_stop_cause,
        ).warning("The shop is not fit for another sale after an uncertain one")

    @property
    def fenced_customers(self) -> tuple[str, ...]:
        """Customers skipped by the Rekap settlement fence (`customer_fence`)."""
        return self._fenced_niks

    def _fence_holds(self, nik: str) -> bool:
        """Ask the Rekap fence; a read error becomes `CustomerFenceError`."""
        fence = self.customer_fence
        if fence is None:
            return False
        try:
            return bool(fence(nik))
        except Exception as exc:
            logger.bind(
                event="transaction.rekap_fence_failed",
                operator_id=self.operator_id,
                error_type=type(exc).__name__,
            ).error("The Rekap settlement fence could not be read")
            raise CustomerFenceError(
                "The Rekap settlement fence could not be read; the run stops before "
                "this customer's sale."
            ) from exc

    def _note_fenced(self, nik: str, *, stage: str) -> None:
        self._fenced_niks = (*self._fenced_niks, nik)
        logger.bind(
            event="transaction.rekap_hold_skipped",
            operator_id=self.operator_id,
            position=len(self._fenced_niks),
            stage=stage,
        ).warning("Customer skipped: another sale is still being settled")

    def _fence_at_submit(self, run: _CustomerRun) -> bool:
        """The last check before any sale evidence or click (DEC-091).

        Every attempt, including a retry, reaches it. A held customer or a read error
        closes the customer's open quota event first, so nothing is written for a sale
        that was never attempted.
        """
        if self.customer_fence is None:
            return False
        try:
            fenced = self._fence_holds(str(run.nik))
        except CustomerFenceError:
            self._abandon_started_customer(run)
            raise
        if fenced:
            self._abandon_started_customer(run)
        return fenced

    def _abandon_started_customer(self, run: _CustomerRun) -> None:
        try:
            self.reporter.abandon_item(run.nik)
        except Exception as exc:
            raise CustomerFenceError(
                "The quota event of a customer held before the sale could not be "
                "closed; the run stops."
            ) from exc

    def _end_fenced_customer(self, run: _CustomerRun) -> None:
        """Leave the sale page of a customer held at the sale; a failure stops the run."""
        self._note_fenced(str(run.nik), stage="before_sale")
        self._handle_session_recovery()

    @property
    def review_holds(self) -> tuple[str, ...]:
        """Customers held for review whose quota event was deferred (DEC-073)."""
        return self._review_hold_niks

    def _require_review_if_unconfirmed(
        self, nik: str, cause: BaseException | None = None
    ) -> None:
        """Stop the operator for a receipt check when this customer's sale is unconfirmed."""
        if str(nik) in self._unconfirmed_transaction_niks:
            raise UnconfirmedSaleRequiresReview from cause

    def _stop_for_unusable_dashboard(self, exc: Exception, failures: int) -> str:
        logger.bind(
            event="transaction.dashboard_unusable",
            operator_id=self.operator_id,
            consecutive_failures=failures,
        ).warning(f"Stopping account processing: {exc}")
        return DASHBOARD_UNUSABLE

    def process_single_nik(self, nik: str) -> None:
        """Process a single NIK transaction.

        The retry loop runs one attempt at a time (`_run_attempt`); `_handle_attempt_error`
        decides whether an error ends the customer or retries it, and empty stock stops
        the account. A submitted sale is read only after the loop (`_confirm_sale`), so an
        uncertain result can never submit it again. Any other error once the submission
        started ends the customer as an unconfirmed sale (`_record_interrupted_sale`).
        """
        if self._already_handled(nik):
            return
        run = _CustomerRun(nik=nik, started_at=self.reporter.start_item(nik))
        try:
            self._process_started_customer(run)
        finally:
            if run.sale_health is not None:
                run.sale_health.close()

    def _already_handled(self, nik: str) -> bool:
        return (
            str(nik) in self._confirmed_success_niks
            or str(nik) in self._unconfirmed_transaction_niks
            or str(nik) in self._review_hold_niks
        )

    def _process_started_customer(self, run: _CustomerRun) -> None:
        nik = run.nik
        self._log_transaction_stage(nik, "started", attempt_number=run.attempt_number)

        while True:
            run.start_attempt()

            try:
                result = self._run_attempt(run)
            except CustomerFenceError:
                # Raised before any click: never retried, never reported as a sale.
                raise
            except Exception as exc:
                if run.sale_submission_started and not isinstance(
                    exc, PuzzleSolveFailedError
                ):
                    # The sale may have reached the shop: never retry or replay it.
                    self._record_interrupted_sale(run, exc)
                    return
                if not isinstance(exc, OutOfSellableStockError):
                    if self._handle_attempt_error(run, exc):
                        continue
                    return
                if not exc.reported:
                    self.reporter.skip_out_of_stock(
                        nik,
                        run.started_at,
                        url=self.page.url,
                        reason=str(exc),
                        nama_pengguna=run.customer_information.nama_pengguna,
                        jenis_pengguna=run.customer_information.jenis_pengguna,
                    )
                raise
            if result is _AttemptEnd.RESTART:
                continue
            break

        if result is _AttemptEnd.FENCED:
            self._end_fenced_customer(run)
        elif isinstance(result, _SubmittedSale):
            self._confirm_sale(run, result)
        else:
            if self._review_deferral_available():
                rows = self.reporter.rows
                if (
                    rows
                    and rows[-1].nik == nik
                    and rows[-1].started_at == run.started_at
                ):
                    status = rows[-1].status
                    self._definitive_result = status.startswith(
                        "skipped_"
                    ) and status not in {
                        "skipped_nik_parsing_failed",
                        "skipped_registration_request_limited",
                    }
            if result is _AttemptEnd.RECOVER_AFTER_SKIP:
                self._recover_after_recorded_skip(nik)

    def _run_attempt(self, run: _CustomerRun) -> _AttemptEnd | _SubmittedSale:
        """Run one attempt: navigation, the prechecks, then the sale and its puzzle.

        Errors go to the caller's retry loop. Returns how the attempt ended, or the
        submitted sale once its puzzle is solved.
        """
        nik = run.nik
        self._log_transaction_stage(
            nik,
            "attempt_started",
            attempt_number=run.attempt_number,
            update_rechecks_used=run.update_rechecks_used,
        )
        self._probe_session_if_due(
            reason=f"before processing NIK {nik}",
            force=run.attempt_number > 1,
        )
        self._wait_for_rate_limit()
        self._probe_session_if_due(reason=f"after wait before NIK {nik} navigation")
        try:
            navigation_outcome = self._navigate_to_transaction(nik)
        except OutOfSellableStockError, SessionExpiredError:
            raise
        except PlaywrightError, AssertionError, RuntimeError:
            run.navigation_failed = True
            self._capture_navigation_failure(nik, "customer_navigation_failed")
            raise
        if navigation_outcome == "registration_request_limited":
            self._log_transaction_stage(
                nik,
                "customer_precheck_interrupted_navigation",
                attempt_number=run.attempt_number,
                blocker="registration_request_limited",
            )
        else:
            self._log_transaction_stage(
                nik, "nik_submitted", attempt_number=run.attempt_number
            )

        try:
            precheck_action = self._handle_pre_checks(
                nik,
                run.started_at,
                allow_customer_update=(
                    run.update_rechecks_used < self._MAX_UPDATE_RECHECKS_PER_NIK
                ),
            )
        except UnexpectedCustomerStateError:
            run.navigation_failed = True
            self._capture_navigation_failure(nik, "unknown_customer_state")
            raise
        except CustomerUpdateFailedError as exc:
            if isinstance(exc.__cause__, UnexpectedCustomerStateError):
                self._capture_navigation_failure(nik, "unknown_customer_state")
            raise
        self._log_transaction_stage(
            nik,
            "customer_prechecks_resolved",
            attempt_number=run.attempt_number,
            action=precheck_action.value,
        )
        if precheck_action is PrecheckAction.SKIP:
            return _AttemptEnd.SKIPPED
        if precheck_action is PrecheckAction.SKIP_REQUIRES_RECOVERY:
            return _AttemptEnd.RECOVER_AFTER_SKIP
        if precheck_action is PrecheckAction.RESTART_AFTER_UPDATE:
            self._prepare_restart_after_update(run)
            return _AttemptEnd.RESTART
        return self._submit_sale(run)

    def _prepare_restart_after_update(self, run: _CustomerRun) -> None:
        """Count the restart after a successful customer update; a second one is terminal."""
        nik = run.nik
        if run.update_rechecks_used >= self._MAX_UPDATE_RECHECKS_PER_NIK:
            raise CustomerUpdateLoopError(
                "Customer update requested again after the allowed restart"
            )
        run.update_rechecks_used += 1
        self._record_workflow_event(
            nik,
            "same_nik_restart_after_update",
            reason="Customer update succeeded; restarting the same NIK",
        )
        logger.bind(
            event="customer.update.restart_same_nik",
            operator_id=self.operator_id,
            nik=str(nik),
            update_restart_count=run.update_rechecks_used,
        ).info("Restarting the same NIK after customer update")
        self._wait_before_update_action("restart_same_nik")

    def _record_rekap_pre_click(self, run: _CustomerRun) -> None:
        """Pass shadow evidence to the optional in-memory Rekap callback."""
        callback = self.rekap_pre_click
        if callback is None:
            return
        # The shadow check is read-only evidence. Its failure must never block,
        # retry or reclassify the sale click, so every error is discarded here.
        # Only an interpreter stop (KeyboardInterrupt, SystemExit) passes through.
        try:
            callback(run.nik, run.started_at, run.customer_information)
        except KeyboardInterrupt, SystemExit:
            raise
        except BaseException:  # noqa: BLE001, S110 - shadow evidence never affects the sale.
            pass

    def _submit_sale(self, run: _CustomerRun) -> _AttemptEnd | _SubmittedSale:
        """Check the order, submit the sale and solve its puzzle, stopping at a blocker."""
        nik = run.nik
        penjualan = Penjualan(self.page)
        run.customer_information = self._merge_customer_information(
            run.customer_information,
            self._read_customer_information(penjualan),
        )

        self._probe_session_if_due(reason=f"before cek pesanan for NIK {nik}")
        if self._check_transaction_blocker(
            penjualan,
            nik,
            run.started_at,
            stage="before cek pesanan",
            timeout_ms=self._PRE_CEK_PESANAN_BLOCKER_TIMEOUT_MS,
            customer_information=run.customer_information,
        ):
            return _AttemptEnd.SKIPPED

        penjualan.cek_pesanan()
        self._log_transaction_stage(
            nik, "order_checked", attempt_number=run.attempt_number
        )

        self._probe_session_if_due(reason=f"after cek pesanan for NIK {nik}")
        if self._check_transaction_blocker(
            penjualan,
            nik,
            run.started_at,
            stage="after cek pesanan",
            timeout_ms=max(self._MAX_KUOTA_TIMEOUT_MS, self._ZERO_STOCK_TIMEOUT_MS),
            customer_information=run.customer_information,
        ):
            return _AttemptEnd.SKIPPED

        # The last safe point: after it come the sale evidence and the click.
        if self._fence_at_submit(run):
            return _AttemptEnd.FENCED

        cek_penjualan = CekPenjualan(self.page)
        if self.rekap_pre_click is not None:
            self._record_rekap_pre_click(run)
        if self._review_deferral_available():
            health = None
            try:
                health = SaleSessionHealth(
                    self.page, self.dashboard, self.config.url_application
                )
                health.start()
            except AttributeError, PlaywrightError, ValueError:
                if health is not None:
                    health.close()
            else:
                run.sale_health = health
        run.sale_submission_started = True
        not_clicked: Exception | None = None
        try:
            cek_penjualan.proses_penjualan()
        except ClickNotSentError as exc:
            not_clicked = exc.cause
        if not_clicked is not None:
            # The button was never ready, so no sale can exist: apply the same policy
            # as for any other error before the sale.
            run.sale_submission_started = False
            if run.sale_health is not None:
                run.sale_health.close()
                run.sale_health = None
            raise not_clicked
        self._log_transaction_stage(
            nik, "sale_submitted", attempt_number=run.attempt_number
        )

        puzzle_outcome = self._solve_puzzle(nik)
        run.puzzle_solved = puzzle_outcome.solved
        if run.puzzle_solved:
            # CAPTCHA completion is not sale confirmation. Observe the result
            # outside the retry boundary so uncertainty cannot resubmit it.
            return _SubmittedSale(cek_penjualan, puzzle_outcome)
        run.puzzle_attempts = puzzle_outcome.attempts
        run.puzzle_retry_count = puzzle_outcome.retry_count
        run.puzzle_retry_process = puzzle_outcome.retry_process
        self._log_transaction_stage(
            nik,
            "puzzle_finished",
            attempt_number=run.attempt_number,
            puzzle_solved=run.puzzle_solved,
            puzzle_attempts=run.puzzle_attempts,
            puzzle_retry_count=run.puzzle_retry_count,
        )
        raise PuzzleSolveFailedError(
            self._build_puzzle_failure_reason(run.puzzle_attempts)
        )

    def _handle_attempt_error(self, run: _CustomerRun, exc: Exception) -> bool:
        """Apply the error policy to an error of one attempt; True retries the customer.

        Called from the retry loop's `except` clause, so the error is still being
        handled. The types are checked in the order of an `except` chain:
        `CustomerUpdateLoopError` is a `CustomerUpdateFailedError` and must stay
        terminal instead of reaching the general retry.
        """
        if isinstance(exc, CustomerUpdateFailedError):
            self._end_after_customer_update_failure(run, exc)
            return False
        if isinstance(exc, PuzzleSolveFailedError):
            self._end_after_puzzle_failure(run, exc)
            return False
        if isinstance(exc, SessionExpiredError):
            return self._retry_after_session_expiry(run, exc)
        return self._retry_after_error(run, exc)

    def _end_after_customer_update_failure(
        self, run: _CustomerRun, exc: CustomerUpdateFailedError
    ) -> None:
        nik = run.nik
        logger.bind(
            event="customer.update.failed",
            operator_id=self.operator_id,
            nik=str(nik),
            reason=str(exc),
        ).error("Automatic customer update failed")
        self._record_workflow_event(
            nik,
            "customer_update_failed",
            reason=str(exc),
        )
        self._report_error(run, exc)
        self._capture_failure_artifact(nik, "customer_update_failed")
        self._recover_after_customer_error(run)

    def _end_after_puzzle_failure(
        self, run: _CustomerRun, exc: PuzzleSolveFailedError
    ) -> None:
        nik = run.nik
        logger.bind(
            event="transaction.puzzle_failed",
            operator_id=self.operator_id,
            nik=str(nik),
        ).warning(str(exc))
        self.reporter.failed_puzzle_solve(
            nik,
            run.started_at,
            exc=exc,
            url=self.page.url,
            puzzle_attempts=run.puzzle_attempts,
            puzzle_retry_count=run.puzzle_retry_count,
            puzzle_retry_process=run.puzzle_retry_process,
            nama_pengguna=run.customer_information.nama_pengguna,
            jenis_pengguna=run.customer_information.jenis_pengguna,
        )
        self._definitive_result = True
        self._handle_session_recovery()

    def _retry_after_session_expiry(
        self, run: _CustomerRun, exc: SessionExpiredError
    ) -> bool:
        nik = run.nik
        logger.bind(
            event="transaction.session_expired",
            operator_id=self.operator_id,
            nik=str(nik),
            attempt_number=run.attempt_number,
            retries_used=run.session_retries_used,
            retry_limit=self._MAX_SESSION_RECOVERY_RETRIES_PER_NIK,
        ).warning(str(exc))

        if run.session_retries_used >= self._MAX_SESSION_RECOVERY_RETRIES_PER_NIK:
            self._report_error(run, exc)
            self._recover_after_customer_error(run)
            return False

        run.session_retries_used += 1
        self._record_retry(
            nik=nik,
            exc=exc,
            trigger="session_expired",
            attempt_number=run.attempt_number,
            retry_number=run.session_retries_used,
            max_retries=self._MAX_SESSION_RECOVERY_RETRIES_PER_NIK,
        )
        self._recover_after_customer_error(run, unreported_error=exc)
        run.attempt_number += 1
        return True

    def _retry_after_error(self, run: _CustomerRun, exc: Exception) -> bool:
        nik = run.nik
        if run.general_error_retries_used < self._MAX_GENERAL_ERROR_RETRIES_PER_NIK:
            if run.navigation_failed:
                self._recover_after_customer_error(run, unreported_error=exc)
            run.general_error_retries_used += 1
            logger.bind(
                event="transaction.retrying_after_general_error",
                operator_id=self.operator_id,
                nik=str(nik),
                attempt_number=run.attempt_number,
                retry_number=run.general_error_retries_used,
                retry_limit=self._MAX_GENERAL_ERROR_RETRIES_PER_NIK,
            ).warning(str(exc))
            self._record_retry(
                nik=nik,
                exc=exc,
                trigger="general_error",
                attempt_number=run.attempt_number,
                retry_number=run.general_error_retries_used,
                max_retries=self._MAX_GENERAL_ERROR_RETRIES_PER_NIK,
            )
            if not run.navigation_failed:
                self._recover_after_customer_error(run, unreported_error=exc)
            run.attempt_number += 1
            return True

        logger.bind(
            event="transaction.failed",
            operator_id=self.operator_id,
            nik=str(nik),
            attempt_number=run.attempt_number,
            retries_used=run.general_error_retries_used,
            retry_limit=self._MAX_GENERAL_ERROR_RETRIES_PER_NIK,
        ).exception("Failed processing NIK")
        self._report_error(run, exc)
        self._recover_after_customer_error(run)
        return False

    def _recover_after_customer_error(
        self, run: _CustomerRun, *, unreported_error: Exception | None = None
    ) -> None:
        try:
            self._handle_session_recovery()
        except DashboardRecoveryError as exc:
            if run.sale_submission_started:
                raise
            failure = exc
        else:
            return

        # Write the original pre-sale traceback while its handler is active.
        if unreported_error is not None:
            self._report_error(run, unreported_error)
        raise _CustomerDashboardRecoveryFailed(str(failure)) from failure

    def _report_error(self, run: _CustomerRun, exc: Exception) -> None:
        """Write the customer's error row with the current attempt's puzzle result.

        Call it only while `exc` is being handled: the reporter stores the traceback of
        the exception in hand (`traceback.format_exc()`) and classifies the row by it.
        """
        self.reporter.error(
            run.nik,
            run.started_at,
            exc=exc,
            url=self.page.url,
            puzzle_solved=run.puzzle_solved,
            puzzle_attempts=run.puzzle_attempts,
            puzzle_retry_count=run.puzzle_retry_count,
            puzzle_retry_process=run.puzzle_retry_process,
            nama_pengguna=run.customer_information.nama_pengguna,
            jenis_pengguna=run.customer_information.jenis_pengguna,
        )

    def _confirm_sale(self, run: _CustomerRun, sale: _SubmittedSale) -> None:
        """Read a submitted sale's result once; only a confirmed sale completes.

        Runs after the retry loop: an unreadable or unconfirmed result is recorded and
        never retried, so a sale cannot be submitted twice.
        """
        nik = run.nik
        self._unconfirmed_transaction_niks.add(str(nik))
        try:
            result_ms = waits_of(getattr(self, "config", None)).ms(SALE_RESULT)
            outcome = (
                sale.sale_page.wait_for_transaction_outcome()
                if result_ms is None
                else sale.sale_page.wait_for_transaction_outcome(timeout_ms=result_ms)
            )
            if not isinstance(outcome, TransactionOutcome):
                raise TransactionConfirmationError("Invalid transaction outcome")
        except Exception as exc:  # noqa: BLE001 - observation failure must be reported, never retried.
            self.review_stop_cause = "unconfirmed_result"
            self._record_unconfirmed_transaction(
                nik,
                run.started_at,
                TransactionOutcome("unknown", "confirmation_error"),
                sale.puzzle,
                run.customer_information,
                observation_error=exc,
            )
            return

        if not outcome.success_confirmed:
            if (
                self._review_deferral_available()
                and outcome.status == "unknown"
                and outcome.reason == "confirmation_timeout"
            ):
                self._review_confirmation_timeout(run, sale, outcome)
                return
            if outcome.status == "completed":
                outcome = TransactionOutcome("unknown", "missing_success_evidence")
            self._record_unconfirmed_transaction(
                nik,
                run.started_at,
                outcome,
                sale.puzzle,
                run.customer_information,
            )
            return

        if requires_receipt_review(outcome, sale.puzzle.attempts):
            self._hold_sale_for_review(run, sale, outcome)
            return

        self._unconfirmed_transaction_niks.discard(str(nik))
        self._confirmed_success_niks.add(str(nik))
        self._definitive_result = True
        if self.rekap_receipt is not None:
            self._record_rekap_receipt(run, sale, outcome)
        self._finish_confirmed_sale(run, sale, outcome)

    def _review_deferral_available(self) -> bool:
        return getattr(self.reporter, "review_deferral_available", False) is True

    def _review_confirmation_timeout(
        self, run: _CustomerRun, sale: _SubmittedSale, outcome: TransactionOutcome
    ) -> None:
        health = run.sale_health
        original_problem = (
            health.inspect() if health is not None else "shop_health_unavailable"
        )
        self._record_unconfirmed_transaction(
            run.nik,
            run.started_at,
            outcome,
            sale.puzzle,
            run.customer_information,
            recover=False,
        )
        try:
            fit = self._recover_timeout_on_same_session(health, original_problem)
        except SessionExpiredError as exc:
            self._hold_after_sign_out(run, exc, login_without_next=False)
            return
        if fit:
            self._defer_recorded_review_hold(run.nik)
        elif self.review_stop_cause is not None:
            self._log_review_stop()

    def _hold_after_sign_out(
        self, run: _CustomerRun, error: SessionExpiredError, *, login_without_next: bool
    ) -> None:
        """Store the hold first; only a stored hold may be followed by a login (DEC-094).

        Raises the sign-out, which stops the operator for review, when the hold cannot
        be stored or the shop shows a problem that a login would not mend.
        """
        problem = (
            run.sale_health.problem_besides_sign_out()
            if run.sale_health is not None
            else "shop_health_unavailable"
        )
        self.review_stop_cause = problem or "shop_signed_out"
        if problem is None:
            self._defer_recorded_review_hold(run.nik)
        if str(run.nik) not in self._review_hold_niks:
            self._log_review_stop()
            raise error
        self._signed_out_hold = _SignedOutHold(error, login_without_next)

    def _recover_timeout_on_same_session(
        self, health: SaleSessionHealth | None, original_problem: str | None
    ) -> bool:
        problem = original_problem or (
            health.inspect() if health is not None else "shop_health_unavailable"
        )
        if problem is not None or health is None:
            self.review_stop_cause = problem
        else:
            try:
                self._get_session_recovery_service().recover_dashboard_without_login()
            except SessionExpiredError:
                self.review_stop_cause = "shop_signed_out"
            except DashboardRecoveryError, PlaywrightError:
                self.review_stop_cause = health.inspect() or DASHBOARD_UNUSABLE
            else:
                self.review_stop_cause = health.inspect()
        if self.review_stop_cause == "shop_signed_out":
            raise SessionExpiredError("The submitted sale's shop session expired")
        return self.review_stop_cause is None

    def _hold_sale_for_review(
        self, run: _CustomerRun, sale: _SubmittedSale, outcome: TransactionOutcome
    ) -> None:
        """Hold a first-attempt completion off the receipt route for review (DEC-073).

        The customer is recorded as an unconfirmed sale with its own reason, and its
        quota event stays open. When the journal can defer the event
        (`TASKBOT_QUOTA_DEFERRED_EVENTS=1`), the operator continues; otherwise the
        customer stays unconfirmed and the operator stops for review (DEC-053).
        """
        nik = run.nik
        diagnostics = outcome.diagnostics
        held = TransactionOutcome(
            "unknown",
            COMPLETED_OFF_RECEIPT_ROUTE,
            outcome.evidence,
            diagnostics=(
                replace(diagnostics, review_flag="off_receipt_first_attempt")
                if diagnostics is not None
                else None
            ),
        )
        deferrable = self._review_deferral_available()
        self._record_unconfirmed_transaction(
            nik,
            run.started_at,
            held,
            sale.puzzle,
            run.customer_information,
            recover=not deferrable,
        )
        if deferrable:
            try:
                self._get_session_recovery_service().recover_dashboard_without_login()
            except SessionExpiredError as exc:
                self._hold_after_sign_out(run, exc, login_without_next=True)
                return
        self._defer_recorded_review_hold(nik)

    def _defer_recorded_review_hold(self, nik: str) -> None:
        defer = getattr(self.reporter, "defer_review_hold", None)
        if not callable(defer):
            return
        try:
            deferred = defer() is True
        except Exception:  # noqa: BLE001 - an undeferred hold stops the operator.
            self.review_stop_cause = "hold_persistence_failed"
            logger.bind(
                event="transaction.review_hold_defer_failed",
                operator_id=self.operator_id,
                nik=str(nik),
            ).exception("Could not defer the held sale; stopping for review")
            return
        if deferred:
            self.review_stop_cause = None
            self._unconfirmed_transaction_niks.discard(str(nik))
            self._review_hold_niks = (*self._review_hold_niks, str(nik))

    def _record_rekap_receipt(
        self, run: _CustomerRun, sale: _SubmittedSale, outcome: TransactionOutcome
    ) -> None:
        """Pass the confirmed receipt page to the optional private recorder."""
        callback = self.rekap_receipt
        if callback is None:
            return
        # Receipt recording is passive evidence. Its failure must never change the
        # confirmed sale, so every error is discarded here. Only an interpreter
        # stop (KeyboardInterrupt, SystemExit) passes through.
        try:
            callback(run.started_at, outcome, sale.sale_page)
        except KeyboardInterrupt, SystemExit:
            raise
        except BaseException:  # noqa: BLE001, S110 - receipt evidence never affects the sale.
            pass

    def _finish_confirmed_sale(
        self, run: _CustomerRun, sale: _SubmittedSale, outcome: TransactionOutcome
    ) -> None:
        """Checkpoint, log and report a confirmed sale, then return to the dashboard."""
        nik = run.nik
        # Success is terminal even when any post-transaction operation fails.
        try:
            checkpoint = getattr(self.reporter, "checkpoint_confirmed_sale", None)
            if callable(checkpoint):
                try:
                    checkpoint(
                        nik,
                        run.customer_information.nama_pengguna,
                        run.customer_information.jenis_pengguna,
                    )
                except Exception:  # noqa: BLE001 - still attempt the terminal write.
                    # Keep the durable open marker and still attempt the terminal write.
                    logger.bind(
                        event="report.quota_checkpoint_failed",
                        operator_id=self.operator_id,
                    ).exception("Could not checkpoint the confirmed sale")
            self._log_transaction_outcome(nik, outcome)
            self._log_transaction_stage(
                nik,
                "puzzle_finished",
                attempt_number=run.attempt_number,
                puzzle_solved=True,
                puzzle_attempts=sale.puzzle.attempts,
                puzzle_retry_count=sale.puzzle.retry_count,
            )
            try:
                self._return_to_dashboard(sale.sale_page)
            except Exception as exc:  # noqa: BLE001 - still report the confirmed sale.
                self._handle_post_processing_failure(nik, exc)

            self.reporter.complete(
                nik,
                run.started_at,
                url=self.page.url,
                puzzle_solved=True,
                puzzle_attempts=sale.puzzle.attempts,
                puzzle_retry_count=sale.puzzle.retry_count,
                puzzle_retry_process=sale.puzzle.retry_process,
                nama_pengguna=run.customer_information.nama_pengguna,
                jenis_pengguna=run.customer_information.jenis_pengguna,
            )
            self.limiter.record_success()
            self._log_transaction_stage(
                nik, "completed", attempt_number=run.attempt_number
            )
        except Exception as exc:  # noqa: BLE001 - never retry a confirmed sale.
            self._handle_post_processing_failure(nik, exc)

    def _recover_after_recorded_skip(self, nik: str) -> None:
        """Recover the session after a skip that needs it; the skip row stays as recorded."""
        # This NIK already has a terminal skip row. Recovery must stay outside
        # the transaction retry loop, even when hard navigation also fails.
        self._record_workflow_event(nik, "skipped_nik_recovery_started")
        try:
            self._handle_session_recovery()
        except Exception as exc:  # noqa: BLE001 - preserve the recorded skip on recovery failure.
            self._record_workflow_event(
                nik,
                "skipped_nik_recovery_failed",
                reason=f"Pemulihan sesi setelah skip gagal: {exc}",
            )
        else:
            self._record_workflow_event(nik, "skipped_nik_recovery_succeeded")

    def _record_interrupted_sale(self, run: _CustomerRun, exc: Exception) -> None:
        """Handle an error after the sale submission started like an unconfirmed sale.

        The click on PROSES PENJUALAN may already have reached the shop, so the error
        is never retried: the error row carries the unconfirmed marker, the open quota
        event stays for a receipt check and the operator stops for review. A failed
        puzzle (`PuzzleSolveFailedError`) keeps its own terminal path. When the shop
        signed out and the journal can defer the event, the sale is held instead and
        the run may log in once (`_hold_after_sign_out`, DEC-094).
        """
        signed_out = (
            exc
            if isinstance(exc, SessionExpiredError)
            and self._review_deferral_available()
            else None
        )
        self._unconfirmed_transaction_niks.add(str(run.nik))
        self._record_unconfirmed_transaction(
            run.nik,
            run.started_at,
            TransactionOutcome("unknown", "sale_interrupted"),
            PuzzleSolveOutcome(
                solved=run.puzzle_solved is True,
                attempts=run.puzzle_attempts,
                retry_count=run.puzzle_retry_count,
                retry_process=run.puzzle_retry_process,
            ),
            run.customer_information,
            observation_error=exc,
            puzzle_solved=run.puzzle_solved,
            recover=signed_out is None,
        )
        if signed_out is not None:
            self._hold_after_sign_out(run, signed_out, login_without_next=True)

    def _record_unconfirmed_transaction(
        self,
        nik: str,
        started_at: str,
        outcome: TransactionOutcome,
        puzzle: PuzzleSolveOutcome,
        customer: CustomerInformation,
        *,
        observation_error: Exception | None = None,
        puzzle_solved: bool | None = True,
        recover: bool = True,
    ) -> None:
        """Persist a rejection/unknown result before recovery, without resubmission."""
        self._log_transaction_outcome(nik, outcome)
        fields = {
            "url": self.page.url,
            "nama_pengguna": customer.nama_pengguna,
            "jenis_pengguna": customer.jenis_pengguna,
        }
        skip_methods = {
            "customer_data_required": self.reporter.skip_needs_update,
            "max_kuota": self.reporter.skip_max_kuota,
            "zero_stock": self.reporter.skip_out_of_stock,
        }
        if outcome.status == "blocked" and outcome.reason in skip_methods:
            # A known rejection stays a no-sale outcome if writing its skip row fails.
            self._unconfirmed_transaction_niks.discard(str(nik))
            skip_methods[outcome.reason](
                nik, started_at, reason=outcome.evidence, **fields
            )
            self._definitive_result = True
            if outcome.reason == "zero_stock":
                raise OutOfSellableStockError(outcome.evidence, reported=True)
            self.limiter.record_skip()
        else:
            self.review_stop_cause = "unconfirmed_result"
            # Use the existing error row/schema, retaining a real traceback and
            # the cause of an observation failure. Unknown sales are not replayed.
            try:
                raise TransactionConfirmationError(
                    f"Transaction outcome unconfirmed: {outcome.reason or 'unknown'}"
                ) from observation_error
            except TransactionConfirmationError as exc:
                logger.bind(
                    event="transaction.confirmation_failed",
                    operator_id=self.operator_id,
                    nik=str(nik),
                    transaction_confirmed=False,
                    reason=outcome.reason,
                ).exception("Transaction result could not be confirmed")
                self.reporter.error(
                    nik,
                    started_at,
                    exc=exc,
                    puzzle_solved=puzzle_solved,
                    puzzle_attempts=puzzle.attempts,
                    puzzle_retry_count=puzzle.retry_count,
                    puzzle_retry_process=puzzle.retry_process,
                    unconfirmed_sale=True,
                    **fields,
                )
        self._capture_failure_artifact(nik, "transaction_unconfirmed")
        if not recover:
            return
        if self._hold_login_used and str(nik) in self._unconfirmed_transaction_niks:
            # The run already logged in once after a possible sale (DEC-094).
            self._get_session_recovery_service().recover_dashboard_without_login()
        else:
            self._handle_session_recovery()

    def _navigate_to_transaction(self, nik: str) -> str | None:
        outcome = self.dashboard.catat_penjualan(nik)

        if outcome == "zero_stock":
            raise OutOfSellableStockError(
                "Stok Tabung Kosong; transaction processing stopped."
            )
        return outcome

    def _return_to_dashboard(self, cek_penjualan: CekPenjualan) -> None:
        cek_penjualan.kembali_ke_dashboard()
        self.page.wait_for_load_state(self._LOAD_STATE)
        self.dashboard.get_current_stock()

    def _check_transaction_blocker(
        self,
        penjualan: Penjualan,
        nik: str,
        started_at: str,
        stage: str,
        timeout_ms: int | None = None,
        customer_information: CustomerInformation | None = None,
    ) -> bool:
        information = customer_information or CustomerInformation()
        outcome = self._get_precheck_service().check_transaction_blocker(
            penjualan,
            nik,
            started_at,
            stage,
            timeout_ms=timeout_ms,
            nama_pengguna=information.nama_pengguna,
            jenis_pengguna=information.jenis_pengguna,
        )
        if outcome.stop_reason:
            raise OutOfSellableStockError(outcome.stop_reason, reported=True)
        return outcome.should_skip

    @staticmethod
    def _read_customer_information(penjualan: Penjualan) -> CustomerInformation:
        reader = getattr(penjualan, "read_customer_information", None)
        if reader is None:
            # Lightweight compatibility doubles and legacy page objects may not
            # expose the new scraper yet.
            return CustomerInformation()

        observed = reader()
        if isinstance(observed, CustomerInformation):
            return observed
        return CustomerInformation(
            nama_pengguna=str(getattr(observed, "nama_pengguna", "") or "").strip(),
            jenis_pengguna=str(getattr(observed, "jenis_pengguna", "") or "").strip(),
        )

    @staticmethod
    def _merge_customer_information(
        current: CustomerInformation,
        observed: CustomerInformation,
    ) -> CustomerInformation:
        """Retain the last non-empty values across bounded same-NIK retries."""
        return CustomerInformation(
            nama_pengguna=observed.nama_pengguna or current.nama_pengguna,
            jenis_pengguna=observed.jenis_pengguna or current.jenis_pengguna,
        )

    def _get_precheck_service(self) -> TransactionPrechecksService:
        service = getattr(self, "_precheck_service", None)
        if service is None:
            service = TransactionPrechecksService(
                page=self.page,
                dashboard=self.dashboard,
                reporter=self.reporter,
                limiter=self.limiter,
                post_skip_cooldown_ms=self._POST_SKIP_COOLDOWN_MS,
                max_kuota_timeout_ms=self._MAX_KUOTA_TIMEOUT_MS,
                zero_stock_timeout_ms=self._ZERO_STOCK_TIMEOUT_MS,
                log_func=log_print,
            )
            self._precheck_service = service
        return service

    def _get_puzzle_service(self) -> PuzzleService:
        service = getattr(self, "_puzzle_service", None)
        if service is None:
            waits = waits_of(self.config)
            helpers_factory: Callable[[Page], PuzzleImageCapture] = PuzzleImageCapture
            slider_solver = solve_slider_with_puzzle
            run_dir = getattr(
                getattr(self.config, "run_context", None), "run_dir", None
            )
            if run_dir is not None:
                artifact_root = Path(run_dir) / "artifacts"
                helpers_factory = partial(
                    PuzzleImageCapture,
                    output_dir=(artifact_root / "screenshots" / self.operator_id),
                )
                slider_solver = partial(
                    solve_slider_with_puzzle,
                    debug_root=str(artifact_root / "traces" / self.operator_id),
                    run_id=str(getattr(self.config.run_context, "run_id", "")),
                    operator_id=self.operator_id,
                )
            service = PuzzleService(
                page=self.page,
                dashboard=self.dashboard,
                operator_email=self.operator_id,
                helpers_factory=helpers_factory,
                puzzle_solver_factory=PuzzleSolver,
                slider_solver=slider_solver,
                max_attempts=self._MAX_PUZZLE_ATTEMPTS,
                max_wait_success_ms=(
                    waits.ms(PUZZLE_RESULT) or self._MAX_WAIT_SUCCESS_MS
                ),
                retry_modal_timeout_ms=self._PUZZLE_RETRY_MODAL_TIMEOUT_MS,
                refresh_timeout_ms=self._PUZZLE_REFRESH_TIMEOUT_MS,
                retry_process=self._PUZZLE_RETRY_PROCESS,
                write_debug_artifacts=getattr(
                    self.config, "puzzle_debug_artifacts", False
                ),
                log_func=log_print,
                first_image_timeout_ms=waits.ms(PUZZLE_IMAGE),
            )
            self._puzzle_service = service
        return service

    def _get_session_recovery_service(self) -> SessionRecoveryService:
        service = getattr(self, "_session_recovery_service", None)
        if service is None:
            service = SessionRecoveryService(
                page=self.page,
                config=self.config,
                dashboard=self.dashboard,
                login=self.login,
                load_state=self._LOAD_STATE,
                logged_out_check_timeout_ms=self._LOGGED_OUT_CHECK_TIMEOUT_MS,
                session_probe_interval_ms=self._SESSION_PROBE_INTERVAL_MS,
                login_page_detector=is_login_page,
            )
            self._session_recovery_service = service
        return service
