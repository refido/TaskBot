"""Persistent report synchronization adapter with per-account resource ownership.

`main.py` builds one `DatabaseReportSyncer` per account run and gives it to the
account runner, which prepares quota delivery, syncs report rows and finishes the
delivery. The quota recovery command uses it to open the journal and drain it.
"""

from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import asdict
from os import getenv
from pathlib import Path
from threading import Lock
from typing import Any, Protocol, cast
from uuid import UUID

from psycopg2 import Error as PostgresError

from src.database import customer_anomalies
from src.database.app_store import batch_store, run_store
from src.database.customer_selection_preview import OutsideSales, capture_preview
from src.database.operator_quota_store.operator_store import (
    OperatorDatabaseManager,
    OperatorTargets,
    counts_toward_quota,
)
from src.database.quota_delivery.quota_journal import (
    QuotaJournal,
    quota_deferrals_enabled,
    recovery_directory,
    review_fence_message,
)
from src.database.quota_delivery.recovery_reader import (
    operator_review_fenced,
    review_report_reference,
)
from src.database.quota_delivery.rekap_settlement_store import (
    Checkpoint,
    SettlementStore,
    SettlementUnsupported,
)
from src.shared.logging_utils import logger
from src.shared.privacy import sanitize_text
from src.shared.transaction_outcome import SALE_UNCONFIRMED

_DATABASE_SETUP_LOCK = Lock()


class ReviewBatchSettlementError(RuntimeError):
    """The quota receipt committed and the separately stored batch effect failed."""


class QuotaDeliveryReport(Protocol):
    """The parts of a run's report that the database sync reads and sets.

    `TransactionReporter` in `src/reporting/transaction_report_coordinator.py`
    provides them. The sync describes
    them here instead of importing the reporter, so the database service does not
    depend on the report service (project structure plan, Phase R4).
    """

    @property
    def jsonl_path(self) -> Path: ...

    @property
    def operator_id(self) -> str: ...

    def configure_quota_journal(
        self,
        *,
        begin: Callable[..., None],
        confirm: Callable[..., None],
        stage: Callable[..., None],
        check: Callable[[], None],
        defer: Callable[[], None] | None = None,
        abandon: Callable[[str], None] | None = None,
    ) -> None: ...


class DatabaseReportSyncer:
    """Lazily initialize one database manager and sync only supplied report rows."""

    _journal: QuotaJournal | None = None
    _receipts_ready = False
    _api_run_id: str | None = None
    _settlement_store: SettlementStore | None = None
    _stopped_events: frozenset[str] = frozenset()

    def __init__(self, *, api_run_id: UUID | None = None) -> None:
        self._manager: OperatorDatabaseManager | None = None
        self._awaiting_receipt_event_id: str | None = None
        self._database_ready = False
        self._configuration_error: str | None = None
        self._connection: Any | None = None
        if api_run_id is not None:
            self._api_run_id = str(api_run_id)

    def open_journal(
        self,
        operator_id: str,
        manager: OperatorDatabaseManager,
        *,
        allow_deferrals: bool = False,
    ) -> QuotaJournal:
        config = manager.config
        # Both startup and manual recovery construct the manager with required targets.
        target = cast(OperatorTargets, manager.targets).resolve(operator_id)
        self._manager = manager
        self._awaiting_receipt_event_id = None
        self._expected_deferrals: set[str] = set()
        self._journal = QuotaJournal(
            recovery_directory(),
            (
                config.host.casefold(),
                config.port,
                config.name,
                target.table_name,
                target.operator_id,
            ),
            target.operator_id,
            allow_deferrals=allow_deferrals,
        )
        return self._journal

    def require_manager(self) -> OperatorDatabaseManager:
        """The manager of the open journal's destination."""
        if self._manager is None:
            raise RuntimeError("The quota database is unavailable")
        return self._manager

    def prepare_delivery(self, reporter: QuotaDeliveryReport) -> bool:
        manager = self._get_manager(reporter.jsonl_path)
        if manager is None:
            if operator_review_fenced(recovery_directory(), reporter.operator_id):
                raise RuntimeError(review_fence_message(reporter.operator_id))
            return False
        journal = self.open_journal(
            reporter.operator_id, manager, allow_deferrals=quota_deferrals_enabled()
        )
        if journal.review_event_ids():
            raise RuntimeError(review_fence_message(reporter.operator_id))
        recovered = journal.drain(self._deliver_event)
        journal.require_resolved()
        reporter.configure_quota_journal(
            begin=self._begin_row if journal.allow_deferrals else journal.begin,
            confirm=journal.confirm,
            stage=self._stage_row,
            check=self._check_finalized_journal,
            defer=self._defer_review_hold if journal.allow_deferrals else None,
            abandon=journal.finish_without_quota,
        )
        return recovered > 0

    def select_customer_numbers(
        self,
        operator_id: str,
        *,
        first_processing_day: bool = False,
        area: str = "inside",
        outside_sales: OutsideSales | None = None,
    ) -> list[str]:
        """Load the DB2 queue after opening the recovery journal."""
        if area not in {"inside", "outside"} or (area == "outside") != (
            outside_sales is not None
        ):
            raise ValueError("Outside selection requires confirmed monthly sales.")
        manager = self._manager
        journal = self._journal
        if manager is None or journal is None or manager.targets is None:
            raise RuntimeError(
                "Database customer mode requires configured quota delivery."
            )
        journal.require_resolved()

        config = manager.config
        preview_user = getenv("DB_PREVIEW_USER", "").strip()
        if not preview_user or preview_user == config.user:
            raise ValueError(
                "Set DB_PREVIEW_USER to a separate SELECT-only PostgreSQL login."
            )
        target = manager.targets.resolve(operator_id)
        operator = {"OPERATOR_1": 1, "OPERATOR_2": 2}.get(target.table_name)
        if operator is None:
            raise ValueError(
                "Database customer mode supports OPERATOR_1 and OPERATOR_2."
            )

        _, rows = capture_preview(
            host=config.host,
            port=config.port,
            database=config.name,
            user=preview_user,
            operator=operator,
            first_processing_day=first_processing_day,
            **({"outside_sales": outside_sales} if outside_sales is not None else {}),
        )
        numbers = [
            str(number) for position, number, _, _ in rows if position is not None
        ]
        held = sum(row[3] == customer_anomalies.REVIEW_REASON for row in rows)
        if held:
            logger.bind(
                event="database.selection.customers_left_out",
                operator_id=operator_id,
                area=area,
                count=held,
            ).info(
                "Customers left out by the three-month rule wait for the owner: {}",
                held,
            )
        if numbers:
            self._ensure_database(manager)
            self._ensure_receipts(manager, self._get_connection(manager))
        return numbers

    def finish_delivery(self) -> None:
        if self._journal is not None:
            self._journal.drain(self._deliver_event)

    def shadow_active_event_id(self) -> str | None:
        """Expose the in-memory current attempt ID without opening the journal."""
        return self._journal.active_id if self._journal is not None else None

    def _require_journal(self) -> QuotaJournal:
        if self._journal is None:
            raise RuntimeError("Quota delivery journal is unavailable")
        return self._journal

    def _begin_row(self, nik: str, started_at: str, source: str) -> None:
        self._check_finalized_journal()
        self._require_journal().begin(
            nik, started_at, source, api_run_id=self._api_run_id
        )

    def defer(self, event_id: str) -> None:
        """Hold the current attempt after its unconfirmed report row is durable."""
        journal = self._require_journal()
        if event_id != self._awaiting_receipt_event_id:
            raise ValueError("Only a documented receipt hold can be deferred")
        journal.defer(event_id)
        self._expected_deferrals.add(event_id)
        self._awaiting_receipt_event_id = None

    def _defer_review_hold(self) -> None:
        """Defer the documented receipt hold of a sale held for review (DEC-073)."""
        event_id = self._awaiting_receipt_event_id
        if event_id is None:
            raise RuntimeError("No documented receipt hold to defer")
        self.defer(event_id)

    def prepare_run_settlement(self) -> None:
        """After processing stops, include the last documented hold even on a broken dashboard."""
        if self._awaiting_receipt_event_id is not None:
            self._defer_review_hold()

    def list_deferred(self) -> tuple[str, ...]:
        return self._require_journal().deferred_event_ids()

    def review_count(self) -> int:
        """Count all review events to settle, including an undeferred stopping event."""
        return len(self._journal.review_event_ids()) if self._journal is not None else 0

    def deliver_review_confirmation(self, event_id: str) -> None:
        self._require_journal().deliver_review_confirmation(
            event_id, self._deliver_event
        )

    def resolve_deferred(self, event_id: str, *, confirmed_at: str | None) -> None:
        """Resolve one deferred ID with a verified sale time or explicit no sale."""
        from src.database.quota_delivery.recover_quota import resolve_deferred_event

        journal = self._require_journal()
        if (
            event_id in self._stopped_events
            and event_id not in journal.deferred_event_ids()
        ):
            journal.defer_stopped(event_id)
        resolve_deferred_event(
            journal,
            event_id,
            confirmed_at=confirmed_at,
            deliver=self._deliver_event,
            before_dismiss=self.dismiss_review_batch,
        )
        self._expected_deferrals.discard(event_id)

    # Rekap settlement (Phase 2) reads and resolves deferred events through
    # these methods. They implement `rekap_settlement.JournalPort`.

    def deferred_checkpoint(self, event_id: str) -> Checkpoint | None:
        """Return one deferred event, or None once its journal row is gone."""
        journal = self._require_journal()
        try:
            state, payload = journal.deferred_item(event_id)
        except ValueError:
            if event_id not in self._stopped_events:
                return None
            try:
                state, payload = 0, journal.open_item(event_id)
            except ValueError:
                return None
        return Checkpoint(
            event_id=event_id,
            state=state,
            deferred=True,
            nik=payload.get("nik"),
            operator_id=payload.get("operator_id"),
            started_at=payload.get("started_at"),
            source=None,
        )

    def delivered(self, event_id: str) -> bool:
        """Whether PostgreSQL committed the quota receipt for this event."""
        manager = cast(OperatorDatabaseManager, self._manager)
        connection = self._get_connection(manager)
        self._ensure_receipts(manager, connection)
        with connection, connection.cursor() as cursor:
            cursor.execute(
                "SELECT 1 FROM public.taskbot_quota_receipts WHERE event_id=%s",
                (event_id,),
            )
            return cursor.fetchone() is not None

    def settle_stopped(self, event_ids: Sequence[str]) -> None:
        """Let settlement act on a stopped run's events, deferred or not.

        A run that stops at an unconfirmed sale can leave that last event undeferred. The
        caller must hold the lease and must have checked that the run stopped. Nothing is
        written until the event is resolved, so a dry run changes nothing.
        """
        if self._require_journal().active_id is not None:
            raise RuntimeError("This run has not stopped")
        self._stopped_events = frozenset(event_ids)

    def open_settlement_store(self, *, read_only: bool = False) -> SettlementStore:
        """Open the settlement store under this run's journal writer lease.

        The syncer closes it. `read_only` never creates or changes a file.
        """
        if self._journal is None:
            raise RuntimeError("Settlement needs the open quota journal")
        from src.database.operator_quota_store.normalized_operator_store import (
            NormalizedOperatorDatabaseManager,
        )

        if isinstance(self._manager, NormalizedOperatorDatabaseManager):
            # Late and cross-month delivery are proved on the legacy operator
            # tables only. Hold instead of writing an unproved target.
            raise SettlementUnsupported(
                "Settlement is not supported on the normalized store"
            )
        if self._settlement_store is not None:
            self._settlement_store.close()
        self._settlement_store = SettlementStore(self._journal, read_only=read_only)
        return self._settlement_store

    def _stage_row(self, row, source: str) -> None:
        # prepare_delivery registers this callback after open_journal sets the journal.
        journal = cast(QuotaJournal, self._journal)
        if getattr(row, "error_label", None) == SALE_UNCONFIRMED:
            if journal.open_item(journal.active_id)["nik"] != row.nik:
                raise ValueError("Unconfirmed sale does not match the open quota event")
            self._awaiting_receipt_event_id = journal.active_id
            return
        if not counts_toward_quota(row.status):
            # Invalid customer IDs can be reportable skips. Keep zero-quota
            # rows on the ordinary sync path so they cannot block sale recovery.
            journal.finish_without_quota(row.nik)
            return
        payload = _database_report_payload(row)
        # Pass database fields only. The journal carries the checkpoint's start
        # time forward separately for the local recovery list.
        keys = (
            "operator_id",
            "nik",
            "status",
            "finished_at",
            "nama_pengguna",
            "jenis_pengguna",
            "reason",
            "error_label",
            "error",
        )
        journal.stage({key: payload[key] for key in keys}, source)

    def _check_finalized_journal(self) -> None:
        journal = cast(QuotaJournal, self._journal)
        if journal.allow_deferrals:
            # The journal's own set also covers deferrals made outside this
            # syncer; this set holds only the ones the report documented.
            journal.require_exact_holds(
                self._expected_deferrals, self._awaiting_receipt_event_id
            )
            return
        if (
            self._awaiting_receipt_event_id is not None
            and journal.unresolved_event_id() == self._awaiting_receipt_event_id
        ):
            return  # Only the recorded receipt hold is expected at finalization.
        journal.require_resolved()

    def _deliver_event(self, event_id, source, payload) -> None:
        self._sync(self._manager, source, [payload], event_id=event_id)
        if payload.get("manual_confirmation") is True:
            try:
                self.settle_review_batch(payload, source=source, confirmed=True)
            except (PostgresError, OSError, RuntimeError, ValueError) as exc:
                raise ReviewBatchSettlementError(
                    "Receipt delivered, batch settlement pending"
                ) from exc

    def dismiss_review_batch(self, event_id: str) -> None:
        journal = self._require_journal()
        if event_id in journal.review_event_ids():
            self.settle_review_batch(
                journal.open_item(event_id),
                source=journal.event_source(event_id),
                confirmed=False,
            )

    def review_settlement_conflict(self, event_id: str, *, confirmed: bool) -> bool:
        """True when Rekap settlement already decided this review event's sale against
        the owner's answer (F775).

        Read before the answer records anything, so a refusal changes nothing. Only an
        API run's event can have a Rekap hold. A database error raises: the answer must
        not go ahead unchecked.
        """
        journal = self._require_journal()
        if event_id not in journal.review_event_ids():
            return False
        try:
            payload = journal.open_item(event_id)
        except ValueError:
            return False  # Not open: the answer's own path reports it.
        api_run_id = payload.get("api_run_id")
        if api_run_id is None or self._manager is None:
            return False
        connection = self._get_connection(self._manager)
        with connection, connection.cursor() as cursor:
            run = run_store.get_run(cursor, UUID(api_run_id))
            if run is None or run.operator_id != journal.operator_id:
                return False  # The answer's own path refuses an unverifiable run.
            return batch_store.review_settlement_conflict(
                cursor, run.run_id, payload["nik"], confirmed=confirmed
            )

    def settle_review_batch(
        self, payload: dict[str, Any], *, source: str, confirmed: bool
    ) -> None:
        """Finish the original batch effect, or the Rekap hold of a run without a batch,
        while SQLite still fences the operator."""
        api_run_id = payload.get("api_run_id")
        operator = self._require_journal().operator_id
        legacy_report = (
            review_report_reference(source, operator)
            if api_run_id is None and not payload.get("manual_review")
            else None
        )
        if api_run_id is None and legacy_report is None:
            return
        if self._manager is None:
            raise RuntimeError("The quota database is unavailable for batch settlement")
        connection = self._get_connection(self._manager)
        with connection, connection.cursor() as cursor:
            cursor.execute("SET LOCAL synchronous_commit = on")
            if legacy_report is not None:
                cursor.execute("SELECT to_regclass('taskbot_app.run')")
                if cursor.fetchone()[0] is None:
                    return
                linked = run_store.find_report_run(cursor, operator, legacy_report)
                if linked is None:
                    return
                api_run_id = str(linked.run_id)
            run_id = UUID(api_run_id)
            run = run_store.get_run(cursor, run_id, for_update=True)
            if run is None or run.operator_id != operator:
                if legacy_report is not None:
                    return
                raise RuntimeError("The original batch run cannot be verified")
            if run.batch_id is None:
                # A database-queue run: only its Rekap hold, if any, takes the answer.
                batch_store.settle_review_hold(
                    cursor, run_id, payload["nik"], confirmed=confirmed
                )
                return
            batch_store.settle_review_item(
                cursor, run.batch_id, run_id, payload["nik"], confirmed=confirmed
            )

    def __call__(
        self,
        reporter: QuotaDeliveryReport,
        rows: Sequence[Any] | None = None,
    ) -> None:
        if rows is not None:
            rows = [
                row
                for row in rows
                if getattr(row, "error_label", None) != SALE_UNCONFIRMED
            ]
            if not rows:
                return

        report_path = getattr(reporter, "jsonl_path", None)

        if report_path is None:
            logger.bind(
                event="report.db_sync.skipped",
                reason="missing_report_path",
            ).info("Report database sync skipped")

            return

        manager = self._get_manager(report_path)

        if manager is None:
            return

        if self._journal is not None and rows is not None:
            for row in rows:
                if counts_toward_quota(row.status):
                    self._journal.drain(self._deliver_event)
                else:
                    self._sync(manager, report_path, [row])
            return
        self._sync(manager, report_path, rows)

    def _sync(self, manager, report_path, rows, *, event_id=None):
        batch_size = len(rows) if rows is not None else None

        logger.bind(
            event="report.db_sync.started",
            report_path=str(report_path),
            batch_size=batch_size,
        ).info("Report database sync started")

        try:
            self._ensure_database(manager)

            connection = self._get_connection(manager)

            if rows is None:
                summary = manager.sync_report_file(
                    report_path,
                    connection=connection,
                )
            else:
                if event_id is not None:
                    self._ensure_receipts(manager, connection)
                payloads = (
                    rows
                    if event_id is not None
                    else (_database_report_payload(row) for row in rows)
                )
                summary = manager.sync_report_payloads(
                    payloads,
                    source=str(report_path),
                    connection=connection,
                    **({"delivery_id": event_id} if event_id is not None else {}),
                )

                expected_rows = len(rows)
                if (
                    summary.processed != expected_rows
                    or summary.inserted_or_updated != expected_rows
                    or summary.skipped
                ):
                    raise RuntimeError(
                        "Per-NIK database sync did not persist every terminal row: "
                        f"expected={expected_rows}, processed={summary.processed}, "
                        f"inserted_or_updated={summary.inserted_or_updated}, "
                        f"skipped={summary.skipped}."
                    )

        except Exception:
            # Do not keep a connection around after a failed DB operation.
            # A later retry will create a fresh connection.
            self._discard_connection()

            logger.bind(
                event="report.db_sync.failed",
                report_path=str(report_path),
                batch_size=batch_size,
            ).exception("Report database sync failed")

            raise

        logger.bind(
            event="report.db_sync.finished",
            report_path=summary.source,
            batch_size=batch_size,
            processed=summary.processed,
            inserted_or_updated=summary.inserted_or_updated,
            skipped=summary.skipped,
        ).info("Report synced to database")

    def _get_manager(self, report_path: object) -> OperatorDatabaseManager | None:
        if self._manager is not None:
            return self._manager

        if self._configuration_error is not None:
            if self._configuration_error.startswith(
                "Missing database environment variables:"
            ):
                return None
            raise ValueError(self._configuration_error)

        try:
            self._manager = OperatorDatabaseManager.from_env(
                require_operator_targets=True
            )
        except ValueError as exc:
            self._configuration_error = str(exc)
            if self._configuration_error.startswith(
                "Missing database environment variables:"
            ):
                logger.bind(
                    event="report.db_sync.skipped",
                    reason=self._configuration_error,
                    report_path=str(report_path),
                ).info("Report database sync skipped because database is disabled")
                return None
            logger.bind(
                event="report.db_sync.configuration_failed",
                reason=self._configuration_error,
                report_path=str(report_path),
            ).error("Report database sync configuration is invalid")
            raise

        return self._manager

    def _get_connection(self, manager: OperatorDatabaseManager):
        """Return the reusable PostgreSQL connection for this account run."""

        if self._connection is not None:
            if not self._connection.closed:
                return self._connection

            self._connection = None

        self._connection = manager.open_connection()

        logger.bind(
            event="report.db_connection.opened",
        ).debug("Persistent report database connection opened")

        return self._connection

    def _discard_connection(self) -> None:
        """Close and forget the current PostgreSQL connection."""

        connection = self._connection
        self._connection = None

        if connection is None:
            return

        try:
            connection.close()
        except Exception:  # noqa: BLE001 - cleanup must not mask the caller failure.
            with suppress(Exception):  # Cleanup error reporting is best-effort.
                logger.bind(
                    event="report.db_connection.close_failed",
                ).exception("Failed to close report database connection")

    def close(self) -> None:
        """Release database resources owned by this syncer."""

        try:
            self._discard_connection()
        finally:
            try:
                if self._settlement_store is not None:
                    self._settlement_store.close()
                    self._settlement_store = None
            finally:
                if self._journal is not None:
                    self._journal.close()
                    self._journal = None

    def _ensure_database(self, manager: OperatorDatabaseManager) -> None:
        if self._database_ready:
            return

        with _DATABASE_SETUP_LOCK:
            if self._database_ready:
                return
            manager.ensure_database_and_tables()
            self._database_ready = True

    def _ensure_receipts(
        self, manager: OperatorDatabaseManager, connection: Any
    ) -> None:
        if not self._receipts_ready:
            manager.ensure_delivery_receipts(connection)
            self._receipts_ready = True


def _database_report_payload(row: Any) -> dict[str, Any]:
    """Keep raw NIK routing while removing credentials from DB report text."""
    payload = asdict(row)
    for key in ("url", "reason", "error"):
        payload[key] = sanitize_text(payload.get(key, ""))
    return payload
