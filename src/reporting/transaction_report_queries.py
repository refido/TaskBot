"""Read-only views of a run's report rows: `TransactionReportQueries`.

The summary, the analytics, and the rows, customer numbers, retries and workflow events
grouped by status, skip type or error. A mixin of `TransactionReporter`
(`transaction_report_coordinator.py`), split out of it in Phase R8 with no code change; the
console summary, the run metadata and the account runner read through these methods.
"""

from collections import defaultdict
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from src.reporting.report_files.models import (
    RetryEvent,
    TransactionRow,
    WorkflowEvent,
)
from src.reporting.run_summaries import row_queries
from src.reporting.run_summaries.analytics import MetricsCalculator
from src.reporting.run_summaries.classification import (
    _FAILED_PUZZLE_SOLVE_STATUS,
    _UNREGISTERED_SKIP_TYPE,
)
from src.shared.privacy import display_nik


class TransactionReportQueries:
    """Reporter methods that read the recorded rows; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        operator: str
        operator_id: str
        retry_events: list[RetryEvent]
        rows: list[TransactionRow]
        run_id: str
        run_started_at: str
        workflow_events: list[WorkflowEvent]

        @staticmethod
        def _append_unique(values: list[str], value: str) -> None: ...

        def _is_unregistered_row(self, row: TransactionRow) -> bool: ...

        def _index_meta_events(
            self, kind: str, events: list[Any]
        ) -> dict[str, Any]: ...

    def summary(self) -> dict[str, int]:
        """Get summary counts."""
        return MetricsCalculator(self.rows).get_summary()

    def get_analytics(self) -> dict[str, Any]:
        """Get comprehensive analytics."""
        return MetricsCalculator(self.rows).get_analytics(self.run_started_at)

    def get_rows_by_status(self, status: str) -> list[TransactionRow]:
        """Filter rows by status."""
        return [r for r in self.rows if r.status == status]

    def get_failed_niks(self) -> list[str]:
        """Get list of failed NIKs (error rows only)."""
        return [
            display_nik(r.nik)
            for r in self.rows
            if r.status == "error" and not self._is_unregistered_row(r)
        ]

    def get_successful_niks(self) -> list[str]:
        """Get list of successful NIKs."""
        return [display_nik(r.nik) for r in self.rows if r.status == "completed"]

    def get_skipped_niks_by_type(
        self, include_unregistered: bool = False
    ) -> dict[str, list[str]]:
        """Get skipped NIKs grouped by skip type."""
        skipped_by_type: defaultdict[str, list[str]] = defaultdict(list)
        for row in self.rows:
            if row.status.startswith("skipped_"):
                skip_type = row.status.replace("skipped_", "")
                if skip_type == _UNREGISTERED_SKIP_TYPE and not include_unregistered:
                    continue
                skipped_by_type[skip_type].append(display_nik(row.nik))
        return dict(skipped_by_type)

    def get_nik_parsing_failure_report(self) -> dict[str, Any]:
        """Group parsing skips by their full explanation within this operator run."""
        return row_queries.get_nik_parsing_failure_report(self.rows)

    def get_unregistered_niks(self) -> list[str]:
        """Get NIKs flagged as 'Pelanggan Tidak Terdaftar'."""
        return [display_nik(r.nik) for r in self.rows if self._is_unregistered_row(r)]

    def get_mapping_report(self) -> dict[str, Any]:
        """Build the main mapping report buckets for the current run."""
        return {
            "failed": self.get_failed_niks(),
            "failed_puzzle_solve": self.get_failed_puzzle_solve_niks(),
            "successful": self.get_successful_niks(),
            "skipped": self.get_skipped_niks_by_type(),
            "unregistered": self.get_unregistered_niks(),
        }

    def get_mapping_error_report(self) -> dict[str, list[str]]:
        """Group actual failed NIKs by normalized error reason."""
        return row_queries.get_mapping_error_report(self.rows)

    def get_mapping_failed_puzzle_report(self) -> dict[str, list[str]]:
        """Group failed puzzle solves by their reporting reason."""
        return row_queries.get_mapping_failed_puzzle_report(self.rows)

    def get_retry_report(self) -> dict[str, Any]:
        """Build retry telemetry for the current operator run."""
        events = self._get_retry_events()
        retried_niks: list[str] = []
        by_process: defaultdict[str, list[str]] = defaultdict(list)
        by_trigger: defaultdict[str, list[str]] = defaultdict(list)

        for event in events:
            self._append_unique(retried_niks, event.nik)
            self._append_unique(by_process[event.process], event.nik)
            self._append_unique(by_trigger[event.trigger], event.nik)

        return {
            "operator": self.operator,
            "operator_id": self.operator_id,
            "run_id": self.run_id,
            "run_started_at": self.run_started_at,
            "total_retry_events": len(events),
            "total_retried_niks": len(retried_niks),
            "retried_niks": retried_niks,
            "by_process": dict(by_process),
            "by_trigger": dict(by_trigger),
            "events": [asdict(event) for event in events],
        }

    def _compact_retry_report(self) -> dict[str, Any]:
        """Keep event history in retries.jsonl, not duplicated in summaries."""
        index = self._index_meta_events("retry", self._get_retry_events())
        return {
            "operator": self.operator,
            "operator_id": self.operator_id,
            "run_id": self.run_id,
            "run_started_at": self.run_started_at,
            "total_retry_events": index["count"],
            "total_retried_niks": len(index["niks"]),
            "retried_niks": list(index["niks"]),
            "by_process": {key: list(niks) for key, niks in index["process"].items()},
            "by_trigger": {key: list(niks) for key, niks in index["trigger"].items()},
        }

    def _retry_report_for_file(self) -> dict[str, Any]:
        """Use the stable operator ID in both operator fields of saved reports."""
        return {
            **self._compact_retry_report(),
            "operator": self.operator_id,
            "operator_id": self.operator_id,
            "run_id": self.run_id,
        }

    def get_error_niks_by_reason(self) -> dict[str, list[str]]:
        """Get failed NIKs grouped by normalized error reason."""
        return row_queries.get_error_niks_by_reason(self.rows)

    def get_error_niks_by_label(self) -> dict[str, list[str]]:
        """Get failed NIKs grouped by error label."""
        return row_queries.get_error_niks_by_label(self.rows)

    def get_other_status_niks_by_status(self) -> dict[str, list[str]]:
        """Get NIKs grouped by any non-standard status."""
        return row_queries.get_other_status_niks_by_status(self.rows)

    def get_puzzle_failed_niks(self) -> list[str]:
        """Get NIKs where puzzle solving failed."""
        return self.get_failed_puzzle_solve_niks()

    def get_failed_puzzle_solve_niks(self) -> list[str]:
        """Get NIKs where puzzle solving failed."""
        return [
            display_nik(r.nik)
            for r in self.rows
            if r.status == _FAILED_PUZZLE_SOLVE_STATUS
        ]

    def get_puzzle_stats_by_nik(self) -> dict[str, dict[str, Any]]:
        """Get puzzle statistics grouped by NIK."""
        nik_stats: defaultdict[str, dict[str, Any]] = defaultdict(
            lambda: {
                "attempts": 0,
                "solved": False,
                "retry_count": 0,
                "retry_process": "",
            }
        )
        for row in self.rows:
            if row.puzzle_solved is not None:
                public_nik = display_nik(row.nik)
                nik_stats[public_nik]["attempts"] = row.puzzle_attempts
                nik_stats[public_nik]["solved"] = row.puzzle_solved
                nik_stats[public_nik]["retry_count"] = row.puzzle_retry_count
                nik_stats[public_nik]["retry_process"] = row.puzzle_retry_process
        return dict(nik_stats)

    def get_analytics_with_niks(self) -> dict[str, Any]:
        """Get comprehensive analytics including NIK lists."""
        base_analytics = self.get_analytics()
        base_analytics["nik_details"] = {
            "mapping_report": self.get_mapping_report(),
            "mapping_error_report": self.get_mapping_error_report(),
            "mapping_failed_puzzle_report": self.get_mapping_failed_puzzle_report(),
            "successful_niks": self.get_successful_niks(),
            "failed_niks": self.get_failed_niks(),
            "failed_puzzle_solve_niks": self.get_failed_puzzle_solve_niks(),
            "skipped_by_type": self.get_skipped_niks_by_type(),
            "unregistered_niks": self.get_unregistered_niks(),
            "errors_by_label": self.get_error_niks_by_label(),
            "errors_by_reason": self.get_error_niks_by_reason(),
            "other_statuses": self.get_other_status_niks_by_status(),
            "puzzle_failed_niks": self.get_puzzle_failed_niks(),
            "puzzle_stats": self.get_puzzle_stats_by_nik(),
            "retry_report": self.get_retry_report(),
        }
        return base_analytics

    def get_workflow_event_report(self) -> dict[str, Any]:
        by_name: defaultdict[str, list[str]] = defaultdict(list)
        for workflow_event in self.workflow_events:
            self._append_unique(by_name[workflow_event.event], workflow_event.nik)
        return {
            "total_events": len(self.workflow_events),
            "consent_niks": len(by_name["consent_detected"]),
            "update_required_niks": len(by_name["customer_update_required"]),
            "updated_niks": len(by_name["customer_update_success"]),
            "same_nik_restarts": len(by_name["same_nik_restart_after_update"]),
            "update_failures": len(by_name["customer_update_failed"]),
            "repeated_update_requests": len(by_name["customer_update_required_again"]),
            "updated_nik_values": by_name["customer_update_success"],
            "consent_nik_values": by_name["consent_detected"],
            "update_failed_nik_values": by_name["customer_update_failed"],
        }

    def _get_retry_events(self) -> list[RetryEvent]:
        retry_events = getattr(self, "retry_events", None)
        if retry_events is None:
            retry_events = []
            self.retry_events = retry_events
        return retry_events
