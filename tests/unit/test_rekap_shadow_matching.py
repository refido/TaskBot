from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from src.business_workflow.operator_run.rekap_matching import (
    TYPES,
    WIB,
    Attempt,
    RekapError,
    RekapRow,
    complete,
    detail_matches,
    instant,
    wire_stamp,
)
from src.business_workflow.operator_run.rekap_shadow import (
    Comparison,
    Settings,
    enabled,
)

DAY = date(2026, 12, 5)
NOW = datetime(2026, 12, 5, 12, tzinfo=WIB)
NUMBER = "1000000000000001"
MASK = "100**********001"
CATEGORY = TYPES[0]
ROW = RekapRow("a" * 88, MASK, "contoh", CATEGORY, DAY, instant(NOW), 1)


@pytest.mark.parametrize("fraction", ["1", "1234567", "12345678", "123456789"])
def test_fraction_precision_and_wib_zone(fraction: str) -> None:
    stamp = f"{DAY}T12:00:00.{fraction}"
    expected = DAY, instant(NOW) + int(fraction.ljust(9, "0"))
    assert wire_stamp(stamp + "+07:00") == expected
    assert wire_stamp(stamp + "Z", detail=True) == expected
    with pytest.raises(RekapError, match="invalid_timestamp"):
        wire_stamp(stamp + "Z")


def summary_payload(quantity: int) -> dict:
    return {
        "success": True,
        "data": {
            "totalQuantity": quantity,
            "summary": [
                {"customerType": kind, "quantity": quantity if kind == CATEGORY else 0}
                for kind in TYPES
            ],
        },
    }


def listing_payload(*, duplicate: bool = False, quantity: int = 1) -> dict:
    row = {
        "customerReportId": ROW.report_id,
        "nationalityId": MASK,
        "name": "Contoh",
        "categories": [CATEGORY],
        "total": quantity,
        "createdAt": f"{DAY}T12:00:00+07:00",
    }
    return {
        "success": True,
        "data": {
            "summaryReport": {
                "sold": 2 if duplicate else 1,
                "modal": 0,
                "profit": 0,
                "gross": 0,
            },
            "customersReport": [row, row] if duplicate else [row],
        },
    }


def test_stable_snapshot_enforces_report_and_summary_counts() -> None:
    before = summary_payload(1)
    assert complete(before, listing_payload(), before, DAY) == [ROW]
    for after, listing, reason in (
        (summary_payload(2), listing_payload(), "unstable_summary"),
        (before, listing_payload(duplicate=True), "duplicate_report_id"),
        (before, listing_payload(quantity=2), "report_count_mismatch"),
    ):
        with pytest.raises(RekapError, match=reason):
            complete(before, listing, after, DAY)


def detail_payload(*, canceled: bool = False, end_cursor: bool = False) -> dict:
    return {
        "data": {
            "data": [
                {
                    "transactionIdUnique": f"LPG000001T{ROW.timestamp // 10**6}",
                    "transactionId": "00000000-0000-4000-8000-000000000001",
                    "createdAt": f"{DAY}T12:00:00Z",
                    "isCanceled": canceled,
                    "quantity": 1,
                    "nationalityId": MASK,
                    "customerName": "  CoNtOh ",
                    "customerCategory": CATEGORY,
                }
            ],
            "meta": {"endCursor": end_cursor, "pageCursor": "b" * 94},
        }
    }


def test_detail_uses_receipt_epoch_and_fails_closed_on_pagination() -> None:
    assert detail_matches(detail_payload(), ROW)
    assert not detail_matches(detail_payload(canceled=True), ROW)
    with pytest.raises(RekapError, match="detail_pagination_unverified"):
        detail_matches(detail_payload(end_cursor=True), ROW)


class Reader:
    def __init__(self, snapshots: list[list[RekapRow]], exact: list[RekapRow]) -> None:
        self.snapshots = iter(snapshots)
        self.exact = exact
        self.waits: list[int] = []

    def snapshot(self, day: date) -> list[RekapRow]:
        assert day == DAY
        return next(self.snapshots)

    def search(self, day: date, number: str) -> list[RekapRow]:
        assert (day, number) == (DAY, NUMBER)
        return self.exact

    def detail(self, day: date, row: RekapRow) -> object:
        assert (day, row) == (DAY, ROW)
        return detail_payload()

    def wait(self, seconds: int) -> None:
        self.waits.append(seconds)


def attempt(*, confirmed: bool) -> Attempt:
    return Attempt(
        None,
        NUMBER,
        " Contoh  ",
        CATEGORY,
        NOW - timedelta(seconds=2),
        NOW,
        NOW + timedelta(seconds=1),
        confirmed,
    )


def test_exact_search_ignores_an_unrelated_duplicate_mask() -> None:
    decoy = RekapRow("d" * 88, MASK, "decoy", CATEGORY, DAY, instant(NOW), 1)
    comparison = Comparison([attempt(confirmed=False)], Settings())
    comparison.run(Reader([[ROW, decoy]], [ROW]), NOW, NOW)
    assert comparison.results[0]["verdict"] == "match"
    assert comparison.days[0]["unexplained"] == 1
    assert NUMBER not in str(comparison.payload())
    assert "Contoh" not in str(comparison.payload())


@pytest.mark.parametrize(
    ("listed", "expected"),
    [
        ([{}], ("match", "search_detail_matched")),
        ([{"report_id": "b" * 88}], ("ambiguous", "search_report_id_changed")),
        ([{}, {"report_id": "b" * 88}], ("match", "search_detail_matched")),
        ([{"quantity": 2}], ("ambiguous", "search_attribution_ambiguous")),
        ([], ("ambiguous", "search_attribution_ambiguous")),
    ],
    ids=["same", "other-id", "same-and-lookalike", "changed", "absent"],
)
def test_a_searched_row_must_be_the_very_row_of_the_day_list(
    listed: list[dict[str, Any]], expected: tuple[str, str]
) -> None:
    """F806: a row that differs only by its ID is named, and never matched.

    It can be another sale with the same visible fields, so its detail is not opened.
    """
    comparison = Comparison([attempt(confirmed=False)], Settings(rereads=0))
    reader = Reader([[replace(ROW, **changes) for changes in listed]], [ROW])
    opened: list[RekapRow] = []
    original = reader.detail

    def detail(day: date, row: RekapRow) -> object:
        opened.append(row)
        return original(day, row)

    reader.detail = detail  # type: ignore[method-assign]
    comparison.run(reader, NOW - timedelta(minutes=1), NOW)
    (result,) = comparison.results
    assert (result["verdict"], result["reason"]) == expected
    assert len(opened) == int(expected[0] == "match")


def test_only_missing_confirmed_sales_trigger_visibility_rereads() -> None:
    reader = Reader([[], [ROW]], [])
    comparison = Comparison([attempt(confirmed=True)], Settings())
    comparison.run(reader, NOW, NOW)
    assert reader.waits == [30]
    assert comparison.results[0]["verdict"] == "match"
    assert comparison.results[0]["visible_after_seconds"] is not None

    reader = Reader([[]], [])
    comparison = Comparison([attempt(confirmed=False)], Settings())
    comparison.run(reader, NOW, NOW)
    assert reader.waits == []
    assert comparison.results[0]["verdict"] == "no_match_yet"


def test_one_row_cannot_confirm_overlapping_attempts() -> None:
    comparison = Comparison(
        [attempt(confirmed=True), attempt(confirmed=True)], Settings()
    )
    comparison.run(Reader([[ROW]], []), NOW, NOW)
    assert [result["verdict"] for result in comparison.results] == ["ambiguous"] * 2


def test_switch_and_budget_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TASKBOT_REKAP_SHADOW", raising=False)
    assert not enabled()
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    assert enabled()
    monkeypatch.setenv("TASKBOT_REKAP_REREADS", "3")
    with pytest.raises(RekapError, match="invalid_settings"):
        Settings.from_environment()


def at(seconds: float) -> datetime:
    return NOW + timedelta(seconds=seconds)


def row_at(when: datetime, **changes: object) -> RekapRow:
    fields = {
        "report_id": "r" * 88,
        "mask": MASK,
        "name": "contoh",
        "category": CATEGORY,
        "day": when.astimezone(WIB).date(),
        "timestamp": instant(when),
        "quantity": 1,
    }
    fields.update(changes)
    return RekapRow(**fields)  # type: ignore[arg-type]


def confirmed(
    category: str = CATEGORY,
    *,
    started: datetime = NOW - timedelta(seconds=2),
    pre_click: datetime = NOW,
    finished: datetime = NOW + timedelta(seconds=1),
) -> Attempt:
    return Attempt(None, NUMBER, "Contoh", category, started, pre_click, finished, True)


class DayReader:
    """Serve one queue of snapshots per WIB day; never search or detail."""

    def __init__(self, snapshots: dict[date, list[list[RekapRow]]]) -> None:
        self.snapshots = {day: iter(rows) for day, rows in snapshots.items()}
        self.waits: list[int] = []
        self.days: list[date] = []

    def snapshot(self, day: date) -> list[RekapRow]:
        self.days.append(day)
        return next(self.snapshots[day])

    def search(self, day: date, number: str) -> list[RekapRow]:
        raise AssertionError("confirmed sales never search")

    def detail(self, day: date, row: RekapRow) -> object:
        raise AssertionError("confirmed sales never read detail")

    def wait(self, seconds: int) -> None:
        self.waits.append(seconds)


def verdict(attempt: Attempt, rows: list[RekapRow], **settings: int) -> tuple[str, str]:
    comparison = Comparison([attempt], Settings(**{"rereads": 0, **settings}))
    comparison.run(DayReader({DAY: [rows]}), NOW, NOW)
    result = comparison.results[0]
    return result["verdict"], result["reason"]


def test_row_visible_only_on_the_second_reread_is_measured() -> None:
    reader = DayReader({DAY: [[], [], [ROW]]})
    comparison = Comparison([attempt(confirmed=True)], Settings(rereads=2))
    comparison.run(reader, NOW, NOW)
    assert reader.waits == [30, 30]
    assert comparison.results[0]["verdict"] == "match"
    assert comparison.results[0]["visible_after_seconds"] is not None
    assert comparison.days[0]["rereads"] == 2


def test_row_after_the_last_reread_stays_no_match_yet() -> None:
    reader = DayReader({DAY: [[], [], []]})
    comparison = Comparison([attempt(confirmed=True)], Settings(rereads=2))
    comparison.run(reader, NOW, NOW)
    assert reader.waits == [30, 30]
    assert comparison.results[0]["verdict"] == "no_match_yet"
    assert comparison.days[0]["rereads"] == 2


def test_row_before_the_sale_click_is_ambiguous() -> None:
    # Inside the window but before the pre-click: another sale may own it.
    assert verdict(confirmed(), [row_at(at(-1))]) == (
        "ambiguous",
        "confirmed_attribution_ambiguous",
    )
    assert verdict(confirmed(), [row_at(at(0))]) == ("match", "confirmed_matched")


def test_category_must_match_the_customer_type() -> None:
    other = row_at(at(0), category="Usaha Mikro")
    assert verdict(confirmed(), [other]) == ("no_match_yet", "confirmed_missing")
    assert verdict(confirmed("  rumah   TANGGA "), [row_at(at(0))]) == (
        "match",
        "confirmed_matched",
    )


def test_unmapped_customer_type_is_ambiguous() -> None:
    assert verdict(confirmed("Rumah Tangga Baru"), [row_at(at(0))]) == (
        "ambiguous",
        "unmapped_customer_type",
    )


@pytest.mark.parametrize(
    "offset,expected",
    [
        (1 + 5, ("match", "confirmed_matched")),
        (1 + 4.999, ("match", "confirmed_matched")),
        (1 + 5.001, ("no_match_yet", "confirmed_missing")),
    ],
)
def test_window_end_includes_the_skew(offset: float, expected) -> None:
    assert verdict(confirmed(), [row_at(at(offset))]) == expected


@pytest.mark.parametrize(
    "offset,expected",
    [
        # From started - skew up to the pre-click the row is in the window but
        # before the click; outside the window it is not a candidate at all.
        (-2 - 5, ("ambiguous", "confirmed_attribution_ambiguous")),
        (-2 - 5.001, ("no_match_yet", "confirmed_missing")),
    ],
)
def test_window_start_includes_the_skew(offset: float, expected) -> None:
    assert verdict(confirmed(), [row_at(at(offset))]) == expected


def test_zero_skew_window_is_exactly_the_attempt() -> None:
    assert verdict(confirmed(), [row_at(at(1))], skew=0) == (
        "match",
        "confirmed_matched",
    )
    assert verdict(confirmed(), [row_at(at(1.001))], skew=0) == (
        "no_match_yet",
        "confirmed_missing",
    )


def test_attempt_longer_than_the_window_limit_is_ambiguous() -> None:
    long = confirmed(started=NOW - timedelta(seconds=301))
    assert verdict(long, [row_at(at(0))]) == ("ambiguous", "attempt_window_exceeded")


def test_run_across_midnight_reads_both_days() -> None:
    late = datetime(2026, 12, 5, 23, 59, 58, tzinfo=WIB)
    early = datetime(2026, 12, 6, 0, 0, 3, tzinfo=WIB)
    attempt_ = confirmed(
        started=late, pre_click=late + timedelta(seconds=1), finished=early
    )
    sale = row_at(early - timedelta(seconds=1))
    earlier = row_at(late - timedelta(hours=1), report_id="e" * 88)
    reader = DayReader({DAY: [[earlier]], date(2026, 12, 6): [[sale]]})
    comparison = Comparison([attempt_], Settings(rereads=0))
    comparison.run(reader, late, early)
    assert reader.days == [DAY, date(2026, 12, 6)]
    assert comparison.results[0]["verdict"] == "match"
    assert [day["day"] for day in comparison.days] == ["2026-12-05", "2026-12-06"]
    assert comparison.days[0]["earlier_explained"] == 1
    assert comparison.days[1]["matched"] == 1
