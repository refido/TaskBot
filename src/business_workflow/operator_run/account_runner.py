"""Run one operator account from login to the last customer: `AccountRunner`.

`main.py` builds one per account (`_build_account_runner`) with the browser session,
reporter, database delivery and customer-loop factories; `process_account.py` calls
`run()`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import suppress
from typing import TYPE_CHECKING, Any

from src.business_workflow.operator_run import rekap_receipt, rekap_run
from src.business_workflow.operator_run.rekap_shadow import (
    enabled as rekap_shadow_enabled,
)
from src.shared.logging_utils import operator_logging_context
from src.shared.transaction_outcome import (
    DASHBOARD_UNUSABLE,
    STOPPED_BY_OWNER,
    CustomerFenceError,
    UnconfirmedSaleRequiresReview,
)

if TYPE_CHECKING:
    from src.business_workflow.operator_run.rekap_in_run import RunSettlement
    from src.database.customer_selection_preview import OutsideSales


class AccountRunner:
    """Run one account end-to-end using injected infrastructure and workflow factories."""

    _DATABASE_BATCH_SIZE = 1

    def __init__(
        self,
        *,
        reporter_factory: Callable[..., Any],
        limiter_factory: Callable[[], Any],
        browser_session_factory: Callable[..., Any],
        transaction_processor_factory: Callable[[Any, Any, Any, Any], Any],
        logger: Any,
        report_syncer: Callable[..., Any] | None = None,
        outcome: dict[str, Any] | None = None,
        database_area: str | None = None,
        outside_sales: OutsideSales | None = None,
        max_items: int | None = None,
        should_stop: Callable[[], bool] | None = None,
        settlement_factory: Callable[[Any, Any], RunSettlement] | None = None,
        customer_fence: Callable[[Sequence[str]], set[str]] | None = None,
    ) -> None:
        self.reporter_factory = reporter_factory
        self.limiter_factory = limiter_factory
        self.browser_session_factory = browser_session_factory
        self.transaction_processor_factory = transaction_processor_factory
        self.report_syncer = report_syncer
        self.logger = logger
        self.outcome = outcome if outcome is not None else {}
        self.database_area = database_area
        self.outside_sales = outside_sales
        self.max_items = max_items
        self.should_stop = should_stop
        # Set by the API worker for a run with Rekap settlement on (DEC-091).
        self.settlement_factory = settlement_factory
        # With Rekap settlement on: the customers among these whose sale is still being
        # settled. Applied to a database-queue selection and before each customer.
        self.customer_fence = customer_fence
        # Customers the selection left out for a Rekap hold in the current run.
        self._selection_held = 0

    def run(self, config: Any) -> tuple[str, bool]:
        """Return the legacy tuple, with True reserved for a clean account outcome."""
        self.outcome.clear()
        self.outcome.update(
            status="failed", execution_status="failed", persistence_status="failed"
        )
        operator_id = getattr(config, "operator_id", "") or "operator_01"
        with operator_logging_context(operator_id):
            return self._run_with_context(config, operator_id)

    def _run_with_context(self, config: Any, operator_id: str) -> tuple[str, bool]:
        reporter = self.reporter_factory(operator=operator_id)
        limiter = self.limiter_factory()
        is_successful = True
        batch_sync_configured = False
        finalization_error: Exception | None = None
        execution_status = "completed"
        persistence_status = "successful"
        requires_review = False
        stop_reason = None
        review_count = 0
        processor: Any = None
        fence_failed = False
        self._selection_held = 0
        shadow_on = rekap_shadow_enabled()
        shadow = (
            rekap_run.start(reporter, self.report_syncer, self.logger)
            if shadow_on
            else None
        )
        # With the check and settlement both off, the report files stay as they were
        # before this record existed (P4).
        if (
            shadow_on
            or self.settlement_factory is not None
            or self.customer_fence is not None
        ):
            rekap_run.record_policy(
                reporter, shadow, self.logger, switched_on=shadow_on
            )
        database_source = getattr(config, "use_database_customers", False) is True
        if database_source:
            config.nik = []

        self.logger.bind(
            event="account.run.started",
            operator_id=operator_id,
            nik_count=len(config.nik),
        ).info("Account run started")

        try:
            batch_sync_configured = self._configure_batch_sync(reporter)
            prepare = getattr(self.report_syncer, "prepare_delivery", None)
            if database_source and (not batch_sync_configured or not callable(prepare)):
                raise RuntimeError("Database customer mode requires quota delivery.")
            recovered = False
            if self._stop_requested():
                # An account that waited for a free thread: do not log in (F745).
                stop_reason = STOPPED_BY_OWNER
            elif batch_sync_configured and callable(prepare):
                try:
                    recovered = prepare(reporter) is True
                except Exception:
                    persistence_status = "failed"
                    raise

            if stop_reason is not None:
                self._log_stopped_before_login(operator_id)
            elif recovered:
                execution_status = "not_started"
                is_successful = False
                self.logger.bind(
                    event="account.previous_quota_recovered", operator_id=operator_id
                ).warning(
                    "Recovered the previous quota updates. Review the customer list before starting new sales."
                )
            else:
                if database_source:
                    select = getattr(
                        self.report_syncer, "select_customer_numbers", None
                    )
                    if not callable(select):
                        raise RuntimeError(
                            "Database customer selection is unavailable."
                        )
                    selection_options = (
                        {}
                        if self.database_area is None
                        else {
                            "area": self.database_area,
                            "outside_sales": self.outside_sales,
                        }
                    )
                    numbers = select(
                        operator_id,
                        first_processing_day=getattr(
                            config, "database_first_processing_day", False
                        ),
                        **selection_options,
                    )
                    numbers = self._without_fenced(numbers, operator_id)
                    config.nik = numbers[: self.max_items]
                    if (
                        self.outside_sales is not None
                        and self.outside_sales.reaches_target(len(config.nik))
                    ):
                        self.logger.bind(
                            event="account.database_customers.outside_target_reached",
                            operator_id=operator_id,
                        ).warning(
                            "Projected monthly outside share reaches the 30% target"
                        )
                    self.logger.bind(
                        event="account.database_customers.selected",
                        operator_id=operator_id,
                        nik_count=len(config.nik),
                    ).info("Database customer queue selected")
                if (config.nik or not database_source) and self._stop_requested():
                    stop_reason = STOPPED_BY_OWNER
                    self._log_stopped_before_login(operator_id)
                elif config.nik or not database_source:
                    # Only the shadow pilot asks the session for its guarded context.
                    session_context = (
                        self.browser_session_factory(config)
                        if shadow is None
                        else self.browser_session_factory(config, rekap_shadow=True)
                    )
                    with session_context as session:
                        if shadow is not None:
                            shadow.observe_session(session, config.url_application)
                        # Opening the browser takes a while, so ask once more (F745).
                        if self._stop_requested():
                            stop_reason = STOPPED_BY_OWNER
                            self._log_stopped_before_login(operator_id)
                        else:
                            session.initialize_session()
                            processor = self.transaction_processor_factory(
                                config, session.require_page(), reporter, limiter
                            )
                            processor.shop_profile_name = getattr(
                                session, "profile_name", None
                            )
                            if self.customer_fence is not None:
                                fence = self.customer_fence
                                processor.customer_fence = lambda nik: (
                                    nik in fence([nik])
                                )
                            if shadow is not None:
                                processor.rekap_pre_click = shadow.pre_click
                                shadow.observe_attempts(processor)
                                self._connect_settlement(
                                    shadow, processor, reporter, config.url_application
                                )
                            try:
                                reason = (
                                    processor.process_all_niks()
                                    if self.should_stop is None
                                    else processor.process_all_niks(
                                        should_stop=self.should_stop
                                    )
                                )
                            except UnconfirmedSaleRequiresReview as exc:
                                if shadow is not None:
                                    shadow.after_review(
                                        exc, session, config.url_application
                                    )
                                raise
                            if reason in (DASHBOARD_UNUSABLE, STOPPED_BY_OWNER):
                                stop_reason = reason
                            if shadow is not None:
                                shadow.after_return(
                                    reason, session, config.url_application
                                )
                elif shadow is not None:
                    shadow.skip("no_session")

        except UnconfirmedSaleRequiresReview as exc:
            is_successful = False
            execution_status = "failed"
            # A broken dashboard still ends the run. A verified last sale needs
            # no manual recovery when the journal and settlement are both clear.
            requires_review = not self._settled_all(shadow)
            if requires_review:
                self.logger.bind(
                    event="account.run.sale_unconfirmed", operator_id=operator_id
                ).warning(str(exc))
            elif getattr(processor, "review_stop_cause", None) == DASHBOARD_UNUSABLE:
                # Use the normal dashboard stop outcome after positive settlement.
                stop_reason = DASHBOARD_UNUSABLE
                is_successful = True
                execution_status = "completed"
        except Exception as exc:  # noqa: BLE001 - account boundary records all infrastructure failures.
            fence_failed = isinstance(exc, CustomerFenceError)
            if shadow is not None:
                shadow.after_crash(exc)
            is_successful = False
            execution_status = "failed"

            self.logger.bind(
                event="account.run.fatal_error",
                operator_id=operator_id,
            ).exception("Fatal account-level error")

        finally:
            holds = getattr(processor, "review_holds", ())
            if isinstance(holds, tuple) and holds and not self._settled_all(shadow):
                # DEC-073: deferred holds keep their events open for review, also
                # when the session ends with an error after them (review RD73).
                requires_review = True
            if requires_review:
                read_review_count = getattr(self.report_syncer, "review_count", None)
                if callable(read_review_count):
                    try:
                        value = read_review_count()
                        if isinstance(value, int):
                            review_count = value
                    except Exception:  # noqa: BLE001 - retain the existing review outcome.
                        review_count = len(holds) if isinstance(holds, tuple) else 0
            if shadow is not None:
                shadow.skip("no_session")
                if shadow.receipts is not None:
                    shadow.receipts.clear()
            # Processing and DB sync errors keep the existing unsuccessful-result
            # contract. Otherwise, re-raise the first finalization error after
            # cleanup; later failures are logged without replacing the primary one.
            try:
                reporter.write_files()
            except Exception as exc:  # noqa: BLE001 - still attempt final sync and close.
                persistence_status = "failed"
                if is_successful:
                    finalization_error = exc
                is_successful = False
                with suppress(Exception):  # Cleanup error reporting is best-effort.
                    self.logger.bind(
                        event="account.report_write_error",
                        operator_id=operator_id,
                    ).exception("Final report file writing failed")

            if self.report_syncer is not None:
                try:
                    if batch_sync_configured:
                        reporter.flush_pending_batches()
                        finish = getattr(self.report_syncer, "finish_delivery", None)
                        if callable(finish):
                            finish()
                    else:
                        self.report_syncer(reporter)

                except Exception:  # noqa: BLE001 - database errors must mark the account unsuccessful.
                    is_successful = False
                    persistence_status = "failed"

                    with suppress(Exception):  # Cleanup error reporting is best-effort.
                        self.logger.bind(
                            event="account.report_db_sync_error",
                            operator_id=operator_id,
                        ).exception("Report database sync failed")

                finally:
                    try:
                        close_syncer = getattr(self.report_syncer, "close", None)
                        if callable(close_syncer):
                            close_syncer()
                    except Exception as exc:  # noqa: BLE001 - preserve the primary failure.
                        persistence_status = "failed"
                        if is_successful:
                            finalization_error = exc
                        is_successful = False
                        with suppress(
                            Exception
                        ):  # Cleanup error reporting is best-effort.
                            self.logger.bind(
                                event="account.report_db_close_error",
                                operator_id=operator_id,
                            ).exception("Report database syncer close failed")

            try:
                reporter.print_summary()
            except Exception as exc:  # noqa: BLE001 - summary cannot replace a primary failure.
                persistence_status = "failed"
                if is_successful:
                    finalization_error = exc
                is_successful = False
                with suppress(Exception):  # Cleanup error reporting is best-effort.
                    self.logger.bind(
                        event="account.report_summary_error",
                        operator_id=operator_id,
                    ).exception("Final report summary printing failed")

        fenced = getattr(processor, "fenced_customers", ())
        transactions = self._transaction_outcome(
            reporter, config, fenced if isinstance(fenced, tuple) else ()
        )
        if requires_review:
            status = "needs_review"
        elif is_successful:
            status = transactions["transaction_status"] or "completed"
        else:
            status = "failed"
        if stop_reason is not None and is_successful and not requires_review:
            # A review always wins: an unconfirmed sale sets is_successful=False,
            # and a deferred hold (DEC-073) is checked here.
            status = "completed_with_errors"
            self.outcome["status_reason"] = stop_reason
        self.outcome.update(
            **transactions,
            execution_status=execution_status,
            persistence_status=persistence_status,
            status=status,
        )
        if self.customer_fence is not None or self.settlement_factory is not None:
            self.outcome["rekap_fence"] = self._fence_facts(
                shadow, fenced if isinstance(fenced, tuple) else (), fence_failed
            )
        if review_count:
            self.outcome["review"] = {
                "hold_count": review_count,
                "stop_cause": (
                    stop_reason
                    or getattr(processor, "review_stop_cause", None)
                    or (
                        "run_interrupted"
                        if execution_status == "failed"
                        else "queue_completed"
                    )
                ),
                "recovery_path": "/v1/recovery",
            }
        self.logger.bind(
            event="account.run.finished",
            operator_id=operator_id,
            success=status == "completed",
            status=status,
            execution_status=execution_status,
            persistence_status=persistence_status,
            transaction_status=transactions["transaction_status"],
        ).info("Account run finished")

        if finalization_error is not None:
            raise finalization_error

        return operator_id, status == "completed"

    def _without_fenced(self, numbers: list[str], operator_id: str) -> list[str]:
        """Drop customers whose sale is still being settled from a database selection.

        Before `max_items`, so the run still takes as many free customers as it may.
        An error stops the account before login.
        """
        if self.customer_fence is None or not numbers:
            return numbers
        try:
            fenced = self.customer_fence(numbers)
        except Exception as exc:
            raise CustomerFenceError(
                "The Rekap settlement fence could not be read; the run stops before login."
            ) from exc
        self._selection_held = len(fenced)
        if not fenced:
            return numbers
        self.logger.bind(
            event="account.database_customers.rekap_hold_skipped",
            operator_id=operator_id,
            nik_count=len(fenced),
        ).warning("Customers whose sale is still being settled were left out")
        return [number for number in numbers if number not in fenced]

    def _fence_facts(
        self,
        shadow: rekap_run.ShadowRun | None,
        fenced: tuple[str, ...],
        fence_failed: bool,
    ) -> dict[str, Any]:
        """Aggregate Rekap facts of this account for the run detail (counts and codes only).

        The same facts the log carries as `rekap_hold_skipped`, `rekap_fence_failed` and
        `account.rekap_settlement`. `settlement_state` is None when settlement never ran.
        """
        result = shadow.settlement_result if shadow is not None else None
        state = getattr(result, "state", None)
        return {
            "selection_held": self._selection_held,
            "sale_step_held": len(fenced),
            "fence_failed": fence_failed,
            "settlement_state": state if isinstance(state, str) else None,
        }

    def _stop_requested(self) -> bool:
        return self.should_stop is not None and self.should_stop()

    def _log_stopped_before_login(self, operator_id: str) -> None:
        self.logger.bind(
            event="account.run.stopped_before_login", operator_id=operator_id
        ).info("Stop requested; the account was not logged in")

    def _connect_settlement(
        self, shadow: rekap_run.ShadowRun, processor: Any, reporter: Any, shop_url: str
    ) -> None:
        """Attach the receipt recorder and the in-run settlement, each behind its switch.

        A failure leaves the run without settlement: its unconfirmed sales stay held.
        """
        shadow.receipts = rekap_receipt.attach(processor, self.report_syncer, shop_url)
        if self.settlement_factory is None:
            return
        try:
            shadow.settlement = self.settlement_factory(reporter, self.report_syncer)
        except Exception as exc:  # noqa: BLE001 - settlement never blocks a sale.
            self.logger.bind(
                event="account.rekap_settlement_unavailable",
                error_type=type(exc).__name__,
            ).warning("Rekap settlement is unavailable for this run")

    def _settled_all(self, shadow: rekap_run.ShadowRun | None) -> bool:
        """Whether settlement ran and left no sale for the owner to review."""
        result = shadow.settlement_result if shadow is not None else None
        # A settlement whose last step failed has no open event but is not finished.
        if result is None or result.state != "settled":
            return False
        count = getattr(self.report_syncer, "review_count", None)
        try:
            return callable(count) and count() == 0
        except Exception:  # noqa: BLE001 - an unreadable journal keeps the review.
            return False

    @staticmethod
    def _transaction_outcome(
        reporter: Any, config: Any, fenced: tuple[str, ...] = ()
    ) -> dict[str, Any]:
        """Count terminal rows once; workflow/retry events and summaries are not outcomes.

        A customer the Rekap fence skipped was never attempted and is not requested.
        """
        rows = getattr(reporter, "rows", None)
        counts: dict[str, int] = {}
        observed_niks: set[str] = set()
        if rows is None:
            return {"transaction_status": None}  # Legacy reporters may expose no rows.
        for row in rows:
            if not hasattr(row, "status") or not hasattr(row, "nik"):
                return {"transaction_status": None}
            counts[row.status] = counts.get(row.status, 0) + 1
            observed_niks.add(str(row.nik))
        requested_niks = {str(nik) for nik in config.nik} - set(fenced)
        remaining = len(requested_niks - observed_niks)
        counts["total"] = sum(counts.values())
        return {
            "transaction_status": (
                "completed"
                if not remaining and counts.get("completed", 0) == counts["total"]
                else "completed_with_errors"
            ),
            "counts": counts,
            "transaction_error_count": (
                counts.get("error", 0) + counts.get("failed_puzzle_solve", 0)
            ),
            "requested_nik_count": len(requested_niks),
            "processed_nik_count": len(requested_niks & observed_niks),
            "remaining_nik_count": remaining,
        }

    def _configure_batch_sync(self, reporter: Any) -> bool:
        if self.report_syncer is None:
            return False

        configure_batch_sync = getattr(reporter, "configure_batch_sync", None)
        flush_pending_batches = getattr(reporter, "flush_pending_batches", None)
        if not callable(configure_batch_sync) or not callable(flush_pending_batches):
            return False

        configure_batch_sync(
            lambda rows: self.report_syncer(reporter, rows),
            batch_size=self._DATABASE_BATCH_SIZE,
        )
        return True
