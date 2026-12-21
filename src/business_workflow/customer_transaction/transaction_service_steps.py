"""The steps the customer loop hands to its services: `TransactionServiceSteps`.

Waiting on the rate limiter, the prechecks, solving the puzzle and the session recovery
calls. `TransactionProcessor` builds the services (`_get_precheck_service`,
`_get_puzzle_service`, `_get_session_recovery_service`). A mixin of `TransactionProcessor`
(`transaction_processor.py`), split out of it in Phase R8 with no code change.
"""

from typing import TYPE_CHECKING

from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome
from src.shared.customer_workflow import PrecheckAction

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from src.business_workflow.customer_transaction.transaction_prechecks import (
        TransactionPrechecksService,
    )
    from src.business_workflow.pacing.rate_limiter import SkipRateLimiter
    from src.business_workflow.session_recovery.session_recovery import (
        SessionRecoveryService,
    )
    from src.puzzle_solving.puzzle_solving_service import PuzzleService


class TransactionServiceSteps:
    """Customer-loop methods that call the services; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        limiter: SkipRateLimiter
        page: Page
        _PUZZLE_SOLVE_FAILED_REASON: str

        def _get_precheck_service(self) -> TransactionPrechecksService: ...

        def _get_puzzle_service(self) -> PuzzleService: ...

        def _get_session_recovery_service(self) -> SessionRecoveryService: ...

    def _wait_for_rate_limit(self) -> None:
        self.limiter.wait_if_needed(self.page)

    def _wait_before_update_action(self, action: str) -> None:
        """Pace update-related actions without affecting skip pressure."""
        wait = getattr(self.limiter, "wait_before_update_action", None)
        if callable(wait):
            wait(self.page, action)

    def _handle_pre_checks(
        self,
        nik: str,
        started_at: str,
        *,
        allow_customer_update: bool,
    ) -> PrecheckAction:
        return self._get_precheck_service().handle_pre_checks(
            nik,
            started_at,
            allow_customer_update=allow_customer_update,
        )

    def _solve_puzzle(self, nik: str) -> PuzzleSolveOutcome:
        return self._get_puzzle_service().solve(nik)

    def _build_puzzle_failure_reason(self, attempts: int) -> str:
        if attempts <= 1:
            return self._PUZZLE_SOLVE_FAILED_REASON
        return f"{self._PUZZLE_SOLVE_FAILED_REASON} after {attempts} attempts"

    def _handle_session_recovery(self) -> None:
        self._get_session_recovery_service().handle_session_recovery()

    def _probe_session_if_due(self, *, reason: str, force: bool = False) -> None:
        self._get_session_recovery_service().probe_if_due(
            reason=reason,
            force=force,
        )
