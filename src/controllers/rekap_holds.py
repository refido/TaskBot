"""Open Rekap holds that need action (Operator API Q25, DEC-063).

A hold (`taskbot_app.rekap_hold`, migration 007) never expires on its own: the quota and the
customer state stay unknown until settlement or the owner resolves it. This module lists the
open ones so none is forgotten, and flags those from an earlier day (H+1).

The rule, exactly, in `is_overdue` (the only place it lives): a hold made on WIB day D is
*overdue* from 00:00 WIB on day D+1. WIB is UTC+7 with no daylight saving, so the WIB day is
`instant + 7 hours`, taken as a date. A hold made at 23:59 WIB is overdue one minute later.
`held_at` is the hold row's `created_at`, the time the unverified sale was published. Times
are shown in WIB; `age_seconds` is informational only. Only the masked customer number ever
leaves this module.

Everything is behind `TASKBOT_REKAP_SETTLEMENT` (default 0): with the switch off nothing is
read and the result says `enabled: false`.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

from src.controllers.batches import display_customer_number
from src.controllers.context import ControllerContext
from src.database.app_store import batch_store
from src.shared.rekap_settlement_projection import settlement_enabled

WIB = timezone(timedelta(hours=7))
DEFAULT_LIMIT = 200


@dataclass(frozen=True, slots=True)
class OpenHoldRow:
    """One open hold as stored: the full number stays inside this module."""

    run_id: uuid.UUID
    operator_id: str
    customer_number: str
    held_at: datetime


@dataclass(frozen=True, slots=True)
class OpenHold:
    run_id: uuid.UUID
    held_at: datetime
    customer_number: str  # masked
    age_seconds: int
    overdue: bool


@dataclass(frozen=True, slots=True)
class OperatorHolds:
    operator_id: str
    open_count: int
    overdue_count: int
    oldest_age_seconds: int | None
    holds: tuple[OpenHold, ...]


@dataclass(frozen=True, slots=True)
class RekapHolds:
    enabled: bool
    checked_at: datetime
    operators: tuple[OperatorHolds, ...]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("A hold time needs a time zone.")
    return value


def is_overdue(held_at: datetime, now: datetime) -> bool:
    """True from 00:00 WIB on the day after the hold's WIB day."""
    return _aware(now).astimezone(WIB).date() > _aware(held_at).astimezone(WIB).date()


def _age_seconds(held_at: datetime, now: datetime) -> int:
    return max(0, int((now - held_at).total_seconds()))


def summarize(
    rows: Sequence[OpenHoldRow], *, now: datetime, limit: int = DEFAULT_LIMIT
) -> RekapHolds:
    """Group open holds per operator. The counts are totals; `limit` caps each listing."""
    now = _aware(now)
    grouped: defaultdict[str, list[OpenHoldRow]] = defaultdict(list)
    for row in rows:
        _aware(row.held_at)
        grouped[row.operator_id].append(row)
    operators = []
    for operator_id in sorted(grouped):
        ordered = sorted(
            grouped[operator_id], key=lambda row: (row.held_at, row.run_id)
        )
        holds = tuple(
            OpenHold(
                run_id=row.run_id,
                held_at=row.held_at.astimezone(WIB),
                customer_number=display_customer_number(row.customer_number, mask=True)
                or "",
                age_seconds=_age_seconds(row.held_at, now),
                overdue=is_overdue(row.held_at, now),
            )
            for row in ordered
        )
        operators.append(
            OperatorHolds(
                operator_id=operator_id,
                open_count=len(holds),
                overdue_count=sum(hold.overdue for hold in holds),
                oldest_age_seconds=holds[0].age_seconds,
                holds=holds[:limit],
            )
        )
    return RekapHolds(
        enabled=True,
        checked_at=now.astimezone(WIB),
        operators=tuple(operators),
    )


def open_holds(
    context: ControllerContext,
    *,
    now: datetime | None = None,
    limit: int = DEFAULT_LIMIT,
) -> RekapHolds:
    """The read-only view. With the switch off it reads nothing."""
    moment = _utcnow() if now is None else now
    if not settlement_enabled():
        return RekapHolds(
            enabled=False,
            checked_at=_aware(moment).astimezone(WIB),
            operators=(),
        )
    with context.transaction(readonly=True) as cursor:
        stored = batch_store.open_holds(cursor)
    rows = [OpenHoldRow(*row) for row in stored]
    return summarize(rows, now=moment, limit=limit)
