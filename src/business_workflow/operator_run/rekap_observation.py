"""Gather one held attempt's evidence from Rekap, for settlement.

Used by the reconcile command for a stopped run and by the run itself after its last
customer. Both read only through the guarded `BrowserReader`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID

from src.business_workflow.operator_run.rekap_detail_pages import (
    PageSource,
    PagesUnproven,
    sale_on_pages,
)
from src.business_workflow.operator_run.rekap_matching import (
    WIB,
    Attempt,
    RekapError,
    RekapRow,
    SaleNotSelectable,
    detail_matches,
    items,
    obj,
)

CustomerAttempts = Callable[[str, date], Sequence[Attempt]]


def canonical_id(payload: object) -> str | None:
    transactions = items(obj(obj(payload).get("data")).get("data"))
    value = obj(transactions[0]).get("transactionId") if transactions else None
    if not isinstance(value, str) or not value:
        return None
    try:
        return str(UUID(value))  # one spelling, so that one sale has one identity
    except ValueError:
        return value


def _before_click(sale: Any, rows: Sequence[RekapRow]) -> bool:
    # Stand-in sales without a click exist only in the command's tests.
    click = getattr(sale, "click", None)
    return click is not None and any(row.timestamp < click() for row in rows)


def _on_later_pages(
    source: PageSource | None,
    first: object,
    row: RekapRow,
    found: Sequence[RekapRow],
    day_rows: Sequence[RekapRow],
) -> str | None:
    """The ID of a sale whose detail goes on, or None while that is not proved.

    An error of the page reader propagates, as for every other read.
    """
    if source is None or any(known not in day_rows for known in found):
        return None
    try:
        return sale_on_pages(source(first, row), row, found)
    except PagesUnproven:
        return None


def _read_detail(
    p1: Any,
    reader: Any,
    row: RekapRow,
    matches: Callable[[object, RekapRow], bool],
    later_pages: Callable[[object], str | None],
) -> tuple[Any, str | None, str | None]:
    """What the detail says, the ID of a matching sale, and the reason of a hold.

    A sale that the page cannot select concerns only this sale. Any other error of the
    reader propagates.
    """
    try:
        payload = reader.detail(row.day, row)
    except SaleNotSelectable:
        return p1.Detail.UNAVAILABLE, None, None
    try:
        matched = matches(payload, row)
    except RekapError as exc:
        if str(exc) != "detail_pagination_unverified":
            return p1.Detail.UNAVAILABLE, None, None
        canonical = later_pages(payload)
        if canonical is None:
            return p1.Detail.UNAVAILABLE, None, str(exc)
        return p1.Detail.MATCH, canonical, None
    canonical = canonical_id(payload) if matched else None
    return p1.Detail.MATCH if canonical else p1.Detail.CONFLICT, canonical, None


def unavailable_observation(p1: Any) -> Any:
    """No usable evidence: P1 holds it, recording the report and batch hold."""
    return p1.Observation(
        p1.Search.UNAVAILABLE,
        p1.Detail.UNAVAILABLE,
        p1.Stock.UNKNOWN,
        p1.Receipt.ABSENT,
        day_safe=False,
    )


def gather_observation(
    p1: Any,
    p4: Any,
    reader: Any,
    sale: Any,
    number: str,
    gate: Any,
    policy: Any,
    clock: Callable[[], datetime],
    *,
    matches: Callable[[object, RekapRow], bool] = detail_matches,
    customer_attempts: CustomerAttempts | None = None,
    receipt_of: Callable[[str | None], Any] | None = None,
    detail_pages: PageSource | None = None,
) -> Any:
    """Build P1's `Observation` for one attempt whose days P4 found complete.

    The exact search runs on every WIB day the attempt touches. A candidate
    counts only if P4's `LocalSale.owns` places it in the attempt window with
    the attempt's identity, and only if the complete snapshot of its day holds
    the same row, unchanged. A row from before the sale click is someone else's sale to that
    customer, so it makes the search ambiguous, as in the Rekap check. Stock stays `Unknown` until the owner approves a rule.

    `customer_attempts` supplies the count rule's evidence; without it P1 holds.
    `receipt_of` compares the canonical ID of the detail with the receipts this
    run recorded; a stopped run has none, so its receipt is `Absent`. Reader
    errors propagate: the caller discards the whole session.

    `detail_pages` reads a detail beyond its first page. No caller passes one: the shop's
    later pages have never been seen (Rekap pilot Q11), so such a sale stays held.
    """
    days = sale.days(gate.policy)
    searched_at = clock()
    owned: list[RekapRow] = []
    found: dict[date, list[RekapRow]] = {}
    search = p1.Search.EMPTY
    for day in days:
        rows = found[day] = reader.search(day, number)
        try:
            owned.extend(row for row in rows if sale.owns(row, gate.policy))
        except RekapError:
            search = p1.Search.UNAVAILABLE
    detail = p1.Detail.NONE
    shop_row: RekapRow | None = None
    canonical: str | None = None
    detail_reason: str | None = None
    if search is p1.Search.UNAVAILABLE:
        detail = p1.Detail.UNAVAILABLE
    elif (
        len(owned) > 1
        or any(row not in gate.results[row.day].rows for row in owned)
        or _before_click(sale, owned)
    ):
        search = p1.Search.AMBIGUOUS
    elif owned:
        search = p1.Search.UNIQUE
        (row,) = owned
        detail, canonical, detail_reason = _read_detail(
            p1,
            reader,
            row,
            matches,
            lambda first: _on_later_pages(
                detail_pages, first, row, found[row.day], gate.results[row.day].rows
            ),
        )
        shop_row = row if canonical else None
    negative = None
    if search is p1.Search.EMPTY:
        rule = getattr(policy, "no_sale_rule", None)
        horizon = timedelta(seconds=rule.visibility_horizon_seconds if rule else 0)
        not_before = sale.finished + horizon
        negative = p1.NegativeChecks(
            seconds_since_attempt=(searched_at - sale.finished).total_seconds(),
            fresh_day_complete=all(
                p4.fresh_day_complete(gate, day, sale, not_before=not_before)
                for day in days
            ),
            exact_rechecks=1 if searched_at >= not_before else 0,
        )
    evidence: dict[str, Any] = {}
    if customer_attempts is not None and shop_row is not None:
        day = sale.started.astimezone(WIB).date()
        evidence["customer_day"] = p1.customer_day_from_attempts(
            customer_attempts(number, day),
            gate.results[day].rows,
            day=day,
            skew=gate.policy.skew,
            limit=gate.policy.window_seconds,
        )
    return p1.Observation(
        search,
        detail,
        p1.Stock.UNKNOWN,
        p1.Receipt.ABSENT if receipt_of is None else receipt_of(canonical),
        day_safe=gate.ready(sale),
        negative=negative,
        shop_row=shop_row,
        canonical_id=canonical,
        detail_reason=detail_reason,
        **evidence,
    )
