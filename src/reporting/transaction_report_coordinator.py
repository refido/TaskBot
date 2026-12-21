"""Coordinate what is written about a run: `TransactionReporter`.

For each customer result it stages the quota delivery, appends the row to the CSV and
then the JSONL report file, and queues the database sync, in that order. At the end of
a run it writes the summary files and prints the console summary. `main.py` gives the
account runner a factory for it; the runner builds one reporter per account and passes
it to the customer loop (`src/business_workflow/customer_transaction/transaction_processor.py`). The read-only report views, the
specific skip reasons and the console summary are mixins in `transaction_report_queries.py`,
`transaction_report_skips.py` and `transaction_report_console.py` (split in Phase R8).
"""

import json
import os
import re
import traceback
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from src.reporting.report_files.file_writer import FileWriter
from src.reporting.report_files.models import (
    RetryEvent,
    TransactionRow,
    WorkflowEvent,
    now_iso,
    parse_iso,
)
from src.reporting.run_summaries import meta_payload
from src.reporting.run_summaries.analytics import MetricsCalculator
from src.reporting.run_summaries.classification import (
    _APPLICATION_ERROR_LABEL,
    _CANNOT_TRANSACT_AT_BASE_REASON,
    _CANNOT_TRANSACT_AT_BASE_STATUS,
    _FAILED_PUZZLE_SOLVE_REASON,
    _FAILED_PUZZLE_SOLVE_STATUS,
    _INVALID_REGISTERED_NIK_REASON,
    _INVALID_REGISTERED_NIK_STATUS,
    _NEEDS_UPDATE_REASON,
    _NEEDS_UPDATE_STATUS,
    _NETWORK_ERROR_LABEL,
    _NIK_PARSING_FAILED_STATUS,
    _UNDER_17_REASON,
    _UNDER_17_STATUS,
    _UNREGISTERED_SKIP_TYPE,
    _UNREGISTERED_STATUS,
    _UNUSUAL_TRANSACTION_OTHER_BASE_REASON,
    _UNUSUAL_TRANSACTION_OTHER_BASE_STATUS,
    classify_error_label,
    is_unregistered_row,
    normalize_error_reason,
    reason_indicates_cannot_transact_at_base,
    reason_indicates_failed_puzzle_solve,
    reason_indicates_invalid_registered_nik,
    reason_indicates_needs_update,
    reason_indicates_under_17,
    reason_indicates_unregistered,
    reason_indicates_unusual_transaction_at_other_base,
)
from src.shared.logging_utils import log_print, logger
from src.shared.path_utils import build_dated_dir
from src.shared.privacy import display_nik, sanitize_text
from src.shared.rekap_settlement_projection import (
    ARTIFACT as SETTLEMENT_ARTIFACT,
)
from src.shared.rekap_settlement_projection import (
    SettlementBlock,
    SettlementEffect,
    StoredEffects,
    batch_outcome,
    read_effects,
    record_effect,
    settlement_block,
    settlement_enabled,
)
from src.shared.rekap_shadow_summary import read_shadow_summary
from src.shared.status_rules import fallback_counts, fallback_of, normalize
from src.shared.transaction_outcome import SALE_UNCONFIRMED

BatchSyncCallback = Callable[[tuple[TransactionRow, ...]], None]
_SAFE_OPERATOR_ID_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")

__all__ = [
    "_APPLICATION_ERROR_LABEL",
    "_NETWORK_ERROR_LABEL",
    "FileWriter",
    "MetricsCalculator",
    "RetryEvent",
    "TransactionReporter",
    "TransactionRow",
    "WorkflowEvent",
    "now_iso",
    "parse_iso",
]
from src.reporting.transaction_report_console import TransactionReportConsole
from src.reporting.transaction_report_queries import TransactionReportQueries
from src.reporting.transaction_report_skips import TransactionReportSkips


class TransactionReporter(
    TransactionReportQueries, TransactionReportSkips, TransactionReportConsole
):
    """Main reporter class for managing transaction logging and analytics."""

    def __init__(
        self,
        out_dir: str = "reports",
        run_name: str | None = None,
        per_run_subdir: bool = True,
        operator: str | None = None,
        operator_id: str | None = None,
        run_context: Any | None = None,
    ):
        self.operator_id = self._resolve_operator_id(operator_id, operator)
        # ``operator`` remains a compatibility alias, but never stores credentials.
        self.operator = self.operator_id
        self.run_context = run_context
        self.run_id = str(getattr(run_context, "run_id", "") or run_name or "")
        self.run_started_at = str(getattr(run_context, "started_at", "") or now_iso())
        self.rows: list[TransactionRow] = []
        self.retry_events: list[RetryEvent] = []
        self.workflow_events: list[WorkflowEvent] = []
        # Only the frequent metadata path uses these derived caches. Public
        # queries/final snapshots continue to read history (no resume loader).
        self._meta_calculator = MetricsCalculator([], incremental=True)
        self._meta_history = self.rows
        self._meta_row_count = 0
        self._meta_cache_valid = True
        self._meta_niks: dict[str, list[str]] = {
            key: []
            for key in ("failed", "failed_puzzle_solve", "successful", "unregistered")
        }
        self._meta_groups: dict[str, defaultdict[str, list[str]]] = {
            key: defaultdict(list)
            for key in ("skipped", "errors", "puzzle_errors", "labels", "other")
        }
        self._meta_parsing: dict[tuple[str, str], None] = {}
        self._meta_parsing_total = 0
        self._meta_event_indexes: dict[str, Any] = {}
        self._batch_size: int | None = None
        self._batch_sync_callback: BatchSyncCallback | None = None
        self._pending_batch_rows: list[TransactionRow] = []
        self._unqueued_file_error_rows: list[TransactionRow] = []
        self._terminal_file_failures = 0
        self._begin_quota_item = None
        self._confirm_quota_item = None
        self._quota_start_failed = False
        self._stage_quota_row = None
        self._check_quota_items = None
        self._defer_quota_hold = None
        self._abandon_quota_item = None
        self._batch_sync_failed = False

        self._setup_directories(out_dir, run_name, per_run_subdir)

        self.file_writer = FileWriter(self.csv_path, self.jsonl_path)
        self.file_writer.init_csv()

        if not self.jsonl_path.exists():
            self.jsonl_path.touch()
        if not self.workflow_events_path.exists():
            self.workflow_events_path.touch()
        if not self.retries_path.exists():
            self.retries_path.touch()

        self._write_meta()

    # Public methods (external API)
    def start_item(self, nik: str) -> str:
        """Start timing for a new item."""
        started_at = now_iso()
        if self._begin_quota_item is not None:
            try:
                self._begin_quota_item(nik, started_at, str(self.jsonl_path))
            except Exception:
                self._quota_start_failed = True
                raise
        return started_at

    def configure_quota_journal(
        self, *, begin, confirm, stage, check, defer=None, abandon=None
    ) -> None:
        self._begin_quota_item = begin
        self._confirm_quota_item = confirm
        self._stage_quota_row = stage
        self._check_quota_items = check
        # Set only when the journal can hold deferred events (DEC-073 mode 1).
        self._defer_quota_hold = defer
        # Closes the open event of a customer that ends with no sale and no row.
        self._abandon_quota_item = abandon

    def abandon_item(self, nik: str) -> None:
        """End a started customer with no sale and no report row (DEC-091).

        The Rekap fence held it before any click, so its open quota event is removed.
        """
        abandon = getattr(self, "_abandon_quota_item", None)
        if abandon is not None:
            abandon(nik)

    def defer_review_hold(self) -> bool:
        """Defer the open event of the sale just held for review (DEC-073).

        Returns False when the journal cannot defer it; the operator then stops
        for review as for any unconfirmed sale.
        """
        defer = getattr(self, "_defer_quota_hold", None)
        if defer is None:
            return False
        defer()
        return True

    @property
    def review_deferral_available(self) -> bool:
        return getattr(self, "_defer_quota_hold", None) is not None

    def checkpoint_confirmed_sale(
        self, nik: str, name: str, customer_type: str
    ) -> None:
        if self._confirm_quota_item is not None:
            self._confirm_quota_item(nik, now_iso(), name, customer_type)

    def configure_batch_sync(
        self,
        sync_callback: BatchSyncCallback,
        *,
        batch_size: int,
    ) -> None:
        """Synchronize each completed batch without coupling reporting to storage."""
        if batch_size <= 0:
            raise ValueError("batch_size must be greater than zero.")

        self._batch_size = batch_size
        self._batch_sync_callback = sync_callback
        self._sync_complete_batches()

    def flush_pending_batches(self) -> None:
        """Synchronize all unsent terminal rows, including a final partial batch."""
        sync_callback = self._batch_sync_callback
        batch_size = self._batch_size
        if sync_callback is None or batch_size is None:
            return

        while self._pending_batch_rows:
            batch = tuple(self._pending_batch_rows[:batch_size])
            sync_callback(batch)
            del self._pending_batch_rows[: len(batch)]

        self._batch_sync_failed = False

    def complete(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        puzzle_solved: bool | None = None,
        puzzle_attempts: int = 0,
        puzzle_retry_count: int = 0,
        puzzle_retry_process: str = "",
        reason: str = "",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record a completed transaction."""
        self._add_row(
            status="completed",
            nik=nik,
            started_at=started_at,
            url=url,
            puzzle_solved=puzzle_solved,
            puzzle_attempts=puzzle_attempts,
            puzzle_retry_count=puzzle_retry_count,
            puzzle_retry_process=puzzle_retry_process,
            reason=reason,
            nama_pengguna=nama_pengguna,
            jenis_pengguna=jenis_pengguna,
        )

    def skip(
        self,
        nik: str,
        started_at: str,
        skip_type: str,
        url: str = "",
        reason: str = "",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record a skipped transaction with specific type."""
        status = f"skipped_{skip_type}"
        self._add_row(
            status=status,
            nik=nik,
            started_at=started_at,
            url=url,
            reason=reason,
            nama_pengguna=nama_pengguna,
            jenis_pengguna=jenis_pengguna,
        )

    def error(
        self,
        nik: str,
        started_at: str,
        exc: Exception,
        url: str = "",
        puzzle_solved: bool | None = None,
        puzzle_attempts: int = 0,
        puzzle_retry_count: int = 0,
        puzzle_retry_process: str = "",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
        *,
        unconfirmed_sale: bool = False,
    ) -> None:
        """Record an error."""
        reason = str(exc)
        error_details = traceback.format_exc()
        combined_reason = f"{reason}\n{error_details}"
        if unconfirmed_sale:
            status = "error"
        elif puzzle_solved is False or self._reason_indicates_failed_puzzle_solve(
            combined_reason
        ):
            self.failed_puzzle_solve(
                nik,
                started_at,
                exc=exc,
                url=url,
                puzzle_attempts=puzzle_attempts,
                puzzle_retry_count=puzzle_retry_count,
                puzzle_retry_process=puzzle_retry_process,
                nama_pengguna=nama_pengguna,
                jenis_pengguna=jenis_pengguna,
            )
            return
        elif self._reason_indicates_unregistered(combined_reason):
            status = _UNREGISTERED_STATUS
        elif self._reason_indicates_needs_update(combined_reason):
            status = _NEEDS_UPDATE_STATUS
            reason = _NEEDS_UPDATE_REASON
        elif self._reason_indicates_invalid_registered_nik(combined_reason):
            status = _INVALID_REGISTERED_NIK_STATUS
            reason = _INVALID_REGISTERED_NIK_REASON
        elif self._reason_indicates_unusual_transaction_at_other_base(combined_reason):
            status = _UNUSUAL_TRANSACTION_OTHER_BASE_STATUS
            reason = _UNUSUAL_TRANSACTION_OTHER_BASE_REASON
        elif self._reason_indicates_cannot_transact_at_base(combined_reason):
            status = _CANNOT_TRANSACT_AT_BASE_STATUS
            reason = _CANNOT_TRANSACT_AT_BASE_REASON
        elif self._reason_indicates_under_17(combined_reason):
            status = _UNDER_17_STATUS
            reason = _UNDER_17_REASON
        else:
            status = "error"
        error_label = ""
        if unconfirmed_sale:
            error_label = SALE_UNCONFIRMED
        elif status == "error":
            error_label = self._classify_error_label(exc, reason, error_details)
        row = self._create_row(
            status=status,
            nik=nik,
            started_at=started_at,
            url=url,
            puzzle_solved=puzzle_solved,
            puzzle_attempts=puzzle_attempts,
            puzzle_retry_count=puzzle_retry_count,
            puzzle_retry_process=puzzle_retry_process,
            reason=reason,
            error=error_details,
            error_label=error_label,
            nama_pengguna=nama_pengguna,
            jenis_pengguna=jenis_pengguna,
        )
        self._record_row(row)

    def failed_puzzle_solve(
        self,
        nik: str,
        started_at: str,
        exc: Exception | None = None,
        url: str = "",
        puzzle_attempts: int = 0,
        puzzle_retry_count: int = 0,
        puzzle_retry_process: str = "",
        reason: str = _FAILED_PUZZLE_SOLVE_REASON,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record a failed puzzle solve separately from actual errors."""
        error_details = traceback.format_exc() if exc is not None else ""
        resolved_reason = str(exc).strip() if exc is not None else reason
        self._add_row(
            status=_FAILED_PUZZLE_SOLVE_STATUS,
            nik=nik,
            started_at=started_at,
            url=url,
            puzzle_solved=False,
            puzzle_attempts=puzzle_attempts,
            puzzle_retry_count=puzzle_retry_count,
            puzzle_retry_process=puzzle_retry_process,
            reason=resolved_reason or _FAILED_PUZZLE_SOLVE_REASON,
            error=error_details,
            nama_pengguna=nama_pengguna,
            jenis_pengguna=jenis_pengguna,
        )

    def record_retry(
        self,
        nik: str,
        *,
        process: str,
        trigger: str,
        attempt_number: int,
        retry_number: int,
        max_retries: int,
        exc: Exception | None = None,
        url: str = "",
    ) -> None:
        """Record retry telemetry without adding another transaction row."""
        reason = str(exc).strip() if exc is not None else ""
        error_details = traceback.format_exc() if exc is not None else ""
        error_label = (
            self._classify_error_label(exc, reason, error_details)
            if exc is not None
            else ""
        )
        event = RetryEvent(
            operator=self.operator,
            operator_id=self.operator_id,
            run_id=self.run_id,
            nik=display_nik(nik),
            process=process,
            trigger=trigger,
            attempt_number=attempt_number,
            retry_number=retry_number,
            max_retries=max_retries,
            recorded_at=now_iso(),
            url=sanitize_text(url),
            reason=sanitize_text(reason),
            error_label=error_label,
        )
        self._get_retry_events().append(event)
        self._append_jsonl(self.retries_path, asdict(event))
        self._write_meta()
        logger.bind(
            event="report.retry_recorded",
            operator_id=self.operator_id,
            nik=nik,
            process=process,
            trigger=trigger,
            attempt_number=attempt_number,
            retry_number=retry_number,
            max_retries=max_retries,
            error_label=error_label,
            reason=reason,
        ).info("Transaction retry recorded")

    def record_workflow_event(
        self,
        nik: str,
        *,
        event: str,
        stage: str = "",
        url: str = "",
        reason: str = "",
    ) -> None:
        """Append one business milestone without creating a terminal row."""
        workflow_event = WorkflowEvent(
            operator=self.operator_id,
            operator_id=self.operator_id,
            run_id=self.run_id,
            nik=display_nik(nik),
            event=event,
            recorded_at=now_iso(),
            stage=stage,
            url=sanitize_text(url),
            reason=sanitize_text(reason),
        )
        self.workflow_events.append(workflow_event)
        self._append_jsonl(self.workflow_events_path, asdict(workflow_event))
        logger.bind(
            event=f"customer.workflow.{event}",
            run_id=self.run_id,
            operator_id=self.operator_id,
            nik=nik,
            stage=stage,
            reason=reason,
        ).info("Customer workflow milestone recorded")

    def write_files(self, run_name: str | None = None) -> None:
        """Write final snapshot files and update operator summary."""
        self._stage_file_error_rows_for_sync()
        # NOTE: run_name is kept for backward compatibility; original code did not use it.
        calculator = MetricsCalculator(self.rows)
        mapping_report = self.get_mapping_report()
        mapping_error_report = self.get_mapping_error_report()
        mapping_failed_puzzle_report = self.get_mapping_failed_puzzle_report()
        retry_report = self._retry_report_for_file()
        workflow_summary = self.get_workflow_event_report()
        payload = {
            "run_id": self.run_id,
            "operator": self.operator_id,
            "operator_id": self.operator_id,
            "run_started_at": self.run_started_at,
            "run_ended_at": now_iso(),
            "counts": calculator.get_summary(),
            "analytics": calculator.get_analytics(self.run_started_at),
            "retry_report": retry_report,
            "workflow_summary": workflow_summary,
            "nik_parsing_failures": self.get_nik_parsing_failure_report(),
            "items": [self.file_writer.public_row_payload(r) for r in self.rows],
            "mapping_report": mapping_report,
            "mapping_error_report": mapping_error_report,
            "mapping_failed_puzzle_report": mapping_failed_puzzle_report,
            "nik_lists": {
                **mapping_report,
                "mapping_error_report": mapping_error_report,
                "mapping_failed_puzzle_report": mapping_failed_puzzle_report,
                "errors_by_label": self.get_error_niks_by_label(),
                "errors_by_reason": self.get_error_niks_by_reason(),
                "other_statuses": self.get_other_status_niks_by_status(),
                "failed_puzzle_solve": self.get_failed_puzzle_solve_niks(),
                "retried": retry_report["retried_niks"],
            },
            "puzzle_stats_by_nik": self.get_puzzle_stats_by_nik(),
        }

        self.file_writer.write_json(self.final_json_path, payload)
        self.file_writer.write_json(
            self.analytics_path,
            {
                "run_id": self.run_id,
                "operator_id": self.operator_id,
                **calculator.get_analytics(self.run_started_at),
            },
        )

        self._write_status_fallbacks()
        self._write_meta()
        if self._check_quota_items is not None:
            self._check_quota_items()
        if self._quota_start_failed:
            raise OSError("An item could not start with a durable quota journal")
        if self._terminal_file_failures:
            raise OSError(
                f"Terminal file persistence failed for {self._terminal_file_failures} row(s). "
                "See items_snapshot.json for the recorded outcomes."
            )
        logger.bind(
            event="report.files_written",
            operator_id=self.operator_id,
            run_id=self.run_id,
            run_dir=str(self.run_dir),
            row_count=len(self.rows),
            counts=payload["counts"],
            snapshot_path=str(self.final_json_path),
            csv_path=str(self.csv_path),
            jsonl_path=str(self.jsonl_path),
            analytics_path=str(self.analytics_path),
        ).info("Run report files written")

        log_print(
            f"Report written: {self.final_json_path}, {self.csv_path}, "
            f"{self.jsonl_path}, {self.analytics_path}"
        )

    def _write_status_fallbacks(self) -> None:
        """Status Q4 (DEC-090): count items whose status has no own entry in `status_rules`.

        An additive companion file, written once at the end of a run and only when such
        an item exists, so every other run keeps exactly its existing files. It holds
        counts and statuses, never customer numbers.
        """
        statuses = Counter(row.status for row in self.rows)
        totals = fallback_counts(statuses)
        if not any(totals.values()):
            return
        self.file_writer.write_json(
            self.status_fallbacks_path,
            {
                "run_id": self.run_id,
                "operator_id": self.operator_id,
                "status_fallbacks": {k: v for k, v in totals.items() if v},
                "by_status": {
                    sanitize_text(status): count
                    for status, count in sorted(statuses.items())
                    if fallback_of(normalize(status)) is not None
                },
            },
        )

    # Protected-ish methods (kept private to preserve current design)
    def _setup_directories(
        self, out_dir: str, run_name: str | None, per_run_subdir: bool
    ) -> None:
        """Place this operator beneath the one application execution directory."""
        now_local = datetime.now().astimezone()
        safe_operator = self._sanitize_folder_name(self.operator_id)
        context_run_dir = getattr(self.run_context, "run_dir", None)
        if context_run_dir is not None:
            self.application_run_dir = Path(context_run_dir)
            if not self.run_id:
                self.run_id = self.application_run_dir.name
        else:
            if not self.run_id:
                self.run_id = f"{now_local:%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:4]}"
            report_root = Path(out_dir)
            self.application_run_dir = build_dated_dir(
                report_root, now_local
            ) / self._sanitize_folder_name(self.run_id)

        self.operator_dir = self.application_run_dir / "operators" / safe_operator
        self.base_dir = self.operator_dir
        self.run_dir = self.operator_dir

        self.run_dir.mkdir(parents=True, exist_ok=True)

        self.csv_path = self.run_dir / "items.csv"
        self.jsonl_path = self.run_dir / "items.jsonl"
        self.meta_path = self.run_dir / "summary.json"
        self.final_json_path = self.run_dir / "items_snapshot.json"
        self.analytics_path = self.run_dir / "analytics.json"
        self.workflow_events_path = self.run_dir / "workflow_events.jsonl"
        self.retries_path = self.run_dir / "retries.jsonl"
        self.status_fallbacks_path = self.run_dir / "status_fallbacks.json"

        self.operator_summary_path = self.meta_path

    @staticmethod
    def _sanitize_folder_name(name: str) -> str:
        """Sanitize string for use as folder name."""
        if not name:
            return "unknown_operator"

        invalid_chars = '<>:"/\\|?*'
        sanitized = name
        for char in invalid_chars:
            sanitized = sanitized.replace(char, "_")

        sanitized = sanitized.strip(". ")
        sanitized = sanitized.replace(" ", "_")
        return sanitized if sanitized else "unknown_operator"

    @staticmethod
    def _resolve_operator_id(
        operator_id: str | None,
        legacy_operator: str | None,
    ) -> str:
        """Accept only non-secret IDs and safely handle legacy email callers."""
        if operator_id is not None:
            candidate = operator_id.strip()
            if _SAFE_OPERATOR_ID_PATTERN.fullmatch(candidate) is None:
                raise ValueError(
                    "operator_id must be a non-secret identifier containing only "
                    "letters, numbers, underscores, or hyphens."
                )
            return candidate

        candidate = (legacy_operator or "").strip()
        if _SAFE_OPERATOR_ID_PATTERN.fullmatch(candidate) is not None:
            return candidate

        # Historical callers supplied the login email as ``operator``.  It cannot
        # be reused, masked, or hashed as identity, so use the stable first-account
        # compatibility ID. Production multi-account callers pass operator_id.
        return "operator_01"

    @staticmethod
    def _normalize_error_reason(reason: str) -> str:
        return normalize_error_reason(reason)

    @staticmethod
    def _append_unique(values: list[str], value: str) -> None:
        if value not in values:
            values.append(value)

    @staticmethod
    def _classify_error_label(exc: Exception, reason: str, error_details: str) -> str:
        return classify_error_label(exc, reason, error_details)

    @staticmethod
    def _reason_indicates_unregistered(reason: str) -> bool:
        return reason_indicates_unregistered(reason)

    @staticmethod
    def _reason_indicates_failed_puzzle_solve(reason: str) -> bool:
        return reason_indicates_failed_puzzle_solve(reason)

    @staticmethod
    def _reason_indicates_needs_update(reason: str) -> bool:
        return reason_indicates_needs_update(reason)

    @staticmethod
    def _reason_indicates_under_17(reason: str) -> bool:
        return reason_indicates_under_17(reason)

    @staticmethod
    def _reason_indicates_invalid_registered_nik(reason: str) -> bool:
        return reason_indicates_invalid_registered_nik(reason)

    @staticmethod
    def _reason_indicates_cannot_transact_at_base(reason: str) -> bool:
        return reason_indicates_cannot_transact_at_base(reason)

    @staticmethod
    def _reason_indicates_unusual_transaction_at_other_base(reason: str) -> bool:
        return reason_indicates_unusual_transaction_at_other_base(reason)

    def _is_unregistered_row(self, row: TransactionRow) -> bool:
        return is_unregistered_row(row)

    # Private helpers (data recording)
    def _add_row(
        self,
        status: str,
        nik: str,
        started_at: str,
        url: str = "",
        puzzle_solved: bool | None = None,
        puzzle_attempts: int = 0,
        puzzle_retry_count: int = 0,
        puzzle_retry_process: str = "",
        reason: str = "",
        error: str = "",
        error_label: str = "",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        row = self._create_row(
            status=status,
            nik=nik,
            started_at=started_at,
            url=url,
            puzzle_solved=puzzle_solved,
            puzzle_attempts=puzzle_attempts,
            puzzle_retry_count=puzzle_retry_count,
            puzzle_retry_process=puzzle_retry_process,
            reason=reason,
            error=error,
            error_label=error_label,
            nama_pengguna=nama_pengguna,
            jenis_pengguna=jenis_pengguna,
        )
        self._record_row(row)

    def _create_row(
        self,
        status: str,
        nik: str,
        started_at: str,
        url: str = "",
        puzzle_solved: bool | None = None,
        puzzle_attempts: int = 0,
        puzzle_retry_count: int = 0,
        puzzle_retry_process: str = "",
        reason: str = "",
        error: str = "",
        error_label: str = "",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> TransactionRow:
        row = TransactionRow(
            operator=self.operator,
            operator_id=self.operator_id,
            run_id=self.run_id,
            nik=nik,
            status=status,
            nama_pengguna=str(nama_pengguna or "").strip(),
            jenis_pengguna=str(jenis_pengguna or "").strip(),
            started_at=started_at or self.run_started_at,
            finished_at=now_iso(),
            url=url,
            error=error,
            error_label=error_label,
            puzzle_solved=puzzle_solved,
            puzzle_attempts=puzzle_attempts,
            puzzle_retry_count=puzzle_retry_count,
            puzzle_retry_process=puzzle_retry_process,
            reason=reason,
        )
        row.compute_duration()
        return row

    def _record_row(self, row: TransactionRow) -> None:
        self.rows.append(row)
        try:
            if self._stage_quota_row is not None:
                self._stage_quota_row(row, str(self.jsonl_path))
            self.file_writer.append_row(row)
        except BaseException as exc:
            # Memory-first history/error semantics are unchanged. Do not count
            # a failed persistence attempt as an accepted cached terminal row.
            self._meta_cache_valid = False
            if isinstance(exc, Exception):
                self._terminal_file_failures += 1
                if self._batch_sync_callback is not None:
                    self._unqueued_file_error_rows.append(row)
            raise
        try:
            self._queue_row_for_batch_sync(row)
        finally:
            # Summary is rebuildable; it must not gate terminal persistence or DB sync.
            try:
                try:
                    self._update_meta_cache(row)
                except Exception:  # noqa: BLE001 - rebuild from history below.
                    self._meta_cache_valid = False
                    logger.bind(
                        event="report.aggregate_failed",
                        operator_id=self.operator_id,
                        run_id=self.run_id,
                    ).exception("Metadata cache update failed; using row history")
                self._write_meta()
            except Exception:  # noqa: BLE001 - isolate derived output failures.
                with suppress(Exception):  # Cleanup error reporting is best-effort.
                    logger.bind(
                        event="report.summary_failed",
                        operator_id=self.operator_id,
                        run_id=self.run_id,
                        meta_path=str(self.meta_path),
                    ).exception(
                        "Summary update failed; terminal row files are preserved"
                    )
        logger.bind(
            event="report.row_recorded",
            operator_id=self.operator_id,
            run_id=self.run_id,
            nik=row.nik,
            status=row.status,
            duration_seconds=row.duration_seconds,
            puzzle_solved=row.puzzle_solved,
            puzzle_attempts=row.puzzle_attempts,
            puzzle_retry_count=row.puzzle_retry_count,
            puzzle_retry_process=row.puzzle_retry_process,
            error_label=row.error_label,
            reason=row.reason,
        ).info("Transaction row recorded")

    def _stage_file_error_rows_for_sync(self) -> None:
        # Preserve event order even if a later customer's file write succeeds.
        self._pending_batch_rows.extend(self._unqueued_file_error_rows)
        self._unqueued_file_error_rows.clear()

    def _queue_row_for_batch_sync(self, row: TransactionRow) -> None:
        if self._batch_sync_callback is None:
            return

        self._stage_file_error_rows_for_sync()
        self._pending_batch_rows.append(row)
        self._sync_complete_batches()

    def _sync_complete_batches(self) -> None:
        sync_callback = self._batch_sync_callback
        batch_size = self._batch_size
        if sync_callback is None or batch_size is None or self._batch_sync_failed:
            return

        while len(self._pending_batch_rows) >= batch_size:
            batch = tuple(self._pending_batch_rows[:batch_size])
            try:
                sync_callback(batch)
            except Exception:  # noqa: BLE001 - database callback errors are retried at finalization.
                self._batch_sync_failed = True
                logger.bind(
                    event="report.batch_sync.deferred",
                    operator_id=self.operator_id,
                    run_id=self.run_id,
                    batch_size=len(batch),
                    pending_row_count=len(self._pending_batch_rows),
                ).exception("Report batch sync failed; retrying during finalization")
                return
            del self._pending_batch_rows[:batch_size]

    # Private helpers (meta + operator summary)
    def _update_meta_cache(self, row: TransactionRow) -> None:
        if self._meta_history is not self.rows:
            if self._meta_row_count == 0 and len(self.rows) == 1:
                self._meta_history = self.rows
            else:
                self._meta_cache_valid = False
        if self._meta_row_count != len(self.rows) - 1:
            self._meta_cache_valid = False
        if not self._meta_cache_valid:
            return
        try:
            self._meta_calculator.add_row(row)
            status, nik = row.status, row.nik
            unregistered = self._is_unregistered_row(row)
            if unregistered:
                self._meta_niks["unregistered"].append(nik)
            if status == "completed":
                self._meta_niks["successful"].append(nik)
            elif status == "error" and not unregistered:
                self._meta_niks["failed"].append(nik)
                reason = self._normalize_error_reason(row.reason)
                self._meta_groups["errors"][reason].append(nik)
                label = row.error_label or _APPLICATION_ERROR_LABEL
                self._meta_groups["labels"][label].append(nik)
            elif status == _FAILED_PUZZLE_SOLVE_STATUS:
                self._meta_niks["failed_puzzle_solve"].append(nik)
                reason = (
                    row.reason.strip() if row.reason else _FAILED_PUZZLE_SOLVE_REASON
                )
                self._meta_groups["puzzle_errors"][reason].append(nik)
            elif status.startswith("skipped_"):
                skip_type = status.replace("skipped_", "")
                if skip_type != _UNREGISTERED_SKIP_TYPE:
                    self._meta_groups["skipped"][skip_type].append(nik)
            elif status != "error":
                self._meta_groups["other"][status].append(nik)
            if status == _NIK_PARSING_FAILED_STATUS:
                self._meta_parsing_total += 1
                self._meta_parsing[(row.reason, nik)] = None
            self._meta_row_count += 1
        except BaseException:
            # An interrupted/partial cache update must never be reused. The
            # exceptional path can still rebuild derived output from history.
            self._meta_cache_valid = False
            raise

    def _meta_row_reports(self) -> dict[str, Any]:
        # Project raw indexed values at read time: runtime privacy settings,
        # duplicate NIKs and first-seen ordering retain their existing behavior.
        nik_lists = {
            key: [display_nik(nik) for nik in niks]
            for key, niks in self._meta_niks.items()
        }
        groups = {
            name: {
                key: [display_nik(nik) for nik in niks] for key, niks in grouped.items()
            }
            for name, grouped in self._meta_groups.items()
        }
        parsing: defaultdict[str, dict[str, None]] = defaultdict(dict)
        for reason, nik in self._meta_parsing:
            parsing[sanitize_text(reason) or "Gagal parsing NIK"][display_nik(nik)] = (
                None
            )
        return {
            "mapping": {
                "failed": nik_lists["failed"],
                "failed_puzzle_solve": nik_lists["failed_puzzle_solve"],
                "successful": nik_lists["successful"],
                "skipped": groups["skipped"],
                "unregistered": nik_lists["unregistered"],
            },
            **groups,
            "parsing": {
                "total": self._meta_parsing_total,
                "by_reason": {key: list(niks) for key, niks in parsing.items()},
            },
        }

    def _index_meta_events(self, kind: str, events: list[Any]) -> dict[str, Any]:
        index = self._meta_event_indexes.get(kind)
        if (
            index is None
            or index["events"] is not events
            or index["count"] > len(events)
        ):
            index = {
                "events": events,
                "count": 0,
                "niks": {},
                "process": defaultdict(dict),
                "trigger": defaultdict(dict),
                "event": defaultdict(dict),
            }
            self._meta_event_indexes[kind] = index
        while index["count"] < len(events):
            event = events[index["count"]]
            if kind == "retry":
                index["niks"][event.nik] = None
                index["process"][event.process][event.nik] = None
                index["trigger"][event.trigger][event.nik] = None
            else:
                index["event"][event.event][event.nik] = None
            index["count"] += 1
        return index

    def _meta_workflow_report(self) -> dict[str, Any]:
        index = self._index_meta_events("workflow", self.workflow_events)
        by_name = index["event"]
        return {
            "total_events": index["count"],
            "consent_niks": len(by_name["consent_detected"]),
            "update_required_niks": len(by_name["customer_update_required"]),
            "updated_niks": len(by_name["customer_update_success"]),
            "same_nik_restarts": len(by_name["same_nik_restart_after_update"]),
            "update_failures": len(by_name["customer_update_failed"]),
            "repeated_update_requests": len(by_name["customer_update_required_again"]),
            "updated_nik_values": list(by_name["customer_update_success"]),
            "consent_nik_values": list(by_name["consent_detected"]),
            "update_failed_nik_values": list(by_name["customer_update_failed"]),
        }

    def _write_meta(self) -> None:
        cached = (
            self._meta_cache_valid
            and self._meta_history is self.rows
            and self._meta_row_count == len(self.rows)
        )
        reports = self._meta_row_reports() if cached else None
        calculator = self._meta_calculator if cached else MetricsCalculator(self.rows)
        mapping_report = (
            reports["mapping"] if reports is not None else self.get_mapping_report()
        )
        mapping_error_report = (
            reports["errors"]
            if reports is not None
            else self.get_mapping_error_report()
        )
        mapping_failed_puzzle_report = (
            reports["puzzle_errors"]
            if reports is not None
            else self.get_mapping_failed_puzzle_report()
        )
        retry_report = self._retry_report_for_file()
        counts = calculator.get_summary()
        workflow_summary = self._meta_workflow_report()
        ended_at = now_iso()
        skipped = sum(
            count for key, count in counts.items() if key.startswith("skipped_")
        )
        failed = counts.get("error", 0) + counts.get(_FAILED_PUZZLE_SOLVE_STATUS, 0)
        payload = meta_payload.build_metadata_payload(
            run_id=self.run_id,
            operator_id=self.operator_id,
            run_started_at=self.run_started_at,
            ended_at=ended_at,
            total_niks=len(self.rows),
            completed=counts.get("completed", 0),
            skipped=skipped,
            failed=failed,
            customer_updates=workflow_summary["updated_niks"],
            consent_encounters=workflow_summary["consent_niks"],
            retries=retry_report["total_retry_events"],
            counts=counts,
            analytics=calculator.get_analytics(self.run_started_at),
            retry_report=retry_report,
            workflow_summary=workflow_summary,
            nik_parsing_failures=(
                reports["parsing"]
                if reports is not None
                else self.get_nik_parsing_failure_report()
            ),
            mapping_report=mapping_report,
            mapping_error_report=mapping_error_report,
            mapping_failed_puzzle_report=mapping_failed_puzzle_report,
            errors_by_label=(
                reports["labels"]
                if reports is not None
                else self.get_error_niks_by_label()
            ),
            other_statuses=(
                reports["other"]
                if reports is not None
                else self.get_other_status_niks_by_status()
            ),
            retried_niks=retry_report["retried_niks"],
            files={
                "csv": str(self.csv_path),
                "jsonl": str(self.jsonl_path),
                "final_snapshot": str(self.final_json_path),
                "analytics": str(self.analytics_path),
                "workflow_events": str(self.workflow_events_path),
                "retries": str(self.retries_path),
            },
            paths={
                "application_run_dir": str(self.application_run_dir),
                "run_dir": str(self.run_dir),
            },
        )
        # The shadow check is an observer. Its evidence must never stop the
        # run summary from being written.
        shadow = None
        try:
            shadow = read_shadow_summary(self.run_dir)
        except Exception as exc:  # noqa: BLE001 - contain any reader failure.
            logger.bind(
                event="report.rekap_shadow_unreadable",
                operator_id=self.operator_id,
                error_type=type(exc).__name__,
            ).warning("Rekap shadow summary skipped")
        if shadow is not None:
            payload["rekap_shadow"] = shadow
        if settlement_enabled():
            try:
                settlement = self._settlement_block(counts)
            except Exception as exc:  # noqa: BLE001 - the summary must still be written.
                settlement = None
                logger.bind(
                    event="report.rekap_settlement_unreadable",
                    operator_id=self.operator_id,
                    error_type=type(exc).__name__,
                ).warning("Rekap settlement summary skipped")
            if settlement is not None:
                payload["rekap_settlement"] = settlement
        self.file_writer.write_json(self.meta_path, payload)
        logger.bind(
            event="report.meta_written",
            operator_id=self.operator_id,
            run_id=self.run_id,
            run_dir=str(self.run_dir),
            counts=payload["counts"],
            meta_path=str(self.meta_path),
        ).debug("Run meta updated")

    # Rekap settlement (P5, behind TASKBOT_REKAP_SETTLEMENT) -------------------------

    def apply_settlement(self, effect: SettlementEffect) -> bool:
        """Record P1's decision for one journal event and republish the summary.

        The original row stays unchanged; the correction is keyed by `effect.event_id`
        and locates its row by the journal's `started_at`. Returns False for a replay.
        Raises `LookupError` unless exactly one row started at that time.
        """
        if not settlement_enabled():
            raise RuntimeError("TASKBOT_REKAP_SETTLEMENT is off")
        rows = [row for row in self.rows if row.started_at == effect.item_started_at]
        if len(rows) != 1:
            raise LookupError("The settled event has no unique report row")
        changed = record_effect(
            self.run_dir, effect, rows[0].status, rows[0].error_label
        )
        self._write_meta()
        return changed

    def _settlement_effects(self) -> StoredEffects | None:
        """The recorded corrections; `None` when an artifact exists but is unreadable."""
        stored = read_effects(self.run_dir)
        if stored is None and not (self.run_dir / SETTLEMENT_ARTIFACT).exists():
            return StoredEffects(0, {})
        return stored

    def _settlement_block(self, counts: dict[str, int]) -> SettlementBlock | None:
        stored = self._settlement_effects()
        unconfirmed = sum(
            row.status == "error" and row.error_label == SALE_UNCONFIRMED
            for row in self.rows
        )
        if stored is None or (not stored.records and not unconfirmed):
            return None
        return settlement_block(counts, unconfirmed, stored)

    def settlement_batch_results(
        self,
    ) -> tuple[dict[str, str], dict[str, str]] | None:
        """Each customer's effective batch outcome, and the settlement of each sale
        that was originally Unverified. `None` with the switch off.

        An unreadable correction artifact leaves every unconfirmed sale held.
        """
        if not settlement_enabled():
            return None
        stored = self._settlement_effects()
        decided = {
            record.effect.item_started_at: record.effect.outcome
            for record in ({} if stored is None else stored.records).values()
        }
        outcomes: dict[str, str] = {}
        holds: dict[str, str] = {}
        for row in self.rows:
            outcome = decided.get(row.started_at)
            outcomes[str(row.nik)] = batch_outcome(row.status, row.error_label, outcome)
            if row.status == "error" and row.error_label == SALE_UNCONFIRMED:
                holds[str(row.nik)] = (
                    "unverified_hold" if outcome in (None, "audit_hold") else outcome
                )
        return outcomes, holds

    def _write_operator_summary(self) -> None:
        """Compatibility wrapper for the current-run operator summary."""
        self._write_meta()

    @staticmethod
    def _append_jsonl(path: Path, payload: dict[str, Any]) -> None:
        with path.open("a", encoding="utf-8") as file_handle:
            file_handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
            file_handle.flush()
            try:
                os.fsync(file_handle.fileno())
            except OSError:
                pass
