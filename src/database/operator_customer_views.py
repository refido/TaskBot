"""Read the current inside-area queue and last-updated records via the preview login."""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING, Literal

from psycopg2 import sql

from src.database import customer_anomalies
from src.database.app_store.operator_registry import LEGACY_TABLE_PATTERN
from src.database.customer_selection_preview import (
    LOWOKWARU_PREFIX,
    PREVIEW_OPERATOR_TABLES,
    preview_snapshot,
    preview_statement,
    read_anomalies,
)

if TYPE_CHECKING:
    from psycopg2.extensions import cursor

QUEUE_LIMIT = 100
DAILY_LIMIT = 500
SEARCH_LIMIT = 100
_STATEMENT_TIMEOUT_MS = 5000
_OUTSIDE_EXCLUSIONS = [
    "Registered consumer NIK is invalid",
    "Consumer not registered",
    "Consumer is under 17",
    "Consumer cannot transact at this base",
    "Consumer data needs update",
]

_CUSTOMER_FIELDS = """
    customer."NIK"::text, customer."NAMA_KONSUMER",
    customer."UPDATED_TIME" AT TIME ZONE 'Asia/Jakarta',
    customer."STATUS_CODE_DESCRIPTION", customer."STATUS_CODE",
    customer."LAST_TRANSACTION_TIME" AT TIME ZONE 'Asia/Jakarta',
    customer."KUOTA"
"""
_DAILY_FILTER = """
    FROM {table} AS customer
    WHERE LEFT(customer."NIK"::text, 6) = %(area_prefix)s
      AND customer."UPDATED_TIME" >= %(day)s::date
      AND customer."UPDATED_TIME" < %(day)s::date + 1
"""
_SEARCH_FILTER = """
    WHERE CASE %(area)s
        WHEN 'inside' THEN LEFT(customer."NIK"::text, 6) = %(prefix)s
        WHEN 'outside' THEN LEFT(customer."NIK"::text, 6) <> %(prefix)s
             AND customer."KUOTA" <= 5
             AND customer."STATUS_CODE_DESCRIPTION" <> ALL(%(outside_exclusions)s)
        ELSE TRUE
    END
    AND (%(numbers)s::bigint[] IS NULL OR customer."NIK" = ANY(%(numbers)s::bigint[]))
    AND (%(statuses)s::text[] IS NULL OR customer."STATUS_CODE_DESCRIPTION" = ANY(%(statuses)s))
    AND (%(exclude_statuses)s::text[] IS NULL OR customer."STATUS_CODE_DESCRIPTION" IS NULL
         OR customer."STATUS_CODE_DESCRIPTION" <> ALL(%(exclude_statuses)s))
    AND (%(status_codes)s::int[] IS NULL OR customer."STATUS_CODE" = ANY(%(status_codes)s))
    AND (%(quota_min)s IS NULL OR customer."KUOTA" >= %(quota_min)s)
    AND (%(quota_max)s IS NULL OR customer."KUOTA" <= %(quota_max)s)
    AND (%(max_quota_min)s IS NULL OR customer."MAX_KUOTA" >= %(max_quota_min)s)
    AND (%(max_quota_max)s IS NULL OR customer."MAX_KUOTA" <= %(max_quota_max)s)
    AND (%(updated_from)s::date IS NULL OR customer."UPDATED_TIME" >= %(updated_from)s::date)
    AND (%(updated_to)s::date IS NULL OR customer."UPDATED_TIME" < %(updated_to)s::date + 1)
"""

type SearchArea = Literal["inside", "outside", "all"]
type SearchSort = Literal["updated_newest", "updated_oldest", "max_quota_asc"]


@dataclass(frozen=True, slots=True)
class CustomerRow:
    nik: str
    name: str | None
    updated_at: datetime | None
    status_description: str | None
    status_code: int | None
    last_transaction_at: datetime | None
    quota: int | None


@dataclass(frozen=True, slots=True)
class QueueRow(CustomerRow):
    position: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class SearchRow(CustomerRow):
    source_table: str


@dataclass(frozen=True, slots=True, kw_only=True)
class CustomerSearch:
    area: SearchArea = "all"
    statuses: list[str] | None = None
    exclude_statuses: list[str] | None = None
    status_codes: list[int] | None = None
    quota_min: int | None = None
    quota_max: int | None = None
    max_quota_min: int | None = None
    max_quota_max: int | None = None
    updated_from: date | None = None
    updated_to: date | None = None
    customer_numbers: list[int] | None = None
    sort: SearchSort = "updated_newest"
    limit: int = SEARCH_LIMIT
    offset: int = 0


@dataclass(frozen=True, slots=True)
class StatusGroup:
    source_table: str
    operator: str | None
    conflict: bool | None
    status_code: int | None
    status_description: str | None
    count: int


@dataclass(frozen=True, slots=True)
class StatusCounts:
    totals: dict[str, int]
    groups: list[StatusGroup]


@dataclass(frozen=True, slots=True)
class RecoveryCustomer:
    name: str | None
    customer_type: str | None
    updated_at: datetime | None
    status_description: str | None
    status_code: int | None
    last_transaction_at: datetime | None
    quota: int | None


@dataclass(frozen=True, slots=True)
class PreviewDatabase:
    host: str
    port: int
    name: str
    user: str

    @classmethod
    def for_api(cls, source: Mapping[str, str]) -> PreviewDatabase | None:
        """Use the API's validated database destination and a separate login."""
        user = source.get("DB_PREVIEW_USER", "").strip()
        if user in {
            "",
            source["DB_API_USER"].strip(),
            source.get("DB_USER", "").strip(),
        }:
            return None
        return cls(
            source["DB_HOST"].strip(),
            int(source["DB_PORT"]),
            source["DB_NAME"].strip(),
            user,
        )

    def queue(
        self, operator: int, *, first_processing_day: bool, limit: int
    ) -> tuple[date, int, int, list[QueueRow]]:
        with preview_snapshot(
            host=self.host, port=self.port, database=self.name, user=self.user
        ) as (
            db_cursor,
            business_day,
        ):
            eligible_count, total_count, rows = read_queue(
                db_cursor,
                operator=operator,
                business_day=business_day,
                first_processing_day=first_processing_day,
                limit=limit,
            )
            return business_day, eligible_count, total_count, rows

    def anomalies(
        self, operator: int
    ) -> tuple[date, customer_anomalies.History, dict[int, CustomerRow]]:
        """Who waits for the owner under the three-month rule, with their current rows."""
        with preview_snapshot(
            host=self.host,
            port=self.port,
            database=self.name,
            user=self.user,
            statement_timeout_ms=_STATEMENT_TIMEOUT_MS,
        ) as (db_cursor, business_day):
            history = customer_anomalies.read_history(
                db_cursor, operator=operator, business_day=business_day
            )
            db_cursor.execute(
                f"""
                SELECT customer."NIK", {_CUSTOMER_FIELDS}
                FROM {PREVIEW_OPERATOR_TABLES[operator]} AS customer
                WHERE customer."NIK" = ANY(%s::bigint[])
                """,
                ([customer.customer_number for customer in history.customers],),
            )
            rows = {
                number: CustomerRow(*fields) for number, *fields in db_cursor.fetchall()
            }
            return business_day, history, rows

    def recovery_customers(
        self, table: str, customer_numbers: list[int]
    ) -> dict[int, RecoveryCustomer]:
        if not LEGACY_TABLE_PATTERN.fullmatch(table) or not customer_numbers:
            return {}
        with preview_snapshot(
            host=self.host,
            port=self.port,
            database=self.name,
            user=self.user,
            statement_timeout_ms=3000,
        ) as (db_cursor, _):
            query = sql.SQL(  # type: ignore[no-untyped-call]  # psycopg2 ships no type annotations
                'SELECT "NIK", "NAMA_KONSUMER", "JENIS_PENGGUNA", '
                '"UPDATED_TIME" AT TIME ZONE \'Asia/Jakarta\', "STATUS_CODE_DESCRIPTION", '
                '"STATUS_CODE", "LAST_TRANSACTION_TIME" AT TIME ZONE \'Asia/Jakarta\', "KUOTA" '
                'FROM public.{} WHERE "NIK" = ANY(%s)'
            ).format(sql.Identifier(table))  # type: ignore[no-untyped-call]  # psycopg2 ships no type annotations
            db_cursor.execute(query, (customer_numbers,))
            return {
                number: RecoveryCustomer(*values)
                for number, *values in db_cursor.fetchall()
            }

    def daily(
        self, operator: int, *, day: date | None, limit: int, offset: int
    ) -> tuple[date, int, list[CustomerRow]]:
        with preview_snapshot(
            host=self.host, port=self.port, database=self.name, user=self.user
        ) as (
            db_cursor,
            business_day,
        ):
            requested = day if day is not None else business_day
            total, rows = read_daily(
                db_cursor, operator=operator, day=requested, limit=limit, offset=offset
            )
            return requested, total, rows

    def search(
        self, operators: tuple[int, ...], filters: CustomerSearch
    ) -> tuple[int, list[SearchRow]]:
        with preview_snapshot(
            host=self.host,
            port=self.port,
            database=self.name,
            user=self.user,
            statement_timeout_ms=_STATEMENT_TIMEOUT_MS,
        ) as (db_cursor, _):
            return read_search(db_cursor, operators, filters)

    def status_counts(self) -> StatusCounts:
        with preview_snapshot(
            host=self.host,
            port=self.port,
            database=self.name,
            user=self.user,
            statement_timeout_ms=_STATEMENT_TIMEOUT_MS,
        ) as (db_cursor, _):
            return read_status_counts(db_cursor)


def read_queue(
    db_cursor: cursor,
    *,
    operator: int,
    business_day: date,
    first_processing_day: bool,
    limit: int,
) -> tuple[int, int, list[QueueRow]]:
    statement, parameters = preview_statement(
        operator=operator,
        business_day=business_day,
        first_processing_day=first_processing_day,
        outside_sales=None,
        anomalies=read_anomalies(db_cursor, operator, business_day),
    )
    # Preserve the existing DB2 result shape. Look up display fields only for
    # the selected page. Both counts come from the same classified rows.
    db_cursor.execute(
        f"""
        WITH db2 AS MATERIALIZED ({statement.rstrip().removesuffix(";")}),
        totals AS (
            SELECT COUNT(position) AS eligible_count, COUNT(*) AS total_count
            FROM db2
        ),
        page AS (
            SELECT position, customer_number, reason FROM db2
            ORDER BY position NULLS LAST, customer_number
            LIMIT %(limit)s
        )
        SELECT totals.eligible_count, totals.total_count,
               {_CUSTOMER_FIELDS}, page.position, page.reason
        FROM totals
        LEFT JOIN page ON TRUE
        LEFT JOIN {PREVIEW_OPERATOR_TABLES[operator]} AS customer
          ON customer."NIK" = page.customer_number
        ORDER BY page.position NULLS LAST, page.customer_number
        """,
        {**parameters, "limit": min(limit, QUEUE_LIMIT)},
    )
    result = db_cursor.fetchall()
    eligible_count, total_count, *_ = result[0]
    # The aggregate still yields one row for an empty queue.
    return (
        eligible_count,
        total_count,
        [QueueRow(*fields) for _, _, *fields in result if fields[0] is not None],
    )


def read_daily(
    db_cursor: cursor, *, operator: int, day: date, limit: int, offset: int
) -> tuple[int, list[CustomerRow]]:
    query_filter = _DAILY_FILTER.format(table=PREVIEW_OPERATOR_TABLES[operator])
    parameters = {
        "area_prefix": LOWOKWARU_PREFIX,
        "day": day,
        "limit": min(limit, DAILY_LIMIT),
        "offset": offset,
    }
    db_cursor.execute("SELECT COUNT(*) " + query_filter, parameters)
    (total,) = db_cursor.fetchone()
    db_cursor.execute(
        f"""
        SELECT {_CUSTOMER_FIELDS}
        {query_filter}
        ORDER BY customer."UPDATED_TIME", customer."NIK"
        LIMIT %(limit)s OFFSET %(offset)s
        """,
        parameters,
    )
    return int(total), [CustomerRow(*row) for row in db_cursor.fetchall()]


def read_search(
    db_cursor: cursor, operators: tuple[int, ...], filters: CustomerSearch
) -> tuple[int, list[SearchRow]]:
    parameters = {
        "area": filters.area,
        "prefix": LOWOKWARU_PREFIX,
        "outside_exclusions": _OUTSIDE_EXCLUSIONS,
        "numbers": filters.customer_numbers,
        "statuses": filters.statuses,
        "exclude_statuses": filters.exclude_statuses,
        "status_codes": filters.status_codes,
        "quota_min": filters.quota_min,
        "quota_max": filters.quota_max,
        "max_quota_min": filters.max_quota_min,
        "max_quota_max": filters.max_quota_max,
        "updated_from": filters.updated_from,
        "updated_to": filters.updated_to,
        "sort": filters.sort,
        "limit": filters.limit,
        "offset": filters.offset,
        "source_1": "OPERATOR_1",
        "source_2": "OPERATOR_2",
    }
    # The table map supplies fixed quoted identifiers. All request values are bound.
    tables = [
        (PREVIEW_OPERATOR_TABLES[operator], source)
        for operator, source in ((1, "%(source_1)s"), (2, "%(source_2)s"))
        if operator in operators
    ]
    count_sql = " UNION ALL ".join(
        f"SELECT COUNT(*) AS total FROM {table} AS customer {_SEARCH_FILTER}"
        for table, _ in tables
    )
    db_cursor.execute(f"SELECT SUM(total) FROM ({count_sql}) AS counts", parameters)
    (total,) = db_cursor.fetchone()
    if total <= filters.offset:
        return int(total), []

    page_sql = " UNION ALL ".join(
        f"""
        SELECT customer."NIK", customer."NAMA_KONSUMER", customer."UPDATED_TIME",
               customer."STATUS_CODE_DESCRIPTION", customer."STATUS_CODE",
               customer."LAST_TRANSACTION_TIME", customer."KUOTA", customer."MAX_KUOTA",
               {source}::text AS source_table
        FROM {table} AS customer {_SEARCH_FILTER}
        """
        for table, source in tables
    )
    db_cursor.execute(
        f"""
        SELECT {_CUSTOMER_FIELDS}, source_table
        FROM ({page_sql}) AS customer
        ORDER BY CASE WHEN %(sort)s = 'max_quota_asc' THEN "MAX_KUOTA" END NULLS LAST,
                 CASE WHEN %(sort)s = 'updated_oldest' THEN "UPDATED_TIME" END NULLS LAST,
                 CASE WHEN %(sort)s <> 'updated_oldest' THEN "UPDATED_TIME" END DESC NULLS LAST,
                 source_table, customer."NIK"
        LIMIT %(limit)s OFFSET %(offset)s
        """,
        parameters,
    )
    return int(total), [SearchRow(*row) for row in db_cursor.fetchall()]


def read_status_counts(db_cursor: cursor) -> StatusCounts:
    totals = {}
    groups = []
    for table in PREVIEW_OPERATOR_TABLES.values():
        source_table = table.removeprefix('public."').removesuffix('"')
        db_cursor.execute(
            f"""
            SELECT GROUPING("OPERATOR") AS is_total,
                   "OPERATOR", "CONFLICT", "STATUS_CODE", "STATUS_CODE_DESCRIPTION", COUNT(*)
            FROM {table}
            GROUP BY GROUPING SETS ((), ("OPERATOR", "CONFLICT", "STATUS_CODE", "STATUS_CODE_DESCRIPTION"))
            ORDER BY is_total DESC, "OPERATOR", "CONFLICT", "STATUS_CODE", "STATUS_CODE_DESCRIPTION"
            """
        )
        for (
            is_total,
            operator,
            conflict,
            code,
            description,
            count,
        ) in db_cursor.fetchall():
            if is_total:
                totals[source_table] = count
            else:
                groups.append(
                    StatusGroup(
                        source_table, operator, conflict, code, description, count
                    )
                )
    return StatusCounts(totals, groups)
