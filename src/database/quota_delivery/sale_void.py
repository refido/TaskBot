"""Void one delivered sale that the shop never made, and list a customer's sales.

The owner runs this through `recover_quota <operator> sales` and `void-sale`.
A delivered sale leaves two records: its receipt in
`public.taskbot_quota_receipts` and its effect on the customer's row in
`public."OPERATOR_n"`. A void keeps the receipt, so a replayed delivery of the
same event stays a no-op. It adds one row to `public.taskbot_quota_voids`
and reverses the sale's quota effect on the operator row, both in one
transaction. The first void creates the voids table.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import TYPE_CHECKING, Any
from uuid import UUID

from src.database.operator_quota_store._operator_sql import normalize_table_name
from src.database.operator_quota_store.report_payload_records import (
    _normalize_datetime,
    counts_toward_quota,
)

if TYPE_CHECKING:
    from psycopg2.extensions import connection, cursor

    from src.database.operator_quota_store.operator_targets import OperatorTarget

# Every operator-row column except the key "NIK", in the order the preview
# prints them.
ROW_FIELDS = (
    "OPERATOR",
    "NAMA_KONSUMER",
    "JENIS_PENGGUNA",
    "KUOTA",
    "MAX_KUOTA",
    "CONFLICT",
    "STATUS_CODE",
    "STATUS_CODE_DESCRIPTION",
    "PROBLEM",
    "LAST_TRANSACTION_TIME",
    "PREVIOUS_TRANSACTION_TIME",
    "UPDATED_TIME",
    "CREATED_TIME",
)

# The status a voided sale leaves when the sale is still the row's latest
# outcome (rule Q5 of the void-sale note).
VOID_STATUS_CODE = 0
VOID_STATUS_DESCRIPTION = "Sale voided"

# The columns a void row keeps before and after: only what a void can change,
# plus UPDATED_TIME for context. No name, user type or operator label.
VOID_RECORD_FIELDS = (
    "KUOTA",
    "MAX_KUOTA",
    "LAST_TRANSACTION_TIME",
    "PREVIOUS_TRANSACTION_TIME",
    "STATUS_CODE",
    "STATUS_CODE_DESCRIPTION",
    "UPDATED_TIME",
)

_CREATE_VOIDS = """
    CREATE TABLE IF NOT EXISTS public.taskbot_quota_voids (
        event_id uuid PRIMARY KEY
            REFERENCES public.taskbot_quota_receipts (event_id),
        operator_table text NOT NULL,
        nik bigint NOT NULL,
        voided_at timestamptz NOT NULL DEFAULT now(),
        before_row jsonb NOT NULL,
        after_row jsonb NOT NULL
    )
"""

type Row = Mapping[str, Any]


class VoidRefusal(Enum):
    UNKNOWN_EVENT = "unknown_event"
    OTHER_OPERATOR = "other_operator"
    NOT_A_SALE = "not_a_sale"
    ALREADY_VOIDED = "already_voided"
    MISSING_ROW = "missing_row"
    NO_QUOTA = "no_quota"
    NOT_LATEST = "not_latest"
    ROW_MISMATCH = "row_mismatch"
    CHANGED = "changed"


_MESSAGES = {
    VoidRefusal.UNKNOWN_EVENT: "has no delivery receipt.",
    VoidRefusal.OTHER_OPERATOR: "belongs to another operator table ({detail}).",
    VoidRefusal.NOT_A_SALE: "is not a confirmed sale.",
    VoidRefusal.ALREADY_VOIDED: "was already voided at {detail}.",
    VoidRefusal.MISSING_ROW: "has no customer row in {detail}.",
    VoidRefusal.NO_QUOTA: "cannot be voided because KUOTA is 0.",
    VoidRefusal.NOT_LATEST: "is not the customer's most recent sale ({detail}).",
    VoidRefusal.ROW_MISMATCH: "does not match the customer row ({detail}).",
    VoidRefusal.CHANGED: "changed after the preview. Run void-sale again.",
}


class VoidDeclined(RuntimeError):
    """The owner did not approve the void. Nothing was changed."""


class VoidRefused(ValueError):
    """The sale cannot be voided. Nothing was changed."""

    def __init__(self, event_id: str, reason: VoidRefusal, detail: str = "") -> None:
        self.event_id = event_id
        self.reason = reason
        self.detail = detail
        super().__init__(event_id, reason.value)

    def __str__(self) -> str:
        message = _MESSAGES[self.reason].format(detail=self.detail)
        return f"Sale {self.event_id} {message} Nothing was changed."


@dataclass(frozen=True)
class SaleReceipt:
    event_id: str
    sale_time: datetime
    status: str
    voided_at: datetime | None


@dataclass(frozen=True)
class VoidPlan:
    event_id: str
    operator_id: str
    table_name: str
    customer_number: int
    sale_time: datetime
    before: Row
    after: Row

    @property
    def masked_customer_number(self) -> str:
        number = str(self.customer_number)
        return "****" + (number[-4:] if len(number) > 4 else "")

    def changes(self) -> list[tuple[str, Any, Any]]:
        return [(field, self.before[field], self.after[field]) for field in ROW_FIELDS]


def reversed_row(
    before: Row, sale_time: datetime, earlier_sale: datetime | None
) -> Row:
    """Undo one sale that is the row's latest sale (rules Q3 to Q5).

    `sale_time` is the sale's time in the row's local form. `earlier_sale` is
    the newest other live sale receipt before the restored last sale.
    """
    quota = int(before["KUOTA"])
    high = int(before["MAX_KUOTA"])
    after = dict(before)
    after["KUOTA"] = quota - 1
    # The row cannot tell whether an earlier month also reached the high.
    after["MAX_KUOTA"] = high if high > quota else quota - 1
    after["LAST_TRANSACTION_TIME"] = before["PREVIOUS_TRANSACTION_TIME"]
    after["PREVIOUS_TRANSACTION_TIME"] = earlier_sale
    if before["UPDATED_TIME"] == sale_time:
        # A later outcome's status is still true and stays.
        after["STATUS_CODE"] = VOID_STATUS_CODE
        after["STATUS_CODE_DESCRIPTION"] = VOID_STATUS_DESCRIPTION
    return after


def _quoted(name: str) -> str:
    """Quote a fixed column name or a validated operator table name."""
    return f'"{name if name in ROW_FIELDS else normalize_table_name(name)}"'


def _canonical_event_id(event_id: str) -> str | None:
    try:
        canonical = str(UUID(event_id))
    except ValueError:
        return None
    return canonical if canonical == event_id else None


def _relation_exists(db_cursor: cursor, name: str) -> bool:
    db_cursor.execute("SELECT to_regclass(%s) IS NOT NULL", (name,))
    row = db_cursor.fetchone()
    return bool(row and row[0])


def _sale_receipts(
    db_cursor: cursor, table_name: str, customer_number: int
) -> list[SaleReceipt]:
    if not _relation_exists(db_cursor, "public.taskbot_quota_receipts"):
        return []
    has_voids = _relation_exists(db_cursor, "public.taskbot_quota_voids")
    voided = "v.voided_at" if has_voids else "NULL::timestamptz"
    join = (
        "LEFT JOIN public.taskbot_quota_voids AS v USING (event_id)"
        if has_voids
        else ""
    )
    db_cursor.execute(
        f"SELECT r.event_id::text, r.event_time, r.status, {voided} "
        f"FROM public.taskbot_quota_receipts AS r {join} "
        "WHERE r.operator_table = %s AND r.nik = %s "
        "ORDER BY r.event_time, r.event_id",
        (table_name, customer_number),
    )
    return [SaleReceipt(*row) for row in db_cursor.fetchall()]


def list_sales(
    connect: Callable[[], connection], target: OperatorTarget, customer_number: int
) -> list[SaleReceipt]:
    """List one customer's delivered receipts for one operator, oldest first."""
    with closing(connect()) as db_connection:
        db_connection.set_session(readonly=True)
        with db_connection, db_connection.cursor() as db_cursor:
            return _sale_receipts(db_cursor, target.table_name, customer_number)


def _read_row(
    db_cursor: cursor, table_name: str, customer_number: int, *, lock: bool
) -> Row | None:
    fields = ", ".join(map(_quoted, ROW_FIELDS))
    db_cursor.execute(
        f"SELECT {fields} FROM {_quoted(table_name)} "
        f'WHERE "NIK" = %s{" FOR UPDATE" if lock else ""}',
        (customer_number,),
    )
    row = db_cursor.fetchone()
    return dict(zip(ROW_FIELDS, row, strict=True)) if row is not None else None


def _plan(
    db_cursor: cursor,
    target: OperatorTarget,
    event_id: str,
    *,
    lock: bool,
) -> VoidPlan:
    canonical = _canonical_event_id(event_id)
    if canonical is None or not _relation_exists(
        db_cursor, "public.taskbot_quota_receipts"
    ):
        raise VoidRefused(event_id, VoidRefusal.UNKNOWN_EVENT)
    db_cursor.execute(
        "SELECT operator_table, nik, event_time, status "
        "FROM public.taskbot_quota_receipts WHERE event_id = %s",
        (canonical,),
    )
    receipt = db_cursor.fetchone()
    if receipt is None:
        raise VoidRefused(event_id, VoidRefusal.UNKNOWN_EVENT)
    table_name, customer_number, sale_time, status = receipt
    if table_name != target.table_name:
        raise VoidRefused(event_id, VoidRefusal.OTHER_OPERATOR, str(table_name))
    if not counts_toward_quota(status):
        raise VoidRefused(event_id, VoidRefusal.NOT_A_SALE)

    # Lock the row before reading the other receipts: a concurrent delivery
    # for this customer then waits for the void to commit.
    before = _read_row(db_cursor, target.table_name, customer_number, lock=lock)
    receipts = _sale_receipts(db_cursor, target.table_name, customer_number)
    this = next(item for item in receipts if item.event_id == canonical)
    if this.voided_at is not None:
        raise VoidRefused(
            event_id, VoidRefusal.ALREADY_VOIDED, this.voided_at.isoformat()
        )
    if before is None:
        raise VoidRefused(event_id, VoidRefusal.MISSING_ROW, target.table_name)
    if int(before["KUOTA"]) <= 0:
        raise VoidRefused(event_id, VoidRefusal.NO_QUOTA)

    local_sale = _normalize_datetime(sale_time)
    live_sales = [
        item
        for item in receipts
        if item.event_id != canonical
        and item.voided_at is None
        and counts_toward_quota(item.status)
    ]
    if any(item.sale_time >= sale_time for item in live_sales):
        raise VoidRefused(
            event_id, VoidRefusal.NOT_LATEST, "a later sale receipt exists"
        )
    if before["LAST_TRANSACTION_TIME"] != local_sale:
        raise VoidRefused(
            event_id,
            VoidRefusal.NOT_LATEST,
            "LAST_TRANSACTION_TIME is not this sale",
        )
    if before["UPDATED_TIME"] < local_sale:
        raise VoidRefused(
            event_id, VoidRefusal.ROW_MISMATCH, "UPDATED_TIME is before the sale"
        )
    restored = before["PREVIOUS_TRANSACTION_TIME"]
    if restored is not None and restored >= local_sale:
        raise VoidRefused(
            event_id,
            VoidRefusal.ROW_MISMATCH,
            "PREVIOUS_TRANSACTION_TIME is not before the sale",
        )
    earlier = [
        local
        for item in live_sales
        if restored is not None
        and (local := _normalize_datetime(item.sale_time)) < restored
    ]
    after = reversed_row(before, local_sale, max(earlier, default=None))
    return VoidPlan(
        canonical,
        target.operator_id,
        target.table_name,
        int(customer_number),
        sale_time,
        before,
        after,
    )


def _ensure_voids_table(db_cursor: cursor) -> None:
    db_cursor.execute("SELECT pg_advisory_xact_lock(hashtext('taskbot_quota_voids'))")
    db_cursor.execute(_CREATE_VOIDS)


def _record_void(db_cursor: cursor, plan: VoidPlan) -> None:
    db_cursor.execute(
        "INSERT INTO public.taskbot_quota_voids "
        "(event_id, operator_table, nik, before_row, after_row) "
        "VALUES (%s, %s, %s, %s::jsonb, %s::jsonb) ON CONFLICT (event_id) DO NOTHING "
        "RETURNING event_id",
        (
            plan.event_id,
            plan.table_name,
            plan.customer_number,
            json.dumps(void_record(plan.before)),
            json.dumps(void_record(plan.after)),
        ),
    )
    if db_cursor.fetchone() is None:
        raise VoidRefused(plan.event_id, VoidRefusal.ALREADY_VOIDED, "the same time")


def _write_row(db_cursor: cursor, plan: VoidPlan) -> None:
    changed = [field for field, old, new in plan.changes() if old != new]
    assignments = ", ".join(f"{_quoted(field)} = %s" for field in changed)
    db_cursor.execute(
        f'UPDATE {_quoted(plan.table_name)} SET {assignments} WHERE "NIK" = %s',
        (*(plan.after[field] for field in changed), plan.customer_number),
    )
    if db_cursor.rowcount != 1:
        raise VoidRefused(plan.event_id, VoidRefusal.CHANGED)


def void_record(row: Row) -> dict[str, Any]:
    """Return the JSON a void row stores for one side of the change."""
    return {field: _json_value(row[field]) for field in VOID_RECORD_FIELDS}


def _json_value(value: object) -> object:
    return value.isoformat() if isinstance(value, datetime) else value


def void_sale(
    connect: Callable[[], connection],
    target: OperatorTarget,
    event_id: str,
    approve: Callable[[VoidPlan], bool],
) -> VoidPlan:
    """Preview one void, ask for approval, then apply it in one transaction.

    The write re-plans under a row lock and refuses if anything differs from
    the approved preview. Any failure rolls back every change.
    """
    with closing(connect()) as db_connection:
        with db_connection, db_connection.cursor() as db_cursor:
            db_cursor.execute("SET TRANSACTION READ ONLY")
            plan = _plan(db_cursor, target, event_id, lock=False)
        if approve(plan) is not True:
            raise VoidDeclined("Confirmation declined. Nothing was changed.")
        with db_connection, db_connection.cursor() as db_cursor:
            _ensure_voids_table(db_cursor)
            if _plan(db_cursor, target, event_id, lock=True) != plan:
                raise VoidRefused(plan.event_id, VoidRefusal.CHANGED)
            _record_void(db_cursor, plan)
            _write_row(db_cursor, plan)
    return plan
