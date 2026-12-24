"""Rekap capture proof against an isolated, synthetic loopback merchant."""

import json
import socket
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler
from ipaddress import ip_address
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest

from scripts import rekap_capture, rekap_capture_browser
from scripts.rekap_capture import capture_operator
from scripts.rekap_capture_browser import Capture
from scripts.rekap_capture_privacy import WIB, epoch_counts
from src.shared.config import Config
from src.shared.settings import AccountSettings, AppSettings

NIK = "9876543210123456"
MASK = "987xxxxxxxxxx456"
NAME = "Synthetic Customer Zebra"
OPERATOR = "Synthetic Operator Marten"
EMAIL = "demo-capture@example.invalid"
PIN = "914682"
COOKIE = "synthetic-session-zinc"
TOKEN = "synthetic-token-elm"
DAY = date(2026, 12, 3)
EPOCH = int(datetime(2026, 12, 3, 9, 37, 14, tzinfo=WIB).timestamp() * 1000)
TX = f"LPG876543T{EPOCH}"
REPORT = "/merchant/app/transaction-report"
DETAIL = "/merchant/app/transaction-detail"
CUSTOMER_TEST_ID = "btnDetail" + "a4" * 48
SECOND_TEST_ID = "btnDetail" + "b5" * 48
CALENDAR = """
let displayed = '2 Nov 2025 – 2 Nov 2025';
let month = 'November', year = 2025, clicks = 0;
function calendar(view) {
    const panel = document.querySelector('#calendar');
    panel.innerHTML = {
        day: '<button onclick="calendar(\\'month\\')">' + month + ' ' + year + '</button>' +
             '<button onclick="pickDay()">3 ' + month + ' ' + year + '</button>',
        month: '<button onclick="calendar(\\'year\\')">' + year + '</button>' +
               '<button onclick="pickMonth()">Des</button>',
        year: '<button>2020 – 2029</button><button onclick="pickYear()">2026</button>',
    }[view];
    fetch('/test/echo?mode=' + view);
}
function pickYear() { year = 2026; calendar('month'); }
function pickMonth() { month = 'Desember'; calendar('day'); }
function pickDay() {
    fetch('/test/echo?mode=pick');
    if (++clicks === 2) {
        if (variant !== 'wrong-range') displayed = '03 Des 2026 – 03 Des 2026';
        document.querySelector('#range').textContent = displayed;
        document.querySelector('#calendar').replaceChildren();
    }
}
function dateRange() {
    clicks = 0;
    return '<p>Atur Rentang Waktu</p><button id="range" onclick="calendar(\\'day\\')">' +
        displayed + '</button><div id="calendar"></div>';
}
"""


@pytest.fixture
def merchant(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[str, list[tuple[str, str]]]]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "harness"))
    from loopback import HOST, LoopbackHTTPServer

    requests: list[tuple[str, str]] = []
    variant = getattr(request, "param", "")

    class ShopAPI(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            pass

        def reply(self, body: bytes = b"") -> None:
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Server-Timing", "localhost")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            requests.append(("API GET", self.path))
            parsed = urlsplit(self.path)
            if parsed.path != "/api/recap":
                self.reply(b'{"pageIndex": 1, "skip": 0, "take": 2}')
                return
            query = parse_qs(parsed.query)
            second = query.get("page") == ["2"]
            pages = (
                [second] if variant == "paginated" or "nik" in query else [False, True]
            )
            body = {
                "data": [
                    {
                        "name": NAME,
                        "nik": NIK,
                        "maskedNik": "876xxxxxxxxxx567" if later else MASK,
                        "transactionId": TX,
                        "createdAt": "2026-12-03T02:37:14Z",
                        "quantity": 2 if later else 1,
                    }
                    for later in pages
                ],
                "page": int(query.get("page", ["1"])[0]),
                "total": 3,
                "nextCursor": "synthetic-cursor-raven",
                NAME: {"label": "synthetic keyed value"},
            }
            self.reply(json.dumps(body).encode())

        def do_POST(self) -> None:
            requests.append(("API POST", self.path))
            self.reply()

    class Analytics(ShopAPI):
        def do_POST(self) -> None:
            requests.append(("ANALYTICS POST", self.path))
            self.reply()

    class IPv6Server(LoopbackHTTPServer):
        address_family = socket.AF_INET6

    class Shop(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            pass

        def send(
            self, body: str, content_type: str = "text/html; charset=utf-8"
        ) -> None:
            encoded = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Vary", "Accept-Encoding")
            self.end_headers()
            self.wfile.write(encoded)

        def do_POST(self) -> None:
            requests.append(("POST", self.path))
            if self.path == "/api/login":
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.send_header("Set-Cookie", f"session={COOKIE}; HttpOnly; Path=/")
                self.end_headers()
            else:
                self.send_error(405)

        def do_GET(self) -> None:
            parsed = urlsplit(self.path)
            requests.append(("GET", self.path))
            if parsed.path == "/merchant-login":
                self.send(f"""
                <div class="mantine-TextInput-root"><label>Nomor Ponsel atau Email<input></label></div>
                <div class="mantine-TextInput-root"><label>PIN<input type="password"></label></div>
                <button onclick="fetch('{api_url}/api/auth', {{method:'POST'}})
                  .then(() => fetch('/api/login', {{method:'POST', body:'dummy'}}))
                  .then(() => location.assign('/merchant/app'))">MASUK</button>
                """)
            elif parsed.path == "/merchant/app":
                self.send(f"""
                <main></main>
                <script>
                const report = {json.dumps(REPORT)}, detail = {json.dumps(DETAIL)};
                const variant = {json.dumps(variant)}, api = {json.dumps(api_url)};
                const analytics = {json.dumps(analytics_url)};
                const main = document.querySelector('main');
                function paint(html) {{ main.innerHTML = html; }}
                function go(url, render) {{ history.pushState(null, '', url); render(); }}
                function forbidden(name) {{ fetch('/test/echo?mode=' + name); }}
                const chevron = '<svg aria-hidden="true"><path d="M2 2l3 3-3 3"/></svg>';
                function tile(icon, label, action) {{
                  return `<button type="button" class="styles_root__fixture styles_green__fixture"
                    onclick="${{action}}"><div class="styles_leftSection__fixture">
                    <img alt="${{icon}}"><div class="mantine-Text-root">${{label}}</div></div>
                    <button type="button" class="styles_btnDetail__fixture">${{chevron}}</button></button>`;
                }}
                {CALENDAR}
                function dashboard() {{
                  paint(`<div id="__next"><div class="styles_wrapper__ASq0Q">
                    <p class="mantine-Text-root">{OPERATOR}</p></div></div>
                    <button onclick="forbidden('catat')">Catat Penjualan</button>
                    <button onclick="forbidden('catat-icon')"><img alt="icon-sale"> Catat Penjualan</button>
                    ${{tile('icon-xxx', 'Catat Penjualan', "forbidden('catat-nested')")}}
                    <button data-testid="btnLogout" onclick="forbidden('logout')">KELUAR</button>
                    ${{variant === 'missing-tile' ? `
                      <button aria-label="{NAME}" data-testid="{CUSTOMER_TEST_ID}"></button>
                      <div role="tab" aria-label="icon-types JENIS PELANGGAN">Jenis Pelanggan</div>
                      <div role="tab">{NAME}</div>
                      <button hidden>Profil Saya</button><div hidden data-testid="btnBack"></div>
                    ` : ''}}
                    ${{variant === 'missing-tile' ? '' :
                      tile('icon-saleReport', 'Laporan Penjualan', 'openReport()')}}`);
                  // Restore the client-rendered nesting after the HTML parser closes the outer button.
                  main.querySelectorAll('.styles_root__fixture').forEach(tile => {{
                    tile.append(tile.nextElementSibling);
                  }});
                  fetch(api + '/general/v1/users/profile').catch(() => {{}});
                  for (const endpoint of ['metrics', 'survey']) {{
                    fetch(analytics + '/' + endpoint, {{method: 'POST'}}).catch(() => {{}});
                  }}
                }}
                function openReport() {{
                  if (variant === 'stay-dashboard') return;
                  go(report, renderReport);
                }}
                function renderReport() {{
                  const recap = variant === 'missing-recap' ? '' :
                    `<div class="mantine-Paper-root mantine-Card-root" data-with-border="true"
                       data-testid="btnSaleRecap" onclick="openRecap()">
                       <img alt="icon-unduh-logbook"><div>Rekap Penjualan</div>
                       <button type="button" class="styles_btnDetail__fixture">${{chevron}}</button>
                       </div>`;
                  paint(`<h1>Laporan Penjualan</h1>${{dateRange()}}
                    <section><p>Total Tabung LPG 3 Kg Terjual</p><strong>3 <span>Tabung</span></strong></section>
                    <button data-testid="btnBack" onclick="go('/merchant/app', dashboard)">Kembali</button>
                    ${{recap}}`);
                }}
                function openRecap() {{
                  displayed = '2 Nov 2025 – 2 Nov 2025';
                  month = 'November';
                  year = 2025;
                  go(report + '?mode=saleRecap', renderRecap);
                }}
                function list(params='page=1') {{
                  return fetch(api + '/api/recap?' + params).then(x => x.json());
                }}
                function row(data) {{
                  const first = data.maskedNik === '{MASK}';
                  const open = first ? "go(detail + '?id=customer', customer)" : "forbidden('later-customer')";
                  const button = `<button type="button" class="styles_btnDetail__fixture styles_cusBtnDetail__fixture"
                    onclick="${{open}}">${{chevron}}</button>`;
                  const buttons = first && variant === 'ambiguous-customer' ? button + button : button;
                  const testId = first ? '{CUSTOMER_TEST_ID}' : '{SECOND_TEST_ID}';
                  return `<div><div style="min-height: 100px" data-state="open"
                    class="styles_listTransactionRoot__fixture" data-testid="${{testId}}">
                    <img alt=""><div>${{data.name}}</div><div>${{data.maskedNik}}</div>${{buttons}}
                    <span class="mantine-Badge-root">1 Jenis Pelanggan</span>
                    <div>${{data.quantity}} Tabung LPG 3 Kg</div></div></div>
                    <div class="mantine-Divider-root" role="separator"></div>`;
                }}
                function renderRecap() {{
                  paint(`<h1>Rekap Penjualan</h1>${{dateRange()}}
                    <button data-testid="btnBack" onclick="go(report, renderReport)">Kembali</button>
                    <button type="button" role="tab" aria-selected="true" onclick="showRows()">
                      RINCIAN PENJUALAN</button>
                    <button type="button" role="tab" aria-selected="false" onclick="showTypes()">
                      JENIS PELANGGAN</button>
                    <h5>Penjualan</h5><span>Pelanggan</span>
                    <input type="text" data-testid="searchbar-component" inputmode="numeric"
                      maxlength="16" placeholder="Cari data berdasarkan NIK">
                    <button type="button" data-testid="">${{chevron}}</button>
                    <div id="results" class="mantine-Paper-root"
                      style="height: 65px; overflow-y: scroll"></div>`);
                  const results = document.querySelector('#results');
                  showRows();
                  fetch('/api/required-post', {{method: 'POST'}}).catch(() => {{}});
                  fetch(api + '/api/blocked-post', {{method: 'POST'}}).catch(() => {{}});
                  fetch('/api/customer-type?pageIndex=1&skip=0&take=2', {{
                    headers: {{Authorization: 'Bearer {TOKEN}'}}
                  }}).catch(() => {{}});
                  fetch('/api/redirect').catch(() => {{}});
                  if (variant === 'paginated') results.addEventListener('scroll', () => {{
                    if (results.dataset.loaded === 'false' && results.scrollTop > 0) {{
                      results.dataset.loaded = 'true';
                      list('page=2').then(x => results.insertAdjacentHTML('beforeend', row(x.data[0])));
                    }}
                  }});
                  document.querySelector('input').addEventListener('input', e => {{
                    if (/^[0-9]{{16}}$/.test(e.target.value)) {{
                      if (variant === 'address') {{
                        history.pushState(null, '', '?mode=saleRecap&search=' + e.target.value);
                        document.title = e.target.value;
                      }}
                      list('nik=' + e.target.value).then(x => results.innerHTML = row(x.data[0]));
                    }}
                  }});
                }}
                function selectTab(index) {{
                  document.querySelectorAll('[role=tab]').forEach(
                    (tab, i) => tab.setAttribute('aria-selected', i === index));
                  const results = document.querySelector('#results');
                  results.replaceChildren();
                  return results;
                }}
                function showRows() {{
                  const results = selectTab(0);
                  if (variant === 'blocked-list') {{
                    fetch('/api/list-required-post', {{method: 'POST', body: '{{"page":1}}'}})
                      .then(x => x.json()).then(x => results.innerHTML = row(x.data[0])).catch(() => {{}});
                    return;
                  }}
                  list().then(x => {{
                    results.innerHTML = `<div hidden data-testid="btnDetailHidden">
                      <button type="button" onclick="forbidden('hidden-customer')">Hidden</button></div>`
                      + x.data.map(row).join('');
                    results.dataset.loaded = 'false';
                  }});
                }}
                function showTypes() {{ selectTab(1); fetch('/api/customer-type'); }}
                function customer() {{
                  const stamp = '<span><span>03 Des 2026</span> · <span>09:37</span></span>';
                  const open = '<button type="button" onclick="openTransaction()">' + stamp +
                    '<span> Data Penjualan</span></button>';
                  const extra = '<button type="button" onclick="forbidden(&quot;extra-history&quot;)">Detail</button>';
                  const actions = variant === 'missing-history-button' ? stamp :
                    variant === 'ambiguous-history-button' ? open + extra + extra : open;
                  const row = variant === 'ambiguous-history-button' ? 'div' : 'article';
                  const later = actions === open ? '' :
                    '<article><span>02 Des 2026 · 09:37</span>' +
                    '<button type="button" onclick="forbidden(&quot;later-history&quot;)">Detail</button></article>';
                  const identity = [
                    ['Nama Pelanggan', '{NAME}'], ['NIK', '{MASK}'],
                    ['Pelanggan Terdaftar sebagai', 'Rumah Tangga'],
                    ['Rentang Waktu Pembelian', displayed], ['Total Pembelian Tabung', '1']
                  ].flat().map(text => `<div class="mantine-Text-root">${{text}}</div>`).join('');
                  paint(`<h6>Identitas Pelanggan</h6>${{identity}}<h2>Riwayat Transaksi</h2>
                    <button data-testid="backBtn" onclick="go(report + '?mode=saleRecap', renderRecap)">Kembali</button>
                    <button type="button">Semua Jenis Pelanggan</button>
                    <${{row}}><span>1 Tabung LPG 3 Kg</span><span>{TX}</span><span>Rp18.000 · Tunai</span>
                    ${{actions}}</${{row}}>${{later}}`);
                }}
                function openTransaction() {{
                  if (variant === 'unknown-document') {{
                    location.assign('/merchant/app/receipt-document');
                    return;
                  }}
                  if (variant === 'unknown-detail') {{
                    go('/merchant/app/receipt', transaction);
                    history.replaceState(null, '', detail + '?id=transaction');
                    return;
                  }}
                  go(detail + '?id=transaction', transaction);
                }}
                function transaction() {{
                  // The real receipt view has no back control. Its only exit returns home.
                  const home = variant === 'home-elsewhere' ? "go('/merchant/app/catat', dashboard)" :
                    "go('/merchant/app', dashboard)";
                  paint(`<h1>Data Penjualan</h1><p data-state="open" class="{NIK}" aria-label="{NAME}">{TX}</p>
                    <button type="button">KIRIM STRUK KE PELANGGAN</button>
                    <button type="button" onclick="${{home}}">KEMBALI KE HALAMAN UTAMA</button>`);
                }}
                dashboard();
                </script>
                """)
            elif parsed.path == "/api/customer-type":
                self.send('{"pageIndex": 1, "skip": 0, "take": 2}', "application/json")
            elif parsed.path == "/test/echo":
                self.send("{}", "application/json")
            elif parsed.path == "/api/redirect":
                self.send_response(302)
                self.send_header("Location", "/merchant/app/catat")
                self.end_headers()
            else:
                self.send_error(404)

    with (
        LoopbackHTTPServer((HOST, 0), Shop) as server,
        LoopbackHTTPServer((HOST, 0), ShopAPI) as api,
        IPv6Server(("::1", 0), Analytics) as analytics,
    ):
        handlers = (server, api, analytics)
        assert all(handler.server_port != 8765 for handler in handlers)
        addresses = {
            info[4][0] for info in socket.getaddrinfo("localhost", api.server_port)
        }
        assert "127.0.0.1" in addresses and all(
            ip_address(addr).is_loopback for addr in addresses
        )
        api_url = f"http://localhost:{api.server_port}"
        analytics_url = f"http://[::1]:{analytics.server_port}"
        threads = [
            Thread(target=handler.serve_forever, daemon=True) for handler in handlers
        ]
        for thread in threads:
            thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/merchant-login", requests
        finally:
            for handler in handlers:
                handler.shutdown()
            for thread in threads:
                thread.join()


@pytest.fixture
def captured(
    merchant: tuple[str, list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> tuple[Capture, list[tuple[str, str]]]:
    origin, requests = merchant
    monkeypatch.setattr(
        rekap_capture, "getpass", lambda prompt: NIK if "hidden" in prompt else ""
    )
    # The CLI requires HTTPS. This test invokes the same capture pipeline with a
    # loopback-only config and replaces only the terminal's hidden-input provider.
    config = Config(AppSettings(origin, (AccountSettings(EMAIL, PIN, ()),)))
    # The default suite also uses pytest-playwright, whose session-scoped
    # synchronous Playwright loop stays active on the test runner's thread.
    with ThreadPoolExecutor(max_workers=1) as worker:
        capture = worker.submit(
            capture_operator,
            config,
            getattr(request, "param", DAY),
            search=rekap_capture.hidden_nik,
        ).result()
    return capture, requests


def test_capture_navigation_network_dom_measurements_and_hidden_search(
    captured: tuple[Capture, list[tuple[str, str]]], tmp_path: Path
) -> None:
    capture, received = captured
    payload, hits = capture.serialize()
    assert hits == dict.fromkeys(hits, 0)
    assert capture.publish(tmp_path / "capture") == hits
    assert (tmp_path / "capture" / "capture.json").read_text(
        encoding="utf-8"
    ) == payload
    assert (tmp_path / "capture" / "README.txt").is_file()
    result = json.loads(payload)
    assert result["stage"] == "complete"
    assert result["incomplete"] is False
    assert [path for method, path in received if method == "POST"] == ["/api/login"]
    assert [path for method, path in received if method == "API POST"] == ["/api/auth"]
    assert result["stopped_reason"] == "none"
    assert capture.summary()["stopped_reason"] == "none"
    assert result["other_hosts"]["third_party_host_count"] == 2
    # Returning home renders the dashboard again, which repeats its two analytics POSTs.
    assert result["other_hosts"]["third_party_aborted_count"] == 6
    assert set(result["other_hosts"]["third_party"]) == {"localhost", "::1"}
    assert not any(method == "ANALYTICS POST" for method, _ in received)
    assert any(
        method == "API GET" and path == "/general/v1/users/profile"
        for method, path in received
    )
    assert any(
        entry["host"] == "localhost"
        and entry["path"] == "/general/v1/users/profile"
        and entry["stage"] == "dashboard"
        and entry["status"] == 200
        and entry["body_schema"]["type"] == "object"
        for entry in result["network"]
    )
    assert not any(path.startswith((REPORT, DETAIL)) for _, path in received)
    assert not any(
        pathname in path
        for _, path in received
        for pathname in ("/catat", "mode=catat", "mode=logout", "mode=return-home")
    )
    calendar_clicks = [
        path.split("=")[-1] for _, path in received if path.startswith("/test/echo")
    ]
    # Check multiplicity, as the loopback threads can complete adjacent GETs out of order.
    # Reopening the recap from home resets its range, so the search range is picked again.
    assert sorted(calendar_clicks) == sorted(
        ["day", "month", "year", "month", "day", "pick", "pick"] * 3
    )
    assert result["rejected_redirects"] == 2
    assert {
        (entry["host"], entry["path"], entry["stage"], entry["next_stage_failed"])
        for entry in result["blocked_non_get"]
    } == {
        ("127.0.0.1", "/api/required-post", stage, False)
        for stage in ("recap", "return_to_recap")
    }
    assert {
        (entry["host"], entry["path"], entry["next_stage_failed"])
        for entry in result["blocked_third_party"]
    } == {
        ("localhost", "/api/blocked-post", False),
        ("::1", "/metrics", False),
        ("::1", "/survey", False),
    }
    blocked = [
        entry
        for entry in result["network"]
        if entry["method"] == "POST" and entry["stage"] != "login"
    ]
    assert blocked and all(
        entry["failed"] and entry["status"] is None for entry in blocked
    )
    login = [entry for entry in result["network"] if entry["stage"] == "login"]
    assert {entry["host"] for entry in login} == {"localhost", "127.0.0.1"}
    assert all(
        entry["status"] == 200
        and set(entry) == {"stage", "host", "path", "method", "status"}
        for entry in login
    )
    pagination = [
        entry
        for entry in result["network"]
        if entry.get("query_pagination_hints") == ["pageIndex", "skip", "take"]
    ]
    assert len(pagination) == 2
    assert all(
        entry["status"] == 200
        and entry["response_pagination_hints"] == ["pageIndex", "skip", "take"]
        and entry["body_schema"]["type"] == "object"
        and {"authorization", "cookie"} <= set(entry["request_header_names"])
        for entry in pagination
    )
    pages = result["pages"]
    assert any(entry["stage"] == "jenis_pelanggan" for entry in pages)
    assert all(
        entry["page_load_ms"] >= 0
        for entry in pages
        if entry.get("page_load_ms") is not None
    )
    measurements = result["measurements"]
    assert measurements["summary_total_tabung"] == 3
    assert measurements["recap_rows_after_scroll"] == 2
    assert measurements["recap_tabung_after_scroll"] == 3
    assert measurements["recap_rows_with_tabung"] == 2
    assert measurements["summary_range_matches_list"] is True
    assert measurements["epoch"] == dict.fromkeys(
        ("unique_ids", "comparable", "in_selected_range", "same_wib_minute", "both"), 1
    )
    assert result["scrolls"][0]["before"] == result["scrolls"][0]["after"] == 2
    assert result["scrolls"][0]["request_indices"] == []
    search = measurements["search"]
    assert search["result_rows"] == 1
    searched = [result["network"][index] for index in search["request_indices"]]
    assert len(searched) == 1
    entry = searched[0]
    assert entry["query_keys"] == ["nik"]
    assert entry["response_pagination_hints"] == ["nextCursor", "page", "total"]
    assert entry["status"] == 200
    assert entry["host"] == "localhost" and entry["stage"] == "search"
    assert "content-type" in entry["response_header_names"]
    assert "<text:13>" in entry["response_header_names"]  # Server-Timing
    for token in (
        "<digits:16>",
        "<txid LPG d6 T d13>",
        "<masked-nik>",
        "<datetime-iso>",
    ):
        assert token in json.dumps(entry["body_schema"])
    assert "Atur Rentang Waktu" in payload
    assert "btnSaleRecap" in payload and "searchbar-component" in payload
    assert "btnDetail<opaque:96>" in payload
    assert CUSTOMER_TEST_ID not in payload
    assert '"value": "open"' in payload
    assert '"name": "aria-label"' in payload
    for raw in (
        NIK,
        MASK,
        NAME,
        TX,
        OPERATOR,
        EMAIL,
        PIN,
        COOKIE,
        TOKEN,
        SECOND_TEST_ID,
    ):
        assert raw not in payload


@pytest.mark.parametrize("merchant", ["paginated"], indirect=True)
@pytest.mark.parametrize("captured", [None], indirect=True)
def test_capture_measures_rows_loaded_on_scroll(
    captured: tuple[Capture, list[tuple[str, str]]],
) -> None:
    capture, _ = captured
    payload, hits = capture.serialize()
    assert not any(hits.values())
    result = json.loads(payload)
    assert result["stage"] == "complete"
    scroll = result["scrolls"][0]
    assert (scroll["before"], scroll["after"]) == (1, 2)
    assert [
        result["network"][ix]["query_keys"] for ix in scroll["request_indices"]
    ] == [["page"]]


@pytest.mark.parametrize("merchant", ["ambiguous-customer"], indirect=True)
@pytest.mark.parametrize("captured", [None], indirect=True)
def test_capture_stops_when_first_visible_customer_row_has_two_buttons(
    captured: tuple[Capture, list[tuple[str, str]]],
) -> None:
    capture, received = captured
    payload, hits = capture.serialize()
    assert not any(hits.values())
    result = json.loads(payload)
    assert result["stage"] == "customer_detail"
    assert result["stopped_reason"] == "selector_not_found"
    assert result["failed_selector"] == "customer_row"
    assert result["visible_controls"]["test_ids"] == ["btnBack", "searchbar-component"]
    assert CUSTOMER_TEST_ID not in payload and SECOND_TEST_ID not in payload
    assert not any(path.startswith("/test/echo") for _, path in received)


@pytest.mark.parametrize("merchant", ["blocked-list", "unknown-detail"], indirect=True)
def test_capture_stops_before_search_on_blocked_list_or_unknown_route(
    captured: tuple[Capture, list[tuple[str, str]]],
) -> None:
    capture, received = captured
    payload, hits = capture.serialize()
    assert hits == dict.fromkeys(hits, 0)
    result = json.loads(payload)
    assert result["incomplete"]
    assert "search" not in result["measurements"]
    assert not any("nik=" in path for _, path in received)
    if result["stage"] == "rincian_penjualan":
        assert result["stopped_reason"] == "expected_page_not_reached"
        assert capture.summary()["stopped_reason"] == "expected_page_not_reached"
        assert result["possible_blocked_load_dependency"]
        assert "recap_list" in result["possible_dependency_stages"]
        assert result["measurements"]["recap_rows_after_scroll"] == 0
        assert [path for method, path in received if method == "API POST"] == [
            "/api/auth"
        ]
        assert any(
            entry["host"] == "127.0.0.1"
            and entry["path"] == "/api/list-required-post"
            and entry["stage"] == "recap"
            and entry["next_stage_failed"]
            for entry in result["blocked_non_get"]
        )
        assert any(
            entry["path"] == "/api/list-required-post"
            and entry["host"] == "127.0.0.1"
            and entry.get("request_body_schema", {}).get("type") == "object"
            and entry["failed"]
            for entry in result["network"]
        )
    else:
        assert result["stage"] == "transaction_detail"
        assert result["stopped_reason"] == "unexpected_route"
        assert result["unexpected_path"] == "/merchant/app/receipt"
        assert not any("/receipt" in path for _, path in received)


@pytest.mark.parametrize(
    "name", ["Catat Penjualan", "icon-sale Catat Penjualan", "icon-xxx Catat Penjualan"]
)
def test_capture_click_guard_rejects_a_misdirected_report_tile(
    merchant: tuple[str, list[tuple[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
    name: str,
) -> None:
    origin, received = merchant
    monkeypatch.setattr(rekap_capture_browser, "REPORT_TILE", name)
    config = Config(AppSettings(origin, (AccountSettings(EMAIL, PIN, ()),)))
    with ThreadPoolExecutor(max_workers=1) as worker:
        capture = worker.submit(capture_operator, config, None).result()
    assert capture.summary()["stopped_reason"] == "selector_not_found"
    assert capture.stage == "report"
    assert capture.failed_selector == "report_tile"
    assert not any(path.startswith("/test/echo") for _, path in received)


@pytest.mark.parametrize(
    "merchant", ["missing-history-button", "ambiguous-history-button"], indirect=True
)
@pytest.mark.parametrize("captured", [None], indirect=True)
def test_capture_requires_exactly_one_button_in_the_first_history_row(
    captured: tuple[Capture, list[tuple[str, str]]],
) -> None:
    capture, received = captured
    payload, hits = capture.serialize()
    assert not any(hits.values())
    result = json.loads(payload)
    assert result["stage"] == "transaction_detail"
    assert result["stopped_reason"] == "selector_not_found"
    assert result["failed_selector"] == "history_row"
    assert result["measurements"]["epoch"]["same_wib_minute"] == 1
    assert not any(page["stage"] == "return_home" for page in result["pages"])
    assert not any(path.startswith("/test/echo") for _, path in received)


def test_capture_without_search_returns_home_from_the_receipt_and_completes(
    merchant: tuple[str, list[tuple[str, str]]],
) -> None:
    # This is the owner's command shape: a date and no --search.
    origin, received = merchant
    config = Config(AppSettings(origin, (AccountSettings(EMAIL, PIN, ()),)))
    with ThreadPoolExecutor(max_workers=1) as worker:
        capture = worker.submit(capture_operator, config, DAY).result()
    payload, hits = capture.serialize()
    assert not any(hits.values())
    result = json.loads(payload)
    assert (result["stage"], result["stopped_reason"]) == ("complete", "none")
    assert result["incomplete"] is False
    assert result["failed_selector"] is None
    assert "click_failure_detail" not in result
    stages = [page["stage"] for page in result["pages"]]
    assert stages[-2:] == ["transaction_detail", "return_home"]
    assert stages.count("dashboard") == 1
    assert {entry["stage"] for entry in result["blocked_non_get"]} == {"recap"}
    assert [path for method, path in received if method == "POST"] == ["/api/login"]
    assert not any(path.startswith((REPORT, DETAIL)) for _, path in received)
    assert not any("catat" in path or "logout" in path for _, path in received)


@pytest.mark.parametrize("merchant", ["home-elsewhere"], indirect=True)
@pytest.mark.parametrize("captured", [DAY], indirect=True)
def test_capture_stops_when_the_receipt_home_button_leaves_known_routes(
    captured: tuple[Capture, list[tuple[str, str]]],
) -> None:
    capture, received = captured
    payload, hits = capture.serialize()
    assert not any(hits.values())
    result = json.loads(payload)
    assert (result["stage"], result["stopped_reason"]) == (
        "return_home",
        "unexpected_route",
    )
    assert result["unexpected_path"] == "/merchant/app/<text:5>"
    assert not any(
        entry["stage"] in {"return_to_report", "return_to_recap", "search"}
        for entry in result["network"]
    )
    assert not any(path.startswith("/merchant/app/catat") for _, path in received)


@pytest.mark.parametrize(
    "injection",
    [
        {"text": NAME},
        {"attributes": {"data-state": NIK}},
        pytest.param(
            {"attributes": {"data-testid": CUSTOMER_TEST_ID}}, id="opaque-test-id"
        ),
    ],
)
def test_capture_fails_closed_when_private_value_reaches_output(
    captured: tuple[Capture, list[tuple[str, str]]],
    tmp_path: Path,
    injection: dict[str, object],
) -> None:
    capture, _ = captured
    capture.visited.append(injection)
    target = tmp_path / "must-not-exist" / "capture"
    hits = capture.publish(target)
    assert hits["raw_values"] + hits["private_values"] >= 1
    assert hits["long_digit_runs"] == int(
        injection == {"attributes": {"data-state": NIK}}
    )
    assert hits["section_pages"] > 0
    assert hits["section_network"] == hits["section_blocked"] == 0
    if injection == {"attributes": {"data-testid": CUSTOMER_TEST_ID}}:
        assert hits["private_values"] == hits["source_dom_attr"] == 2
    elif "attributes" in injection:
        assert hits["source_dom_attr"] == hits["source_json_string"] == 1
    else:
        assert (
            hits["source_dom_text"]
            == hits["source_dom_attr"]
            == hits["source_json_string"]
            == 1
        )
    assert not target.parent.exists()


@pytest.mark.parametrize(
    ("merchant", "stage", "reason"),
    [
        ("missing-tile", "dashboard", "selector_not_found"),
        ("stay-dashboard", "report", "expected_page_not_reached"),
        ("missing-recap", "report", "expected_page_not_reached"),
        ("wrong-range", "report_range", "date_range_not_verified"),
        ("unknown-document", "transaction_detail", "unexpected_route"),
    ],
    indirect=["merchant"],
)
def test_capture_reports_fixed_stop_reason(
    captured: tuple[Capture, list[tuple[str, str]]], stage: str, reason: str
) -> None:
    capture, received = captured
    payload, hits = capture.serialize()
    assert not any(hits.values())
    result = json.loads(payload)
    assert (result["stage"], result["stopped_reason"]) == (stage, reason)
    assert capture.summary()["stopped_reason"] == reason
    if stage == "dashboard":
        assert result["failed_selector"] == "report_tile"
        assert result["visible_controls"] == {
            "buttons": ["Catat Penjualan", "KELUAR"],
            "tabs": ["JENIS PELANGGAN"],
            "test_ids": ["btnLogout"],
            "unreported_count": 4,
        }
        assert NAME not in payload and CUSTOMER_TEST_ID not in payload
        assert "icon-xxx" not in payload and "icon-types" not in payload
        assert not result["blocked_non_get"]
        assert {
            (entry["host"], entry["path"], entry["next_stage_failed"])
            for entry in result["blocked_third_party"]
        } == {("::1", "/metrics", False), ("::1", "/survey", False)}
        assert not result["possible_blocked_load_dependency"]
        assert not any(method == "ANALYTICS POST" for method, _ in received)
    if stage == "report" and reason == "expected_page_not_reached":
        if "Laporan Penjualan" in result["visible_controls"]["buttons"]:
            assert result["failed_selector"] is None
        else:
            assert result["failed_selector"] == "recap_card"
    if stage == "report_range":
        assert result["failed_selector"] == "selected_range"
    if stage == "transaction_detail":
        assert result["rejected_document_requests"] == 1
        assert result["unexpected_path"] == "/merchant/app/receipt-document"
        assert not any("receipt-document" in path for _, path in received)


@pytest.mark.parametrize("captured", [None], indirect=True)
def test_capture_leaves_default_range(
    captured: tuple[Capture, list[tuple[str, str]]],
) -> None:
    capture, received = captured
    assert not any(path.startswith("/test/echo") for _, path in received)
    payload, hits = capture.serialize()
    assert not any(hits.values())
    measurements = json.loads(payload)["measurements"]
    assert measurements["summary_range_matches_list"]
    assert measurements["epoch"]["in_selected_range"] == 0


def test_epoch_checks_count_date_and_displayed_minute_independently() -> None:
    other = f"LPG876544T{EPOCH + 60_000}"
    unmatched = f"LPG876545T{EPOCH - 86_400_000}"
    invalid = f"LPG876546T{EPOCH}"
    assert epoch_counts(
        [
            f"{TX} 03 Des 2026 · 09:37",
            f"{other} 03 Des 2026 · 09:37",
            f"{unmatched} 02 Des 2026 · 09:37",
            f"{invalid} 03 Des 2026 · 99:37",
        ],
        (DAY, DAY),
    ) == {
        "unique_ids": 4,
        "comparable": 3,
        "in_selected_range": 2,
        "same_wib_minute": 2,
        "both": 1,
    }
