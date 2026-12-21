"""Day-total and history completeness check for Rekap settlement (package P4).

Settlement may act on an operator's WIB day only when the shop's Rekap for
that day is complete and every row is explained. This module reads each day
with a stable summary/report/summary triple, validates the totals, and
compares the rows with TaskBot's own sale history for the day:

- every confirmed local sale must own exactly one row inside its attempt
  window (a deficit is reread for late visibility, then held);
- a row inside an unconfirmed attempt's window with that customer's identity
  is left *pending* for the settlement engine (P1) to decide;
- any other row inside a TaskBot attempt window is unexplained surplus;
- rows outside every TaskBot window are explained as earlier or manual sales,
  which is only sound when the local history for the day is complete.

Any failure holds the day. A hold on either side of an attempt that spans
WIB midnight holds every day that attempt touches. The check only reads: its
reader contract has no method that can reach a sale control. It has no switch
of its own and runs only when the settlement or recovery switch calls it.
"""

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Protocol

from src.business_workflow.operator_run.rekap_matching import (
    CATEGORY_MAP,
    EPOCH,
    WIB,
    RekapError,
    RekapRow,
    complete,
    instant,
    masked,
    normal_name,
    obj,
)
from src.business_workflow.operator_run.rekap_shadow import Settings

# F536: both owner captures returned exactly 100 rows with a summary of 100.
# The owner answered Operator API Q24 (2026-12-06): each operator's daily
# allocation is 100 cylinders, so 100 rows is a sold-out day, not a cut page.
# More than 100 rows cannot be explained by the allocation and is held (F591).
ROW_LIMIT = 100
HOLD_AT_LIMIT = False
COMPLETE = "complete"
LINKED = "linked_day_held"
READ_FAILED = "read_failed"
# Every reason a DayResult can carry: the day check's own codes, and the codes
# the Rekap parser and the guarded reader raise inside it. Any other text
# becomes ``read_failed``, so no free text reaches a result.
DAY_REASON_CODES = frozenset(
    {
        COMPLETE,
        # Day check
        "attribution_overlap",
        "confirmed_attribution_ambiguous",
        "confirmed_missing",
        "day_not_checked",
        LINKED,
        "possible_truncation",
        READ_FAILED,
        "report_pagination_unverified",
        "unexplained_surplus",
        "unstable_reread",
        # Local history and attempts
        "attempt_boundary_unavailable",
        "attempt_identity_unavailable",
        "attempt_window_exceeded",
        "history_conflict",
        "history_incomplete",
        "history_paging_invalid",
        "history_unavailable",
        "history_unknown",
        "unmapped_customer_type",
        # Rekap parser (rekap_matching), including detail codes it can raise
        "detail_pagination_unverified",
        "duplicate_report_id",
        "duplicate_summary_category",
        "invalid_category",
        "invalid_mask",
        "invalid_quantity",
        "invalid_receipt",
        "invalid_report_id",
        "invalid_shape",
        "invalid_timestamp",
        "report_category_mismatch",
        "report_count_mismatch",
        "report_date_mismatch",
        "summary_category_mismatch",
        "summary_count_mismatch",
        "unstable_summary",
        "unsuccessful_response",
        # Guarded reader (rekap_reader)
        "expected_read_missing",
        "guarded_request_failed",
        "invalid_response_json",
        "navigation_control_missing",
        "read_http_error",
        "reader_tab_close_failed",
        "reader_tab_open_failed",
        "reader_tab_refused",
        "redirect_blocked",
        "request_budget_exhausted",
        "session_lost",
        "shop_throttled",
        "time_budget_exhausted",
        "unexpected_route",
        "unsafe_browser_context",
        "unsupported_origin",
    }
)
# A key that looks like paging means a response shape without a proven contract.
PAGING_KEY = re.compile(r"cursor|page|pagin|next|offset|limit|meta", re.IGNORECASE)


class DayHold(RekapError):
    """A day-check code that the shadow runner never emits.

    The shadow summary allow-lists only shadow reasons; settlement surfaces
    (P5) project day-check codes with their own allow-list.
    """


class DayReader(Protocol):
    """Read-only access to one WIB day; ``BrowserReader`` implements it."""

    def day_payloads(self, day: date) -> tuple[object, object, object]: ...
    def wait(self, seconds: int) -> None: ...


@dataclass(frozen=True)
class DayPolicy:
    skew: int
    window_seconds: int
    rereads: int
    reread_seconds: int
    row_limit: int = ROW_LIMIT
    # True holds a day with exactly ``row_limit`` rows; False holds only above it.
    hold_at_limit: bool = HOLD_AT_LIMIT

    @classmethod
    def from_settings(cls, settings: Settings) -> DayPolicy:
        """Start from the shadow bounds; the pilot validates them."""
        return cls(
            skew=settings.skew,
            window_seconds=settings.window_seconds,
            rereads=settings.rereads,
            reread_seconds=settings.reread_seconds,
        )


@dataclass(frozen=True)
class LocalSale:
    """One TaskBot attempt on the operator, from the trusted local history.

    ``confirmed`` sales must appear in Rekap. Unconfirmed attempts may or may
    not; their candidate rows are reported as pending. Only the masked number
    is kept.
    """

    event_id: str
    mask: str
    name: str
    category: str
    started: datetime
    pre_click: datetime | None
    finished: datetime
    confirmed: bool

    @classmethod
    def from_number(
        cls,
        *,
        event_id: str,
        number: str,
        name: str,
        category: str,
        started: datetime,
        pre_click: datetime | None,
        finished: datetime,
        confirmed: bool,
    ) -> LocalSale:
        return cls(
            event_id,
            masked(number) or "",
            name,
            category,
            started,
            pre_click,
            finished,
            confirmed,
        )

    def window(self, policy: DayPolicy) -> tuple[int, int]:
        """Return the attempt window in nanoseconds, or raise a fixed code."""
        start, click, end = self._instants()
        if not start <= click <= end:
            raise RekapError("attempt_boundary_unavailable")
        if end - start > policy.window_seconds * 10**9:
            raise RekapError("attempt_window_exceeded")
        if CATEGORY_MAP.get(normal_name(self.category)) is None:
            raise RekapError("unmapped_customer_type")
        if not normal_name(self.name) or not self.mask:
            raise RekapError("attempt_identity_unavailable")
        skew = policy.skew * 10**9
        return start - skew, end + skew

    def _instants(self) -> tuple[int, int, int]:
        if self.pre_click is None or any(
            moment.utcoffset() is None
            for moment in (self.started, self.pre_click, self.finished)
        ):
            raise RekapError("attempt_boundary_unavailable")
        return instant(self.started), instant(self.pre_click), instant(self.finished)

    def click(self) -> int:
        return self._instants()[1]

    def days(self, policy: DayPolicy) -> list[date]:
        """WIB days the attempt window touches; never the machine's local date."""
        try:
            start, end = self.window(policy)
        except RekapError:
            known = [
                moment.astimezone(WIB).date()
                for moment in (self.started, self.finished)
                if moment.utcoffset() is not None
            ]
            return sorted(set(known))
        return wib_days(start, end)

    def owns(self, row: RekapRow, policy: DayPolicy) -> bool:
        start, end = self.window(policy)
        return (
            row.mask == self.mask
            and row.name == normal_name(self.name)
            and row.category == CATEGORY_MAP.get(normal_name(self.category))
            and start <= row.timestamp <= end
        )


def wib_days(start: int, end: int) -> list[date]:
    first = _wib_date(start)
    last = _wib_date(end)
    return [first + timedelta(days=n) for n in range((last - first).days + 1)]


def _wib_date(nanoseconds: int) -> date:
    moment = EPOCH + timedelta(microseconds=nanoseconds // 1000)
    return moment.astimezone(WIB).date()


@dataclass(frozen=True)
class HistoryPage:
    """One page of local history; the source marks the final page ``last``."""

    sales: tuple[LocalSale, ...]
    last: bool


@dataclass(frozen=True)
class DayHistory:
    """Local sales for the operator, and the WIB days whose history is whole.

    The history source must return every TaskBot attempt whose window touches
    the requested days, across current and earlier runs.
    """

    days: frozenset[date]
    sales: tuple[LocalSale, ...]
    reason: str | None = None


def collect_history(days: Iterable[date], pages: Iterable[HistoryPage]) -> DayHistory:
    """Join paged history, deduplicating one event reported by several runs."""
    wanted = frozenset(days)
    by_event: dict[str, LocalSale] = {}
    finished = False
    try:
        for page in pages:
            if finished:
                return DayHistory(frozenset(), (), "history_paging_invalid")
            for sale in page.sales:
                known = by_event.setdefault(sale.event_id, sale)
                if known != sale:
                    return DayHistory(frozenset(), (), "history_conflict")
            finished = page.last
    except Exception:  # noqa: BLE001 - any source failure leaves history unknown.
        return DayHistory(frozenset(), (), "history_unavailable")
    if not finished:
        return DayHistory(frozenset(), (), "history_incomplete")
    return DayHistory(wanted, tuple(by_event.values()))


@dataclass(frozen=True)
class DayResult:
    day: date
    reason: str
    rows: tuple[RekapRow, ...] = ()
    matched: tuple[tuple[str, str], ...] = ()
    pending: tuple[tuple[str, str], ...] = ()
    outside: int = 0
    rereads: int = 0

    @property
    def complete(self) -> bool:
        return self.reason == COMPLETE


@dataclass(frozen=True)
class DayGate:
    """Per-day results; settlement may act only on attempts whose days all pass."""

    results: dict[date, DayResult]
    policy: DayPolicy = field(repr=False)
    # Taken before the first read: every result is at least this fresh.
    checked_at: datetime = field(default=EPOCH, repr=False)

    def hold_reason(self, sale: LocalSale) -> str | None:
        days = sale.days(self.policy)
        if not days or any(day not in self.results for day in days):
            return "day_not_checked"
        reasons = [
            self.results[day].reason for day in days if not self.results[day].complete
        ]
        if not reasons:
            return None
        root = [reason for reason in reasons if reason != LINKED]
        return root[0] if root else LINKED

    def ready(self, sale: LocalSale) -> bool:
        return self.hold_reason(sale) is None

    def summary(self) -> dict[str, object]:
        """Aggregate counts and fixed reason codes only, never row identity."""
        return {
            "days": [
                {
                    "day": day.isoformat(),
                    "reason": result.reason,
                    "rekap_rows": len(result.rows),
                    "matched": len(result.matched),
                    "pending": len(result.pending),
                    "outside": result.outside,
                    "rereads": result.rereads,
                }
                for day, result in sorted(self.results.items())
            ]
        }


def paging_unverified(*payloads: object) -> bool:
    for payload in payloads:
        envelope = obj(payload)
        body = envelope.get("data")
        keys = list(envelope) + (list(body) if isinstance(body, dict) else [])
        if any(PAGING_KEY.search(str(key)) for key in keys):
            return True
    return False


def failure_code(error: BaseException) -> str:
    """A fixed reason for a read failure, never free text."""
    code = str(error) if isinstance(error, RekapError) else READ_FAILED
    return code if code in DAY_REASON_CODES else READ_FAILED


def validated(
    payloads: tuple[object, object, object], day: date, policy: DayPolicy
) -> list[RekapRow]:
    if paging_unverified(*payloads):
        raise DayHold("report_pagination_unverified")
    rows = complete(*payloads, day)
    # complete() has already required sum(total) == sold == totalQuantity
    # with every row one unit, so the row count is the unit count.
    limit = policy.row_limit
    if len(rows) > limit or (policy.hold_at_limit and len(rows) == limit):
        raise DayHold("possible_truncation")
    return rows


class _Check:
    def __init__(
        self,
        reader: DayReader,
        history: DayHistory,
        policy: DayPolicy,
    ) -> None:
        self.reader = reader
        self.history = history
        self.policy = policy
        self.holds: dict[date, str] = {}
        self.rows: dict[date, list[RekapRow]] = {}
        self.rereads: dict[date, int] = {}

    def relevant(self, days: set[date]) -> list[LocalSale]:
        return [
            sale
            for sale in self.history.sales
            if days.intersection(sale.days(self.policy))
        ]

    def read(self, day: date) -> None:
        try:
            self.rows[day] = validated(self.reader.day_payloads(day), day, self.policy)
        except Exception as exc:  # noqa: BLE001 - every read failure holds the day.
            self.holds[day] = failure_code(exc)

    def reread(self, day: date) -> None:
        before = {row.report_id: row for row in self.rows[day]}
        self.read(day)
        if day in self.holds:
            del self.rows[day]
            return
        after = {row.report_id: row for row in self.rows[day]}
        if any(after.get(key) != row for key, row in before.items()):
            self.holds[day] = "unstable_reread"
            del self.rows[day]

    def run(self, requested: Iterable[date], checked_at: datetime) -> DayGate:
        days = set(requested)
        while True:
            sales = self.relevant(days)
            wider = days.union(*(sale.days(self.policy) for sale in sales))
            if wider == days:
                break
            days = wider

        for day in sorted(days):
            self.rereads[day] = 0
            if self.history.reason is not None:
                self.holds[day] = self.history.reason
            elif day not in self.history.days:
                self.holds[day] = "history_unknown"
        for sale in sales:
            try:
                sale.window(self.policy)
            except RekapError as exc:
                for day in sale.days(self.policy):
                    self.holds.setdefault(day, str(exc))
        for day in sorted(days):
            if day not in self.holds:
                self.read(day)

        matched, pending = self.attribute(sales)
        for check in range(self.policy.rereads):
            missing = {
                day
                for day, reason in self.verdicts(sales, matched, pending).items()
                if reason == "confirmed_missing"
            }
            if not missing:
                break
            try:
                self.reader.wait(self.policy.reread_seconds)
            except Exception as exc:  # noqa: BLE001 - a failed wait holds, never raises.
                for day in missing:
                    self.holds[day] = failure_code(exc)
                    self.rows.pop(day, None)
                break
            for day in sorted(missing):
                self.rereads[day] = check + 1
                self.reread(day)
            matched, pending = self.attribute(sales)

        self.holds.update(self.verdicts(sales, matched, pending))
        self.link(sales)
        return DayGate(
            {day: self.result(day, matched, pending) for day in sorted(days)},
            self.policy,
            checked_at,
        )

    def attribute(
        self, sales: list[LocalSale]
    ) -> tuple[dict[str, list[RekapRow]], dict[str, list[RekapRow]]]:
        """Candidate rows per confirmed and per unconfirmed event."""
        matched: dict[str, list[RekapRow]] = {}
        pending: dict[str, list[RekapRow]] = {}
        for sale in sales:
            try:
                sale.window(self.policy)
            except RekapError:
                continue
            if any(day in self.holds for day in sale.days(self.policy)):
                continue
            rows = [
                row
                for day in sale.days(self.policy)
                for row in self.rows.get(day, [])
                if sale.owns(row, self.policy)
            ]
            (matched if sale.confirmed else pending)[sale.event_id] = rows
        return matched, pending

    def verdicts(
        self,
        sales: list[LocalSale],
        matched: dict[str, list[RekapRow]],
        pending: dict[str, list[RekapRow]],
    ) -> dict[date, str]:
        found: dict[date, list[str]] = {}
        owners = Counter(
            row.report_id
            for rows in (*matched.values(), *pending.values())
            for row in rows
        )
        by_id = {sale.event_id: sale for sale in sales}
        for event_id, rows in matched.items():
            sale = by_id[event_id]
            if not rows:
                reason = "confirmed_missing"
            elif len(rows) != 1 or rows[0].timestamp < sale.click():
                reason = "confirmed_attribution_ambiguous"
            else:
                reason = ""
            if reason:
                for day in sale.days(self.policy):
                    found.setdefault(day, []).append(reason)
        windows = [
            (sale.window(self.policy), sale)
            for sale in sales
            if sale.event_id in matched or sale.event_id in pending
        ]
        for day, rows in self.rows.items():
            for row in rows:
                if owners[row.report_id] > 1:
                    found.setdefault(day, []).append("attribution_overlap")
                elif not owners[row.report_id] and any(
                    start <= row.timestamp <= end for (start, end), _ in windows
                ):
                    found.setdefault(day, []).append("unexplained_surplus")
        order = (
            "attribution_overlap",
            "confirmed_attribution_ambiguous",
            "confirmed_missing",
            "unexplained_surplus",
        )
        return {
            day: min(reasons, key=order.index)
            for day, reasons in found.items()
            if day not in self.holds
        }

    def link(self, sales: list[LocalSale]) -> None:
        """A hold on one side of a multi-day attempt holds the other side too."""
        changed = True
        while changed:
            changed = False
            for sale in sales:
                days = sale.days(self.policy)
                if any(day in self.holds for day in days):
                    for day in days:
                        if day not in self.holds:
                            self.holds[day] = LINKED
                            changed = True

    def result(
        self,
        day: date,
        matched: dict[str, list[RekapRow]],
        pending: dict[str, list[RekapRow]],
    ) -> DayResult:
        if day in self.holds:
            return DayResult(day, self.holds[day], rereads=self.rereads[day])
        rows = self.rows[day]
        ids = {row.report_id for row in rows}

        def pairs(source: dict[str, list[RekapRow]]) -> tuple[tuple[str, str], ...]:
            return tuple(
                sorted(
                    (event_id, row.report_id)
                    for event_id, candidates in source.items()
                    for row in candidates
                    if row.report_id in ids
                )
            )

        mine, waiting = pairs(matched), pairs(pending)
        owned = {report_id for _, report_id in (*mine, *waiting)}
        return DayResult(
            day,
            COMPLETE,
            tuple(rows),
            mine,
            waiting,
            sum(row.report_id not in owned for row in rows),
            self.rereads[day],
        )


def check_days(
    reader: DayReader,
    days: Sequence[date] | Iterable[date],
    history: DayHistory,
    policy: DayPolicy,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> DayGate:
    """Check each requested WIB day and every day linked to it by an attempt."""
    return _Check(reader, history, policy).run(days, clock())


def fresh_day_complete(
    gate: DayGate, day: date, sale: LocalSale, *, not_before: datetime
) -> bool:
    """Answer P1's ``NegativeChecks.fresh_day_complete`` for one attempt.

    True only if ``day`` is a WIB day the attempt touches, the check started
    at or after ``not_before`` (the caller's visibility horizon), every day
    the attempt touches is complete, and no row on those days is attributed
    to the attempt, confirmed or pending. A false answer keeps the negative
    rule unsatisfied; it never decides a sale.
    """
    if not_before.utcoffset() is None or gate.checked_at < not_before:
        return False
    days = sale.days(gate.policy)
    if day not in days or not gate.ready(sale):
        return False
    return not any(
        event_id == sale.event_id
        for touched in days
        for event_id, _ in (
            *gate.results[touched].matched,
            *gate.results[touched].pending,
        )
    )
