"""Synthetic Rekap ledger and UI, independent of TaskBot's reconciliation."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from time import monotonic
from uuid import uuid4

WIB = timezone(timedelta(hours=7))
TYPES = (
    "Rumah Tangga",
    "Usaha Mikro",
    "Petani Sasaran",
    "Nelayan Sasaran",
    "Pengecer",
    "Subpangkalan",
)
REPORT = "/general/v3/transactions/report"
SUMMARY = "/general/transactions/v1/summary"
DETAIL = "/general/v1/transactions"
SHOP_PATH = "/merchant/app/transaction-report"
CUSTOMER_PATH = "/merchant/app/transaction-detail"
# The page a real sale opens (F651): one `transactionId` query key.
SALE_RECEIPT_PATH = "/merchant/app/sale/struk"
PRODUCTS = "/general/products/v1/products/user"
PRODUCTS_SCRIPT_PATH = "/_next/static/rekap-products.js"
PRODUCTS_SCRIPT_TAG = f'<script defer src="{PRODUCTS_SCRIPT_PATH}"></script>'
PRODUCTS_SCRIPT = f"""
fetch('{PRODUCTS}').then(response => response.json()).catch(() => {{}}).finally(() => {{
  document.querySelector('#fixture-stock').hidden = false;
}});
"""
SCRIPT_PATH = "/_next/static/rekap-fixture.js"
REPORT_TILE = '<button type="button" id="report-tile"><img alt="icon-saleReport"> Laporan Penjualan</button>'
# The dashboard's own GET requests (F650). The real dashboard reads the profile,
# notifications, products and the manual-transaction status, and the report page
# one merchant record. Except MANUAL_STATUS, these paths are fixture-only stand-ins. The reader's
# dashboard shows the tile only after its reads succeed, and the report page shows
# the Rekap button only after the merchant read succeeds. Products stay on the
# operator's home page only, so the pilot's stock reads keep their meaning.
PROFILE = "/general/fixture/v1/profile"
NOTIFICATIONS = "/general/fixture/v1/notifications"
# The owner's capture saw this real path at the dashboard, report and recap
# stages. It sits under the detail data path, so it must stay a UI read.
MANUAL_STATUS = "/general/v1/transactions/manual/status"
MERCHANT = "/general/fixture/v1/merchant"
DASHBOARD_READS = (PROFILE, NOTIFICATIONS, MANUAL_STATUS)
GATED_TILE = REPORT_TILE.replace('id="report-tile"', 'id="report-tile" hidden')
DASHBOARD_SCRIPT_PATH = "/_next/static/rekap-dashboard.js"
DASHBOARD_SCRIPT_TAG = f'<script defer src="{DASHBOARD_SCRIPT_PATH}"></script>'
DASHBOARD_SCRIPT = (
    "Promise.all("
    + repr(list(DASHBOARD_READS))
    + ".map(path => fetch(path).then(response => {"
    " if (!response.ok) throw new Error('dashboard read'); return response.json(); })))"
    ".then(() => { document.querySelector('#report-tile').hidden = false; })"
    ".catch(() => {});"
)
SCRIPT_TAG = f'<script defer src="{SCRIPT_PATH}"></script>'
# Opens a same-origin WebSocket on every page load, as a live shop app might.
# The handshake path answers 404; only its arrival at the server matters.
SOCKET_PATH = "/rekap-socket"
SOCKET_SCRIPT_PATH = "/_next/static/rekap-socket.js"
SOCKET_SCRIPT_TAG = f'<script defer src="{SOCKET_SCRIPT_PATH}"></script>'
SOCKET_SCRIPT = (
    "try { new WebSocket(location.origin.replace(/^http/, 'ws') + "
    f"'{SOCKET_PATH}'); }} catch (error) {{}}"
)
CUSTOMER_NAME = "Synthetic Shopper"
# A sale page that keeps reading while it is open (F670). In pilot 2 the shadow
# started right after an out-of-stock customer, and the reader's dashboard goto
# failed. This stand-in polls one fixture-only path on several lanes, and the
# shop cuts every poll off: it closes the connection without an answer. So
# page GETs are always in flight when the goto starts, and each one that the
# reader lets through has a fetch that fails. Firefox's own cancellation of a
# GET on navigation does not make Playwright raise (see the RS2 note), so the
# cut-off connection stands in for the failed fetch.
SALE_PAGE_PATH = "/merchant/app/sale"
SALE_READ = "/general/fixture/v1/sale-status"
SALE_SCRIPT_PATH = "/_next/static/rekap-sale.js"
SALE_SCRIPT_TAG = f'<script defer src="{SALE_SCRIPT_PATH}"></script>'
SALE_SCRIPT = (
    "for (let lane = 0; lane < 4; lane++) {"
    " (function poll() {"
    f" fetch('{SALE_READ}').catch(() => {{}}).finally(() => setTimeout(poll, 5));"
    " })(); }"
)
STOCK_OUT_TEXT = "Tidak dapat transaksi karena stok tabung kosong"
# RS3 (DEC-074, F693): ways to make the reader's dashboard goto fail.
# "redirect": the dashboard document answers 302 to the report page.
# "interrupt_get" and "interrupt_post": once the operator has a sale, the home
# page starts its own navigation as soon as it is being left, so it interrupts
# the reader's goto. The GET goes to the report page, which the guard allows;
# the POST goes to the dashboard path, which the guard aborts without a code.
# "interrupt_report" is pilot 5: the reader's own document, on the report by
# then, starts a navigation outside the allow-list when it is being left.
# The shop's CSP allows only same-origin scripts, so the script is served.
DASHBOARD_GOTO_CASES = (
    "redirect",
    "interrupt_get",
    "interrupt_post",
    "interrupt_report",
    "signed_out",
    "login_redirect",
    "refused",
)
INTERRUPT_SCRIPT_PATH = "/_next/static/rekap-interrupt.js"
INTERRUPT_SCRIPT_TAG = f'<script defer src="{INTERRUPT_SCRIPT_PATH}"></script>'


def interrupt_script(case: str) -> str:
    action = (
        f"location.href = '{SHOP_PATH}';"
        if case == "interrupt_get"
        else "location.href = '/merchant/app/synthetic-other';"
        if case == "interrupt_report"
        else "const form = document.createElement('form');"
        " form.method = 'post'; form.action = '/merchant/app';"
        " document.body.append(form); form.submit();"
    )
    return (
        "addEventListener('beforeunload', () => {"
        f" setTimeout(() => {{ {action} }}, 20); }});"
    )


@dataclass(frozen=True)
class Sale:
    number: str
    name: str
    category: str
    when: datetime
    appears: float
    report_id: str
    transaction_id: str
    sequence: int

    @property
    def mask(self) -> str:
        return self.number[:3] + "X" * 10 + self.number[-3:]

    def report_row(self) -> dict[str, object]:
        # Simulate wire nanoseconds and the encoder's variable trailing zeros.
        fraction = (
            f"{self.when.microsecond:06}123"[: 7 + self.sequence % 3] + "0"
        ).rstrip("0")
        return {
            "customerReportId": self.report_id,
            "nationalityId": self.mask,
            "name": self.name,
            "categories": [self.category],
            "total": 1,
            "createdAt": self.when.strftime("%Y-%m-%dT%H:%M:%S") + f".{fraction}+07:00",
        }

    def transaction(self) -> dict[str, object]:
        epoch_ms = int(self.when.timestamp() * 1000)
        return {
            "transactionIdUnique": f"LPG{self.sequence:06}T{epoch_ms:013}",
            "quantity": 1,
            "createdAt": self.when.isoformat(timespec="milliseconds").replace(
                "+07:00", "Z"
            ),
            "date": self.when.strftime("%d %b %Y"),
            "time": self.when.strftime("%H:%M"),
            "totalPrice": 18000,
            "transactionId": self.transaction_id,
            "isCanceled": False,
            "nationalityId": self.mask,
            "sourceTypeId": 1,
            "channelInject": False,
            "customerCategory": self.category,
            "paymentType": "Tunai",
            "customerName": self.name,
        }


class RekapLedger:
    def __init__(
        self,
        *,
        lag: float = 0,
        outcome: str = "normal",
        paginated: bool = False,
        websocket: bool = False,
        products: str = "normal",
        broken_read: str | None = None,
        receipt_route: str = "struk",
        busy_sale_page: bool = False,
        dashboard_goto: str | None = None,
        rotating_ids: bool = False,
        sign_out: str | None = None,
        detail_page_size: int | None = None,
    ) -> None:
        assert dashboard_goto in (None, *DASHBOARD_GOTO_CASES)
        self.dashboard_goto = dashboard_goto
        # End the shop session at the first sale: "pending" answers the usual page
        # without a result, "login" answers the login page itself.
        assert sign_out in (None, "pending", "login")
        self.sign_out = sign_out
        # Dashboard documents that reached the server, and POSTs to its path.
        self.dashboard_documents = 0
        self.dashboard_posts = 0
        # Report-page documents that reached the server.
        self.report_documents = 0
        # "struk": a sale opens the sale receipt route (F651); "detail": the
        # customer-history receipt route with receipt=true (F535); "none": the
        # KEMBALI button shows on the sale route itself and the receipt route is
        # never opened, as after a puzzle retry in pilot 2 (F671).
        self.receipt_route = receipt_route
        # The out-of-stock customer lands on the polling sale page (F670).
        self.busy_sale_page = busy_sale_page
        # Sale-page GETs that reached the server.
        self.sale_reads = 0
        self.websocket = websocket
        # A dashboard or report-page GET path that answers 503 instead of data.
        self.broken_read = broken_read
        # Paths of dashboard and report-page GETs that reached the server.
        self.dashboard_reads: list[str] = []
        # Rekap data reads seen when each WebSocket handshake reached the server.
        self.socket_handshakes: list[int] = []
        self.lag = lag
        self.outcome = outcome
        self.paginated = paginated
        # List every sale of the customer on the requested days, newest first and this
        # many on a page. Invented like `paginated`: the shop's own later pages have
        # never been seen (Rekap pilot Q11).
        self.detail_page_size = detail_page_size
        # The cursor of every request for a later page that reached the shop.
        self.later_pages: list[str] = []
        # Give every report row a new `customerReportId` in each response, and answer
        # a detail read for any ID issued so far.
        self.rotating_ids = rotating_ids
        self.issued_ids: dict[str, str] = {}
        self.sales: dict[str, list[Sale]] = defaultdict(list)
        self.stock: dict[str, int] = defaultdict(lambda: 4321)
        self.products = products
        self.product_reads = 0
        self.requests: list[tuple[str, str, str]] = []
        self.forbidden = 0

    def add(
        self,
        operator: str,
        number: str,
        name: str = CUSTOMER_NAME,
        *,
        when: datetime | None = None,
        lag: float | None = None,
    ) -> Sale:
        sale = Sale(
            number,
            name,
            TYPES[0],
            when or datetime.now(WIB),
            monotonic() + (self.lag if lag is None else lag),
            (uuid4().hex * 3)[:88],
            str(uuid4()),
            1 + sum(map(len, self.sales.values())),
        )
        self.sales[operator].append(sale)
        return sale

    def _report_row(self, sale: Sale) -> dict[str, object]:
        row = sale.report_row()
        if self.rotating_ids:
            issued = (uuid4().hex * 3)[:88]
            self.issued_ids[issued] = sale.report_id
            row["customerReportId"] = issued
        return row

    def payload(
        self, operator: str, path: str, params: dict[str, list[str]]
    ) -> dict[str, object]:
        first = date.fromisoformat(params["startDate"][0])
        last = date.fromisoformat(params["endDate"][0])
        rows = sorted(
            (
                sale
                for sale in self.sales[operator]
                if sale.appears <= monotonic() and first <= sale.when.date() <= last
            ),
            key=lambda sale: sale.when,
            reverse=True,
        )
        self.requests.append(
            (operator, path, "search" if params.get("search", [""])[0] else "ordinary")
        )
        if path == REPORT:
            search = params["search"][0]
            if search:
                rows = [sale for sale in rows if sale.number == search]
            return {
                "success": True,
                "data": {
                    "summaryReport": {
                        "sold": len(rows),
                        "modal": 15000 * len(rows),
                        "profit": 3000 * len(rows),
                        "gross": 18000 * len(rows),
                    },
                    "customersReport": [self._report_row(sale) for sale in rows],
                },
            }
        if path == SUMMARY:
            categories = Counter(sale.category for sale in rows)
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
        requested = params["customerReportId"][0]
        requested = self.issued_ids.get(requested, requested)
        if "cursor" in params:
            self.later_pages.append(params["cursor"][0])
        if self.detail_page_size is not None:
            return self._detail_page(
                rows, requested, int(params.get("cursor", ["0"])[0])
            )
        by_id = [sale for sale in rows if sale.report_id == requested]
        transactions = [sale.transaction() for sale in by_id]
        # Synthetic pagination only. Neither the parameter nor cursor meaning has
        # been established in the shop. The production reader never uses it.
        second = params.get("cursor") == ["p" * 94]
        if self.paginated and transactions and second:
            transactions[0]["transactionId"] = str(uuid4())
        return {
            "data": {
                "data": transactions,
                "meta": {
                    "endCursor": bool(self.paginated and not second),
                    "pageCursor": "p" * 94,
                },
            }
        }

    def _detail_page(
        self, rows: list[Sale], requested: str, start: int
    ) -> dict[str, object]:
        numbers = {sale.number for sale in rows if sale.report_id == requested}
        listed = [sale for sale in rows if sale.number in numbers]
        end = start + (self.detail_page_size or 0)
        return {
            "data": {
                "data": [sale.transaction() for sale in listed[start:end]],
                "meta": {"endCursor": end < len(listed), "pageCursor": f"{end:094}"},
            }
        }


class CounterSaleLedger(RekapLedger):
    """The customer of every sale also buys at the counter, an hour apart on the same day.

    An hour is more than the longest attempt that TaskBot accepts (15 minutes), so no
    attempt owns the counter sale. Its time comes from the sale itself, so the start and
    the length of a test do not matter, and neither does midnight.
    """

    def add(
        self,
        operator: str,
        number: str,
        name: str = CUSTOMER_NAME,
        *,
        when: datetime | None = None,
        lag: float | None = None,
    ) -> Sale:
        sale = super().add(operator, number, name, when=when, lag=lag)
        counter = sale.when - timedelta(hours=1)
        if counter.date() != sale.when.date():
            counter = sale.when + timedelta(hours=1)
        super().add(operator, number, name, when=counter, lag=lag)
        return sale


SCRIPT = """
const report = '/merchant/app/transaction-report';
const detail = '/merchant/app/transaction-detail';
const summaryAPI = '/general/transactions/v1/summary';
const reportAPI = '/general/v3/transactions/report';
const detailAPI = '/general/v1/transactions';
const merchantAPI = '/general/fixture/v1/merchant';
const current = new Intl.DateTimeFormat('en-CA', {
  year:'numeric', month:'2-digit', day:'2-digit', timeZone:'Asia/Jakarta'
}).format(new Date());
let day = current;
const short = 'Jan Feb Mar Apr Mei Jun Jul Agu Sep Okt Nov Des'.split(' ');
const full = 'Januari Februari Maret April Mei Juni Juli Agustus September Oktober November Desember'.split(' ');
const mount = document.querySelector('#rekap-root');
let timer;
function read(path, extra={}) {
  const params = new URLSearchParams({startDate:day,endDate:day,...extra});
  return fetch(path + '?' + params, {headers:{Authorization:'Bearer synthetic-rekap-token'}}).then(r => r.json());
}
function range() {
  const [year, month, num] = day.split('-');
  const label = Number(num) + ' ' + short[Number(month)-1] + ' ' + year;
  return '<button id="range" type="button">' + label + ' – ' + label + '</button><div id="calendar"></div>';
}
function bindCalendar(onChange) {
  document.querySelector('#range').onclick = () => {
    const [year, month] = day.split('-');
    const label = full[Number(month)-1] + ' ' + year;
    const calendar = document.querySelector('#calendar');
    calendar.innerHTML = '<button type="button">' + label + '</button>';
    let chosen;
    for(let n=1;n<=new Date(Number(year),Number(month),0).getDate();n++) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = n + ' ' + label;
      button.onclick = () => {
        if(chosen === n) {
          day = year + '-' + month + '-' + String(n).padStart(2,'0');
          onChange();
        }
        chosen = n;
      };
      calendar.append(button);
    }
  };
}
function overview() {
  history.pushState({},'',report);
  mount.innerHTML = '<h1>Laporan Penjualan</h1>' + range() +
    '<button data-testid="btnSaleRecap" type="button" hidden>Rekap Penjualan</button>';
  bindCalendar(overview);
  const recapButton = document.querySelector('[data-testid=btnSaleRecap]');
  recapButton.onclick = recap;
  fetch(merchantAPI).then(r => { if (r.ok) recapButton.hidden = false; }).catch(() => {});
  read(summaryAPI).catch(() => {});
}
function rows(search='') {
  return read(reportAPI,{search,sort:'latest'}).then(x => {
    const target = document.querySelector('#results');
    if (!target) return;
    target.replaceChildren();
    for(const row of x.data.customersReport) {
      const wrapper = document.createElement('div');
      wrapper.dataset.testid = 'btnDetail' + row.customerReportId;
      wrapper.append(document.createTextNode(row.name + ' ' + row.nationalityId));
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = 'Detail';
      button.onclick = () => customer(row.customerReportId);
      wrapper.append(button);
      target.append(wrapper);
    }
  }).catch(() => {});
}
function recap() {
  history.pushState({},'',report + '?mode=saleRecap');
  mount.innerHTML = '<h1>Rekap Penjualan</h1>' + range() +
    '<button type="button" role="tab" aria-selected="false">RINCIAN PENJUALAN</button>' +
    '<button type="button" role="tab" aria-selected="true">JENIS PELANGGAN</button>' +
    '<input data-testid="searchbar-component"><div id="results"></div>';
  const [tab, types] = document.querySelectorAll('[role=tab]');
  tab.onclick = () => {
    // Deliberate synthetic query/fragment change reproduces the overly strict guard.
    history.pushState({},'',report + '?sort=latest#details');
    tab.ariaSelected = 'true';
    types.ariaSelected = 'false';
    rows();
  };
  bindCalendar(() => { recap(); document.querySelector('[role=tab]').click(); });
  document.querySelector('input').oninput = e => {
    clearTimeout(timer);
    const search = e.target.value;
    if (/^[0-9]{16}$/.test(search)) timer = setTimeout(() => rows(search), 40);
  };
  fetch('/rekap-forbidden', {method:'POST'}).catch(() => {});
}
function customer(id) {
  history.pushState({},'',detail);
  mount.innerHTML = '<h2>Identitas Pelanggan</h2><h2>Riwayat Transaksi</h2>';
  // Ask for the next page unasked, as the shop's own page might. The guard must stop it.
  const next = meta => meta.endCursor &&
    read(detailAPI,{customerReportId:id,cursor:meta.pageCursor}).then(x => next(x.data.meta));
  read(detailAPI,{customerReportId:id}).then(x => next(x.data.meta)).catch(() => {});
}
document.querySelector('#report-tile')?.addEventListener('click', overview);
if (location.pathname === report) overview();
"""
