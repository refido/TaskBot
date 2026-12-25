"""Prove one sale from a Rekap detail that goes on after its first page.

**Not connected to the shop.** Nobody has seen how the shop sends such a detail: not the
request for the next page, and not what its cursor fields mean (Rekap pilot Q11). This
module therefore knows no wire format and sends nothing. A `PageSource` would read and
decode the pages. Only the tests have one, for the dummy shop, so in a real run the sale
stays held as `detail_pagination_unverified`.

What is settled here is what decoded pages must prove, whatever their wire looks like:

- The shop stated the end of the list, and no page was empty.
- The list is the customer's day. Every row that the exact search found for the customer
  on that day has exactly one transaction, and no transaction is left over. The search is
  read separately, so a gap, a repeated page, another customer's sale, a cancelled one, or
  a list that moved while it was read all break this.
- No two transactions share an ID.

Whether the shop lists a customer's whole day in one detail is not known either. If it
lists anything else, the second rule fails and the sale stays held.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from src.business_workflow.operator_run.rekap_matching import (
    RekapError,
    RekapRow,
    obj,
    string,
    transaction_matches,
)


@dataclass(frozen=True)
class DetailPage:
    """One decoded page. `last` only when the shop itself stated that nothing follows."""

    transactions: tuple[object, ...]
    last: bool


# Yields the pages of one row's detail, in order, from the first response. A read that
# fails raises the reader's own error; the caller then discards the whole session.
PageSource = Callable[[object, RekapRow], Iterable[DetailPage]]


class PagesUnproven(RekapError):
    """The pages were read but prove no sale. A fixed code with no wire data."""


def sale_on_pages(
    pages: Iterable[DetailPage], row: RekapRow, found: Sequence[RekapRow]
) -> str:
    """The canonical transaction ID of `row`, or `PagesUnproven`.

    `found` is what the exact search returned for this customer on the row's day.
    """
    listed = _whole_list(pages, len(found))
    try:
        ids = [str(UUID(string(obj(entry).get("transactionId")))) for entry in listed]
        owners = {
            known.report_id: [
                transaction_id
                for transaction_id, entry in zip(ids, listed, strict=True)
                if transaction_matches(entry, known)
            ]
            for known in found
        }
    except ValueError:  # Also every RekapError of the shared checks.
        raise PagesUnproven("invalid_transaction") from None
    if len(set(ids)) != len(ids):
        raise PagesUnproven("repeated_transaction")
    explained = sorted(match for matches in owners.values() for match in matches)
    if (
        any(len(matches) != 1 for matches in owners.values())
        or explained != sorted(ids)
        or row not in found
    ):
        raise PagesUnproven("sales_differ")
    return owners[row.report_id][0]


def _whole_list(pages: Iterable[DetailPage], sales: int) -> list[object]:
    """Every transaction up to the stated end. More than `sales` is never read on."""
    listed: list[object] = []
    for page in pages:
        if not page.transactions:
            raise PagesUnproven("empty_page")
        listed.extend(page.transactions)
        if len(listed) > sales:
            raise PagesUnproven("more_sales_than_rows")
        if page.last:
            return listed
    raise PagesUnproven("no_stated_end")
