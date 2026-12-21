"""Synthetic Phase 1 routes exercised through the CLI."""

import json
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import cast
from urllib.parse import parse_qs, urlsplit

from loopback import HOST, LoopbackHTTPServer

CUSTOMERS = {
    "direct": "3573050101000100",
    "consent_nib": "3573050101000105",
    "type_nib": "3573050101000106",
    "both_nib": "3573050101000107",
    "both_update": "3573050101000108",
    "close": "3573050101000112",
    "unclear": "3573050101000003",
    "stock": "3573050101000005",
    "later": "3573050101000006",
}
STEPS: dict[str, tuple[str, ...]] = {
    "type_nib": ("type", "nib"),
    "consent_nib": ("consent", "nib"),
    "both_nib": ("type", "consent", "nib"),
    "both_update": ("type", "consent", "update"),
    "close": ("close",),
}
STOP_STATUSES = {
    "close": "skipped_need updated customer data",
    "unclear": "error",
    "stock": "skipped_out_of_stock",
}
PERSISTENCE_CASES = ("jsonl", "permanent", "db_once", "db_always")
CASES = (
    *(label for label in CUSTOMERS if label != "later"),
    "month",
    *PERSISTENCE_CASES,
)
OPERATOR = "operator_01"
EMAIL = "operator1@example.invalid"
PIN = "fixture-1"


def button(action: str, label: str) -> str:
    return f'<form action="/{action}" method="post"><button>{label}</button></form>'


HOME = (
    '<main id="__next"><div class="styles_wrapper__ASq0Q">'
    '<span class="mantine-Text-root">Fixture Operator</span></div>'
    "<span>100 Tabung</span>" + button("entry", "Catat Penjualan") + "</main>"
)
LOGIN = (
    '<form method="post" action="/home"><div class="mantine-TextInput-root">'
    '<label>Email</label><input name="email"></div><div class="mantine-TextInput-root">'
    '<label>PIN</label><input name="pin"></div><button>MASUK</button></form>'
)
ENTRY = (
    '<form method="post" action="/lookup"><input name="key" '
    'placeholder="Masukkan 16 digit NIK Pelanggan"><button>LANJUTKAN PENJUALAN</button></form>'
)
CARD = (
    '<section><div><h2>Informasi Pelanggan</h2></div><div class="mantine-Text-root">'
    '<div class="mantine-Text-root">Dummy Shopper</div>'
    '<div class="mantine-Text-root">Fixture</div></div></section>'
)
TRANSACTION = CARD + button("review", "CEK PESANAN")
MARKER = '<meta name="phase1-fixture" content="locally-submitted">'
# A completed sale lands on the shop's receipt route, as on the real shop
# (DEC-067, DEC-073). The transaction ID is synthetic.
SALE_RECEIPT_PATH = "/merchant/app/sale/struk"
RECEIPT_PAGE = (
    MARKER + "<h2>Dummy sale receipt</h2>" + button("home", "KEMBALI KE HALAMAN UTAMA")
)
UPDATE_CHOICES = (("Tgl", "1"), ("Bln", "Januari"), ("Thn", "2000"))


def queue(case: str) -> tuple[str, ...]:
    if case == "month" or case in PERSISTENCE_CASES:
        return ("direct",)
    return (case, "later") if case == "stock" else (case,)


def update_form() -> str:
    fields = "".join(
        f'<input role="searchbox" aria-label="{name}" name="{name}" '
        f"onclick=\"document.getElementById('{name}').hidden=false\">"
        f'<button type="button" hidden id="{name}" role="option" '
        f'onclick="this.previousElementSibling.value=this.textContent; this.hidden=true">'
        f"{value}</button>"
        for name, value in UPDATE_CHOICES
    )
    return (
        '<form action="/ask-update" method="post"><h1>Lengkapi Data Pelanggan di Toko</h1>'
        '<input data-testid="input-component" name="city">'
        + fields
        + '<button data-testid="btnSubmitUpdate">Simpan</button></form>'
    )


class DummyShop(LoopbackHTTPServer):
    def __init__(self, port: int, *, customers: dict[str, str] | None = None) -> None:
        super().__init__((HOST, port), Handler)
        self.requests: list[tuple[str, str]] = []
        self.customers = CUSTOMERS if customers is None else customers
        self.events: list[list[str]] = []
        self.receipts: list[list[str]] = []
        self.customer = ""
        self.position = 0
        # The synthetic transaction ID of the last sale's receipt route.
        self.receipt_id = ""
        # Optional: called with the customer's label at each lookup, before the page is
        # served. Settlement cases use it to change the database while a run is going.
        self.on_lookup: Callable[[str], None] | None = None

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def event(self, action: str) -> None:
        self.events.append([OPERATOR, action, self.customer])


class Handler(BaseHTTPRequestHandler):
    @property
    def shop(self) -> DummyShop:
        return cast(DummyShop, self.server)

    def log_message(self, format: str, *args: object) -> None:
        pass

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        self.shop.requests.append((self.command, self.path))
        return True

    def reply(
        self,
        body: bytes,
        content_type: str,
        *,
        login: bool = False,
        status: HTTPStatus = HTTPStatus.OK,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'unsafe-inline'; form-action 'self'; base-uri 'none'",
        )
        if login:
            self.send_header(
                "Set-Cookie", "phase1op=operator_01; Path=/; SameSite=Strict; HttpOnly"
            )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def page(self, html: str, *, login: bool = False) -> None:
        self.reply(
            (
                '<!doctype html><meta charset="utf-8"><title>Phase 1 dummy shop</title>'
                + html
            ).encode(),
            "text/html; charset=utf-8",
            login=login,
        )

    def logged_in(self) -> bool:
        return "phase1op=operator_01" in self.headers.get("Cookie", "").split("; ")

    def do_GET(self) -> None:
        if self.path == "/":
            self.page(HOME if self.logged_in() else LOGIN)
        elif self.path == "/ledger":
            ledger = {"events": self.shop.events, "receipts": self.shop.receipts}
            self.reply(json.dumps(ledger).encode(), "application/json")
        elif (
            self.logged_in()
            and self.shop.receipt_id
            and urlsplit(self.path).path == SALE_RECEIPT_PATH
            and parse_qs(urlsplit(self.path).query)
            == {"transactionId": [self.shop.receipt_id]}
        ):
            self.page(RECEIPT_PAGE)
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def see_other(self, location: str) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if self.path == "/home" and form == {"email": [EMAIL], "pin": [PIN]}:
            self.shop.event("login")
            self.page(HOME, login=True)
        elif not self.logged_in():
            self.send_error(HTTPStatus.FORBIDDEN)
        elif self.path == "/home":
            self.page(HOME)
        elif self.path == "/entry":
            self.page(ENTRY)
        elif self.path == "/lookup":
            self.lookup(form)
        elif self.path.startswith("/step-"):
            self.advance(form)
        elif (
            self.path in ("/edit", "/ask-update", "/saved")
            and self.pending() == "update"
        ):
            self.update(form)
        elif self.path == "/review" and self.can_submit():
            self.page(CARD + button("submit", "PROSES PENJUALAN"))
        elif self.path == "/submit" and self.can_submit():
            self.shop.event("submit")
            if self.shop.customer == "unclear":
                self.page(MARKER + "<p>Pending review</p>" + button("home", "KEMBALI"))
            else:
                self.shop.receipts.append([OPERATOR, self.shop.customer])
                self.shop.receipt_id = f"fixture-sale-{len(self.shop.receipts)}"
                self.see_other(
                    f"{SALE_RECEIPT_PATH}?transactionId={self.shop.receipt_id}"
                )
        else:
            self.send_error(HTTPStatus.CONFLICT)

    def lookup(self, form: dict[str, list[str]]) -> None:
        label = next(
            (
                key
                for key, nik in self.shop.customers.items()
                if form.get("key") == [nik]
            ),
            "",
        )
        if not label:
            self.send_error(HTTPStatus.BAD_REQUEST)
            return
        if self.shop.customer != label:
            self.shop.customer = label
            self.shop.position = 0
        self.shop.event("lookup")
        if self.shop.on_lookup is not None:
            self.shop.on_lookup(label)
        if label == "stock":
            self.page(
                CARD
                + '<div class="mantine-Text-root">Tidak dapat transaksi karena stok tabung kosong</div>'
                + button("home", "GANTI PELANGGAN")
                + button("review", "CEK PESANAN")
            )
        else:
            self.show_stage()

    def pending(self) -> str | None:
        steps = STEPS.get(self.shop.customer, ())
        return steps[self.shop.position] if self.shop.position < len(steps) else None

    def can_submit(self) -> bool:
        return (
            bool(self.shop.customer)
            and self.shop.customer not in {"close", "stock"}
            and self.pending() is None
        )

    def show_stage(self) -> None:
        stage = self.pending()
        if stage == "type":
            self.page(
                '<section role="dialog"><h2>Jenis Pelanggan</h2><form method="post" action="/step-type">'
                '<label><input type="radio" name="kind" value="Rumah Tangga">Rumah Tangga</label>'
                "<button>LANJUTKAN PENJUALAN</button></form></section>"
            )
        elif stage == "consent":
            self.page(
                "<h2>Pernyataan Persetujuan</h2>"
                + button("step-consent", "SELANJUTNYA")
            )
        elif stage in {"nib", "close"}:
            label = "Tutup" if stage == "close" else "Nanti saja, lanjut penjualan"
            self.page(
                '<section><div class="mantine-Text-root">Segera Lengkapi NIB</div>'
                + button(f"step-{stage}", label)
                + "</section>"
            )
        elif stage == "update":
            self.page(
                '<section role="dialog"><h2>Data Pelanggan belum lengkap</h2>'
                + button("edit", "Update Data Pelanggan")
                + "</section>"
            )
        else:
            self.page(TRANSACTION)

    def advance(self, form: dict[str, list[str]]) -> None:
        stage = self.path.removeprefix("/step-")
        if (
            stage not in {"type", "consent", "nib", "close"}
            or stage != self.pending()
            or (stage == "type" and form.get("kind") != ["Rumah Tangga"])
        ):
            self.send_error(HTTPStatus.CONFLICT)
            return
        self.shop.event(stage)
        self.shop.position += 1
        if stage == "close":
            self.page(ENTRY)
        else:
            self.show_stage()

    def update(self, form: dict[str, list[str]]) -> None:
        if self.path == "/edit":
            self.page(update_form())
        elif self.path == "/ask-update":
            if not form.get("city") or any(
                form.get(name) != [choice] for name, choice in UPDATE_CHOICES
            ):
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            self.page(
                '<section role="dialog">Pastikan semua data sudah sesuai'
                + button("saved", "YA, Perbarui DATA PELANGGAN")
                + "</section>"
            )
        else:
            self.shop.position += 1
            self.shop.event("saved")
            self.page(
                '<section role="dialog">Data Pelanggan berhasil diperbarui'
                + button("home", "KEMBALI KE HALAMAN UTAMA")
                + "</section>"
            )
