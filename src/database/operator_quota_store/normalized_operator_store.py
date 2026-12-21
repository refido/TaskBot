"""Run the normalized customer-state writer on the disposable DB4 fixture."""

import re
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from src.database.operator_quota_store import _operator_sql
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager

if TYPE_CHECKING:
    from psycopg2 import sql
    from psycopg2.extensions import connection, cursor

    from src.database.operator_quota_store.operator_targets import (
        DatabaseConfig,
        OperatorTargets,
    )
    from src.database.operator_quota_store.report_payload_records import (
        OperatorDbRecord,
        PreviousTransactionReport,
    )

_OPERATOR_IDS = {"OPERATOR_1": 1, "OPERATOR_2": 2}


class NormalizedOperatorDatabaseManager(OperatorDatabaseManager):
    """Rehearse the DB3 schema through the existing report-delivery contract."""

    def __init__(
        self, config: DatabaseConfig, targets: OperatorTargets | None = None
    ) -> None:
        if (
            config.host != "127.0.0.1"
            or config.port != 55432
            or re.fullmatch(r"taskbot_quota_test_db3_[a-z0-9_]+", config.name) is None
        ):
            raise ValueError(
                "The normalized writer requires a disposable local rehearsal database."
            )
        super().__init__(config, targets)

    def _select_schema(self, db_cursor: cursor, *, local: bool = True) -> None:
        db_cursor.execute("""
            SELECT current_setting('cluster_name'), current_database(),
                   host(inet_server_addr()), inet_server_port(),
                   EXISTS (
                       SELECT FROM pg_catalog.pg_class
                       WHERE oid = to_regclass('taskbot_db3.operator_customer_state')
                         AND relkind = 'r' AND relpersistence = 'p'
                   )
                   AND to_regclass('taskbot_db3."OPERATOR_1"') IS NOT NULL
                   AND to_regclass('taskbot_db3."OPERATOR_2"') IS NOT NULL
        """)
        if db_cursor.fetchone() != (
            "taskbot_phase1",
            self.config.name,
            "127.0.0.1",
            55432,
            True,
        ):
            raise RuntimeError(
                "The DB3 rehearsal schema is required on the isolated test cluster."
            )
        if local:
            db_cursor.execute("SET LOCAL search_path TO pg_catalog, taskbot_db3")
        else:
            db_cursor.execute("SET search_path TO pg_catalog, taskbot_db3")

    def _connect(self, database_name: str) -> connection:
        if database_name != self.config.name:
            raise ValueError(
                "The normalized writer can connect only to its rehearsal database."
            )
        db_connection = cast("connection", super()._connect(database_name))
        try:
            with db_connection, db_connection.cursor() as db_cursor:
                self._select_schema(db_cursor, local=False)
        except BaseException:
            db_connection.close()
            raise
        return db_connection

    def ensure_database_and_tables(self) -> None:
        # DB3 provisioning owns DDL. The writer validates the copy before resetting it.
        self.reset_monthly_quotas()

    def ensure_delivery_receipts(self, db_connection: connection) -> None:
        with db_connection, db_connection.cursor() as db_cursor:
            self._select_schema(db_cursor, local=False)
        super().ensure_delivery_receipts(db_connection)

    def upsert_report_payload(
        self,
        payload: Mapping[str, Any],
        *,
        cursor: cursor,
        table_name: str | None = None,
        delivery_id: str | None = None,
    ) -> PreviousTransactionReport | None:
        # A caller-owned connection must be checked before the receipt insert.
        self._select_schema(cursor)
        return super().upsert_report_payload(
            payload, cursor=cursor, table_name=table_name, delivery_id=delivery_id
        )

    def upsert_record(
        self,
        table_name: str,
        record: OperatorDbRecord,
        *,
        cursor: cursor,
        operator_id: str | None = None,
        distinct_sale: bool = False,
    ) -> PreviousTransactionReport | None:
        self._select_schema(cursor)
        owner = _OPERATOR_IDS[_operator_sql.normalize_table_name(table_name)]
        # Serialize assignment decisions for this customer, including first encounters.
        cursor.execute(
            """
            INSERT INTO taskbot_db3.customer (customer_number)
            VALUES (%s) ON CONFLICT DO NOTHING
        """,
            (record.nik,),
        )
        cursor.execute(
            """
            SELECT customer_number FROM taskbot_db3.customer
            WHERE customer_number = %s FOR UPDATE
        """,
            (record.nik,),
        )
        cursor.execute(
            """
            SELECT operator_id FROM taskbot_db3.customer_assignment
            WHERE customer_number = %s
        """,
            (record.nik,),
        )
        assignment = cursor.fetchone()
        if assignment is None:
            cursor.execute(
                """
                SELECT 1 FROM taskbot_db3.operator_customer_state
                WHERE customer_number = %s LIMIT 1
            """,
                (record.nik,),
            )
            if cursor.fetchone() is not None:
                raise ValueError(
                    "An unresolved customer ownership overlap requires review."
                )
        elif assignment != (owner,):
            raise ValueError("The customer is assigned to another operator.")

        previous = super().upsert_record(
            table_name,
            record,
            cursor=cursor,
            operator_id=operator_id,
            distinct_sale=distinct_sale,
        )
        if assignment is None:
            cursor.execute(
                """
                INSERT INTO taskbot_db3.customer_assignment (customer_number, operator_id)
                VALUES (%s, %s)
            """,
                (record.nik, owner),
            )
        return previous

    @staticmethod
    def _upsert_sql(table_name: str, *, distinct_sale: bool = False) -> sql.Composable:
        return _operator_sql.normalized_upsert_sql(
            _OPERATOR_IDS[table_name], distinct_sale=distinct_sale
        )

    def _record_delivered_outcome(
        self,
        db_cursor: cursor,
        table_name: str,
        record: OperatorDbRecord,
        receipt_time: datetime,
    ) -> None:
        hit = record.status_code_description == "Max kuota reached"
        if not hit and record.kuota_delta == 0:
            return
        db_cursor.execute(
            """
            INSERT INTO taskbot_db3.customer_month AS month (
                operator_id, customer_number, month_start_wib, max_quota_hit, confirmed_sales
            )
            VALUES (%s, %s, date_trunc('month', %s::timestamptz AT TIME ZONE 'Asia/Jakarta')::date, %s, %s)
            ON CONFLICT (operator_id, customer_number, month_start_wib) DO UPDATE SET
                max_quota_hit = month.max_quota_hit OR EXCLUDED.max_quota_hit,
                confirmed_sales = month.confirmed_sales + EXCLUDED.confirmed_sales
        """,
            (
                _OPERATOR_IDS[table_name],
                record.nik,
                receipt_time,
                hit,
                record.kuota_delta,
            ),
        )
