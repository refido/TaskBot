"""P4 day-total and history check, against synthetic wire payloads only."""

import json
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from src.business_workflow.operator_run.rekap_day import (
    ROW_LIMIT,
    DayHistory,
    DayPolicy,
    HistoryPage,
    LocalSale,
    check_days,
    collect_history,
)
from src.business_workflow.operator_run.rekap_matching import RekapError, wire_stamp
from src.business_workflow.operator_run.rekap_shadow import Settings

WIB = timezone(timedelta(hours=7))
TYPES = (
    "Rumah Tangga",
    "Usaha Mikro",
    "Petani Sasaran",
    "Nelayan Sasaran",
    "Pengecer",
    "Subpangkalan",
)
DAY = date(2026, 12, 3)
NOON = datetime(2026, 12, 3, 12, 0, tzinfo=WIB)
POLICY = DayPolicy(skew=5, window_seconds=300, rereads=2, reread_seconds=30)
NUMBER = "3201000000000123"
OTHER = "3201000000000456"


def rid(seed: int) -> str:
    return f"{seed:088d}"


def wire_row(
    seed: int,
    when: datetime,
    *,
    number: str = NUMBER,
    name: str = "Synthetic Shopper",
    category: str = TYPES[0],
    stamp: str | None = None,
    total: int = 1,
) -> dict[str, object]:
    local = when.astimezone(WIB)
    return {
        "customerReportId": rid(seed),
        "nationalityId": number[:3] + "X" * 10 + number[-3:],
        "name": name,
        "categories": [category],
        "total": total,
        "createdAt": stamp
        or local.strftime("%Y-%m-%dT%H:%M:%S") + f".{local.microsecond:06}+07:00",
    }


def summary_payload(rows: list[dict[str, object]]) -> dict[str, object]:
    categories = Counter(row["categories"][0] for row in rows)  # type: ignore[index]
    return {
        "success": True,
        "data": {
            "totalQuantity": len(rows),
            "summary": [
                {"customerType": category, "quantity": categories[category]}
                for category in TYPES
            ],
        },
        "message": "OK",
        "code": 200,
        "status": "OK",
    }


def report_payload(rows: list[dict[str, object]], **extra: object) -> dict[str, object]:
    return {
        "success": True,
        "data": {
            "summaryReport": {
                "sold": len(rows),
                "modal": 15000 * len(rows),
                "profit": 3000 * len(rows),
                "gross": 18000 * len(rows),
            },
            "customersReport": rows,
            **extra,
        },
    }


def reads(rows: list[dict[str, object]]) -> tuple[object, object, object]:
    return summary_payload(rows), report_payload(rows), summary_payload(rows)


class FakeReader:
    """Only the two read methods exist, so any sale control would raise."""

    def __init__(self, days: dict[date, list[object]]) -> None:
        self.days = {day: list(values) for day, values in days.items()}
        self.calls: list[tuple[str, object]] = []

    def day_payloads(self, day: date) -> tuple[object, object, object]:
        self.calls.append(("read", day))
        queue = self.days[day]
        value = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(value, BaseException):
            raise value
        return value  # type: ignore[return-value]

    def wait(self, seconds: int) -> None:
        self.calls.append(("wait", seconds))


def sale(
    event_id: str = "event-1",
    *,
    number: str = NUMBER,
    start: datetime = NOON,
    seconds: int = 20,
    confirmed: bool = True,
    name: str = "Synthetic Shopper",
    category: str = "rumah  tangga",
) -> LocalSale:
    return LocalSale.from_number(
        event_id=event_id,
        number=number,
        name=name,
        category=category,
        started=start,
        pre_click=start + timedelta(seconds=seconds // 2),
        finished=start + timedelta(seconds=seconds),
        confirmed=confirmed,
    )


def history(*sales: LocalSale, days: tuple[date, ...] = (DAY,)) -> DayHistory:
    return collect_history(days, [HistoryPage(tuple(sales), last=True)])


EARLIER = wire_row(1, NOON - timedelta(hours=3), number=OTHER, name="Earlier")
SOLD = wire_row(2, NOON + timedelta(seconds=15))


def test_stable_day_matches_confirmed_sale_and_explains_earlier_sale() -> None:
    reader = FakeReader({DAY: [reads([SOLD, EARLIER])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    result = gate.results[DAY]
    assert result.reason == "complete" and result.complete
    assert result.matched == (("event-1", rid(2)),)
    assert result.outside == 1 and result.rereads == 0
    assert gate.ready(sale()) and gate.hold_reason(sale()) is None
    assert reader.calls == [("read", DAY)]


def test_second_summary_must_equal_the_first() -> None:
    first, listing, _ = reads([SOLD, EARLIER])
    moved = summary_payload([SOLD, EARLIER, wire_row(9, NOON + timedelta(hours=2))])
    reader = FakeReader({DAY: [(first, listing, moved)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "unstable_summary"
    assert not gate.ready(sale())


def test_summary_and_report_totals_must_agree() -> None:
    first, _, last = reads([SOLD, EARLIER])
    reader = FakeReader({DAY: [(first, report_payload([SOLD]), last)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "summary_count_mismatch"


def test_category_totals_must_agree() -> None:
    usaha = wire_row(3, NOON - timedelta(hours=1), number=OTHER, category=TYPES[1])
    reader = FakeReader(
        {
            DAY: [
                (
                    summary_payload([SOLD, EARLIER]),
                    report_payload([SOLD, usaha]),
                    summary_payload([SOLD, EARLIER]),
                )
            ]
        }
    )
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "report_category_mismatch"


def test_zero_unit_row_is_rejected() -> None:
    zero = dict(SOLD, total=0)
    reader = FakeReader({DAY: [reads([zero, EARLIER])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "report_count_mismatch"


def test_same_count_substitution_holds_the_day() -> None:
    # Same totals and categories as the expected day, but the row in the sale
    # window belongs to someone else and the local sale is absent.
    stranger = wire_row(4, NOON + timedelta(seconds=15), number=OTHER, name="Other")
    reader = FakeReader({DAY: [reads([stranger, EARLIER])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "confirmed_missing"
    assert gate.results[DAY].rereads == 2
    assert reader.calls.count(("wait", 30)) == 2


def test_late_visibility_is_reread_until_it_appears() -> None:
    reader = FakeReader(
        {DAY: [reads([EARLIER]), reads([EARLIER]), reads([SOLD, EARLIER])]}
    )
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    result = gate.results[DAY]
    assert result.reason == "complete" and result.rereads == 2
    assert result.matched == (("event-1", rid(2)),)


def test_vanished_row_on_reread_is_unstable() -> None:
    reader = FakeReader({DAY: [reads([EARLIER]), reads([])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "unstable_reread"


def test_changed_row_on_reread_is_unstable() -> None:
    renamed = dict(EARLIER, name="Renamed")
    reader = FakeReader({DAY: [reads([EARLIER]), reads([renamed])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "unstable_reread"


def hundred(extra: int = 0) -> list[dict[str, object]]:
    return [
        wire_row(100 + n, NOON - timedelta(hours=5, seconds=n), number=OTHER)
        for n in range(ROW_LIMIT - 1 + extra)
    ]


def test_row_limit_is_the_daily_allocation_of_a_hundred() -> None:
    # Owner answer to Operator API Q24 (2026-12-06): 100 cylinders per day.
    assert ROW_LIMIT == 100


def test_a_day_with_exactly_the_allocation_is_accepted() -> None:
    rows = [SOLD, *hundred()]
    assert len(rows) == ROW_LIMIT
    reader = FakeReader({DAY: [reads(rows)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "complete"


def test_a_day_above_the_allocation_is_held_as_possible_truncation() -> None:
    rows = [SOLD, *hundred(extra=1)]
    assert len(rows) == ROW_LIMIT + 1
    reader = FakeReader({DAY: [reads(rows)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "possible_truncation"


def test_one_row_below_the_limit_is_accepted() -> None:
    rows = [SOLD, *hundred()][:-1]
    reader = FakeReader({DAY: [reads(rows)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "complete"


def test_above_limit_summary_with_a_truncated_report_is_held() -> None:
    rows = [SOLD, *hundred(extra=20)]
    first, _, last = reads(rows)
    reader = FakeReader({DAY: [(first, report_payload(rows[:ROW_LIMIT]), last)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "summary_count_mismatch"


@pytest.mark.parametrize(
    "extra",
    [
        {"meta": {"endCursor": False, "pageCursor": "p" * 94}},
        {"nextCursor": "abc"},
        {"page": 1},
        {"totalPages": 2},
        {"limit": 100},
    ],
)
def test_unfamiliar_cursor_shape_in_report_is_held(extra: dict[str, object]) -> None:
    first, _, last = reads([SOLD])
    reader = FakeReader({DAY: [(first, report_payload([SOLD], **extra), last)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "report_pagination_unverified"


def test_cursor_in_report_envelope_is_held() -> None:
    first, _, last = reads([SOLD])
    listing = report_payload([SOLD])
    listing["pagination"] = {"next": None}
    reader = FakeReader({DAY: [(first, listing, last)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "report_pagination_unverified"


def test_cursor_in_summary_is_held() -> None:
    first, listing, last = reads([SOLD])
    paged = json.loads(json.dumps(first))
    paged["data"]["pageCursor"] = "x"
    reader = FakeReader({DAY: [(paged, listing, last)]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "report_pagination_unverified"


def test_unexplained_row_inside_a_taskbot_window_is_surplus() -> None:
    stranger = wire_row(5, NOON + timedelta(seconds=3), number=OTHER, name="Other")
    reader = FakeReader({DAY: [reads([SOLD, stranger, EARLIER])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "unexplained_surplus"


def test_second_sale_of_same_customer_in_window_is_ambiguous() -> None:
    twin = wire_row(6, NOON + timedelta(seconds=16))
    reader = FakeReader({DAY: [reads([SOLD, twin])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "confirmed_attribution_ambiguous"


def test_row_before_the_sale_click_is_ambiguous() -> None:
    early = wire_row(7, NOON + timedelta(seconds=2))
    reader = FakeReader({DAY: [reads([early])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "confirmed_attribution_ambiguous"


def test_missing_local_history_holds_without_reading() -> None:
    reader = FakeReader({DAY: [reads([SOLD])]})
    gate = check_days(reader, [DAY], history(sale(), days=()), POLICY)
    assert gate.results[DAY].reason == "history_unknown"
    assert reader.calls == []


def test_paged_history_without_a_last_page_is_incomplete() -> None:
    pages = [HistoryPage((sale(),), last=False)]
    local = collect_history([DAY], pages)
    assert local.reason == "history_incomplete" and not local.days
    reader = FakeReader({DAY: [reads([SOLD])]})
    gate = check_days(reader, [DAY], local, POLICY)
    assert gate.results[DAY].reason == "history_incomplete"
    assert reader.calls == []


def test_paged_history_after_the_last_page_is_rejected() -> None:
    pages = [HistoryPage((), last=True), HistoryPage((sale(),), last=True)]
    assert collect_history([DAY], pages).reason == "history_paging_invalid"


def test_history_source_failure_is_unavailable() -> None:
    def pages() -> Iterator[HistoryPage]:
        yield HistoryPage((), last=False)
        raise OSError("db down")

    assert collect_history([DAY], pages()).reason == "history_unavailable"


def test_same_event_from_two_runs_is_counted_once() -> None:
    pages = [
        HistoryPage((sale(),), last=False),
        HistoryPage((sale(),), last=True),
    ]
    local = collect_history([DAY], pages)
    assert local.reason is None and len(local.sales) == 1
    gate = check_days(FakeReader({DAY: [reads([SOLD])]}), [DAY], local, POLICY)
    assert gate.results[DAY].reason == "complete"


def test_same_event_with_different_facts_is_a_history_conflict() -> None:
    pages = [
        HistoryPage((sale(),), last=False),
        HistoryPage((sale(seconds=40),), last=True),
    ]
    local = collect_history([DAY], pages)
    assert local.reason == "history_conflict"
    gate = check_days(FakeReader({DAY: [reads([SOLD])]}), [DAY], local, POLICY)
    assert gate.results[DAY].reason == "history_conflict"


def test_window_end_is_inclusive_to_the_nanosecond() -> None:
    end = NOON + timedelta(seconds=25)  # finished + skew
    at_end = wire_row(8, NOON, stamp="2026-12-03T12:00:25.000000000+07:00")
    reader = FakeReader({DAY: [reads([at_end])]})
    assert check_days(reader, [DAY], history(sale()), POLICY).results[DAY].complete
    beyond = wire_row(8, end, stamp="2026-12-03T12:00:25.000000001+07:00")
    reader = FakeReader({DAY: [reads([beyond])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "confirmed_missing"


def test_report_stamp_with_utc_offset_is_rejected() -> None:
    utc = wire_row(8, NOON, stamp="2026-12-03T05:00:15.000Z")
    reader = FakeReader({DAY: [reads([utc])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "invalid_timestamp"


MONTH_END = date(2026, 11, 30)
MONTH_START = date(2026, 12, 1)
# 23:59:58 WIB on 30 November, given in UTC as a machine clock would report it.
MIDNIGHT = datetime(2026, 11, 30, 16, 59, 58, tzinfo=UTC)


def midnight_sale(confirmed: bool = True) -> LocalSale:
    return sale(start=MIDNIGHT, seconds=4, confirmed=confirmed)


def test_attempt_across_wib_midnight_and_month_reads_both_days() -> None:
    row = wire_row(10, MIDNIGHT + timedelta(seconds=3))
    assert str(row["createdAt"]).startswith("2026-12-01T00:00:01")
    reader = FakeReader({MONTH_END: [reads([])], MONTH_START: [reads([row])]})
    local = history(midnight_sale(), days=(MONTH_END, MONTH_START))
    gate = check_days(reader, [MONTH_START], local, POLICY)
    assert {call[1] for call in reader.calls} == {MONTH_END, MONTH_START}
    assert gate.results[MONTH_START].matched == (("event-1", rid(10)),)
    assert gate.results[MONTH_END].complete
    assert gate.ready(midnight_sale())


def test_failure_on_either_side_of_midnight_holds_the_attempt() -> None:
    row = wire_row(10, MIDNIGHT + timedelta(seconds=3))
    reader = FakeReader(
        {MONTH_END: [reads([])], MONTH_START: [RekapError("session_lost")]}
    )
    local = history(midnight_sale(), days=(MONTH_END, MONTH_START))
    gate = check_days(reader, [MONTH_END], local, POLICY)
    assert gate.results[MONTH_START].reason == "session_lost"
    assert gate.results[MONTH_END].reason == "linked_day_held"
    assert gate.hold_reason(midnight_sale()) == "session_lost"
    reader = FakeReader(
        {MONTH_END: [RekapError("shop_throttled")], MONTH_START: [reads([row])]}
    )
    gate = check_days(reader, [MONTH_START], local, POLICY)
    assert gate.results[MONTH_START].reason == "linked_day_held"
    assert not gate.ready(midnight_sale())


def test_history_must_cover_both_sides_of_midnight() -> None:
    row = wire_row(10, MIDNIGHT + timedelta(seconds=3))
    reader = FakeReader({MONTH_END: [reads([])], MONTH_START: [reads([row])]})
    local = history(midnight_sale(), days=(MONTH_START,))
    gate = check_days(reader, [MONTH_START], local, POLICY)
    assert gate.results[MONTH_END].reason == "history_unknown"
    assert gate.results[MONTH_START].reason == "linked_day_held"


def test_detail_time_ending_in_z_is_wib_wall_time() -> None:
    day, stamp = wire_stamp("2026-12-01T00:00:01.000Z", detail=True)
    assert day == MONTH_START
    assert stamp == int(MIDNIGHT.timestamp() + 3) * 10**9


@pytest.mark.parametrize(
    "error,reason",
    [
        (RekapError("shop_throttled"), "shop_throttled"),
        (RekapError("session_lost"), "session_lost"),
        (RekapError("time_budget_exhausted"), "time_budget_exhausted"),
        (RekapError("expected_read_missing"), "expected_read_missing"),
        (TimeoutError("slow page"), "read_failed"),
    ],
)
def test_read_failures_hold_the_day(error: BaseException, reason: str) -> None:
    reader = FakeReader({DAY: [error]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == reason
    assert gate.results[DAY].rows == ()


def test_failure_on_reread_holds_the_day() -> None:
    reader = FakeReader({DAY: [reads([EARLIER]), RekapError("shop_throttled")]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "shop_throttled"


def test_unconfirmed_candidate_is_left_pending_for_settlement() -> None:
    pending = sale("event-2", confirmed=False)
    reader = FakeReader({DAY: [reads([SOLD, EARLIER])]})
    gate = check_days(reader, [DAY], history(pending), POLICY)
    result = gate.results[DAY]
    assert result.complete and result.matched == ()
    assert result.pending == (("event-2", rid(2)),)
    assert gate.ready(pending)


def test_unconfirmed_without_a_row_does_not_reread() -> None:
    pending = sale("event-2", confirmed=False)
    reader = FakeReader({DAY: [reads([EARLIER])]})
    gate = check_days(reader, [DAY], history(pending), POLICY)
    assert gate.results[DAY].complete and gate.results[DAY].pending == ()
    assert reader.calls == [("read", DAY)]


def test_row_claimed_by_two_attempts_is_an_overlap() -> None:
    first = sale("event-1")
    second = sale("event-2", start=NOON + timedelta(seconds=5), confirmed=False)
    reader = FakeReader({DAY: [reads([SOLD])]})
    gate = check_days(reader, [DAY], history(first, second), POLICY)
    assert gate.results[DAY].reason == "attribution_overlap"


@pytest.mark.parametrize(
    "local,reason",
    [
        (replace(sale(), pre_click=None), "attempt_boundary_unavailable"),
        (sale(seconds=400), "attempt_window_exceeded"),
        (sale(category="Unknown Type"), "unmapped_customer_type"),
        (sale(name="  "), "attempt_identity_unavailable"),
        (
            replace(sale(), started=NOON.replace(tzinfo=None)),
            "attempt_boundary_unavailable",
        ),
    ],
)
def test_untrusted_local_attempt_holds_its_day(local: LocalSale, reason: str) -> None:
    reader = FakeReader({DAY: [reads([SOLD])]})
    gate = check_days(reader, [DAY], history(local), POLICY)
    assert gate.results[DAY].reason == reason
    assert not gate.ready(local)


def test_invalid_number_has_no_mask() -> None:
    local = sale(number="12345")
    assert local.mask == ""
    gate = check_days(FakeReader({DAY: [reads([SOLD])]}), [DAY], history(local), POLICY)
    assert gate.results[DAY].reason == "attempt_identity_unavailable"


def test_attempt_on_an_unchecked_day_is_not_ready() -> None:
    gate = check_days(
        FakeReader({DAY: [reads([SOLD])]}), [DAY], history(sale()), POLICY
    )
    later = sale("event-9", start=NOON + timedelta(days=1))
    assert gate.hold_reason(later) == "day_not_checked"


def test_summary_is_aggregate_only() -> None:
    reader = FakeReader({DAY: [reads([SOLD, EARLIER])]})
    gate = check_days(
        reader,
        [DAY],
        history(
            sale(), sale("event-2", confirmed=False, start=NOON + timedelta(hours=1))
        ),
        POLICY,
    )
    text = json.dumps(gate.summary())
    assert gate.summary() == {
        "days": [
            {
                "day": "2026-12-03",
                "reason": "complete",
                "rekap_rows": 2,
                "matched": 1,
                "pending": 0,
                "outside": 1,
                "rereads": 0,
            }
        ]
    }
    for private in (
        NUMBER,
        NUMBER[-3:] + '"',
        "Synthetic",
        "Earlier",
        rid(2)[:20],
        "event-",
    ):
        assert private not in text


def test_policy_from_shadow_settings_uses_its_bounds() -> None:
    policy = DayPolicy.from_settings(
        Settings(skew=7, window_seconds=200, rereads=1, reread_seconds=9)
    )
    assert policy == DayPolicy(
        skew=7, window_seconds=200, rereads=1, reread_seconds=9, row_limit=ROW_LIMIT
    )


def test_check_only_reads() -> None:
    reader = FakeReader(
        {DAY: [reads([EARLIER]), reads([EARLIER]), reads([SOLD, EARLIER])]}
    )
    check_days(reader, [DAY], history(sale()), POLICY)
    assert {name for name, _ in reader.calls} == {"read", "wait"}


def test_browser_reader_exposes_the_stable_triple_it_validates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from src.business_workflow.operator_run import rekap_reader
    from src.business_workflow.operator_run.rekap_reader import BrowserReader

    page = SimpleNamespace(main_frame="main")
    reader = BrowserReader(page, "http://127.0.0.1:8123", Settings())  # type: ignore[arg-type]
    first, listing, last = reads([SOLD, EARLIER])
    calls: list[str] = []

    def opened(name: str, value: object) -> Callable[[date], object]:
        def call(day: date) -> object:
            assert day == DAY
            calls.append(name)
            return value

        return call

    report_reads = iter([first, last])

    def open_report(day: date) -> object:
        calls.append("report")
        return next(report_reads)

    monkeypatch.setattr(reader, "_open_report", open_report)
    monkeypatch.setattr(reader, "_open_recap", opened("recap", listing))
    assert reader.day_payloads(DAY) == (first, listing, last)
    assert calls == ["report", "recap", "report"]
    report_reads = iter([first, last])
    seen: list[tuple[object, object, object, date]] = []

    def validate(*args: object) -> list[str]:
        seen.append(args)  # type: ignore[arg-type]
        return ["rows"]

    monkeypatch.setattr(rekap_reader, "complete", validate)
    assert reader.snapshot(DAY) == ["rows"]
    assert seen == [(first, listing, last, DAY)]


@pytest.mark.parametrize(
    "number,name,category",
    [
        (OTHER, "Synthetic Shopper", TYPES[0]),
        (NUMBER, "Another Shopper", TYPES[0]),
        (NUMBER, "Synthetic Shopper", TYPES[1]),
    ],
)
def test_row_must_match_every_identity_part(
    number: str, name: str, category: str
) -> None:
    # Same window, but one identity part differs: it is not the local sale.
    when = NOON + timedelta(seconds=15)
    row = wire_row(11, when, number=number, name=name, category=category)
    reader = FakeReader({DAY: [reads([row])]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "confirmed_missing"
    assert gate.results[DAY].matched == ()


# RQ4 review follow-ups.


class WaitFailsReader(FakeReader):
    def __init__(self, days: dict[date, list[object]], error: BaseException) -> None:
        super().__init__(days)
        self.error = error

    def wait(self, seconds: int) -> None:
        super().wait(seconds)
        raise self.error


@pytest.mark.parametrize(
    "error,reason",
    [
        (RekapError("time_budget_exhausted"), "time_budget_exhausted"),
        (RekapError("shop_throttled"), "shop_throttled"),
        (TimeoutError("slow page"), "read_failed"),
    ],
)
def test_failed_wait_before_a_reread_holds_instead_of_raising(
    error: BaseException, reason: str
) -> None:
    other_day = DAY + timedelta(days=1)
    other = sale("event-2", start=NOON + timedelta(days=1))
    sold_later = wire_row(3, NOON + timedelta(days=1, seconds=15))
    reader = WaitFailsReader(
        {DAY: [reads([EARLIER])], other_day: [reads([sold_later])]}, error
    )
    local = history(sale(), other, days=(DAY, other_day))
    gate = check_days(reader, [DAY, other_day], local, POLICY)
    assert gate.results[DAY].reason == reason
    assert gate.results[DAY].rows == ()
    # The day that needed no reread keeps its result; the loop stops.
    assert gate.results[other_day].complete
    assert reader.calls.count(("wait", 30)) == 1
    assert reader.calls.count(("read", DAY)) == 1


def test_exactly_the_limit_passes_by_default_and_the_flag_can_hold_it() -> None:
    rows = [SOLD, *hundred()]
    assert len(rows) == ROW_LIMIT
    assert POLICY.hold_at_limit is False
    gate = check_days(FakeReader({DAY: [reads(rows)]}), [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "complete"
    # The parameter stays: a stricter policy holds a day at the limit as well.
    strict = replace(POLICY, hold_at_limit=True)
    gate = check_days(FakeReader({DAY: [reads(rows)]}), [DAY], history(sale()), strict)
    assert gate.results[DAY].reason == "possible_truncation"
    over = [SOLD, *hundred(extra=1)]
    for policy in (POLICY, strict):
        reader = FakeReader({DAY: [reads(over)]})
        gate = check_days(reader, [DAY], history(sale()), policy)
        assert gate.results[DAY].reason == "possible_truncation"


@pytest.mark.parametrize(
    "click",
    [NOON - timedelta(seconds=1), NOON + timedelta(seconds=21)],
    ids=["before-started", "after-finished"],
)
def test_pre_click_outside_the_attempt_is_untrusted(click: datetime) -> None:
    local = replace(sale(), pre_click=click)
    gate = check_days(FakeReader({DAY: [reads([SOLD])]}), [DAY], history(local), POLICY)
    assert gate.results[DAY].reason == "attempt_boundary_unavailable"


def _code_literals(path: str) -> set[str]:
    import ast
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / path).read_text(encoding="utf-8")
    codes: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else ""
            if name in {"RekapError", "DayHold"}:
                for arg in node.args[:1]:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        codes.add(arg.value)
        elif isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Attribute) and target.attr == "failure"
            for target in node.targets
        ):
            for value in ast.walk(node.value):
                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    codes.add(value.value)
        elif (
            path.endswith("rekap_day.py")
            and isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and re.fullmatch(r"[a-z]+(?:_[a-z]+)+", node.value)
        ):
            codes.add(node.value)
    return codes


def test_day_reason_codes_cover_every_code_the_check_can_emit() -> None:
    from src.business_workflow.operator_run.rekap_day import COMPLETE, DAY_REASON_CODES

    folder = "src/business_workflow/operator_run/"
    emitted = (_code_literals(folder + "rekap_day.py") - {"rekap_rows"}) | {COMPLETE}
    # The parser and the guarded reader raise inside the check.
    emitted |= _code_literals(folder + "rekap_matching.py")
    emitted |= _code_literals(folder + "rekap_reader.py")
    # Guard the scan itself.
    assert {
        "possible_truncation",
        "history_unknown",
        "linked_day_held",
        "unstable_summary",
        "shop_throttled",
        "read_failed",
    } <= emitted
    assert sorted(emitted - DAY_REASON_CODES) == []
    assert sorted(DAY_REASON_CODES - emitted) == []


def test_an_unlisted_reader_code_becomes_read_failed() -> None:
    reader = FakeReader({DAY: [RekapError("customer 3201 text")]})
    gate = check_days(reader, [DAY], history(sale()), POLICY)
    assert gate.results[DAY].reason == "read_failed"


def test_shadow_modules_never_import_the_day_check() -> None:
    import ast
    from pathlib import Path

    folder = Path(__file__).resolve().parents[2] / "src/business_workflow/operator_run"
    for name in (
        "rekap_shadow.py",
        "rekap_run.py",
        "rekap_matching.py",
        "rekap_reader.py",
        "account_runner.py",
    ):
        tree = ast.parse((folder / name).read_text(encoding="utf-8"))
        imported = {
            node.module or ""
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        } | {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        assert not any("rekap_day" in module for module in imported), name


AFTER = NOON + timedelta(minutes=5)


def clock_at(moment: datetime) -> Callable[[], datetime]:
    return lambda: moment


def test_fresh_day_complete_needs_a_complete_day_read_after_the_horizon() -> None:
    from src.business_workflow.operator_run.rekap_day import fresh_day_complete

    pending = sale("event-2", confirmed=False)
    reader = FakeReader({DAY: [reads([EARLIER])]})
    gate = check_days(reader, [DAY], history(pending), POLICY, clock=clock_at(AFTER))
    assert gate.checked_at == AFTER
    assert fresh_day_complete(gate, DAY, pending, not_before=AFTER)
    # Read before the caller's horizon: not fresh.
    assert not fresh_day_complete(
        gate, DAY, pending, not_before=AFTER + timedelta(seconds=1)
    )
    # A day the attempt does not touch answers nothing about it.
    assert not fresh_day_complete(
        gate, DAY + timedelta(days=1), pending, not_before=AFTER
    )


def test_fresh_day_is_not_complete_with_a_candidate_or_a_hold() -> None:
    from src.business_workflow.operator_run.rekap_day import fresh_day_complete

    pending = sale("event-2", confirmed=False)
    reader = FakeReader({DAY: [reads([SOLD, EARLIER])]})
    gate = check_days(reader, [DAY], history(pending), POLICY, clock=clock_at(AFTER))
    assert gate.results[DAY].complete and gate.results[DAY].pending
    assert not fresh_day_complete(gate, DAY, pending, not_before=AFTER)
    reader = FakeReader({DAY: [RekapError("session_lost")]})
    gate = check_days(reader, [DAY], history(pending), POLICY, clock=clock_at(AFTER))
    assert not fresh_day_complete(gate, DAY, pending, not_before=AFTER)


def test_fresh_day_needs_every_linked_day() -> None:
    from src.business_workflow.operator_run.rekap_day import fresh_day_complete

    pending = midnight_sale(confirmed=False)
    later = MIDNIGHT + timedelta(minutes=10)
    reader = FakeReader(
        {MONTH_END: [reads([])], MONTH_START: [RekapError("shop_throttled")]}
    )
    local = history(pending, days=(MONTH_END, MONTH_START))
    gate = check_days(reader, [MONTH_END], local, POLICY, clock=clock_at(later))
    assert not fresh_day_complete(gate, MONTH_END, pending, not_before=later)
    reader = FakeReader({MONTH_END: [reads([])], MONTH_START: [reads([])]})
    gate = check_days(reader, [MONTH_END], local, POLICY, clock=clock_at(later))
    assert fresh_day_complete(gate, MONTH_END, pending, not_before=later)
    assert fresh_day_complete(gate, MONTH_START, pending, not_before=later)


def test_fresh_day_rejects_a_naive_horizon() -> None:
    from src.business_workflow.operator_run.rekap_day import fresh_day_complete

    pending = sale("event-2", confirmed=False)
    gate = check_days(
        FakeReader({DAY: [reads([])]}),
        [DAY],
        history(pending),
        POLICY,
        clock=clock_at(AFTER),
    )
    assert not fresh_day_complete(
        gate, DAY, pending, not_before=AFTER.replace(tzinfo=None)
    )


def test_fresh_day_checks_every_touched_day_even_on_a_hand_built_gate() -> None:
    from src.business_workflow.operator_run.rekap_day import (
        DayGate,
        DayResult,
        fresh_day_complete,
    )

    pending = midnight_sale(confirmed=False)
    later = MIDNIGHT + timedelta(minutes=10)
    gate = DayGate(
        {
            MONTH_END: DayResult(MONTH_END, "complete"),
            MONTH_START: DayResult(MONTH_START, "shop_throttled"),
        },
        POLICY,
        later,
    )
    assert not fresh_day_complete(gate, MONTH_END, pending, not_before=later)
