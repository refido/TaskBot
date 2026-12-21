"""Read the DB2 customer-selection preview for either area through the preview login.

This module reuses `preview_snapshot`, `read_preview` and `OutsideSales` from
`customer_selection_preview` unchanged: every read opens the `REPEATABLE READ, READ ONLY`
snapshot as the dedicated preview role, which refuses unless that role can only `SELECT`
both operator tables. Nothing here writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import TYPE_CHECKING

from src.database.customer_selection_preview import (
    PREVIEW_OPERATOR_TABLES,
    OutsideSales,
    PreviewRow,
    preview_snapshot,
    read_preview,
)
from src.database.operator_customer_views import PreviewDatabase

if TYPE_CHECKING:
    from psycopg2.extensions import cursor

# The statement classifies the whole table per request, like the CLI; this bounds it.
STATEMENT_TIMEOUT_MS = 10_000
PAGE_LIMIT = 200
MAX_OFFSET = 100_000

_STATE_FIELDS = """
    customer."NIK", customer."UPDATED_TIME" AT TIME ZONE 'Asia/Jakarta',
    customer."STATUS_CODE_DESCRIPTION", customer."STATUS_CODE",
    customer."LAST_TRANSACTION_TIME" AT TIME ZONE 'Asia/Jakarta', customer."KUOTA"
"""


@dataclass(frozen=True, slots=True)
class CustomerState:
    updated_at: datetime | None
    status_description: str | None
    status_code: int | None
    last_transaction_at: datetime | None
    quota: int | None


@dataclass(frozen=True, slots=True)
class Db2Snapshot:
    """The complete classified list of one area, in DB2 order, and its WIB day."""

    business_day: date
    rows: list[PreviewRow]


@dataclass(frozen=True, slots=True)
class Db2Page:
    business_day: date
    rows: list[PreviewRow]
    """The whole ordered list: the caller counts and fingerprints it, then slices."""
    states: dict[int, CustomerState]
    """State fields for the numbers of the requested page only."""


def read_state_fields(
    db_cursor: cursor, operator: int, numbers: list[int]
) -> dict[int, CustomerState]:
    if not numbers:
        return {}
    # Only the fixed, quoted table name is interpolated; the numbers are bound.
    db_cursor.execute(
        f"SELECT {_STATE_FIELDS} FROM {PREVIEW_OPERATOR_TABLES[operator]} AS customer "
        'WHERE customer."NIK" = ANY(%s)',
        (numbers,),
    )
    return {
        int(number): CustomerState(*fields) for number, *fields in db_cursor.fetchall()
    }


def read_snapshot(
    database: PreviewDatabase,
    *,
    operator: int,
    first_processing_day: bool,
    outside_sales: OutsideSales | None,
) -> Db2Snapshot:
    """One whole-list snapshot, without display fields (comparisons need none)."""
    with preview_snapshot(
        host=database.host,
        port=database.port,
        database=database.name,
        user=database.user,
        statement_timeout_ms=STATEMENT_TIMEOUT_MS,
    ) as (db_cursor, business_day):
        return Db2Snapshot(
            business_day,
            read_preview(
                db_cursor,
                operator=operator,
                business_day=business_day,
                first_processing_day=first_processing_day,
                outside_sales=outside_sales,
            ),
        )


def read_page(
    database: PreviewDatabase,
    *,
    operator: int,
    first_processing_day: bool,
    outside_sales: OutsideSales | None,
    limit: int,
    offset: int,
) -> Db2Page:
    """The whole list plus the state fields of the rows in `[offset, offset + limit)`."""
    with preview_snapshot(
        host=database.host,
        port=database.port,
        database=database.name,
        user=database.user,
        statement_timeout_ms=STATEMENT_TIMEOUT_MS,
    ) as (db_cursor, business_day):
        rows = read_preview(
            db_cursor,
            operator=operator,
            business_day=business_day,
            first_processing_day=first_processing_day,
            outside_sales=outside_sales,
        )
        page_numbers = [number for _, number, _, _ in rows[offset : offset + limit]]
        return Db2Page(
            business_day, rows, read_state_fields(db_cursor, operator, page_numbers)
        )
