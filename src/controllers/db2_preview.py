"""DB2 customer-selection preview for the API: lists, manual list and same-day comparisons.

The CLI (`python -m src.database.customer_selection_preview`) is the model. Every read
goes through the read-only preview login, so the queue never changes. Rows follow the
`mask_nik` setting exactly like the existing queue preview; the comparisons return counts
only and never a customer number. The only state kept is the opening snapshot of a day
comparison, in process memory: per customer an HMAC-SHA-256 fingerprint under a random
per-comparison key, with position and reason (Parity Q16, DEC-064).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import uuid
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, timezone
from threading import Lock
from typing import Literal, cast

import psycopg2
import psycopg2.extensions

from src.controllers.batches import display_customer_number
from src.controllers.context import ControllerContext
from src.controllers.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    UnavailableError,
)
from src.controllers.operators import require_operator
from src.database.app_store import settings_store
from src.database.customer_selection_preview import (
    PREVIEW_OPERATOR_TABLES,
    OutsideSales,
    PreviewAccessError,
    PreviewRow,
)
from src.database.db2_preview_views import (
    MAX_OFFSET,
    PAGE_LIMIT,
    STATEMENT_TIMEOUT_MS,
    CustomerState,
    read_page,
    read_snapshot,
)
from src.database.operator_customer_views import PreviewDatabase

type Area = Literal["inside", "outside"]
type OutsideState = Literal["open", "closed"]

_LOG = logging.getLogger("uvicorn.error")
WIB = timezone(timedelta(hours=7), "WIB")
COMPARISON_LIFETIME = timedelta(hours=12)
MAX_MANUAL_ENTRIES = 50_000
MAX_SALES = 100_000
_ABSENT = "Absent from selected area"
_MAX_REPORTED_ENTRIES = 20


# --- Inputs -------------------------------------------------------------------------------


def resolve_outside_sales(
    area: Area,
    inside_sales: int | None,
    outside_sales: int | None,
    outside_state: OutsideState | None,
) -> OutsideSales | None:
    """The CLI's argument rule: outside inputs are required outside and refused inside."""
    given = {
        "inside_sales": inside_sales,
        "outside_sales": outside_sales,
        "outside_state": outside_state,
    }
    if area == "inside":
        refused = [name for name, value in given.items() if value is not None]
        if refused:
            raise InvalidInputError(
                "Monthly sales and outside state apply only to the outside area.",
                code="outside_inputs_not_allowed",
                items=[{"field": name, "reason": "not_allowed"} for name in refused],
            )
        return None
    missing = [name for name, value in given.items() if value is None]
    if missing:
        raise InvalidInputError(
            "The outside area requires monthly inside and outside sales and the outside state.",
            code="outside_inputs_required",
            items=[{"field": name, "reason": "required"} for name in missing],
        )
    if (
        inside_sales is None
        or outside_sales is None
        or not 0 <= inside_sales <= MAX_SALES
        or not 0 <= outside_sales <= MAX_SALES
    ):
        raise InvalidInputError(
            f"Monthly sales must be between 0 and {MAX_SALES}.",
            code="invalid_outside_inputs",
        )
    return OutsideSales(inside_sales, outside_sales, closed=outside_state == "closed")


def parse_manual_list(raw: str) -> list[str]:
    """Split the comma-separated list like the CLI. Errors never carry an entry."""
    manual = [part.strip() for part in raw.split(",") if part.strip()]
    if not manual:
        raise InvalidInputError(
            "Enter a nonempty comma-separated list of decimal customer numbers.",
            code="manual_list_empty",
        )
    if len(manual) > MAX_MANUAL_ENTRIES:
        raise InvalidInputError(
            f"The list has more than {MAX_MANUAL_ENTRIES} entries.",
            code="manual_list_too_long",
        )
    invalid = [
        position
        for position, number in enumerate(manual, start=1)
        if not (number.isascii() and number.isdecimal())
    ]
    if invalid:
        raise InvalidInputError(
            f"{len(invalid)} entries are not decimal customer numbers.",
            code="invalid_customer_number",
            items=[
                {
                    "position": position,
                    "field": "customer_numbers",
                    "reason": "not_a_decimal_number",
                }
                for position in invalid[:_MAX_REPORTED_ENTRIES]
            ],
        )
    return manual


# --- Results ------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Db2Row:
    nik: str
    name: str | None
    updated_at: datetime | None
    status_description: str | None
    status_code: int | None
    last_transaction_at: datetime | None
    quota: int | None
    position: int | None
    reason: str


@dataclass(frozen=True, slots=True)
class Db2Preview:
    business_day: date
    area: Area
    first_processing_day: bool
    eligible_count: int
    review_count: int
    total_count: int
    outside_gate: str | None
    outside_target_reached: bool | None
    limit: int
    offset: int
    order_token: str
    rows: list[Db2Row]


@dataclass(frozen=True, slots=True)
class ReasonCount:
    reason: str
    count: int


@dataclass(frozen=True, slots=True)
class ManualComparison:
    business_day: date
    area: Area
    manual_entries: int
    duplicate_entries: int
    eligible_preview: int
    compared_prefix: int
    shared: int
    manual_only: int
    preview_only: int
    manual_only_reasons: list[ReasonCount]
    relative_order: Literal["matches", "differs"]
    exact_match: bool


@dataclass(frozen=True, slots=True)
class DayComparisonOpened:
    comparison_id: uuid.UUID
    business_day: date
    eligible_count: int
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class DayComparison:
    business_day: date
    area: Area
    eligible_before: int
    eligible_after: int
    added: int
    removed: int
    removal_reasons: list[ReasonCount]
    reason_changed: int
    retained_same_reason: int
    relative_order: Literal["unchanged", "changed"]


# --- Pure comparisons (the CLI's logic, without any printing) ---------------------------


def compare_manual(
    manual: Sequence[str],
    rows: Sequence[PreviewRow],
    *,
    business_day: date,
    area: Area,
) -> ManualComparison:
    """Mirror `customer_selection_preview._compare_manual`, returning the counts."""
    preview = [str(number) for position, number, _, _ in rows if position is not None]
    prefix = preview[: len(manual)]
    manual_order = list(dict.fromkeys(manual))
    manual_members, prefix_members = set(manual_order), set(prefix)
    shared = manual_members & prefix_members
    manual_only = manual_members - prefix_members
    manual_shared = [number for number in manual_order if number in shared]
    prefix_shared = [number for number in prefix if number in shared]

    preview_rows = {
        str(number): (position, reason) for position, number, _, reason in rows
    }
    reasons: Counter[str] = Counter()
    for number in manual_only:
        position, reason = preview_rows.get(number, (None, _ABSENT))
        reasons[
            "Eligible below compared prefix" if position is not None else reason
        ] += 1
    return ManualComparison(
        business_day=business_day,
        area=area,
        manual_entries=len(manual),
        duplicate_entries=len(manual) - len(manual_members),
        eligible_preview=len(preview),
        compared_prefix=len(prefix),
        shared=len(shared),
        manual_only=len(manual_only),
        preview_only=len(prefix_members - manual_members),
        manual_only_reasons=[
            ReasonCount(reason, count) for reason, count in sorted(reasons.items())
        ],
        relative_order="matches" if manual_shared == prefix_shared else "differs",
        exact_match=list(manual) == prefix,
    )


type Fingerprints = dict[bytes, tuple[int, str]]


def fingerprint(key: bytes, number: int) -> bytes:
    return hmac.new(key, str(number).encode("ascii"), hashlib.sha256).digest()


def eligible_fingerprints(key: bytes, rows: Sequence[PreviewRow]) -> Fingerprints:
    """Eligible rows only, in position order: fingerprint to (position, reason)."""
    return {
        fingerprint(key, number): (position, reason)
        for position, number, _, reason in rows
        if position is not None
    }


def compare_day(
    key: bytes,
    opening: Fingerprints,
    closing_rows: Sequence[PreviewRow],
    *,
    business_day: date,
    area: Area,
) -> DayComparison:
    """Mirror `customer_selection_preview._compare_day` over keyed fingerprints."""
    opening_queue = {fp: reason for fp, (_, reason) in opening.items()}
    closing_queue = {
        fingerprint(key, number): reason
        for position, number, _, reason in closing_rows
        if position is not None
    }
    retained = opening_queue.keys() & closing_queue.keys()
    reasons_changed = {fp for fp in retained if opening_queue[fp] != closing_queue[fp]}
    stable = retained - reasons_changed
    opening_order = [fp for fp in opening_queue if fp in stable]
    closing_order = [fp for fp in closing_queue if fp in stable]
    removed = opening_queue.keys() - closing_queue.keys()
    closing_reasons = {
        fingerprint(key, number): reason for _, number, _, reason in closing_rows
    }
    removal_reasons = Counter(closing_reasons.get(fp, _ABSENT) for fp in removed)
    return DayComparison(
        business_day=business_day,
        area=area,
        eligible_before=len(opening_queue),
        eligible_after=len(closing_queue),
        added=len(closing_queue.keys() - opening_queue.keys()),
        removed=len(removed),
        removal_reasons=[
            ReasonCount(reason, count)
            for reason, count in sorted(removal_reasons.items())
        ],
        reason_changed=len(reasons_changed),
        retained_same_reason=len(stable),
        relative_order="unchanged" if opening_order == closing_order else "changed",
    )


# --- State of the open day comparisons ---------------------------------------------------


@dataclass(slots=True)
class _OpenComparison:
    comparison_id: uuid.UUID
    operator: int
    area: Area
    first_processing_day: bool
    business_day: date
    key: bytes
    opening: Fingerprints
    expires_at: datetime = field(compare=False)


def _end_of_wib_day(day: date) -> datetime:
    return datetime.combine(day + timedelta(days=1), datetime.min.time(), WIB)


class Db2PreviewState:
    """Process memory only: the page-order key and the open day comparisons.

    Nothing here is written to disk or the database; an API restart discards it.
    """

    def __init__(self, *, now: Callable[[], datetime] | None = None) -> None:
        self._now = now or (lambda: datetime.now(UTC))
        self._order_key = secrets.token_bytes(32)
        self._lock = Lock()
        self._open: dict[int, _OpenComparison] = {}

    def order_token(
        self,
        rows: Sequence[PreviewRow],
        *,
        operator: int,
        area: Area,
        first_processing_day: bool,
        business_day: date,
    ) -> str:
        """An HMAC of the whole ordered list; it reveals nothing about its content."""
        mac = hmac.new(self._order_key, digestmod=hashlib.sha256)
        mac.update(
            f"{operator}|{area}|{first_processing_day}|{business_day}\n".encode()
        )
        for position, number, _, reason in rows:
            mac.update(f"{position}|{number}|{reason}\n".encode())
        return mac.hexdigest()[:32]

    def _purge(self) -> None:
        now = self._now()
        for operator in [o for o, c in self._open.items() if c.expires_at <= now]:
            del self._open[operator]

    def has_open(self, operator: int) -> bool:
        with self._lock:
            self._purge()
            return operator in self._open

    def open(
        self,
        *,
        operator: int,
        area: Area,
        first_processing_day: bool,
        snapshot_day: date,
        rows: Sequence[PreviewRow],
    ) -> DayComparisonOpened:
        key = secrets.token_bytes(32)
        opening = eligible_fingerprints(key, rows)
        with self._lock:
            self._purge()
            if operator in self._open:
                raise _comparison_open()
            now = self._now()
            expires_at = min(now + COMPARISON_LIFETIME, _end_of_wib_day(snapshot_day))
            comparison = _OpenComparison(
                uuid.uuid4(),
                operator,
                area,
                first_processing_day,
                snapshot_day,
                key,
                opening,
                expires_at,
            )
            self._open[operator] = comparison
        return DayComparisonOpened(
            comparison.comparison_id, snapshot_day, len(opening), expires_at
        )

    def get(self, comparison_id: uuid.UUID) -> _OpenComparison:
        with self._lock:
            self._purge()
            for comparison in self._open.values():
                if comparison.comparison_id == comparison_id:
                    return comparison
        raise NotFoundError(
            "No open comparison has this ID. It may have expired or the API restarted; "
            "start again.",
            code="comparison_not_found",
        )

    def discard(self, comparison_id: uuid.UUID) -> bool:
        with self._lock:
            for operator, comparison in self._open.items():
                if comparison.comparison_id == comparison_id:
                    del self._open[operator]
                    return True
        return False

    def clear(self) -> None:
        with self._lock:
            self._open.clear()


def _comparison_open() -> ConflictError:
    return ConflictError(
        "This operator already has an open comparison. Close or discard it first.",
        code="comparison_open",
    )


# --- Use cases ----------------------------------------------------------------------------


def _preview_database(context: ControllerContext) -> PreviewDatabase:
    if context.preview_database is None:
        raise _unavailable()
    return context.preview_database


def _unavailable() -> UnavailableError:
    return UnavailableError(
        "The read-only customer preview is unavailable. Check the preview login and its access.",
        code="preview_unavailable",
    )


@contextmanager
def _preview_errors() -> Iterator[None]:
    try:
        yield
    except psycopg2.extensions.QueryCanceledError as exc:
        raise UnavailableError(
            f"The preview read took longer than {STATEMENT_TIMEOUT_MS // 1000} seconds "
            "and was cancelled. Try again.",
            code="preview_timeout",
        ) from exc
    except (PreviewAccessError, psycopg2.Error, OSError) as exc:
        raise _unavailable() from exc


def _slot_and_mask(context: ControllerContext, operator_id: str) -> tuple[int, bool]:
    with context.transaction(readonly=True) as cursor:
        slot = require_operator(cursor, operator_id).slot
        if slot not in PREVIEW_OPERATOR_TABLES:
            raise InvalidInputError(
                "Customer views are available for OPERATOR_1 and OPERATOR_2.",
                code="unsupported_operator_table",
            )
        return slot, settings_store.read_settings(cursor).mask_nik


def _operator_slot(context: ControllerContext, operator_id: str) -> int:
    return _slot_and_mask(context, operator_id)[0]


def _row(row: PreviewRow, states: dict[int, CustomerState], *, mask: bool) -> Db2Row:
    position, number, name, reason = row
    state = states.get(number) or CustomerState(None, None, None, None, None)
    return Db2Row(
        nik=cast("str", display_customer_number(str(number), mask=mask)),
        name=name,
        updated_at=_utc(state.updated_at),
        status_description=state.status_description,
        status_code=state.status_code,
        last_transaction_at=_utc(state.last_transaction_at),
        quota=state.quota,
        position=position,
        reason=reason,
    )


def _utc(value: datetime | None) -> datetime | None:
    return None if value is None else value.astimezone(UTC)


def preview_page(
    context: ControllerContext,
    state: Db2PreviewState,
    operator_id: str,
    *,
    area: Area,
    first_processing_day: bool,
    inside_sales: int | None,
    outside_sales: int | None,
    outside_state: OutsideState | None,
    limit: int,
    offset: int,
) -> Db2Preview:
    sales = resolve_outside_sales(area, inside_sales, outside_sales, outside_state)
    if not 1 <= limit <= PAGE_LIMIT or not 0 <= offset <= MAX_OFFSET:
        raise InvalidInputError("The page limit or offset is out of range.")
    slot, mask = _slot_and_mask(context, operator_id)
    database = _preview_database(context)
    with _preview_errors():
        page = read_page(
            database,
            operator=slot,
            first_processing_day=first_processing_day,
            outside_sales=sales,
            limit=limit,
            offset=offset,
        )
    offered = sum(row[0] is not None for row in page.rows)
    return Db2Preview(
        business_day=page.business_day,
        area=area,
        first_processing_day=first_processing_day,
        eligible_count=offered,
        review_count=len(page.rows) - offered,
        total_count=len(page.rows),
        outside_gate=None if sales is None else sales.gate,
        outside_target_reached=None if sales is None else sales.reaches_target(offered),
        limit=limit,
        offset=offset,
        order_token=state.order_token(
            page.rows,
            operator=slot,
            area=area,
            first_processing_day=first_processing_day,
            business_day=page.business_day,
        ),
        rows=[
            _row(row, page.states, mask=mask)
            for row in page.rows[offset : offset + limit]
        ],
    )


def manual_comparison(
    context: ControllerContext,
    operator_id: str,
    *,
    area: Area,
    first_processing_day: bool,
    inside_sales: int | None,
    outside_sales: int | None,
    outside_state: OutsideState | None,
    customer_numbers: str,
) -> ManualComparison:
    """Compare a manual list with the preview. The list is never stored or logged."""
    sales = resolve_outside_sales(area, inside_sales, outside_sales, outside_state)
    slot = _operator_slot(context, operator_id)
    manual = parse_manual_list(customer_numbers)
    database = _preview_database(context)
    with _preview_errors():
        snapshot = read_snapshot(
            database,
            operator=slot,
            first_processing_day=first_processing_day,
            outside_sales=sales,
        )
    return compare_manual(
        manual, snapshot.rows, business_day=snapshot.business_day, area=area
    )


def open_day_comparison(
    context: ControllerContext,
    state: Db2PreviewState,
    operator_id: str,
    *,
    area: Area,
    first_processing_day: bool,
    inside_sales: int | None,
    outside_sales: int | None,
    outside_state: OutsideState | None,
) -> DayComparisonOpened:
    sales = resolve_outside_sales(area, inside_sales, outside_sales, outside_state)
    slot = _operator_slot(context, operator_id)
    if state.has_open(slot):
        raise _comparison_open()
    database = _preview_database(context)
    with _preview_errors():
        snapshot = read_snapshot(
            database,
            operator=slot,
            first_processing_day=first_processing_day,
            outside_sales=sales,
        )
    opened = state.open(
        operator=slot,
        area=area,
        first_processing_day=first_processing_day,
        snapshot_day=snapshot.business_day,
        rows=snapshot.rows,
    )
    _LOG.info(
        "DB2 preview day comparison opened (operator=%s, eligible=%d)",
        operator_id,
        opened.eligible_count,
    )
    return opened


def close_day_comparison(
    context: ControllerContext,
    state: Db2PreviewState,
    comparison_id: uuid.UUID,
    *,
    inside_sales: int | None,
    outside_sales: int | None,
    outside_state: OutsideState | None,
) -> DayComparison:
    comparison = state.get(comparison_id)
    sales = resolve_outside_sales(
        comparison.area, inside_sales, outside_sales, outside_state
    )
    database = _preview_database(context)
    with _preview_errors():
        snapshot = read_snapshot(
            database,
            operator=comparison.operator,
            first_processing_day=comparison.first_processing_day,
            outside_sales=sales,
        )
    state.discard(comparison_id)
    if snapshot.business_day != comparison.business_day:
        raise ConflictError(
            "The WIB date changed. Start a new same-day comparison.",
            code="wib_day_changed",
        )
    result = compare_day(
        comparison.key,
        comparison.opening,
        snapshot.rows,
        business_day=comparison.business_day,
        area=comparison.area,
    )
    _LOG.info(
        "DB2 preview day comparison closed (eligible %d to %d)",
        result.eligible_before,
        result.eligible_after,
    )
    return result


def discard_day_comparison(state: Db2PreviewState, comparison_id: uuid.UUID) -> None:
    if not state.discard(comparison_id):
        raise NotFoundError(
            "No open comparison has this ID. It may have expired or the API restarted; "
            "start again.",
            code="comparison_not_found",
        )
