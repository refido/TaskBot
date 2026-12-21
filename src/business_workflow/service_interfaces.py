"""What the business workflow uses from the other services, written as typing Protocols.

`main.py` builds the browser session, the reporter and the database delivery and gives
them to the account runner (`operator_run/account_runner.py`); the customer loop builds
the puzzle service. Each Protocol lists only the calls the workflow makes on that object
today. They are descriptions: no code calls through this module, and importing it runs
no service. mypy checks that today's implementations match them (see the block at the
end). Added in Phase R7 of the project structure plan.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, Self

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import TracebackType

    from playwright.sync_api import Page

    from src.database.quota_delivery.report_syncer import QuotaDeliveryReport
    from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome


class BrowserSessionHandle(Protocol):
    """One browser session for one account (web page automation: `PlaywrightSession`).

    The account runner opens it with `with`, then calls `initialize_session()` and
    `require_page()` and gives the page to the customer loop.
    """

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None: ...

    def initialize_session(self) -> None: ...

    def require_page(self) -> Page: ...


class PuzzleSolving(Protocol):
    """The puzzle step of a sale (puzzle solving: `PuzzleService`).

    The customer loop calls `solve(nik)` and reads the returned outcome.
    """

    def solve(self, nik: str) -> PuzzleSolveOutcome: ...


class ReportDelivery(Protocol):
    """Sends the run's report rows to the database (database: `DatabaseReportSyncer`).

    The account runner calls it with the reporter, and with batches of rows. It also
    calls `prepare_delivery`, `finish_delivery` and `close` when the object has them;
    because the runner treats them as optional, they are not part of this description.
    """

    def __call__(
        self,
        reporter: QuotaDeliveryReport,
        rows: Sequence[Any] | None = None,
    ) -> None: ...


class RunReport(Protocol):
    """The run's report (reporting: `TransactionReporter`), as the account runner uses it.

    The customer loop uses many more of the reporter's methods; those are not described
    here.
    """

    def write_files(self, run_name: str | None = None) -> None: ...

    def print_summary(self) -> None: ...


if TYPE_CHECKING:
    from src.database.quota_delivery.report_syncer import DatabaseReportSyncer
    from src.puzzle_solving.puzzle_solving_service import PuzzleService
    from src.reporting.transaction_report_coordinator import TransactionReporter
    from src.web_automation.browser_session.playwright_session import (
        PlaywrightSession,
    )

    def _implementations_match(
        session: PlaywrightSession,
        puzzle: PuzzleService,
        delivery: DatabaseReportSyncer,
        report: TransactionReporter,
    ) -> None:
        """Never runs. mypy reports an error here if an implementation stops matching."""
        browser_session: BrowserSessionHandle = session
        puzzle_solving: PuzzleSolving = puzzle
        report_delivery: ReportDelivery = delivery
        run_report: RunReport = report
        del browser_session, puzzle_solving, report_delivery, run_report
