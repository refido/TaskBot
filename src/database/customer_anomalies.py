"""The three-month anomaly rule: its monthly history, its reading and the owner's return.

Database Q16 and Q23 (DEC-097): a customer whose status was "Max kuota reached" in each of
three consecutive complete WIB months, without a confirmed sale, leaves the database queue
and waits for the owner. Migration 010 creates the tables. This module owns them:

- the report sync calls `record_outcome` in the transaction that stores the status;
- `customer_selection_preview` calls `read_history` in its read-only snapshot;
- the owner's decision goes through `add_return`.

Without the tables nothing is recorded and nobody is left out. A month that was not
recorded is unknown: it breaks a streak and never counts as a month without a sale. A
history that cannot be read or written never releases a customer who waits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import psycopg2

from src.database.operator_quota_store.report_payload_records import SALE_STATUSES
from src.shared.logging_utils import logger
from src.shared.status_rules import ITEM_STATUSES

if TYPE_CHECKING:
    from src.database.operator_quota_store.report_payload_records import (
        OperatorDbRecord,
    )

REVIEW_REASON = "Maximum quota three months in a row without a sale, needs owner review"
WIB = timezone(timedelta(hours=7))
LIMIT_REACHED = ITEM_STATUSES["skipped_max_kuota"].description
OPERATOR_TABLES = {1: 'public."OPERATOR_1"', 2: 'public."OPERATOR_2"'}
_QUERY = Path(__file__).resolve().parents[2] / "db_query/queries/customer-anomalies.sql"


class MonthHistoryError(RuntimeError):
    """A sale that only the monthly history can remember cannot be recorded.

    Not a ValueError: the report sync skips a row for that, and stores the rest.
    """


UNREADABLE_SALE_TIME = (
    "A sale without a quota receipt has no readable time, so its month is unknown. "
    "Nothing from this report was stored. Correct the row's finished_at, then sync "
    "the report again."
)
UNREADABLE_HISTORY = (
    "The monthly customer history cannot be read. Nothing from this report was stored. "
    "Give this login its rights with public.taskbot_grant_month_history (migration 010), "
    "then sync the report again."
)


type RecordingState = Literal[
    "not_installed", "unreadable", "stopped", "collecting", "active"
]

type ReturnSource = Literal["gui", "api", "cli"]


@dataclass(frozen=True, slots=True)
class Anomaly:
    """One customer that waits for the owner, with the streak that put them there."""

    customer_number: int
    first_month: date
    last_month: date
    entry_ids: tuple[str, ...]

    @property
    def review_id(self) -> str:
        """The last month of the streak: the decision's key, without a customer number."""
        return self.entry_ids[-1]


@dataclass(frozen=True, slots=True)
class History:
    state: RecordingState
    unseen: bool = False
    """The history cannot be read, and a customer may wait for the owner in it."""
    recording_since: datetime | None = None
    first_review_day: date | None = None
    """The first WIB day on which this operator can have three complete months. A customer
    can wait earlier, because of months recorded for the other operator."""
    customers: tuple[Anomaly, ...] = ()


_INSTALLED = """
    SELECT COALESCE(to_regclass('public.taskbot_customer_months'),
                    to_regclass('public.taskbot_month_recording')) IS NOT NULL
"""
# The preview login has column grants on the two sale tables: a void also holds whole
# customer rows, which this rule does not need.
_READER_ACCESS = """
    SELECT BOOL_AND(COALESCE(
               has_column_privilege(to_regclass('public.' || name), field, 'SELECT'), false)),
           COALESCE(has_table_privilege(
               to_regclass('public.taskbot_month_recording'), 'SELECT'), false)
    FROM (VALUES ('taskbot_month_recording', 'started_at'),
                 ('taskbot_customer_months', 'entry_id'),
                 ('taskbot_customer_returns', 'returned_at'),
                 ('taskbot_quota_receipts', 'event_id'), ('taskbot_quota_receipts', 'nik'),
                 ('taskbot_quota_receipts', 'event_time'), ('taskbot_quota_receipts', 'status'),
                 ('taskbot_quota_voids', 'event_id')) AS needed (name, field)
"""
_RECORDING = """
    SELECT operator_table, started_at,
           (DATE_TRUNC('month', started_at AT TIME ZONE 'Asia/Jakarta' - INTERVAL '1 microsecond')
               + INTERVAL '4 months')::date
    FROM public.taskbot_month_recording
    WHERE ISFINITE(started_at)
"""
# A new operator table starts now, after this outcome, so its first month stays unknown.
_START = """
    INSERT INTO public.taskbot_month_recording (operator_table) VALUES (%s)
    ON CONFLICT DO NOTHING
"""
_RECORD = """
    INSERT INTO public.taskbot_customer_months AS stored
        (customer_number, month_start, operator_table, limit_reached, sale_without_receipt)
    SELECT %(number)s, DATE_TRUNC('month', %(time)s::timestamptz AT TIME ZONE 'Asia/Jakarta'),
           operator_table, %(limit)s, NOT %(limit)s
    FROM public.taskbot_month_recording
    WHERE operator_table = %(table)s AND CASE WHEN %(limit)s THEN started_at <= %(time)s
        -- A sale counts from any time, also against the months of the other table. One that
        -- already has its own receipt is counted, or voided, there. The receipt of another
        -- outcome or of the other operator is not that receipt.
        ELSE NOT EXISTS (
          SELECT FROM public.taskbot_quota_receipts AS receipt
          WHERE receipt.nik = %(number)s AND receipt.event_time = %(time)s
            AND receipt.operator_table = %(table)s
            AND LOWER(BTRIM(receipt.status)) = ANY(%(sale_statuses)s)) END
    ON CONFLICT (customer_number, month_start, operator_table) DO UPDATE
    SET limit_reached = stored.limit_reached OR EXCLUDED.limit_reached,
        sale_without_receipt = stored.sale_without_receipt OR EXCLUDED.sale_without_receipt
"""


def record_outcome(
    cursor: Any, table_name: str, record: OperatorDbRecord, *, has_receipt: bool
) -> None:
    """Remember a month at the limit, or a sale that has no receipt.

    Runs in the caller's transaction and does nothing without migration 010. A month at the
    limit that cannot be recorded stays unknown, which holds nobody back: the status is
    stored and a warning is logged. A sale without a receipt comes only from a report synced
    by hand. Losing it could hold its customer back later, so it raises
    `MonthHistoryError` and the caller stores nothing.
    """
    limit_reached = record.status_code_description == LIMIT_REACHED
    if not limit_reached and (has_receipt or not record.kuota_delta):
        return
    cursor.execute(_INSTALLED)
    if not cursor.fetchone()[0]:
        return
    if not record.event_time_known:
        if limit_reached:
            return  # The month would be a guess.
        raise MonthHistoryError(UNREADABLE_SALE_TIME)
    cursor.execute("SAVEPOINT month_history")
    try:
        cursor.execute(_START, (table_name,))
        cursor.execute(
            _RECORD,
            {
                "number": record.nik,
                "time": record.event_time.astimezone(),
                "table": table_name,
                "limit": limit_reached,
                "sale_statuses": sorted(SALE_STATUSES),
            },
        )
    except psycopg2.Error as exc:
        # Class 42: this login may not, or a table is missing. Anything else, such as a
        # lost connection, stops the status as well, and the delivery is tried again.
        if exc.pgcode is None or not exc.pgcode.startswith("42"):
            raise
        if not limit_reached:
            raise MonthHistoryError(
                "A sale without a quota receipt cannot be recorded in the monthly customer "
                "history. Nothing from this report was stored. Give this login its rights "
                "with public.taskbot_grant_month_history (migration 010), then sync the "
                "report again."
            ) from exc
        cursor.execute("ROLLBACK TO SAVEPOINT month_history")
        logger.bind(
            event="database.month_history.not_recorded", table_name=table_name
        ).warning("No rights to record a month at the limit: it stays unknown")
    else:
        cursor.execute("RELEASE SAVEPOINT month_history")


def read_history(cursor: Any, *, operator: int, business_day: date) -> History:
    """Read who waits for the owner under one operator, as of one WIB day."""
    cursor.execute(_INSTALLED)
    if not cursor.fetchone()[0]:
        return History("not_installed")
    cursor.execute(_READER_ACCESS)
    readable, recording_readable = cursor.fetchone()
    recording: dict[str, tuple[datetime, date]] = {}
    if recording_readable:
        cursor.execute(_RECORDING)
        recording = {table: (start, day) for table, start, day in cursor.fetchall()}
    if not readable:
        # Nobody can wait before the first three complete months of any table.
        return History(
            "unreadable",
            unseen=not recording_readable
            or any(business_day >= day for _, day in recording.values()),
        )
    state: RecordingState = "stopped"
    since = first_review_day = None
    if f"OPERATOR_{operator}" in recording:
        since, first_review_day = recording[f"OPERATOR_{operator}"]
        state = "active" if business_day >= first_review_day else "collecting"
    cursor.execute(
        _QUERY.read_text(encoding="utf-8").format(
            operator_table=OPERATOR_TABLES[operator],
            other_operator_table=OPERATOR_TABLES[3 - operator],
        ),
        {"business_day": business_day, "sale_statuses": sorted(SALE_STATUSES)},
    )
    return History(
        state,
        recording_since=since,
        first_review_day=first_review_day,
        customers=tuple(
            Anomaly(number, first, last, tuple(entries))
            for number, first, last, entries in cursor.fetchall()
        ),
    )


def add_return(
    cursor: Any, *, operator: int, anomaly: Anomaly, source: ReturnSource
) -> None:
    """Store the owner's decision. The same review again keeps the first decision."""
    cursor.execute(
        """
        INSERT INTO public.taskbot_customer_returns
            (review_id, operator_table, first_month, source)
        VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING
        """,
        (anomaly.review_id, f"OPERATOR_{operator}", anomaly.first_month, source),
    )


def read_return(cursor: Any, *, operator: int, review_id: str) -> datetime | None:
    """When the owner returned this review under this operator, or None."""
    cursor.execute(
        """
        SELECT returned_at FROM public.taskbot_customer_returns
        WHERE review_id = %s AND operator_table = %s
        """,
        (review_id, f"OPERATOR_{operator}"),
    )
    row = cursor.fetchone()
    return None if row is None else row[0]
