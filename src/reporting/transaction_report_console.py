"""Print a run's summary to the console: `TransactionReportConsole`.

`print_summary` and the sections it prints, each delegating to
`run_summaries/console_summary.py`. A mixin of `TransactionReporter`
(`transaction_report_coordinator.py`), split out of it in Phase R8 with no code change; the
account runner calls `print_summary` at the end of a run.
"""

from typing import TYPE_CHECKING, Any

from src.reporting.run_summaries.console_summary import (
    print_error_analysis,
    print_nik_parsing_failures,
    print_nik_statistics,
    print_performance,
    print_puzzle_metrics,
    print_retry_report,
    print_section,
    print_skip_reasons,
    print_skipped_niks,
    print_status_breakdown,
    print_unregistered_niks,
    print_workflow_summary,
)
from src.shared.logging_utils import log_print

if TYPE_CHECKING:
    from pathlib import Path


class TransactionReportConsole:
    """Reporter methods for the console summary; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        analytics_path: Path

        def get_analytics(self) -> dict[str, Any]: ...

    def print_summary(self) -> None:
        """Print comprehensive summary."""
        analytics = self.get_analytics()

        log_print("\n" + "=" * 60)
        log_print("RUN SUMMARY")
        log_print("=" * 60)

        self._print_section("Transaction Counts", analytics["summary"], ["_percent"])
        self._print_section(
            "Success Rates",
            analytics["summary"],
            ["success", "failed", "skip", "unregistered"],
            suffix="_percent",
        )
        self._print_performance(analytics["performance"])
        self._print_puzzle_metrics(analytics["puzzle_metrics"])
        self._print_status_breakdown(analytics["breakdown_by_status"])
        self._print_skip_reasons(analytics["skip_reasons"])
        self._print_skipped_niks()
        print_nik_parsing_failures(self, log_print)
        self._print_unregistered_niks()
        self._print_error_analysis(analytics["error_analysis"])
        self._print_retry_report()
        print_workflow_summary(self, log_print)
        self._print_nik_statistics()

        log_print("\n" + "=" * 60)
        log_print(f"Analytics saved to: {self.analytics_path}")
        log_print("=" * 60 + "\n")

    # Private helpers (printing)
    def _print_skipped_niks(self) -> None:
        print_skipped_niks(self, log_print)

    def _print_unregistered_niks(self) -> None:
        print_unregistered_niks(self, log_print)

    def _print_nik_statistics(self) -> None:
        print_nik_statistics(self, log_print)

    def _print_retry_report(self) -> None:
        print_retry_report(self, log_print)

    def _print_section(
        self,
        title: str,
        data: dict[str, Any],
        filters: list[str] | None = None,
        suffix: str = "",
    ) -> None:
        print_section(title, data, log_print, filters=filters, suffix=suffix)

    def _print_performance(self, perf: dict[str, Any]) -> None:
        print_performance(perf, log_print)

    def _print_puzzle_metrics(self, puzzle: dict[str, Any]) -> None:
        print_puzzle_metrics(puzzle, log_print)

    def _print_status_breakdown(self, breakdown: dict[str, Any]) -> None:
        print_status_breakdown(breakdown, log_print)

    def _print_skip_reasons(self, reasons: dict[str, int]) -> None:
        print_skip_reasons(reasons, log_print)

    def _print_error_analysis(self, analysis: dict[str, Any]) -> None:
        print_error_analysis(analysis, log_print)
