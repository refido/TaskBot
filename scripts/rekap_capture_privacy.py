"""In-memory privacy boundary for the owner-run Rekap Penjualan capture."""

import json
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import cast
from urllib.parse import unquote

from src.web_automation.pages import dashboard_texts

TXID = re.compile(r"LPG[0-9]{6}T([0-9]{13})(?![0-9])")
MASKED_NIK = re.compile(r"(?<![0-9])[0-9]{3}[xX*•]{10}[0-9]{3}(?![0-9])")
LONG_DIGITS = re.compile(r"\d{10,}")
ISO_TIME = re.compile(r"\d{4}-\d{2}-\d{2}(?:[Tt ]\d{2}:\d{2}.*)?")
SHOP_DAY = r"[0-9]{1,2}\s+[A-Za-z]{3}\s+[0-9]{4}"
SHOP_MINUTE = re.compile(rf"({SHOP_DAY})\s*·\s*([0-9]{{2}}):([0-9]{{2}})")
SHOP_RANGE = re.compile(rf"({SHOP_DAY})\s*[-–]\s*({SHOP_DAY})")
TEST_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,40}")
API_VERSION = re.compile(r"v[0-9]{1,2}")
PATH_SEPARATOR = re.compile(r"[-_]")
VALUE_SEPARATOR = re.compile(r"(?<=[^\W_])[-_.\s]+(?=[^\W_])")
TEST_ID_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z]|[^A-Za-z]|$)|[A-Z]?[a-z]+")
TEST_ID_HEX = re.compile(r"[0-9a-fA-F]{8,}")
TEST_ID_WORDS = frozenset(
    [
        "btn",
        "button",
        "back",
        "detail",
        "search",
        "searchbar",
        "bar",
        "component",
        "sale",
        "recap",
        "logout",
        "login",
        "tab",
        "tabs",
        "list",
        "item",
        "row",
        "card",
        "modal",
        "dialog",
        "header",
        "footer",
        "icon",
        "input",
        "container",
        "wrapper",
        "date",
        "picker",
        "calendar",
        "range",
        "filter",
        "sort",
        "page",
        "report",
        "summary",
        "total",
        "nav",
        "menu",
        "close",
        "submit",
        "ok",
        "cancel",
        "next",
        "prev",
        "previous",
        "more",
        "load",
        "empty",
        "loading",
        "title",
        "label",
        "select",
        "option",
        "dropdown",
        "chip",
        "badge",
        "avatar",
        "customer",
        "transaction",
        "history",
        "type",
        "data",
        "form",
        "field",
        "text",
        "value",
        "link",
        "home",
        "main",
        "content",
        "section",
        "panel",
        "grid",
        "table",
        "cell",
        "scroll",
        "view",
    ]
)
WIB = timezone(timedelta(hours=7))
SHORT_MONTHS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
)
FULL_MONTHS = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)
MONTHS = {name.casefold(): number for number, name in enumerate(SHORT_MONTHS, 1)}
MONTHS.update({"may": 5, "aug": 8, "oct": 10, "dec": 12})

LABELS = frozenset(
    {
        "Catat Penjualan",
        "Daftarkan Pelanggan",
        "Laporan Penjualan",
        "Atur Stok & Harga",
        "Aduan Pelanggan",
        "Hak Data Pelanggan",
        "Profil Saya",
        "Atur Rentang Waktu",
        "Data Penjualan",
        "Total Tabung LPG 3 Kg Terjual",
        "Modal",
        "Total Penjualan",
        "Total Keuntungan",
        "Rekap Penjualan",
        "Logbook Bulanan",
        "Pencatatan Manual",
        "RINCIAN PENJUALAN",
        "JENIS PELANGGAN",
        "Penjualan",
        "Cari data berdasarkan NIK",
        "Mengurutkan data berdasarkan",
        "Terbaru",
        "Identitas Pelanggan",
        "Nama Pelanggan",
        "NIK",
        "Pelanggan Terdaftar sebagai",
        "Pelanggan Terdaftar sebagai:",
        "Rentang Waktu Pembelian",
        "Total Pembelian Tabung",
        "Riwayat Transaksi",
        "Tunai",
        "Tabung LPG 3 Kg",
        "Jenis Pelanggan",
        "Kembali",
        "MASUK",
        "KELUAR",
        "Nomor Ponsel atau Email",
        "PIN",
        "icon-saleReport Laporan",
        "Laporan",
        "Semua Jenis Pelanggan",
        "Rumah Tangga",
        "KEMBALI KE HALAMAN UTAMA",
        "Senin",
        "Selasa",
        "Rabu",
        "Kamis",
        "Jumat",
        "Sabtu",
        "Minggu",
        "Sen",
        "Sel",
        "Rab",
        "Kam",
        "Jum",
        "Sab",
        "Min",
        *SHORT_MONTHS,
        *FULL_MONTHS,
        *(
            value
            for name, value in vars(dashboard_texts).items()
            if name.startswith("_")
            and not name.startswith("__")
            and isinstance(value, str)
        ),
    }
)

# Arbitrary object keys, path segments and attribute names can themselves be private.
# Preserve known structural names and retain a separate shape entry for every other key.
PAGINATION = frozenset(
    {
        "page",
        "pagenumber",
        "page_number",
        "pagesize",
        "page_size",
        "size",
        "total",
        "count",
        "totalpages",
        "total_pages",
        "totalcount",
        "total_count",
        "next",
        "nextcursor",
        "next_cursor",
        "nextpage",
        "next_page",
        "cursor",
        "limit",
        "offset",
        "hasmore",
        "has_more",
        "perpage",
        "per_page",
        "currentpage",
        "current_page",
        "links",
        "lastpage",
        "last_page",
        "skip",
        "take",
        "pageindex",
    }
)
KEYS = PAGINATION | frozenset(
    [
        "data",
        "result",
        "results",
        "item",
        "items",
        "rows",
        "records",
        "list",
        "content",
        "meta",
        "metadata",
        "pagination",
        "status",
        "success",
        "code",
        "message",
        "error",
        "errors",
        "detail",
        "details",
        "id",
        "value",
        "label",
        "type",
        "name",
        "email",
        "nik",
        "maskednik",
        "masked_nik",
        "customer",
        "customers",
        "customername",
        "customer_name",
        "customertype",
        "customer_type",
        "customerid",
        "customer_id",
        "transaction",
        "transactions",
        "transactionid",
        "transaction_id",
        "trxid",
        "trx_id",
        "sale",
        "sales",
        "recap",
        "report",
        "quantity",
        "qty",
        "amount",
        "price",
        "payment",
        "paymentmethod",
        "payment_method",
        "date",
        "datetime",
        "time",
        "timestamp",
        "createdat",
        "created_at",
        "updatedat",
        "updated_at",
        "start",
        "end",
        "from",
        "to",
        "startdate",
        "enddate",
        "start_date",
        "end_date",
        "mode",
        "sort",
        "sortby",
        "sort_by",
        "order",
        "direction",
        "search",
        "query",
        "keyword",
        "token",
        "accesstoken",
        "access_token",
        "refreshtoken",
        "refresh_token",
        "authorization",
        "totalquantity",
        "total_quantity",
        "totalamount",
        "total_amount",
        "totalcylinders",
        "total_cylinders",
    ]
)
PATH_WORDS = TEST_ID_WORDS | frozenset(
    [
        "api",
        "app",
        "auth",
        "banners",
        "blocked",
        "by",
        "check",
        "config",
        "count",
        "customers",
        "cylinder",
        "cylinders",
        "daily",
        "details",
        "document",
        "echo",
        "export",
        "fetch",
        "first",
        "general",
        "get",
        "health",
        "info",
        "jenis",
        "laporan",
        "logbook",
        "lookup",
        "manual",
        "me",
        "merchant",
        "merchants",
        "metrics",
        "monthly",
        "news",
        "nik",
        "notifications",
        "pelanggan",
        "penjualan",
        "post",
        "price",
        "product",
        "products",
        "profile",
        "quota",
        "receipt",
        "refresh",
        "region",
        "rekap",
        "reporting",
        "reports",
        "required",
        "rincian",
        "sales",
        "second",
        "settings",
        "signin",
        "status",
        "stock",
        "survey",
        "test",
        "token",
        "transactions",
        "types",
        "user",
        "users",
        "verify",
        "version",
    ]
)
# Preserve the existing raw-scan exemptions when adding recognized DOM tags.
RAW_TAG_VOCABULARY = frozenset(
    """
    html head body title meta link script style noscript main header footer nav aside
    div span section article a button p ul ol li dl dt dd table caption colgroup
    col thead tbody tfoot th tr td input select option fieldset legend textarea label
    form dialog h1 h2 h3 h4 h5 h6 b strong em small br hr img svg g path circle
    ellipse line polyline polygon rect use defs symbol clipPath time details summary
    address picture source template mark i u progress
""".casefold().split()
)
# Remaining conforming HTML and SVG 2 elements, including filter primitives.
# https://html.spec.whatwg.org/multipage/indices.html#elements-3
# https://www.w3.org/TR/SVG2/eltindex.html
TAGS = RAW_TAG_VOCABULARY | frozenset(
    """
    abbr area audio base bdi bdo blockquote canvas cite code data datalist del dfn embed
    figcaption figure hgroup iframe ins kbd map menu meter object optgroup output pre q
    rp rt ruby s samp search selectedcontent slot sub sup track var video wbr

    animate animateMotion animateTransform desc feBlend feColorMatrix
    feComponentTransfer feComposite feConvolveMatrix feDiffuseLighting feDisplacementMap
    feDistantLight feDropShadow feFlood feFuncA feFuncB feFuncG feFuncR feGaussianBlur
    feImage feMerge feMergeNode feMorphology feOffset fePointLight feSpecularLighting
    feSpotLight feTile feTurbulence filter foreignObject image linearGradient marker
    mask metadata mpath pattern radialGradient set stop switch text textPath tspan view
""".casefold().split()
)
ATTRIBUTES = frozenset(
    [
        "id",
        "class",
        "role",
        "data-testid",
        "type",
        "data-state",
        "data-active",
        "data-disabled",
        "data-selected",
        "data-checked",
        "data-value",
        "data-position",
        "data-orientation",
        "data-mantine-color-scheme",
        "data-with-icon",
        "data-focus-ring",
        "aria-label",
        "aria-labelledby",
        "aria-describedby",
        "aria-hidden",
        "aria-expanded",
        "aria-selected",
        "aria-checked",
        "aria-pressed",
        "aria-current",
        "aria-disabled",
        "aria-busy",
        "aria-controls",
        "aria-haspopup",
        "aria-live",
        "aria-atomic",
        "aria-required",
        "aria-roledescription",
        "aria-level",
        "aria-valuemax",
        "aria-valuemin",
        "aria-valuenow",
        "aria-valuetext",
        "aria-rowcount",
        "aria-rowindex",
        "aria-setsize",
        "aria-posinset",
        "aria-modal",
    ]
)
ENUMS = frozenset(
    [
        "true",
        "false",
        "mixed",
        "page",
        "step",
        "location",
        "date",
        "time",
        "off",
        "polite",
        "assertive",
        "active",
        "inactive",
        "selected",
        "unselected",
        "checked",
        "unchecked",
        "open",
        "closed",
        "horizontal",
        "vertical",
        "light",
        "dark",
        "button",
        "submit",
        "reset",
        "text",
        "password",
        "link",
        "heading",
        "list",
        "listitem",
        "table",
        "row",
        "cell",
        "columnheader",
        "rowheader",
        "tab",
        "tabpanel",
        "tablist",
        "navigation",
        "main",
        "banner",
        "contentinfo",
        "region",
        "dialog",
        "status",
        "progressbar",
        "alert",
        "presentation",
        "none",
        "textbox",
        "searchbox",
        "combobox",
        "option",
        "grid",
        "group",
        "img",
    ]
)
HEADERS = frozenset(
    [
        "accept",
        "accept-encoding",
        "accept-language",
        "authorization",
        "cache-control",
        "connection",
        "content-encoding",
        "content-language",
        "content-length",
        "content-type",
        "cookie",
        "date",
        "etag",
        "expires",
        "host",
        "if-modified-since",
        "if-none-match",
        "last-modified",
        "location",
        "origin",
        "pragma",
        "referer",
        "server",
        "set-cookie",
        "transfer-encoding",
        "user-agent",
        "vary",
        "x-requested-with",
        "access-control-allow-origin",
        "access-control-allow-credentials",
        "x-request-id",
        "x-csrf-token",
        "x-xsrf-token",
        "sec-fetch-dest",
        "sec-fetch-mode",
        "sec-fetch-site",
        "sec-fetch-user",
    ]
)
STRUCTURAL_HEADERS = frozenset(
    [
        "accept",
        "accept-encoding",
        "accept-language",
        "accept-ranges",
        "age",
        "alt-svc",
        "cache-control",
        "connection",
        "content-encoding",
        "content-language",
        "content-length",
        "content-type",
        "date",
        "etag",
        "expires",
        "host",
        "keep-alive",
        "last-modified",
        "origin",
        "pragma",
        "priority",
        "referer",
        "referrer-policy",
        "server",
        "server-timing",
        "strict-transport-security",
        "te",
        "timing-allow-origin",
        "transfer-encoding",
        "upgrade-insecure-requests",
        "user-agent",
        "vary",
        "via",
        "x-cache",
        "x-content-type-options",
        "x-frame-options",
        "x-xss-protection",
        "nel",
        "report-to",
    ]
)
STRUCTURAL_HEADER_PREFIXES = ("access-control-", "cross-origin-", "sec-", "cf-")
PRIVATE_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "set-cookie",
        "x-csrf-token",
        "x-xsrf-token",
        "x-api-key",
        "x-access-token",
        "x-auth-token",
        "x-session-id",
        "x-user-id",
        "x-device-id",
        "x-request-id",
    }
)
PRIVATE_HEADER_MARKERS = (
    "csrf",
    "xsrf",
    "token",
    "auth",
    "session",
    "key",
    "signature",
    "secret",
)


def shape(value: str) -> str:
    if value.isdecimal():
        return f"<digits:{len(value)}>"
    if MASKED_NIK.fullmatch(value):
        return "<masked-nik>"
    if TXID.fullmatch(value):
        return "<txid LPG d6 T d13>"
    if ISO_TIME.fullmatch(value):
        return "<datetime-iso>"
    if SHOP_MINUTE.fullmatch(value):
        return "<datetime-wib-minute>"
    return f"<text:{len(value)}>"


def structural_name(name: str, allowed: frozenset[str]) -> str:
    return name if name.isascii() and name.casefold() in allowed else shape(name)


def canonical(value: str) -> str:
    return unicodedata.normalize("NFKC", unquote(value)).casefold()


def normalize_separators(value: str) -> str:
    # Match separators within values while preserving identifier punctuation,
    # such as the leading underscores in the framework's __next DOM ID.
    return VALUE_SEPARATOR.sub(" ", value)


OBSERVATION_SOURCES = (
    "dom_text",
    "dom_attr",
    "dom_tag",
    "header_value",
    "header_name",
    "json_string",
    "json_number",
    "json_key",
    "query_key",
    "query_value",
    "path_segment",
    "body_text",
    "storage",
    "configuration",
    "search_input",
    "cookie",
    "observation",
)
OUTPUT_SECTIONS = {
    "pages": ("pages", "visible_controls"),
    "network": ("network", "other_hosts"),
    "blocked": ("blocked_non_get", "blocked_third_party", "blocked_websockets"),
}

# Capture envelope, DOM, schema and measurement keys. Other object keys can
# contain observed data, including host-map keys that happen to be on this list.
DIAGNOSTIC_KEYS = frozenset(
    [
        "stage",
        "incomplete",
        "stopped_reason",
        "failed_selector",
        "visible_controls",
        "unexpected_path",
        "pages",
        "network",
        "blocked_non_get",
        "blocked_third_party",
        "blocked_websockets",
        "other_hosts",
        "possible_blocked_load_dependency",
        "possible_dependency_stages",
        "stages_with_blocked_requests",
        "rejected_document_requests",
        "rejected_redirects",
        "unread_responses",
        "measurements",
        "scrolls",
        "host",
        "method",
        "path",
        "status",
        "next_stage_failed",
        "query_keys",
        "query_pagination_hints",
        "request_header_names",
        "response_header_names",
        "body_schema",
        "request_body_schema",
        "failed",
        "response_pagination_hints",
        "shop_domain",
        "third_party",
        "third_party_host_count",
        "third_party_request_count",
        "third_party_aborted_count",
        "requests",
        "aborted",
        "tag",
        "attributes",
        "children",
        "name",
        "value",
        "dom",
        "network_settled",
        "list_load_ms",
        "rows",
        "page_load_ms",
        "type",
        "fields",
        "key",
        "schema",
        "length",
        "items",
        "shape",
        "length_bytes",
        "before",
        "after",
        "request_indices",
        "load_ms",
        "search",
        "rows_before",
        "result_rows",
        "summary_total_tabung",
        "range_verified",
        "summary_range_matches_list",
        "recap_rows_after_scroll",
        "recap_tabung_after_scroll",
        "recap_rows_with_tabung",
        "epoch",
        "unique_ids",
        "comparable",
        "in_selected_range",
        "same_wib_minute",
        "both",
        "buttons",
        "tabs",
        "test_ids",
        "unreported_count",
    ]
)


OUTPUT_KEY_WORDS = frozenset(
    word
    for key in DIAGNOSTIC_KEYS
    for word in re.findall(r"\w+", normalize_separators(key))
)
OUTPUT_VOCABULARY = (
    LABELS
    | KEYS
    | PATH_WORDS
    | RAW_TAG_VOCABULARY
    | ATTRIBUTES
    | ENUMS
    | HEADERS
    | DIAGNOSTIC_KEYS
    | OUTPUT_KEY_WORDS
    | {"digits"}  # Fixed label in <digits:N>.
)
RAW_STRUCTURAL_WORDS = (
    PATH_WORDS
    | OUTPUT_KEY_WORDS
    | frozenset(
        word
        for label in LABELS
        for word in re.findall(r"\w+", normalize_separators(canonical(label)))
    )
)


def _output_locations(value: object, path: str = "") -> Iterator[tuple[str, object]]:
    if isinstance(value, dict):
        for key, item in cast("dict[str, object]", value).items():
            if path in {"other_hosts.shop_domain", "other_hosts.third_party"}:
                segment = "<host>"
            else:
                segment = key if key in DIAGNOSTIC_KEYS else "<key>"
            item_path = f"{path}.{segment}" if path else segment
            yield item_path, key
            yield from _output_locations(item, item_path)
    elif isinstance(value, list):
        for item in cast("list[object]", value):
            yield from _output_locations(item, f"{path}[]")
    else:
        yield path, value


def _matching(values: set[str], strings: set[str], *, private: bool) -> set[str]:
    def contains(value: str, strings: set[str], combined: str) -> bool:
        if value in strings:
            return True
        if len(value) < 4:
            return False
        if private:
            return value in combined
        return not value.isdecimal() and bool(
            re.search(rf"(?<!\w){re.escape(value)}(?!\w)", combined)
        )

    combined = "\n".join(strings)
    normalized = {normalize_separators(value) for value in strings}
    normalized_combined = "\n".join(normalized)
    hits = set()
    for value in values:
        equivalent = normalize_separators(value)
        if contains(value, strings, combined) or (
            equivalent and contains(equivalent, normalized, normalized_combined)
        ):
            hits.add(value)
    return hits


def output_strings(value: object) -> set[str]:
    if isinstance(value, str):
        return {canonical(value)}
    strings: set[str] = set()
    if isinstance(value, list):
        for item in cast("list[object]", value):
            strings.update(output_strings(item))
    elif isinstance(value, dict):
        for key, item in cast("dict[str, object]", value).items():
            strings.add(canonical(key))
            strings.update(output_strings(item))
    return strings


@dataclass
class LeakScan:
    """Remember raw observations for a separate pre-write check."""

    private: set[str] = field(default_factory=set)
    observed: set[str] = field(default_factory=set)
    sources: dict[str, set[str]] = field(default_factory=dict)
    header_sources: dict[str, set[str]] = field(default_factory=dict)

    def remember(
        self,
        value: str,
        *,
        private: bool = False,
        source: str = "observation",
        header: str | None = None,
    ) -> None:
        if value.strip():
            normalized = canonical(value.strip())
            (self.private if private else self.observed).add(normalized)
            if header is not None:
                source = "header_value"
                label = header if header in HEADERS else "<other-header>"
                self.header_sources.setdefault(normalized, set()).add(label)
            self.sources.setdefault(source, set()).add(normalized)

    def hits(
        self, payload: str, readme: str, *, diagnostics: list[str] | None = None
    ) -> dict[str, int]:
        # Parse back to strings as well as scanning the wire representation.
        # This catches JSON escapes, percent-encoding and embedded sensitive values.
        document = cast("dict[str, object]", json.loads(payload))
        readme_text = canonical(readme)
        vocabulary = {canonical(value) for value in OUTPUT_VOCABULARY} | {readme_text}
        vocabulary.update(re.findall(r"\w+", "\n".join(vocabulary)))
        raw = {
            value
            for value in self.observed - self.private - vocabulary
            if not RAW_STRUCTURAL_WORDS.issuperset(normalize_separators(value).split())
        }

        strings = output_strings(document) | {readme_text}
        private_hits = _matching(self.private, strings, private=True)
        raw_hits = _matching(raw, strings, private=False)
        wire = canonical(payload + "\n" + readme)
        counts = {
            "private_values": len(private_hits),
            "raw_values": len(raw_hits),
            "long_digit_runs": len(LONG_DIGITS.findall(wire)),
            "masked_nik_patterns": len(MASKED_NIK.findall(wire)),
        }
        for source in OBSERVATION_SOURCES:
            counts[f"source_{source}"] = len(
                self.sources.get(source, set()) & (private_hits | raw_hits)
            )
        for section, keys in OUTPUT_SECTIONS.items():
            value = [document.get(key) for key in keys]
            section_strings = output_strings(value)
            section_wire = canonical(json.dumps(value, ensure_ascii=False))
            counts[f"section_{section}"] = (
                len(_matching(private_hits, section_strings, private=True))
                + len(_matching(raw_hits, section_strings, private=False))
                + len(LONG_DIGITS.findall(section_wire))
                + len(MASKED_NIK.findall(section_wire))
            )
        if diagnostics is not None and any(counts.values()):
            diagnostics.extend(
                self._diagnostics(document, readme_text, private_hits, raw_hits, counts)
            )
        return counts

    def _diagnostics(
        self,
        document: dict[str, object],
        readme: str,
        private_hits: set[str],
        raw_hits: set[str],
        counts: dict[str, int],
    ) -> list[str]:
        strings_by_path = {"README.txt": {readme}}
        patterns = {
            category: pattern
            for category, pattern in (
                ("long_digit_runs", LONG_DIGITS),
                ("masked_nik_patterns", MASKED_NIK),
            )
            if counts[category]
        }
        lines: list[str] = []
        for path, item in _output_locations(document):
            if isinstance(item, str):
                strings_by_path.setdefault(path, set()).add(canonical(item))
            if patterns:
                wire = canonical(json.dumps(item, ensure_ascii=False))
                for category, pattern in patterns.items():
                    lines.extend(
                        f"category={category} source=output_pattern path={path}"
                        for _ in pattern.finditer(wire)
                    )
        for category, pattern in patterns.items():
            lines.extend(
                f"category={category} source=output_pattern path=README.txt"
                for _ in pattern.finditer(readme)
            )

        for category, values in (
            ("private_values", private_hits),
            ("raw_values", raw_hits),
        ):
            paths: dict[str, set[str]] = {}
            for path, strings in strings_by_path.items():
                for value in _matching(
                    values, strings, private=category == "private_values"
                ):
                    paths.setdefault(value, set()).add(path)
            for value in values:
                sources = [
                    source
                    for source in OBSERVATION_SOURCES
                    if value in self.sources.get(source, ())
                ]
                # The aggregate check can match across two strings.
                for path in paths.get(value, {"<output>"}):
                    for source in sources or ["observation"]:
                        prefix = f"category={category} source={source}"
                        if source == "header_value":
                            lines.extend(
                                f"{prefix} header={header} path={path}"
                                for header in self.header_sources.get(
                                    value, {"<other-header>"}
                                )
                            )
                        else:
                            lines.append(f"{prefix} path={path}")
        return sorted(lines)


def sanitized_test_id(value: str, scan: LeakScan) -> str:
    opaque_runs = [
        run for run in TEST_ID_HEX.finditer(value) if any(c.isdigit() for c in run[0])
    ]
    word_limit = opaque_runs[0].start() if opaque_runs else len(value)
    end = 0
    for word in TEST_ID_WORD.finditer(value, 0, word_limit):
        between = value[end : word.start()]
        if (
            word[0].casefold() not in TEST_ID_WORDS
            or between.strip("-_")
            or (end == 0 and between)
            or not TEST_ID.fullmatch(value[: word.end()])
        ):
            break
        end = word.end()

    if not opaque_runs and TEST_ID.fullmatch(value):
        words = TEST_ID_WORD.findall(value)
        if sum(c.isdigit() for c in value) <= 3 and all(
            word.casefold() in TEST_ID_WORDS for word in words
        ):
            return value

    scan.remember(value, private=True, source="dom_attr")
    for run in opaque_runs:
        scan.remember(run[0], private=True, source="dom_attr")
    return (
        f"{value[:end]}<opaque:{len(value) - end}>" if end else f"<testid:{len(value)}>"
    )


def sanitized_path(path: str, scan: LeakScan) -> str:
    private = {normalize_separators(value) for value in scan.private}
    parts = []
    for raw_part in path.split("/"):
        part = unquote(raw_part)
        if not raw_part or (
            all(
                word in PATH_WORDS or API_VERSION.fullmatch(word)
                for word in PATH_SEPARATOR.split(raw_part)
            )
            and normalize_separators(canonical(part)) not in private
        ):
            parts.append(raw_part)
        else:
            scan.remember(part, source="path_segment")
            parts.append(shape(part))
    return "/".join(parts)


def schema(
    value: object, scan: LeakScan, hints: set[str], *, source: str = "json_string"
) -> object:
    if isinstance(value, dict):
        fields = []
        for key, item in cast("dict[str, object]", value).items():
            safe_key = structural_name(key, KEYS)
            if key.casefold() in PAGINATION:
                hints.add(safe_key)
            if safe_key != key:
                scan.remember(key, source="json_key")
            fields.append(
                {"key": safe_key, "schema": schema(item, scan, hints, source=source)}
            )
        return {"type": "object", "fields": fields}
    if isinstance(value, list):
        variants: dict[str, object] = {}
        for item in cast("list[object]", value):
            item_schema = schema(item, scan, hints, source=source)
            variants[json.dumps(item_schema, sort_keys=True)] = item_schema
        return {"type": "array", "length": len(value), "items": list(variants.values())}
    if isinstance(value, str):
        scan.remember(
            value,
            private=bool(MASKED_NIK.search(value) or TXID.search(value)),
            source=source,
        )
        return {"type": "string", "shape": shape(value)}
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, int):
        scan.remember(str(value), source="json_number")
        return {"type": "integer", "shape": shape(str(value))}
    if isinstance(value, float):
        scan.remember(str(value), source="json_number")
        return {"type": "number"}
    return {"type": "null"}


def shop_day(raw: str) -> date:
    day, month, year = raw.casefold().split()
    return date(int(year), MONTHS[month], int(day))


def epoch_counts(rows: list[str], selected: tuple[date, date] | None) -> dict[str, int]:
    ids: set[str] = set()
    comparable: set[str] = set()
    in_date: set[str] = set()
    same_minute: set[str] = set()
    both: set[str] = set()
    for row in rows:
        ids.update(match[0] for match in TXID.finditer(row))
        txids = list(TXID.finditer(row))
        displayed = list(SHOP_MINUTE.finditer(row))
        if len(txids) != 1 or len(displayed) != 1:
            continue
        txid, stamp = txids[0], displayed[0]
        decoded = datetime.fromtimestamp(int(txid[1]) // 1000, WIB)
        try:
            visible = datetime.combine(shop_day(stamp[1]), datetime.min.time(), WIB)
            visible = visible.replace(hour=int(stamp[2]), minute=int(stamp[3]))
        except ValueError, KeyError:
            continue
        comparable.add(txid[0])
        if selected and selected[0] <= decoded.date() <= selected[1]:
            in_date.add(txid[0])
        if decoded.replace(second=0, microsecond=0) == visible:
            same_minute.add(txid[0])
            if selected and selected[0] <= decoded.date() <= selected[1]:
                both.add(txid[0])
    return {
        "unique_ids": len(ids),
        "comparable": len(comparable),
        "in_selected_range": len(in_date),
        "same_wib_minute": len(same_minute),
        "both": len(both),
    }
