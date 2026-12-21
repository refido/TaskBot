"""P1: the DEC-062 count rule's customer-day evidence from attempts and Rekap rows."""

from datetime import date, datetime, timedelta

import pytest

from src.business_workflow.operator_run.rekap_matching import (
    WIB,
    Attempt,
    RekapRow,
    instant,
)
from src.business_workflow.operator_run.rekap_settlement import (
    CustomerDay,
    Local,
    PeerAttempt,
    Verdict,
    count_ruling,
    customer_day_from_attempts,
)

DAY = date(2026, 12, 8)
START = datetime(2026, 12, 8, 10, 0, tzinfo=WIB)
SKEW, LIMIT = 60, 600


def attempt(event_id, started=START, *, confirmed=False, number="3200000000000001"):
    return Attempt(
        event_id=event_id,
        number=number,
        name="synthetic customer",
        category="Rumah Tangga",
        started=started,
        pre_click=started + timedelta(seconds=30),
        finished=started + timedelta(seconds=90),
        confirmed=confirmed,
    )


def rekap(at, report_id, *, mask="320**********001", name="synthetic customer"):
    return RekapRow(report_id, mask, name, "Rumah Tangga", DAY, instant(at), 1)


def day(attempts, rows):
    return customer_day_from_attempts(attempts, rows, day=DAY, skew=SKEW, limit=LIMIT)


def test_a_counter_sale_outside_every_window_is_not_counted():
    rows = [
        rekap(START + timedelta(seconds=45), "a" * 88),
        rekap(START + timedelta(hours=3), "b" * 88),  # staff counter sale
    ]
    result = day([attempt("event-1")], rows)
    assert result == CustomerDay(
        rows_in_windows=1,
        distinct_rows=True,
        confirmed_sales=0,
        attempts=(PeerAttempt("event-1", START.isoformat(), has_row=True),),
    )


def test_a_row_inside_two_overlapping_windows_counts_once():
    second = START + timedelta(seconds=100)
    rows = [rekap(START + timedelta(seconds=95), "a" * 88)]
    result = day([attempt("event-1"), attempt("event-2", second)], rows)
    assert result is not None
    assert result.rows_in_windows == 1
    assert [peer.event_id for peer in result.attempts] == ["event-1", "event-2"]


def test_rows_of_another_customer_or_day_are_not_counted():
    rows = [
        rekap(START + timedelta(seconds=45), "a" * 88, mask="320**********002"),
        rekap(START + timedelta(seconds=45), "b" * 88, name="someone else"),
    ]
    result = day([attempt("event-1")], rows)
    assert result is not None and result.rows_in_windows == 0
    other_day = RekapRow(
        "c" * 88,
        "320**********001",
        "synthetic customer",
        "Rumah Tangga",
        DAY + timedelta(days=1),
        instant(START + timedelta(seconds=45)),
        1,
    )
    result = day([attempt("event-1")], [other_day])
    assert result is not None and result.rows_in_windows == 0


def test_confirmed_attempts_count_as_sales_not_as_peers():
    rows = [
        rekap(START + timedelta(seconds=45), "a" * 88),
        rekap(START + timedelta(minutes=30, seconds=45), "b" * 88),
    ]
    later = START + timedelta(minutes=30)
    result = day([attempt("done", confirmed=True), attempt("event-2", later)], rows)
    assert result is not None
    assert (result.rows_in_windows, result.confirmed_sales) == (2, 1)
    assert [peer.event_id for peer in result.attempts] == ["event-2"]


def test_rows_with_the_same_time_cannot_be_told_apart():
    at = START + timedelta(seconds=45)
    result = day([attempt("event-1")], [rekap(at, "a" * 88), rekap(at, "b" * 88)])
    assert result is not None
    assert (result.rows_in_windows, result.distinct_rows) == (2, False)


def test_the_same_report_row_listed_twice_counts_once():
    row = rekap(START + timedelta(seconds=45), "a" * 88)
    result = day([attempt("event-1")], [row, row])
    assert result is not None
    assert (result.rows_in_windows, result.distinct_rows) == (1, True)


def test_attempts_of_another_day_are_ignored():
    yesterday = START - timedelta(days=1)
    result = day([attempt("old", yesterday), attempt("event-1")], [])
    assert result is not None
    assert [peer.event_id for peer in result.attempts] == ["event-1"]


@pytest.mark.parametrize(
    "broken",
    [
        Attempt(
            "e",
            "3200000000000001",
            "synthetic customer",
            "Rumah Tangga",
            START,
            None,
            START + timedelta(seconds=90),
            False,
        ),
        Attempt(
            "e",
            "3200000000000001",
            "synthetic customer",
            "Rumah Tangga",
            START,
            START,
            START + timedelta(hours=2),
            False,
        ),
        Attempt(
            "e",
            "3200000000000001",
            "synthetic customer",
            "Unknown type",
            START,
            START,
            START + timedelta(seconds=90),
            False,
        ),
    ],
)
def test_an_attempt_without_a_usable_window_gives_no_evidence(broken):
    assert day([broken], []) is None


def test_an_unconfirmed_attempt_without_an_event_id_gives_no_evidence():
    nameless = Attempt(
        None,
        "3200000000000001",
        "synthetic customer",
        "Rumah Tangga",
        START,
        START,
        START + timedelta(seconds=90),
        False,
    )
    assert day([nameless], []) is None


def test_an_attempt_without_a_row_in_its_window_is_marked_rowless():
    rows = [rekap(START + timedelta(seconds=45), "a" * 88)]
    later = START + timedelta(hours=1)
    result = day([attempt("event-1"), attempt("event-2", later)], rows)
    assert result is not None
    assert [(p.event_id, p.has_row) for p in result.attempts] == [
        ("event-1", True),
        ("event-2", False),
    ]


MIDNIGHT = datetime(2026, 12, 8, 23, 59, 30, tzinfo=WIB)


@pytest.mark.parametrize(
    "started",
    [
        MIDNIGHT,  # the window runs past 00:00 the next day
        datetime(
            2026, 12, 8, 0, 0, 20, tzinfo=WIB
        ),  # skew reaches back to the day before
    ],
)
def test_a_window_that_crosses_midnight_wib_is_a_deliberate_hold(started):
    rows = [rekap(started + timedelta(seconds=45), "a" * 88)]
    assert day([attempt("event-1", started)], rows) is None


def test_a_window_inside_the_day_is_not_a_midnight_hold():
    started = datetime(2026, 12, 8, 23, 50, tzinfo=WIB)
    assert day([attempt("event-1", started)], []) is not None


def peers(*items):
    return tuple(PeerAttempt(name, started) for name, started in items)


def ruling(attempts, event_id, *, rows=1, confirmed=0, sold=(), no_sale=(), **kw):
    evidence = CustomerDay(rows, kw.pop("distinct", True), confirmed, attempts)
    return count_ruling(
        evidence,
        event_id,
        local=kw.pop("local", Local.UNCONFIRMED),
        settled_sold=set(sold),
        settled_not_sold=set(no_sale),
    )


def test_the_line_orders_attempts_by_time_not_by_event_id():
    # M2: the earlier attempt has the larger event ID.
    line = peers(
        ("z-early", "2026-12-08T10:00:00+07:00"),
        ("a-late", "2026-12-08T10:05:00+07:00"),
    )
    assert ruling(line, "z-early") is None
    assert ruling(line, "a-late") == (Verdict.HOLD, "count_exceeded")


def test_the_line_orders_attempts_as_times_across_offsets():
    # 04:30 UTC is 11:30 WIB, later than 10:00 WIB, though it sorts first as text.
    line = peers(
        ("wib", "2026-12-08T10:00:00+07:00"),
        ("utc", "2026-12-08T04:30:00+00:00"),
    )
    assert ruling(line, "wib") is None
    assert ruling(line, "utc") == (Verdict.HOLD, "count_exceeded")


@pytest.mark.parametrize("started", ["not a time", "2026-12-08T10:00:00"])
def test_an_attempt_time_without_a_zone_gives_no_evidence(started):
    line = peers(("event-1", "2026-12-08T10:00:00+07:00"), ("event-2", started))
    assert ruling(line, "event-1") == (Verdict.HOLD, "count_evidence_missing")


def test_the_audit_check_counts_sold_events_without_confirmed_sales():
    # M4: two settled sold attempts, no confirmed sale, only one row left.
    line = peers(
        ("one", "2026-12-08T10:00:00+07:00"),
        ("two", "2026-12-08T10:05:00+07:00"),
        ("three", "2026-12-08T10:10:00+07:00"),
    )
    assert ruling(line, "three", rows=1, sold={"one", "two"}) == (
        Verdict.AUDIT_HOLD,
        "count_below_recorded",
    )


def test_a_not_sold_attempt_does_not_use_up_a_row():
    line = peers(
        ("failed", "2026-12-08T10:00:00+07:00"),
        ("real", "2026-12-08T10:05:00+07:00"),
    )
    assert ruling(line, "real", no_sale={"failed"}) is None
    assert ruling(line, "real") == (Verdict.HOLD, "count_exceeded")


def test_a_rowless_attempt_does_not_use_up_a_row():
    line = (
        PeerAttempt("failed", "2026-12-08T10:00:00+07:00", has_row=False),
        PeerAttempt("real", "2026-12-08T10:05:00+07:00"),
    )
    assert ruling(line, "real") is None
    # A rowless attempt cannot take the row itself.
    assert ruling(line, "failed") == (Verdict.HOLD, "count_evidence_missing")
