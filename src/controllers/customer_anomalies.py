"""The owner's review of customers whom the three-month anomaly rule left out (DEC-097).

`list_anomalies` reads through the preview login. `return_customer` stores one decision
through the API login, and only for the exact review that the owner saw: the fingerprint
covers the streak and the customer's current state, and holds no customer number.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

import psycopg2

from src.controllers.context import ControllerContext
from src.controllers.customer_views import customer_view, display_any_row
from src.controllers.errors import (
    NotFoundError,
    PreconditionFailedError,
    UnavailableError,
)
from src.database import customer_anomalies as history_store
from src.database.customer_anomalies import (
    WIB,
    Anomaly,
    RecordingState,
    ReturnSource,
)
from src.database.operator_customer_views import CustomerRow

# SQLSTATE of a missing right and of a missing table: the API login has no grants yet.
_NO_ACCESS = {"42501", "42P01"}


@dataclass(frozen=True, slots=True)
class AnomalyRow(CustomerRow):
    review_id: str
    fingerprint: str
    first_month: date
    last_month: date
    month_count: int


@dataclass(frozen=True, slots=True)
class AnomalyList:
    business_day: date
    recording: RecordingState
    recording_since: datetime | None
    first_review_day: date | None
    limit: int
    offset: int
    total: int
    rows: list[AnomalyRow]


@dataclass(frozen=True, slots=True)
class AnomalyReturn:
    review_id: str
    returned_at: datetime
    counts_again_from: date


def list_anomalies(
    context: ControllerContext, operator_id: str, *, limit: int, offset: int
) -> AnomalyList:
    """Read one page, the longest waiting customer first."""
    with customer_view(context, operator_id) as (database, operator, mask):
        business_day, history, states = database.anomalies(operator)
    waiting = sorted(
        (customer.first_month, customer.customer_number, customer)
        for customer in history.customers
    )
    return AnomalyList(
        business_day,
        history.state,
        history.recording_since,
        history.first_review_day,
        limit,
        offset,
        len(waiting),
        [
            display_any_row(_row(customer, states[number]), mask)
            for _, number, customer in waiting[offset : offset + limit]
        ],
    )


def return_customer(
    context: ControllerContext,
    operator_id: str,
    review_id: UUID,
    *,
    fingerprint: str,
    source: ReturnSource,
) -> AnomalyReturn:
    """Put one reviewed customer back in the queue. Repeating it changes nothing."""
    key = str(review_id)
    with customer_view(context, operator_id) as (database, operator, _):
        _, history, states = database.anomalies(operator)
    if history.state in {"not_installed", "unreadable"}:
        raise _unavailable()
    waiting = next((c for c in history.customers if key in c.entry_ids), None)
    if waiting is not None:
        current = _row(waiting, states[waiting.customer_number])
        if (current.review_id, current.fingerprint) != (key, fingerprint):
            raise PreconditionFailedError(
                "This customer changed after the review. Load the list again.",
                code="stale_review",
            )
    try:
        with context.transaction() as cursor:
            if waiting is not None:
                history_store.add_return(
                    cursor, operator=operator, anomaly=waiting, source=source
                )
            returned_at = history_store.read_return(
                cursor, operator=operator, review_id=key
            )
    except psycopg2.Error as exc:
        if exc.pgcode not in _NO_ACCESS:
            raise
        raise _unavailable() from exc
    if returned_at is None:
        raise NotFoundError(
            "This operator's list has no such review. Load the list again.",
            code="review_not_found",
        )
    month = returned_at.astimezone(WIB).date().replace(day=1)
    return AnomalyReturn(key, returned_at, (month + timedelta(days=31)).replace(day=1))


def _row(customer: Anomaly, state: CustomerRow) -> AnomalyRow:
    evidence = [
        customer.entry_ids,
        customer.first_month,
        state.updated_at,
        state.status_code,
        state.status_description,
        state.last_transaction_at,
    ]
    return AnomalyRow(
        **asdict(state),
        review_id=customer.review_id,
        fingerprint=hashlib.sha256(
            json.dumps(evidence, default=str).encode()
        ).hexdigest(),
        first_month=customer.first_month,
        last_month=customer.last_month,
        month_count=len(customer.entry_ids),
    )


def _unavailable() -> UnavailableError:
    return UnavailableError(
        "The monthly customer history is unavailable. Apply migration 010 and its grants.",
        code="month_history_unavailable",
    )
