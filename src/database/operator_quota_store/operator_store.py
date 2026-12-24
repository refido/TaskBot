"""Read and write the PostgreSQL operator tables: setup, monthly quota reset and report rows.

`OperatorDatabaseManager` holds the connection settings and the target operator tables
read from the environment. `DatabaseReportSyncer` (`src/database/quota_delivery/`) and
the quota recovery command use it for every database write, and
`scripts/db_management.py` uses it for manual setup. The settings and operator targets are
in `operator_targets.py`, the report-row parsing in `report_payload_records.py` and the table
setup in the mixin `operator_table_setup.py` (split in Phase R8).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2 import sql

from src.database import customer_anomalies
from src.database.operator_quota_store import _operator_sql
from src.database.operator_quota_store._operator_sql import (
    normalize_table_name as _normalize_table_name,
)
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
    _dedupe_nonempty,
)
from src.database.operator_quota_store.report_payload_records import (
    TIMESTAMP_FORMAT as TIMESTAMP_FORMAT,  # noqa: PLC0414  # re-export: read through this module
)
from src.database.operator_quota_store.report_payload_records import (
    OperatorDbRecord,
    PreviousTransactionReport,
    SyncSummary,
    _coerce_db_datetime,
    _normalize_datetime,
    format_db_datetime,
    read_report_payloads,
)
from src.database.operator_quota_store.report_payload_records import (
    ReportStatusMapping as ReportStatusMapping,  # noqa: PLC0414  # re-export: read through this module
)
from src.database.operator_quota_store.report_payload_records import (
    counts_toward_quota as counts_toward_quota,  # noqa: PLC0414  # re-export: read through this module
)
from src.shared.environment import load_environment
from src.shared.logging_utils import logger
from src.shared.transaction_outcome import SALE_UNCONFIRMED

OPERATOR_TABLE_NAMES = ("OPERATOR_1", "OPERATOR_2")


_COLUMN_NAMES = _operator_sql.COLUMN_NAMES
from src.database.operator_quota_store.operator_table_setup import OperatorTableSetup


class OperatorDatabaseManager(OperatorTableSetup):
    def __init__(self, config: DatabaseConfig, targets: OperatorTargets | None = None):
        self.config = config
        self.targets = targets

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        load_env_file: bool = True,
        require_operator_targets: bool = True,
    ) -> OperatorDatabaseManager:
        source = load_environment(environ, load_env_file=load_env_file)
        config = DatabaseConfig.from_env(source, load_env_file=False)
        targets = (
            OperatorTargets.from_env(source, load_env_file=False)
            if require_operator_targets
            else None
        )
        return cls(config=config, targets=targets)

    def reset_monthly_quotas(self, reference_time: datetime | None = None) -> None:
        table_names = self._operator_table_names()
        normalized_time = _normalize_datetime(
            reference_time or datetime.now().astimezone()
        )
        row_counts: dict[str, int | None] = {}
        logger.bind(
            event="database.monthly_quota_reset.started",
            reference_time=format_db_datetime(normalized_time),
            tables=list(table_names),
            **self._log_context(connection_database=self.config.name),
        ).info("Monthly quota reset started")
        # This call owns its temporary connection; the context owns the transaction.
        connection = self._connect(self.config.name)
        reset_completed = False
        try:
            with connection, connection.cursor() as cursor:
                for table_name in table_names:
                    cursor.execute(
                        sql.SQL(
                            """
                        UPDATE {table}
                        SET {kuota} = 0
                        WHERE date_trunc('month', {updated_time})
                              < date_trunc('month', %s::timestamp)
                          AND {kuota} <> 0
                        """
                        ).format(
                            table=sql.Identifier(table_name),
                            kuota=sql.Identifier("KUOTA"),
                            updated_time=sql.Identifier("UPDATED_TIME"),
                        ),
                        (normalized_time,),
                    )
                    row_counts[table_name] = getattr(cursor, "rowcount", None)
                    logger.bind(
                        event="database.monthly_quota_reset.table_finished",
                        table_name=table_name,
                        rows_updated=row_counts[table_name],
                        **self._log_context(
                            connection_database=self.config.name,
                            operator_id=self._operator_id_for_table(table_name),
                        ),
                    ).info("Monthly quota reset table finished")
            reset_completed = True
        finally:
            try:
                connection.close()
            except BaseException as close_error:
                # Match setup cleanup: ordinary close errors cannot mask reset.
                if reset_completed and not isinstance(close_error, Exception):
                    raise
                with suppress(Exception):  # Cleanup error reporting is best-effort.
                    logger.bind(
                        event="database.monthly_quota_reset.connection.close_failed",
                        **self._log_context(connection_database=self.config.name),
                    ).exception(
                        "Failed to close monthly quota reset database connection"
                    )
        logger.bind(
            event="database.monthly_quota_reset.finished",
            row_counts=row_counts,
            reference_time=format_db_datetime(normalized_time),
            **self._log_context(connection_database=self.config.name),
        ).info("Monthly quota reset finished")

    def sync_report_file(
        self,
        report_path: str | Path,
        *,
        table_name: str | None = None,
        connection: Any | None = None,
    ) -> SyncSummary:
        path = Path(report_path)

        return self.sync_report_payloads(
            read_report_payloads(path),
            source=str(path),
            table_name=table_name,
            connection=connection,
        )

    def sync_report_payloads(
        self,
        payloads: Iterable[Mapping[str, Any]],
        *,
        source: str,
        table_name: str | None = None,
        connection: Any | None = None,
        delivery_id: str | None = None,
    ) -> SyncSummary:
        """
        Synchronize one ordered batch of report payloads.

        When a connection is supplied, the caller owns the connection lifecycle.
        Each call still uses its own transaction, allowing one persistent
        PostgreSQL connection to be reused across multiple report rows.
        """
        processed = 0
        changed = 0
        skipped = 0
        previous_transactions: list[PreviousTransactionReport] = []
        sync_operator_id = self._operator_id_for_table(table_name)

        logger.bind(
            event="database.report_sync.started",
            report_path=source,
            table_name=table_name,
            **self._log_context(
                connection_database=self.config.name,
                operator_id=sync_operator_id,
            ),
        ).info("Report database sync started")

        owns_connection = connection is None
        db_connection = (
            self._connect(self.config.name) if connection is None else connection
        )

        sync_completed = False
        try:
            # psycopg2 connection context creates a transaction boundary.
            #
            # On successful exit:
            #     COMMIT
            #
            # On exception:
            #     ROLLBACK
            #
            # It does NOT close a caller-owned persistent connection.
            with db_connection, db_connection.cursor() as cursor:
                if delivery_id is not None:
                    cursor.execute("SET LOCAL synchronous_commit = on")
                for payload in payloads:
                    processed += 1
                    if delivery_id is not None and processed != 1:
                        raise ValueError(
                            "A quota delivery must contain exactly one event"
                        )

                    try:
                        previous_transaction = self.upsert_report_payload(
                            payload,
                            cursor=cursor,
                            table_name=table_name,
                            **(
                                {"delivery_id": delivery_id}
                                if delivery_id is not None
                                else {}
                            ),
                        )

                    except ValueError as exc:
                        if delivery_id is not None:
                            raise  # Roll back the receipt together with an invalid row.
                        skipped += 1

                        logger.bind(
                            event="database.report_sync.row_skipped",
                            report_path=source,
                            row_number=processed,
                            reason=str(exc),
                            **self._log_context(
                                connection_database=self.config.name,
                                operator_id=self._operator_id_for_payload(
                                    payload,
                                    table_name=table_name,
                                ),
                            ),
                        ).warning("Report row skipped during database sync")

                        continue

                    if previous_transaction is not None:
                        previous_transactions.append(previous_transaction)

                    changed += 1
                if delivery_id is not None and not processed:
                    raise ValueError("An empty quota delivery cannot be acknowledged")

            sync_completed = True
        except Exception:
            logger.bind(
                event="database.report_sync.failed",
                report_path=source,
                table_name=table_name,
                processed=processed,
                inserted_or_updated=changed,
                skipped=skipped,
                **self._log_context(
                    connection_database=self.config.name,
                    operator_id=sync_operator_id,
                ),
            ).exception("Report database sync failed")

            raise

        finally:
            if owns_connection:
                try:
                    close_connection = getattr(db_connection, "close", None)
                    if callable(close_connection):
                        close_connection()
                except BaseException as close_error:
                    # Match setup/reset cleanup without replacing the sync error.
                    if sync_completed and not isinstance(close_error, Exception):
                        raise
                    with suppress(Exception):  # Cleanup error reporting is best-effort.
                        logger.bind(
                            event="database.report_sync.connection.close_failed",
                            report_path=source,
                            table_name=table_name,
                            **self._log_context(
                                connection_database=self.config.name,
                                operator_id=sync_operator_id,
                            ),
                        ).exception("Failed to close report sync database connection")

        summary = SyncSummary(
            source=source,
            processed=processed,
            inserted_or_updated=changed,
            skipped=skipped,
            previous_transactions=tuple(previous_transactions),
        )

        logger.bind(
            event="database.report_sync.finished",
            report_path=summary.source,
            table_name=table_name,
            processed=summary.processed,
            inserted_or_updated=summary.inserted_or_updated,
            skipped=summary.skipped,
            previous_transaction_count=len(summary.previous_transactions),
            **self._log_context(
                connection_database=self.config.name,
                operator_id=sync_operator_id,
            ),
        ).info("Report database sync finished")

        return summary

    def upsert_report_payload(
        self,
        payload: Mapping[str, Any],
        *,
        cursor,
        table_name: str | None = None,
        delivery_id: str | None = None,
    ) -> PreviousTransactionReport | None:
        if payload.get("error_label") == SALE_UNCONFIRMED:
            raise ValueError(
                "An unconfirmed sale requires receipt review before database delivery"
            )
        if self.targets is None:
            raise ValueError("Operator targets are required to sync report payloads.")

        target = self._resolve_payload_target(payload, table_name=table_name)
        record = OperatorDbRecord.from_report_payload(payload, target)
        if delivery_id is not None:
            receipt_time = datetime.fromisoformat(payload["finished_at"])
            if receipt_time.utcoffset() is None:
                raise ValueError("Quota delivery requires a timestamp with a time zone")
            identity = (
                target.table_name,
                record.nik,
                receipt_time,
                str(payload["status"]),
            )
            cursor.execute(
                """
                INSERT INTO public.taskbot_quota_receipts(event_id, operator_table, nik, event_time, status)
                VALUES (%s, %s, %s, %s, %s) ON CONFLICT (event_id) DO NOTHING RETURNING event_id
            """,
                (delivery_id, *identity),
            )
            if cursor.fetchone() is None:
                cursor.execute(
                    """
                    SELECT operator_table, nik, event_time, status
                    FROM public.taskbot_quota_receipts WHERE event_id=%s
                """,
                    (delivery_id,),
                )
                if cursor.fetchone() != identity:
                    raise ValueError("Quota receipt does not match this delivery")
                return None
        result = self.upsert_record(
            target.table_name,
            record,
            cursor=cursor,
            operator_id=target.operator_id,
            **({"distinct_sale": True} if delivery_id and record.kuota_delta else {}),
        )
        # A delayed sale belongs to its sale month, even when recovered after reset.
        if delivery_id and record.kuota_delta:
            month_start = datetime.now().replace(
                day=1, hour=0, minute=0, second=0, microsecond=0
            )
            if record.event_time < month_start:
                cursor.execute(
                    sql.SQL(
                        'UPDATE {} SET "KUOTA"=0 WHERE "NIK"=%s AND "UPDATED_TIME"<%s'
                    ).format(sql.Identifier(target.table_name)),
                    (record.nik, month_start),
                )
        customer_anomalies.record_outcome(
            cursor, target.table_name, record, has_receipt=delivery_id is not None
        )
        if delivery_id is not None:
            self._record_delivered_outcome(
                cursor, target.table_name, record, receipt_time
            )
        return result

    def _record_delivered_outcome(
        self, cursor, table_name: str, record: OperatorDbRecord, receipt_time: datetime
    ) -> None:
        """Apply storage-specific effects after a new receipt, within its transaction."""

    def _resolve_payload_target(
        self,
        payload: Mapping[str, Any],
        *,
        table_name: str | None = None,
    ) -> OperatorTarget:
        if self.targets is None:
            raise ValueError("Operator targets are required to sync report payloads.")

        if table_name is not None:
            return self.targets.resolve("", table_name=table_name)

        identifiers = _dedupe_nonempty(
            (
                str(payload.get("operator_id", "")),
                str(payload.get("operator", "")),
            )
        )
        for identifier in identifiers:
            for target in self.targets.targets:
                if target.matches(identifier):
                    return target

        unresolved_identifier = identifiers[0] if identifiers else ""
        return self.targets.resolve(unresolved_identifier)

    def _operator_id_for_payload(
        self,
        payload: Mapping[str, Any],
        *,
        table_name: str | None = None,
    ) -> str | None:
        try:
            return self._resolve_payload_target(
                payload,
                table_name=table_name,
            ).operator_id
        except ValueError:
            return self._operator_id_for_table(table_name)

    def _operator_id_for_table(self, table_name: str | None) -> str | None:
        if self.targets is None:
            return None
        if table_name is None:
            if len(self.targets.targets) == 1:
                return self.targets.targets[0].operator_id
            return None
        try:
            return self.targets.resolve("", table_name=table_name).operator_id
        except ValueError:
            return None

    def upsert_record(
        self,
        table_name: str,
        record: OperatorDbRecord,
        *,
        cursor,
        operator_id: str | None = None,
        distinct_sale: bool = False,
    ) -> PreviousTransactionReport | None:
        normalized_table = _normalize_table_name(table_name)
        event_time = _normalize_datetime(record.event_time)
        previous_transaction = self._find_previous_transaction(
            normalized_table,
            record,
            event_time=event_time,
            cursor=cursor,
        )
        last_transaction_time = event_time if record.kuota_delta > 0 else None
        previous_transaction_time = (
            previous_transaction.previous_transaction_time
            if previous_transaction is not None
            else None
        )
        cursor.execute(
            self._upsert_sql(normalized_table, distinct_sale=distinct_sale),
            (
                record.operator,
                record.nik,
                record.nama_konsumer,
                record.jenis_pengguna,
                record.kuota_delta,
                record.kuota_delta,
                record.conflict,
                record.status_code,
                record.status_code_description,
                record.problem,
                last_transaction_time,
                previous_transaction_time,
                event_time,
                event_time,
            ),
        )
        logger.bind(
            event="database.report_sync.row_upserted",
            table_name=normalized_table,
            operator=record.operator,
            nik=record.nik,
            status_code=record.status_code,
            conflict=record.conflict,
            event_time=format_db_datetime(event_time),
            **self._log_context(
                connection_database=self.config.name,
                operator_id=operator_id,
            ),
        ).debug("Report row upserted into database")
        if previous_transaction is not None:
            logger.bind(
                event="database.report_sync.previous_transaction_detected",
                table_name=normalized_table,
                operator=record.operator,
                nik=record.nik,
                previous_transaction_time=format_db_datetime(
                    previous_transaction.previous_transaction_time
                ),
                current_transaction_time=format_db_datetime(event_time),
                kuota_before=previous_transaction.kuota_before,
                **self._log_context(
                    connection_database=self.config.name,
                    operator_id=operator_id,
                ),
            ).info("Previous successful transaction found for report NIK")
        return previous_transaction

    @staticmethod
    def _find_previous_transaction(
        table_name: str,
        record: OperatorDbRecord,
        *,
        event_time: datetime,
        cursor,
    ) -> PreviousTransactionReport | None:
        if record.kuota_delta <= 0:
            return None

        normalized_table = _normalize_table_name(table_name)
        last_transaction_time = sql.Identifier("LAST_TRANSACTION_TIME")
        updated_time = sql.Identifier("UPDATED_TIME")
        kuota = sql.Identifier("KUOTA")
        nik = sql.Identifier("NIK")
        cursor.execute(
            sql.SQL(
                """
                SELECT {last_transaction_time}, {updated_time}, {kuota}
                FROM {table}
                WHERE {nik} = %s
                """
            ).format(
                table=sql.Identifier(normalized_table),
                last_transaction_time=last_transaction_time,
                updated_time=updated_time,
                kuota=kuota,
                nik=nik,
            ),
            (record.nik,),
        )
        row = cursor.fetchone()
        if row is None:
            return None

        stored_last_transaction_time, stored_updated_time, stored_kuota = row
        current_stored_time = _coerce_db_datetime(stored_updated_time)
        if current_stored_time is not None and event_time <= current_stored_time:
            return None

        kuota_before = int(stored_kuota or 0)
        previous_transaction_time = _coerce_db_datetime(stored_last_transaction_time)
        if previous_transaction_time is None and kuota_before > 0:
            previous_transaction_time = current_stored_time

        if previous_transaction_time is None:
            return None

        return PreviousTransactionReport(
            table_name=normalized_table,
            operator=record.operator,
            nik=record.nik,
            previous_transaction_time=previous_transaction_time,
            current_transaction_time=event_time,
            kuota_before=kuota_before,
        )

    def _connect(self, database_name: str):
        logger.bind(
            event="database.connection.opening",
            **self._log_context(connection_database=database_name),
        ).debug("Opening PostgreSQL connection")
        return psycopg2.connect(
            host=self.config.host,
            port=self.config.port,
            dbname=database_name,
            user=self.config.user,
            password=self.config.password,
        )

    def open_connection(self):
        """Open a connection to the configured application database."""
        return self._connect(self.config.name)

    def _operator_table_names(self) -> tuple[str, ...]:
        if self.targets is None:
            return OPERATOR_TABLE_NAMES
        return tuple(
            dict.fromkeys(
                _normalize_table_name(target.table_name)
                for target in self.targets.targets
            )
        )

    def _log_context(
        self,
        *,
        connection_database: str | None = None,
        operator_id: str | None = None,
    ) -> dict[str, Any]:
        context: dict[str, Any] = {
            "db_host": self.config.host,
            "db_port": self.config.port,
            "db_name": self.config.name,
        }
        if connection_database is not None:
            context["connection_database"] = connection_database

        configured_operator_ids = (
            [
                target.operator_id
                for target in self.targets.targets
                if target.operator_id
            ]
            if self.targets is not None
            else []
        )
        if configured_operator_ids:
            context["operator_ids"] = configured_operator_ids

        resolved_operator_id = operator_id
        if resolved_operator_id is None and len(configured_operator_ids) == 1:
            resolved_operator_id = configured_operator_ids[0]
        if resolved_operator_id:
            context["operator_id"] = resolved_operator_id

        return context

    @staticmethod
    def _upsert_sql(table_name: str, *, distinct_sale: bool = False):
        return _operator_sql.upsert_sql(table_name, distinct_sale=distinct_sale)
