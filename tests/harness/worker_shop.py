"""Synthetic two-account shop with distinct cookies and per-account ledger state."""

import json
import socket
from collections.abc import Callable
from contextlib import suppress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from time import sleep
from typing import cast
from urllib.parse import parse_qs, urlsplit

from loopback import HOST, LoopbackHTTPServer
from rekap_fixture import (
    CUSTOMER_NAME,
    CUSTOMER_PATH,
    DASHBOARD_READS,
    DASHBOARD_SCRIPT,
    DASHBOARD_SCRIPT_PATH,
    DASHBOARD_SCRIPT_TAG,
    DETAIL,
    GATED_TILE,
    INTERRUPT_SCRIPT_PATH,
    INTERRUPT_SCRIPT_TAG,
    MERCHANT,
    PRODUCTS,
    PRODUCTS_SCRIPT,
    PRODUCTS_SCRIPT_PATH,
    PRODUCTS_SCRIPT_TAG,
    REPORT,
    REPORT_TILE,
    SALE_PAGE_PATH,
    SALE_READ,
    SALE_RECEIPT_PATH,
    SALE_SCRIPT,
    SALE_SCRIPT_PATH,
    SALE_SCRIPT_TAG,
    SCRIPT,
    SCRIPT_PATH,
    SCRIPT_TAG,
    SHOP_PATH,
    SOCKET_PATH,
    SOCKET_SCRIPT,
    SOCKET_SCRIPT_PATH,
    SOCKET_SCRIPT_TAG,
    STOCK_OUT_TEXT,
    SUMMARY,
    RekapLedger,
    interrupt_script,
)
from shop import CARD, ENTRY, HOME, LOGIN, MARKER, TRANSACTION, button

OPERATORS = ("operator_01", "operator_02")
QUEUES = (("3573050101000001", "3573050101000002"), ("3573050101000007",))
LABELS = {QUEUES[0][0]: "sale", QUEUES[0][1]: "quota", QUEUES[1][0]: "other"}
QUOTA = (
    CARD + '<div class="mantine-Text-root">'
    "Tidak dapat transaksi karena telah melebihi batas kewajaran pembelian LPG 3 kg bulan ini."
    "</div>" + button("home", "GANTI PELANGGAN") + button("review", "CEK PESANAN")
)
RECEIPT = (
    MARKER + "<h2>Dummy sale receipt</h2>" + button("home", "KEMBALI KE HALAMAN UTAMA")
)
# operator_01's out-of-stock customer, served only with RekapLedger(busy_sale_page=True).
STOCK_OUT = "3573050101000003"
STOCK_OUT_PAGE = (
    CARD
    + f'<div class="mantine-Text-root">{STOCK_OUT_TEXT}</div>'
    + button("home", "GANTI PELANGGAN")
    + button("review", "CEK PESANAN")
)


class WorkerShop(LoopbackHTTPServer):
    def __init__(self, port: int, *, rekap: RekapLedger | None = None) -> None:
        super().__init__((HOST, port), WorkerHandler)
        self.current: dict[str, str] = {}
        self.events: list[list[str]] = []
        self.receipts: list[list[str]] = []
        self.rekap = rekap
        # Without a Rekap ledger: the synthetic transaction ID of each
        # operator's last sale, served on the receipt route (DEC-073).
        self.receipt_ids: dict[str, str] = {}
        # Optional: called at each lookup before the page is served.
        self.on_lookup: Callable[[], object] | None = None

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class WorkerHandler(BaseHTTPRequestHandler):
    @property
    def shop(self) -> WorkerShop:
        return cast(WorkerShop, self.server)

    def log_message(self, format: str, *args: object) -> None:
        pass

    def operator(self) -> str:
        cookies = self.headers.get("Cookie", "").split("; ")
        return next((op for op in OPERATORS if f"phase1op={op}" in cookies), "")

    def reply(self, content: str, media: str, operator: str = "") -> None:
        body = content.encode()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", media)
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; form-action 'self'; base-uri 'none'",
        )
        if operator:
            self.send_header(
                "Set-Cookie", f"phase1op={operator}; Path=/; SameSite=Strict; HttpOnly"
            )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def signed_out_page(self, content: str) -> None:
        body = ('<!doctype html><meta charset="utf-8">' + content).encode()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Set-Cookie", "phase1op=; Path=/; Max-Age=0; HttpOnly")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def page(self, content: str, operator: str = "") -> None:
        self.reply(
            '<!doctype html><meta charset="utf-8"><title>Phase 1 dummy shop</title>'
            + content,
            "text/html; charset=utf-8",
            operator,
        )

    def do_GET(self) -> None:
        if self.path == "/":
            self.page(self.home() if self.operator() else LOGIN)
        elif self.path == "/ledger":
            self.reply(
                json.dumps(
                    {"events": self.shop.events, "receipts": self.shop.receipts}
                ),
                "application/json",
            )
        elif self.shop.rekap is not None and self.operator():
            self.rekap_get(self.shop.rekap)
        elif (
            self.operator()
            and urlsplit(self.path).path == SALE_RECEIPT_PATH
            and parse_qs(urlsplit(self.path).query)
            == {"transactionId": [self.shop.receipt_ids.get(self.operator(), "")]}
        ):
            self.page(RECEIPT)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def home(self) -> str:
        if self.shop.rekap is None:
            return HOME
        home = HOME.replace(
            "<span>100 Tabung", '<span id="fixture-stock" hidden>100 Tabung'
        )
        page = home + REPORT_TILE + self.rekap_root() + PRODUCTS_SCRIPT_TAG
        ledger = self.shop.rekap
        if (
            ledger.dashboard_goto in {"interrupt_get", "interrupt_post"}
            and ledger.sales[self.operator()]
        ):
            page += INTERRUPT_SCRIPT_TAG
        return page

    def dashboard(self) -> str:
        """The page the Rekap reader opens: its tile waits for the dashboard GETs."""
        home = HOME.replace(
            "<span>100 Tabung", '<span id="fixture-stock" hidden>100 Tabung'
        )
        page = home + GATED_TILE + self.rekap_root() + DASHBOARD_SCRIPT_TAG
        # The report opens inside this document, so it is what the reader leaves.
        if self.shop.rekap and self.shop.rekap.dashboard_goto == "interrupt_report":
            page += INTERRUPT_SCRIPT_TAG
        return page

    def rekap_root(self) -> str:
        socket = (
            SOCKET_SCRIPT_TAG if self.shop.rekap and self.shop.rekap.websocket else ""
        )
        return '<section id="rekap-root"></section>' + SCRIPT_TAG + socket

    def display_customer(self, content: str) -> str:
        if self.shop.rekap is None:
            return content
        return content.replace("Dummy Shopper", CUSTOMER_NAME).replace(
            ">Fixture</div>", ">Rumah Tangga</div>"
        )

    def rekap_get(self, ledger: RekapLedger) -> None:
        parsed = urlsplit(self.path)
        if parsed.path == "/merchant/app":
            ledger.dashboard_documents += 1
            if ledger.dashboard_goto == "redirect":
                self.redirect(HTTPStatus.FOUND, SHOP_PATH)
            elif ledger.dashboard_goto == "login_redirect":
                self.redirect(
                    HTTPStatus.FOUND, "/login?token=synthetic-redirect-secret"
                )
            elif ledger.dashboard_goto == "signed_out":
                self.page(LOGIN)
            elif ledger.dashboard_goto == "refused":
                self.send_error(HTTPStatus.NOT_FOUND)
            else:
                if (ledger.dashboard_goto or "").startswith("interrupt"):
                    # Real-shop latency: the leaving page navigates before this
                    # document answers.
                    sleep(0.3)
                self.page(self.dashboard())
        elif parsed.path == INTERRUPT_SCRIPT_PATH and ledger.dashboard_goto:
            self.reply(
                interrupt_script(ledger.dashboard_goto),
                "text/javascript; charset=utf-8",
            )
        elif parsed.path == SHOP_PATH:
            ledger.report_documents += 1
            self.page(self.rekap_root())
        elif parsed.path == SCRIPT_PATH:
            self.reply(SCRIPT, "text/javascript; charset=utf-8")
        elif parsed.path == PRODUCTS_SCRIPT_PATH:
            self.reply(PRODUCTS_SCRIPT, "text/javascript; charset=utf-8")
        elif parsed.path == DASHBOARD_SCRIPT_PATH:
            self.reply(DASHBOARD_SCRIPT, "text/javascript; charset=utf-8")
        elif parsed.path == PRODUCTS:
            self.products(ledger)
        elif parsed.path in {*DASHBOARD_READS, MERCHANT}:
            self.dashboard_read(ledger, parsed.path)
        elif parsed.path == SALE_PAGE_PATH:
            self.sale_page(ledger)
        elif parsed.path == SALE_SCRIPT_PATH and ledger.busy_sale_page:
            self.reply(SALE_SCRIPT, "text/javascript; charset=utf-8")
        elif parsed.path == SALE_READ and ledger.busy_sale_page:
            # Cut the read off: close the connection without an answer (F670).
            ledger.sale_reads += 1
            self.close_connection = True
            with suppress(OSError):
                self.connection.shutdown(socket.SHUT_RDWR)
        elif parsed.path == SALE_RECEIPT_PATH:
            query = parse_qs(parsed.query)
            if list(query) == ["transactionId"] and any(
                query["transactionId"] == [sale.transaction_id]
                for sale in ledger.sales[self.operator()]
            ):
                self.page(RECEIPT)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        elif parsed.path == CUSTOMER_PATH:
            query = parse_qs(parsed.query)
            if query.get("receipt") == ["true"] and any(
                query.get("transactionId") == [sale.transaction_id]
                for sale in ledger.sales[self.operator()]
            ):
                self.page(RECEIPT)
            else:
                self.send_error(HTTPStatus.NOT_FOUND)
        elif parsed.path == SOCKET_SCRIPT_PATH and ledger.websocket:
            self.reply(SOCKET_SCRIPT, "text/javascript; charset=utf-8")
        elif parsed.path == SOCKET_PATH and ledger.websocket:
            ledger.socket_handshakes.append(len(ledger.requests))
            self.send_error(HTTPStatus.NOT_FOUND)
        elif parsed.path in {SUMMARY, REPORT, DETAIL}:
            if ledger.outcome == "broken":
                self.send_error(HTTPStatus.SERVICE_UNAVAILABLE)
                return
            try:
                body = ledger.payload(
                    self.operator(),
                    parsed.path,
                    parse_qs(parsed.query, keep_blank_values=True),
                )
            except KeyError, ValueError:
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            self.reply(json.dumps(body), "application/json")
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def sale_page(self, ledger: RekapLedger) -> None:
        """The sale route: out of stock (F670), or a sale with no receipt (F671)."""
        current = self.shop.current.get(self.operator(), "")
        if current == "stock" and ledger.busy_sale_page:
            self.page(self.display_customer(STOCK_OUT_PAGE) + SALE_SCRIPT_TAG)
        elif current in {"sale", "other"} and ledger.receipt_route == "none":
            self.page(RECEIPT)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def see_other(self, location: str) -> None:
        self.redirect(HTTPStatus.SEE_OTHER, location)

    def redirect(self, status: HTTPStatus, location: str) -> None:
        self.send_response(status)
        self.send_header("Location", location)
        self.end_headers()

    def dashboard_read(self, ledger: RekapLedger, path: str) -> None:
        ledger.dashboard_reads.append(path)
        if path == ledger.broken_read:
            self.send_error(HTTPStatus.SERVICE_UNAVAILABLE)
            return
        self.reply(json.dumps({"data": {}}), "application/json")

    def products(self, ledger: RekapLedger) -> None:
        ledger.product_reads += 1
        if ledger.products == "http_error":
            self.send_error(HTTPStatus.SERVICE_UNAVAILABLE)
            return
        if ledger.products == "invalid_json":
            self.reply("{", "application/json")
            return
        data: dict[str, object] = {
            "irrelevantFlag": True,
            "irrelevantFraction": 1.5,
            "irrelevantText": "discard fixture text",
            "irrelevantNested": {"number": 10},
        }
        if ledger.products == "normal":
            data.update(
                syntheticStock=ledger.stock[self.operator()], syntheticCapacity=4321
            )
        self.reply(json.dumps({"data": data}), "application/json")

    def do_POST(self) -> None:
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        operator = self.operator()
        name = self.shop.current.get(operator, "")
        if self.path == "/home" and "email" in form:
            for index, op in enumerate(OPERATORS, 1):
                if form == {
                    "email": [f"operator{index}@example.invalid"],
                    "pin": [f"fixture-{index}"],
                }:
                    self.shop.events.append([op, "login", ""])
                    self.page(self.home(), op)
                    return
            self.send_error(HTTPStatus.FORBIDDEN)
        elif not operator:
            self.send_error(HTTPStatus.FORBIDDEN)
        elif self.path == "/home":
            self.page(self.home())
        elif self.path == "/entry":
            self.page(ENTRY)
        elif self.path == "/lookup":
            (nik,) = form.get("key", [""])
            ledger = self.shop.rekap
            if (
                nik == STOCK_OUT
                and operator == OPERATORS[0]
                and ledger is not None
                and ledger.busy_sale_page
            ):
                self.shop.current[operator] = "stock"
                self.shop.events.append([operator, "lookup", "stock"])
                self.see_other(SALE_PAGE_PATH)
                return
            if nik not in QUEUES[OPERATORS.index(operator)]:
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            name = LABELS[nik]
            self.shop.current[operator] = name
            self.shop.events.append([operator, "lookup", name])
            if self.shop.on_lookup is not None:
                self.shop.on_lookup()
            self.page(self.display_customer(QUOTA if name == "quota" else TRANSACTION))
        elif self.path == "/review" and name in {"sale", "other"}:
            self.page(
                self.display_customer(CARD) + button("submit", "PROSES PENJUALAN")
            )
        elif self.path == "/submit" and name in {"sale", "other"}:
            self.shop.events.append([operator, "submit", name])
            ledger = self.shop.rekap
            if ledger is not None:
                if ledger.outcome == "unconfirmed_absent":
                    self.page(MARKER + "<h2>Outcome pending</h2>")
                    return
                nik = next(nik for nik, label in LABELS.items() if label == name)
                sale = ledger.add(operator, nik)
                ledger.stock[operator] -= 1
                if ledger.sign_out is not None:
                    pending = MARKER + "<h2>Outcome pending</h2>"
                    self.signed_out_page(
                        LOGIN if ledger.sign_out == "login" else pending
                    )
                    ledger.sign_out = None
                    return
                if ledger.outcome == "unconfirmed_present":
                    self.page(MARKER + "<h2>Outcome pending</h2>")
                    return
            self.shop.receipts.append([operator, name])
            if ledger is None:
                receipt_id = f"fixture-sale-{len(self.shop.receipts)}"
                self.shop.receipt_ids[operator] = receipt_id
                self.see_other(f"{SALE_RECEIPT_PATH}?transactionId={receipt_id}")
            elif ledger.receipt_route == "none":
                self.see_other(SALE_PAGE_PATH)
            else:
                self.see_other(
                    f"{CUSTOMER_PATH}?receipt=true&transactionId={sale.transaction_id}"
                    if ledger.receipt_route == "detail"
                    else f"{SALE_RECEIPT_PATH}?transactionId={sale.transaction_id}"
                )
        elif self.path == "/merchant/app" and self.shop.rekap is not None:
            # Only an interrupting POST would come here; the guard aborts it.
            self.shop.rekap.dashboard_posts += 1
            self.send_error(HTTPStatus.CONFLICT)
        elif self.path == "/rekap-forbidden" and self.shop.rekap is not None:
            self.shop.rekap.forbidden += 1
            self.send_error(HTTPStatus.FORBIDDEN)
        else:
            self.send_error(HTTPStatus.CONFLICT)
