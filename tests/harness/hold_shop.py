"""The two-account shop with its Rekap, and a planned answer for some customers' first sale.

A sale that the shop took and a sale that it never took can look the same to TaskBot: the
page shows no result. `late` is the first kind; its Rekap row stays out until `publish`.
`seen` is also the first kind, with its Rekap row at once, so the run's own check can
settle it. `absent` is the second kind. Every other submit is an ordinary sale, also a second one for
a planned customer, so a repeated sale is a second row in the shop's own ledger.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import replace
from datetime import datetime
from http import HTTPStatus
from time import monotonic
from typing import Literal, cast
from urllib.parse import parse_qs, urlsplit

from rekap_fixture import DETAIL, SALE_RECEIPT_PATH, RekapLedger
from shop import CARD, MARKER, TRANSACTION, button
from worker_shop import OPERATORS, WorkerHandler, WorkerShop

type Answer = Literal["late", "seen", "absent"]
FIRST, SECOND = OPERATORS
# Label: the operator who may sell to this customer, and the synthetic number.
CUSTOMERS = {
    "seen": (FIRST, "3573050101000001"),
    "paged": (FIRST, "3573050101000002"),
    "late": (FIRST, "3573050101000003"),
    "absent": (FIRST, "3573050101000005"),
    "second": (FIRST, "3573050101000105"),
    "third": (FIRST, "3573050101000100"),
    "free": (SECOND, "3573050101000106"),
    "more": (SECOND, "3573050101000107"),
    "last": (SECOND, "3573050101000108"),
    "extra": (SECOND, "3573050101000112"),
}
LABELS = {number: label for label, (_, number) in CUSTOMERS.items()}
PENDING = MARKER + "<h2>Outcome pending</h2>"
NOT_YET = float("inf")


class HoldShop(WorkerShop):
    def __init__(self, port: int, planned: Mapping[str, Answer]) -> None:
        self.ledger = RekapLedger()
        super().__init__(port, rekap=self.ledger)
        self.RequestHandlerClass = HoldHandler
        self.planned = dict(planned)
        # Every request that reached the shop, by the operator who is signed in.
        self.requests: list[tuple[str, str, str]] = []
        # Optional: called while the shop still handles this customer's submit.
        self.on_submit: Callable[[str], object] | None = None
        # The customer of every Rekap detail that was asked for, and optional: called
        # before the shop answers it. The detail of a `paged` customer says that it goes
        # on after its first page.
        self.details: list[str] = []
        self.on_detail: Callable[[], object] | None = None
        self.paged: set[str] = set()

    def sales(self) -> list[str]:
        """What the shop really sold, in order, whether TaskBot could see it or not."""
        rows = [sale for sales in self.ledger.sales.values() for sale in sales]
        return [LABELS[s.number] for s in sorted(rows, key=lambda s: s.sequence)]

    def detail_of(self, path: str) -> str | None:
        """The customer whose Rekap detail this request asks for."""
        parsed = urlsplit(path)
        if parsed.path != DETAIL:
            return None
        report_id = parse_qs(parsed.query)["customerReportId"][0]
        rows = [sale for sales in self.ledger.sales.values() for sale in sales]
        return LABELS[next(s.number for s in rows if s.report_id == report_id)]

    def publish(self, label: str) -> datetime:
        """Show the customer's one late sale in Rekap; the time the owner reads there."""
        operator, number = CUSTOMERS[label]
        rows = self.ledger.sales[operator]
        (index,) = (i for i, sale in enumerate(rows) if sale.number == number)
        rows[index] = replace(rows[index], appears=monotonic())
        return rows[index].when


class HoldHandler(WorkerHandler):
    @property
    def shop(self) -> HoldShop:
        return cast(HoldShop, self.server)

    def note(self) -> str:
        operator = self.operator()
        self.shop.requests.append(
            (operator, self.command, urlsplit(self.path).path),
        )
        return operator

    def do_GET(self) -> None:
        self.note()
        if (label := self.shop.detail_of(self.path)) is not None:
            self.shop.details.append(label)
            self.shop.ledger.paginated = label in self.shop.paged
            if self.shop.on_detail is not None:
                self.shop.on_detail()
        with suppress(ConnectionError):  # The browser was killed while it waited.
            super().do_GET()

    def do_POST(self) -> None:
        operator = self.note()
        if not operator or self.path not in {"/lookup", "/review", "/submit"}:
            super().do_POST()
            return
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path == "/lookup":
            label = LABELS.get(form.get("key", [""])[0], "")
            if not label or CUSTOMERS[label][0] != operator:
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            self.shop.current[operator] = label
            self.shop.events.append([operator, "lookup", label])
            self.page(self.display_customer(TRANSACTION))
        elif not (label := self.shop.current.get(operator, "")):
            self.send_error(HTTPStatus.CONFLICT)
        elif self.path == "/review":
            self.page(
                self.display_customer(CARD) + button("submit", "PROSES PENJUALAN")
            )
        else:
            self.sell(operator, label)

    def sell(self, operator: str, label: str) -> None:
        shop = self.shop
        shop.events.append([operator, "submit", label])
        answer = shop.planned.pop(label, None)
        if shop.on_submit is not None:
            shop.on_submit(label)
        if answer == "absent":
            self.page(PENDING)
            return
        sale = shop.ledger.add(
            operator, CUSTOMERS[label][1], lag=NOT_YET if answer == "late" else 0
        )
        shop.ledger.stock[operator] -= 1
        if answer in ("late", "seen"):
            self.page(PENDING)
            return
        shop.receipts.append([operator, label])
        self.see_other(f"{SALE_RECEIPT_PATH}?transactionId={sale.transaction_id}")
