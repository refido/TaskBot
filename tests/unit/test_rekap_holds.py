"""P5b: open Rekap holds from an earlier WIB day (H+1) are listed as needing action.

Every value is synthetic. Customer numbers start with 9999. The rule is the WIB calendar
day: a hold made on WIB day D is overdue from 00:00 WIB on day D+1.
"""

import uuid
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from src.controllers.rekap_holds import (
    WIB,
    OpenHoldRow,
    is_overdue,
    open_holds,
    summarize,
)
from src.database.app_store import batch_store

HELD_AT = datetime(2026, 12, 5, 23, 59, 0, tzinfo=WIB)
NUMBER = "9999000000000001"
OTHER = "9999000000000002"


def _row(run: int, operator: str, number: str, held_at: datetime) -> OpenHoldRow:
    return OpenHoldRow(uuid.UUID(int=run), operator, number, held_at)


def test_wib_is_utc_plus_seven():
    assert WIB.utcoffset(None) == timedelta(hours=7)


def _wib(day: int, hour: int, minute: int = 0, second: int = 0, micro: int = 0):
    return datetime(2026, 12, day, hour, minute, second, micro, tzinfo=WIB)


@pytest.mark.parametrize(
    ("held_at", "now", "overdue"),
    [
        # Held at 23:59 WIB on day D: overdue from 00:00 WIB on D+1, one minute later.
        (_wib(5, 23, 59), _wib(5, 23, 59, 59, 999999), False),
        (_wib(5, 23, 59), _wib(6, 0, 0), True),
        # Held at 00:00 WIB on day D: still not overdue at the end of day D.
        (_wib(5, 0, 0), _wib(5, 23, 59, 59, 999999), False),
        (_wib(5, 0, 0), _wib(6, 0, 0), True),
        # A hold from earlier in the day is not overdue later the same day.
        (_wib(5, 8, 0), _wib(5, 20, 0), False),
        # Held at 20:00, seen at 08:00 the next morning: needs action (more than 24 h
        # is not required).
        (_wib(5, 20, 0), _wib(6, 8, 0), True),
        # Held at 00:30, still not overdue 24 h later minus a minute, on the same day.
        (_wib(5, 0, 30), _wib(5, 23, 59), False),
        # Long ago.
        (_wib(1, 12, 0), _wib(5, 12, 0), True),
        # Across a year change.
        (
            datetime(2026, 12, 31, 23, 59, tzinfo=WIB),
            datetime(2026, 12, 31, 23, 59, 59, tzinfo=WIB),
            False,
        ),
        (
            datetime(2026, 12, 31, 23, 59, tzinfo=WIB),
            datetime(2027, 1, 1, 0, 0, tzinfo=WIB),
            True,
        ),
    ],
)
def test_boundary_on_both_sides(held_at, now, overdue):
    assert is_overdue(held_at, now) is overdue


def test_the_day_is_the_wib_day_not_the_utc_day():
    # 16:59 UTC on 5 Dec is 23:59 WIB on 5 Dec; 17:00 UTC is 00:00 WIB on 6 Dec.
    held = datetime(2026, 12, 5, 16, 59, tzinfo=UTC)
    assert not is_overdue(held, datetime(2026, 12, 5, 16, 59, 59, tzinfo=UTC))
    assert is_overdue(held, datetime(2026, 12, 5, 17, 0, tzinfo=UTC))
    # 17:00 UTC on 5 Dec is already 6 Dec in WIB: held on WIB day 6.
    held = datetime(2026, 12, 5, 17, 0, tzinfo=UTC)
    assert held.date() != held.astimezone(WIB).date()
    assert not is_overdue(held, datetime(2026, 12, 6, 16, 59, 59, tzinfo=UTC))
    assert is_overdue(held, datetime(2026, 12, 6, 17, 0, tzinfo=UTC))
    # The same instant in any zone gives the same answer.
    est = timezone(timedelta(hours=-5))
    assert not is_overdue(
        held.astimezone(est), datetime(2026, 12, 6, 16, 59, 59, tzinfo=UTC)
    )
    assert is_overdue(
        held.astimezone(est), datetime(2026, 12, 6, 17, 0, tzinfo=UTC).astimezone(est)
    )


def test_a_hold_from_the_future_is_never_overdue():
    assert not is_overdue(HELD_AT + timedelta(hours=1), HELD_AT)
    assert not is_overdue(HELD_AT + timedelta(days=3), HELD_AT)


def test_naive_times_are_refused():
    with pytest.raises(ValueError, match="time zone"):
        is_overdue(datetime(2026, 12, 5, 12, 0), HELD_AT)
    with pytest.raises(ValueError, match="time zone"):
        is_overdue(HELD_AT, datetime(2026, 12, 5, 12, 0))


def test_summary_counts_age_and_masks_per_operator():
    now = _wib(6, 1, 59)
    rows = [
        _row(1, "operator_01", NUMBER, HELD_AT),  # held 5 Dec: overdue
        _row(2, "operator_01", OTHER, _wib(6, 0, 30)),  # held today
        _row(3, "operator_02", NUMBER, _wib(6, 0, 1)),  # held today
    ]
    result = summarize(rows, now=now, limit=100)
    assert result.enabled is True
    assert not hasattr(result, "overdue_after_hours")
    assert result.checked_at == now.astimezone(WIB)
    first, second = result.operators
    assert (first.operator_id, first.open_count, first.overdue_count) == (
        "operator_01",
        2,
        1,
    )
    assert first.oldest_age_seconds == 2 * 3600
    assert [hold.run_id.int for hold in first.holds] == [1, 2]  # oldest first
    assert [hold.overdue for hold in first.holds] == [True, False]
    assert (second.operator_id, second.open_count, second.overdue_count) == (
        "operator_02",
        1,
        0,
    )
    assert second.holds[0].age_seconds == 1 * 3600 + 58 * 60 + 0
    assert second.holds[0].overdue is False
    assert first.holds[0].held_at.utcoffset() == timedelta(hours=7)
    # Only the masked number, with the middle four digits hidden, ever leaves.
    assert first.holds[0].customer_number == "999900****000001"
    dump = repr(result)
    assert NUMBER not in dump and OTHER not in dump


def test_summary_keeps_true_counts_when_the_listing_is_limited():
    now = HELD_AT + timedelta(days=3)
    rows = [
        _row(index, "operator_01", f"99990000000000{index:02d}", HELD_AT)
        for index in range(1, 6)
    ]
    result = summarize(rows, now=now, limit=2)
    (operator,) = result.operators
    assert (operator.open_count, operator.overdue_count) == (5, 5)
    assert len(operator.holds) == 2


def test_summary_with_no_holds_is_empty_not_an_error():
    result = summarize([], now=HELD_AT, limit=10)
    assert result.enabled is True and result.operators == ()


def test_summary_accepts_database_times_in_any_zone():
    stored = datetime(2026, 12, 5, 16, 59, tzinfo=timezone(timedelta(0)))
    (operator,) = summarize(
        [_row(1, "operator_01", NUMBER, stored)], now=HELD_AT, limit=10
    ).operators
    assert operator.holds[0].held_at == HELD_AT
    assert operator.holds[0].held_at.utcoffset() == timedelta(hours=7)


def test_switch_off_reads_nothing(monkeypatch):
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    context = Mock()
    result = open_holds(context, now=HELD_AT, limit=10)
    assert result.enabled is False
    assert result.operators == ()
    context.transaction.assert_not_called()


def test_switch_on_reads_the_open_rows_in_a_read_only_transaction(monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    cursor = object()
    context = Mock()
    context.transaction.return_value.__enter__ = Mock(return_value=cursor)
    context.transaction.return_value.__exit__ = Mock(return_value=False)
    seen = []

    def fake(received):
        seen.append(received)
        return [(uuid.UUID(int=1), "operator_01", NUMBER, HELD_AT)]

    monkeypatch.setattr(batch_store, "open_holds", fake)
    result = open_holds(context, now=HELD_AT + timedelta(days=2), limit=10)
    context.transaction.assert_called_once_with(readonly=True)
    assert seen == [cursor]
    assert result.operators[0].overdue_count == 1


def test_default_clock_is_utc_aware(monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    context = Mock()
    context.transaction.return_value.__enter__ = Mock(return_value=object())
    context.transaction.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(batch_store, "open_holds", lambda _: [])
    result = open_holds(context)
    assert result.checked_at.utcoffset() == timedelta(hours=7)
    assert abs(result.checked_at - datetime.now(UTC)) < timedelta(seconds=30)
