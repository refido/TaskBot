"""Resolve the operator and apply the current customer-number display policy."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, date
from typing import cast

import psycopg2

from src.controllers.batches import display_customer_number
from src.controllers.context import ControllerContext
from src.controllers.errors import InvalidInputError, UnavailableError
from src.controllers.operators import require_operator
from src.database.app_store import settings_store
from src.database.app_store.connection import Cursor
from src.database.customer_selection_preview import (
    PREVIEW_OPERATOR_TABLES,
    PreviewAccessError,
)
from src.database.operator_customer_views import (
    CustomerRow,
    CustomerSearch,
    PreviewDatabase,
    QueueRow,
    SearchRow,
    StatusCounts,
)


@dataclass(frozen=True, slots=True)
class QueuePreview:
    business_day: date
    first_processing_day: bool
    eligible_count: int
    total_count: int
    rows: list[QueueRow]


@dataclass(frozen=True, slots=True)
class DailyList:
    day: date
    limit: int
    offset: int
    total: int
    rows: list[CustomerRow]


@dataclass(frozen=True, slots=True)
class SearchResult:
    limit: int
    offset: int
    total: int
    rows: list[SearchRow]


def queue_preview(
    context: ControllerContext,
    operator_id: str,
    *,
    first_processing_day: bool,
    limit: int,
) -> QueuePreview:
    with customer_view(context, operator_id) as (database, operator, mask):
        day, eligible_count, total_count, rows = database.queue(
            operator, first_processing_day=first_processing_day, limit=limit
        )
    return QueuePreview(
        day,
        first_processing_day,
        eligible_count,
        total_count,
        [display_row(row, mask) for row in rows],
    )


def daily_list(
    context: ControllerContext,
    operator_id: str,
    *,
    day: date | None,
    limit: int,
    offset: int,
) -> DailyList:
    with customer_view(context, operator_id) as (database, operator, mask):
        selected_day, total, rows = database.daily(
            operator, day=day, limit=limit, offset=offset
        )
    return DailyList(
        selected_day, limit, offset, total, [display_row(row, mask) for row in rows]
    )


def search_customers(
    context: ControllerContext,
    operator_ids: list[str] | None,
    filters: CustomerSearch,
) -> SearchResult:
    with context.transaction() as cursor:
        operators = (
            tuple(PREVIEW_OPERATOR_TABLES)
            if operator_ids is None
            else tuple(
                _operator_slot(cursor, operator_id) for operator_id in operator_ids
            )
        )
        mask = settings_store.read_settings(cursor).mask_nik
    with _preview_connection(context) as database:
        total, rows = database.search(operators, filters)
    return SearchResult(
        filters.limit,
        filters.offset,
        total,
        [display_any_row(row, mask) for row in rows],
    )


def status_counts(context: ControllerContext) -> StatusCounts:
    with _preview_connection(context) as database:
        return database.status_counts()


def _operator_slot(cursor: Cursor, operator_id: str) -> int:
    operator = require_operator(cursor, operator_id).slot
    if operator not in PREVIEW_OPERATOR_TABLES:
        raise InvalidInputError(
            "Customer views are available for OPERATOR_1 and OPERATOR_2.",
            code="unsupported_operator_table",
        )
    return operator


@contextmanager
def customer_view(
    context: ControllerContext, operator_id: str
) -> Iterator[tuple[PreviewDatabase, int, bool]]:
    with context.transaction() as cursor:
        operator = _operator_slot(cursor, operator_id)
        mask = settings_store.read_settings(cursor).mask_nik
    with _preview_connection(context) as database:
        yield database, operator, mask


@contextmanager
def _preview_connection(context: ControllerContext) -> Iterator[PreviewDatabase]:
    try:
        if context.preview_database is None:
            raise PreviewAccessError
        yield context.preview_database
    except (PreviewAccessError, psycopg2.Error, OSError) as exc:
        raise UnavailableError(
            "The read-only customer preview is unavailable. Check the preview login and its access.",
            code="preview_unavailable",
        ) from exc


def display_row[Row: CustomerRow](row: Row, mask: bool) -> Row:
    return replace(
        row,
        nik=cast("str", display_customer_number(row.nik, mask=mask)),
        updated_at=None if row.updated_at is None else row.updated_at.astimezone(UTC),
        last_transaction_at=(
            None
            if row.last_transaction_at is None
            else row.last_transaction_at.astimezone(UTC)
        ),
    )


def display_any_row[Row: CustomerRow](row: Row, mask: bool) -> Row:
    """Like `display_row`; BIGINT can also hold values outside the 16-digit format."""
    unusual = len(row.nik) != 16 or not row.nik.isdigit()
    return display_row(replace(row, nik="****") if mask and unusual else row, mask)
