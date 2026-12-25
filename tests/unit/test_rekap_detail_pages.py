"""One sale proved from a detail that spans several pages, whatever the shop's wire is.

The transactions and rows come from the synthetic ledger, which builds them independently
of TaskBot. How the pages reach TaskBot is invented (`tests/harness/detail_pages.py`).
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from datetime import timedelta
from itertools import islice
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from detail_pages import synthetic_pages
from rekap_fixture import RekapLedger
from settlement_run import NOW, OPERATOR, LedgerReader

from src.business_workflow.operator_run.rekap_detail_pages import (
    DetailPage,
    PagesUnproven,
    sale_on_pages,
)
from src.business_workflow.operator_run.rekap_matching import RekapError, RekapRow

CUSTOMER = "9999000000000001"
OTHER = "9999000000000002"
MINUTES = (0, 60, 120, 180, 240)

type Pages = list[DetailPage]


class Shop:
    """One customer's sales of one day, and the detail that the dummy shop shows of them."""

    def __init__(self, page_size: int, minutes: Iterable[int] = MINUTES) -> None:
        self.ledger = RekapLedger(detail_page_size=page_size)
        for minute in minutes:
            when = NOW - timedelta(minutes=minute)
            self.ledger.add(OPERATOR, CUSTOMER, when=when)
        self.reader = LedgerReader(self.ledger)
        self.day = NOW.date()

    @property
    def rows(self) -> list[RekapRow]:
        return self.reader.search(self.day, CUSTOMER)

    def pages(self, row: RekapRow) -> Iterator[DetailPage]:
        first = self.reader.detail(self.day, row)
        return iter(synthetic_pages(self.reader)(first, row))

    def transaction_of(self, row: RekapRow) -> str:
        (sale,) = (
            sale
            for sale in self.ledger.sales[OPERATOR]
            if sale.report_id == row.report_id
        )
        return sale.transaction_id


@pytest.mark.parametrize("page_size", [1, 2, 3, 5, 9])
@pytest.mark.parametrize("position", range(len(MINUTES)))
def test_a_sale_is_found_on_whichever_page_it_is(page_size: int, position: int) -> None:
    shop = Shop(page_size)
    row = shop.rows[position]
    assert sale_on_pages(shop.pages(row), row, shop.rows) == shop.transaction_of(row)
    # Every page was read, also the ones after the sale: only the whole list proves it.
    assert len(shop.ledger.later_pages) == (len(MINUTES) - 1) // page_size


def changed(pages: Pages, page: int, change: Callable[[list[Any]], object]) -> Pages:
    """The same pages with one page's transactions changed."""
    transactions = [dict(entry) for entry in pages[page].transactions]  # type: ignore[call-overload]  # the ledger's own transactions are dicts
    change(transactions)
    return [
        replace(known, transactions=tuple(transactions)) if index == page else known
        for index, known in enumerate(pages)
    ]


def field(name: str, value: object) -> Callable[[list[Any]], object]:
    return lambda transactions: transactions[0].update({name: value})


def with_foreign_sale(transactions: list[Any]) -> None:
    ledger = RekapLedger()
    transactions[0] = ledger.add(OPERATOR, OTHER, when=NOW).transaction()


BROKEN: dict[str, tuple[Callable[[Pages], Pages], str]] = {
    # The list does not come to an end that the shop stated.
    "no stated end": (lambda p: [*p[:-1], replace(p[-1], last=False)], "no_stated_end"),
    "no page at all": (lambda _: [], "no_stated_end"),
    "ends early": (lambda p: [p[0], replace(p[1], last=True)], "sales_differ"),
    # A page is empty, first, in between or last.
    "first page empty": (lambda p: [DetailPage((), last=False), *p], "empty_page"),
    "empty page between": (
        lambda p: [p[0], DetailPage((), last=False), *p[1:]],
        "empty_page",
    ),
    "last page empty": (
        lambda p: [*p[:-1], replace(p[-1], last=False), DetailPage((), last=True)],
        "empty_page",
    ),
    # A gap, or the list moved while it was read.
    "gap": (lambda p: [p[0], *p[2:]], "sales_differ"),
    "a page came twice": (lambda p: [p[0], p[1], *p[1:]], "more_sales_than_rows"),
    "a page came instead of another": (
        lambda p: [p[0], p[1], p[1], *p[3:]],
        "repeated_transaction",
    ),
    "a sale came again with another ID": (
        lambda p: [
            p[0],
            p[1],
            *changed([p[1]], 0, field("transactionId", str(uuid.uuid4()))),
            *p[3:],
        ],
        "sales_differ",
    ),
    "a new sale on top": (
        lambda p: [p[0], *p],
        "more_sales_than_rows",
    ),
    # What is listed is not this customer's day.
    "another customer": (lambda p: changed(p, 2, with_foreign_sale), "sales_differ"),
    "another name": (
        lambda p: changed(p, 2, field("customerName", "Someone Else")),
        "sales_differ",
    ),
    "another category": (
        lambda p: changed(p, 2, field("customerCategory", "Usaha Mikro")),
        "sales_differ",
    ),
    "a cancelled sale elsewhere": (
        lambda p: changed(p, 3, field("isCanceled", True)),
        "sales_differ",
    ),
    "this sale cancelled": (
        lambda p: changed(p, 1, field("isCanceled", True)),
        "sales_differ",
    ),
    "two units": (lambda p: changed(p, 1, field("quantity", 2)), "sales_differ"),
    # The shop contradicts itself or sends another shape.
    "one ID for two sales": (
        lambda p: changed(
            p,
            2,
            field("transactionId", p[1].transactions[0]["transactionId"]),  # type: ignore[index]  # the ledger's own transactions are dicts
        ),
        "repeated_transaction",
    ),
    "one ID spelled twice": (
        lambda p: changed(
            p,
            2,
            field(
                "transactionId",
                p[1].transactions[0]["transactionId"].upper(),  # type: ignore[index]  # the ledger's own transactions are dicts
            ),
        ),
        "repeated_transaction",
    ),
    "no receipt number": (
        lambda p: changed(p, 3, lambda t: t[0].pop("transactionIdUnique")),
        "invalid_transaction",
    ),
    "no transaction ID": (
        lambda p: changed(p, 3, field("transactionId", None)),
        "invalid_transaction",
    ),
    "not a transaction": (
        lambda p: [*p[:-1], replace(p[-1], transactions=("text",))],
        "invalid_transaction",
    ),
}


@pytest.mark.parametrize("case", BROKEN)
def test_pages_that_do_not_add_up_prove_nothing(case: str) -> None:
    shop = Shop(1)
    row = shop.rows[1]
    change, code = BROKEN[case]
    whole = list(shop.pages(row))
    # The unchanged pages prove the sale, so only the change can be the reason.
    assert sale_on_pages(whole, row, shop.rows) == shop.transaction_of(row)
    with pytest.raises(PagesUnproven) as refused:
        sale_on_pages(change(whole), row, shop.rows)
    assert str(refused.value) == code


def test_nothing_is_read_after_the_stated_end() -> None:
    shop = Shop(2)
    row = shop.rows[4]

    def and_more() -> Iterator[DetailPage]:
        yield from shop.pages(row)
        pytest.fail("a page after the end was asked for")

    assert sale_on_pages(and_more(), row, shop.rows) == shop.transaction_of(row)


def test_a_list_without_an_end_is_not_read_for_ever() -> None:
    """The search found the customer's rows, so more sales than rows is already wrong."""
    shop = Shop(1)
    row = shop.rows[0]
    page = replace(next(shop.pages(row)), last=False)
    read: list[int] = []

    def endless() -> Iterator[DetailPage]:
        while True:
            read.append(1)
            yield page

    with pytest.raises(PagesUnproven, match="more_sales_than_rows"):
        sale_on_pages(endless(), row, shop.rows)
    assert len(read) == len(MINUTES) + 1


def test_two_sales_that_cannot_be_told_apart_prove_nothing() -> None:
    """The detail and the row agree only within a second."""
    shop = Shop(1, minutes=(0, 60))
    shop.ledger.add(OPERATOR, CUSTOMER, when=NOW - timedelta(milliseconds=400))
    for row in shop.rows[:2]:
        with pytest.raises(PagesUnproven, match="sales_differ"):
            sale_on_pages(shop.pages(row), row, shop.rows)
    # The third sale is an hour older, but the list as a whole is not explained.
    with pytest.raises(PagesUnproven, match="sales_differ"):
        sale_on_pages(shop.pages(shop.rows[2]), shop.rows[2], shop.rows)


def test_one_listed_sale_never_proves_two_rows() -> None:
    """Two rows that look the same, and a list that ends too early: both rows match the
    one listed sale, and nothing says which of them it is."""
    shop = Shop(1, minutes=(0,))
    shop.ledger.add(OPERATOR, CUSTOMER, when=NOW - timedelta(milliseconds=400))
    for row in shop.rows:
        only = replace(next(shop.pages(row)), last=True)
        with pytest.raises(PagesUnproven, match="sales_differ"):
            sale_on_pages([only], row, shop.rows)


def test_a_row_that_the_search_did_not_find_is_not_proved() -> None:
    shop = Shop(1)
    row, *others = shop.rows
    with pytest.raises(PagesUnproven, match="more_sales_than_rows"):
        sale_on_pages(shop.pages(row), row, others)
    foreign = replace(row, report_id="z" * 88)
    with pytest.raises(PagesUnproven, match="sales_differ"):
        sale_on_pages(shop.pages(row), foreign, shop.rows)


@pytest.mark.parametrize("page", [1, 2, 4])
@pytest.mark.parametrize(
    "error",
    [RekapError("session_lost"), RekapError("request_budget_exhausted"), OSError()],
    ids=["session", "budget", "other"],
)
def test_an_error_on_a_later_page_is_the_readers_own(
    page: int, error: Exception
) -> None:
    """The caller discards the session. Nothing that was read before may decide."""
    shop = Shop(1)
    row = shop.rows[0]

    def failing() -> Iterator[DetailPage]:
        yield from islice(shop.pages(row), page)
        raise error

    with pytest.raises(type(error)) as raised:
        sale_on_pages(failing(), row, shop.rows)
    assert raised.value is error and not isinstance(raised.value, PagesUnproven)
