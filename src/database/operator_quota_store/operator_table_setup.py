"""Create the database and the operator tables, and migrate older table layouts.

`OperatorTableSetup` holds `ensure_database_and_tables`, the steps it runs, the delivery
receipt table and the schema migration. A mixin of `OperatorDatabaseManager`
(`operator_store.py`), split out of it in Phase R8 with no code change; the database sync and
`scripts/db_management.py init` call it through the manager.
"""

from __future__ import annotations

from contextlib import suppress
from typing import TYPE_CHECKING

from psycopg2 import sql

from src.database.operator_quota_store import _operator_sql
from src.database.operator_quota_store._operator_sql import (
    normalize_table_name as _normalize_table_name,
)
from src.shared.logging_utils import logger

if TYPE_CHECKING:
    from datetime import datetime
    from typing import Any

    from src.database.operator_quota_store.operator_targets import DatabaseConfig


class OperatorTableSetup:
    """Manager methods for creating and migrating tables; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        config: DatabaseConfig

        def reset_monthly_quotas(
            self, reference_time: datetime | None = None
        ) -> None: ...

        def _operator_id_for_table(self, table_name: str | None) -> str | None: ...

        def _connect(self, database_name: str): ...

        def _operator_table_names(self) -> tuple[str, ...]: ...

        def _log_context(
            self,
            *,
            connection_database: str | None = None,
            operator_id: str | None = None,
        ) -> dict[str, Any]: ...

    def ensure_database_and_tables(self) -> None:
        table_names = self._operator_table_names()
        logger.bind(
            event="database.ensure.started",
            **self._log_context(),
        ).info("Database setup started")
        try:
            self.ensure_database_exists()
            self.ensure_tables_exist()
            self.reset_monthly_quotas()
        except Exception:
            logger.bind(
                event="database.ensure.failed",
                **self._log_context(),
            ).exception("Database setup failed")
            raise
        logger.bind(
            event="database.ensure.finished",
            tables=list(table_names),
            **self._log_context(),
        ).info("Database setup finished")

    def ensure_database_exists(self) -> None:
        log_context = self._log_context(
            connection_database=self.config.maintenance_name
        )
        logger.bind(
            event="database.database_check.started",
            **log_context,
        ).info("Checking PostgreSQL database")
        connection = self._connect(self.config.maintenance_name)
        operation_failed = False
        try:
            connection.autocommit = True
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT 1 FROM pg_database WHERE datname = %s",
                    (self.config.name,),
                )
                if cursor.fetchone():
                    logger.bind(
                        event="database.database_check.exists",
                        **log_context,
                    ).info("PostgreSQL database already exists")
                    return

                cursor.execute(
                    sql.SQL("CREATE DATABASE {}").format(
                        sql.Identifier(self.config.name)
                    )
                )
                logger.bind(
                    event="database.database_created",
                    **log_context,
                ).info("PostgreSQL database created")
        except BaseException:
            operation_failed = True
            raise
        finally:
            try:
                connection.close()
            except Exception:
                if not operation_failed:
                    raise

    def ensure_tables_exist(self) -> None:
        table_names = self._operator_table_names()
        logger.bind(
            event="database.tables.ensure.started",
            tables=list(table_names),
            **self._log_context(connection_database=self.config.name),
        ).info("Ensuring PostgreSQL operator tables")
        # The psycopg2 context owns the transaction, not connection teardown.
        # This temporary connection belongs to setup, never to the report syncer.
        connection = self._connect(self.config.name)
        setup_completed = False
        try:
            with connection, connection.cursor() as cursor:
                for table_name in table_names:
                    operator_id = self._operator_id_for_table(table_name)
                    logger.bind(
                        event="database.table.ensure.started",
                        table_name=table_name,
                        **self._log_context(
                            connection_database=self.config.name,
                            operator_id=operator_id,
                        ),
                    ).info("Ensuring PostgreSQL operator table")
                    cursor.execute(self._create_table_sql(table_name))
                    self._migrate_table_schema(cursor, table_name)
                    logger.bind(
                        event="database.table.ensure.finished",
                        table_name=table_name,
                        **self._log_context(
                            connection_database=self.config.name,
                            operator_id=operator_id,
                        ),
                    ).info("PostgreSQL operator table is ready")
            setup_completed = True
        finally:
            try:
                connection.close()
            except BaseException as close_error:
                # Best-effort ordinary close; preserve any primary setup error.
                if setup_completed and not isinstance(close_error, Exception):
                    raise
                with suppress(Exception):  # Cleanup error reporting is best-effort.
                    logger.bind(
                        event="database.tables.connection.close_failed",
                        **self._log_context(connection_database=self.config.name),
                    ).exception("Failed to close table setup database connection")
        logger.bind(
            event="database.tables.ensure.finished",
            tables=list(table_names),
            **self._log_context(connection_database=self.config.name),
        ).info("PostgreSQL operator tables are ready")

    def ensure_delivery_receipts(self, connection) -> None:
        with connection, connection.cursor() as cursor:
            cursor.execute("SHOW fsync")
            if cursor.fetchone() != ("on",):
                raise RuntimeError("Quota delivery needs PostgreSQL fsync enabled")
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtext('taskbot_quota_receipts'))"
            )
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS public.taskbot_quota_receipts (
                    event_id uuid PRIMARY KEY, operator_table text NOT NULL,
                    nik bigint NOT NULL, event_time timestamptz NOT NULL, status text NOT NULL
                )
            """)
            for relation in (
                "public.taskbot_quota_receipts",
                *(f'"{table}"' for table in self._operator_table_names()),
            ):
                cursor.execute(
                    "SELECT relpersistence FROM pg_catalog.pg_class WHERE oid=to_regclass(%s)",
                    (relation,),
                )
                if cursor.fetchone() != ("p",):
                    raise RuntimeError(
                        f"Quota delivery requires a permanent logged table: {relation}"
                    )

    @staticmethod
    def _create_table_sql(table_name: str):
        return _operator_sql.create_table_sql(table_name)

    @staticmethod
    def _migrate_table_schema(cursor, table_name: str) -> None:
        normalized_table = _normalize_table_name(table_name)
        cursor.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = %s
            """,
            (normalized_table,),
        )
        existing_columns = {str(row[0]).upper() for row in cursor.fetchall()}
        should_backfill_last_transaction_time = (
            "LAST_TRANSACTION_TIME" not in existing_columns
        )

        if "NAMA" in existing_columns and "OPERATOR" not in existing_columns:
            cursor.execute(
                sql.SQL("ALTER TABLE {table} RENAME COLUMN {old} TO {new}").format(
                    table=sql.Identifier(normalized_table),
                    old=sql.Identifier("NAMA"),
                    new=sql.Identifier("OPERATOR"),
                )
            )
            existing_columns.discard("NAMA")
            existing_columns.add("OPERATOR")

        add_columns = (
            ("OPERATOR", sql.SQL("TEXT NOT NULL DEFAULT ''")),
            ("NAMA_KONSUMER", sql.SQL("TEXT NOT NULL DEFAULT ''")),
            ("JENIS_PENGGUNA", sql.SQL("TEXT NOT NULL DEFAULT ''")),
            ("KUOTA", sql.SQL("INTEGER NOT NULL DEFAULT 0")),
            ("MAX_KUOTA", sql.SQL("INTEGER NOT NULL DEFAULT 0")),
            ("CONFLICT", sql.SQL("BOOLEAN NOT NULL DEFAULT FALSE")),
            ("STATUS_CODE", sql.SQL("INTEGER NOT NULL DEFAULT 0")),
            ("STATUS_CODE_DESCRIPTION", sql.SQL("TEXT NOT NULL DEFAULT ''")),
            ("PROBLEM", sql.SQL("TEXT NOT NULL DEFAULT ''")),
            (
                "LAST_TRANSACTION_TIME",
                sql.SQL("TIMESTAMP WITHOUT TIME ZONE"),
            ),
            (
                "PREVIOUS_TRANSACTION_TIME",
                sql.SQL("TIMESTAMP WITHOUT TIME ZONE"),
            ),
            (
                "UPDATED_TIME",
                sql.SQL(
                    "TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP"
                ),
            ),
            (
                "CREATED_TIME",
                sql.SQL(
                    "TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP"
                ),
            ),
        )
        for column_name, column_type in add_columns:
            if column_name in existing_columns:
                continue
            cursor.execute(
                sql.SQL("ALTER TABLE {table} ADD COLUMN {column} {column_type}").format(
                    table=sql.Identifier(normalized_table),
                    column=sql.Identifier(column_name),
                    column_type=column_type,
                )
            )
            existing_columns.add(column_name)

        if should_backfill_last_transaction_time:
            cursor.execute(
                sql.SQL(
                    """
                    UPDATE {table}
                    SET {last_transaction_time} = {updated_time}
                    WHERE {kuota} > 0
                      AND {last_transaction_time} IS NULL
                    """
                ).format(
                    table=sql.Identifier(normalized_table),
                    last_transaction_time=sql.Identifier("LAST_TRANSACTION_TIME"),
                    updated_time=sql.Identifier("UPDATED_TIME"),
                    kuota=sql.Identifier("KUOTA"),
                )
            )
