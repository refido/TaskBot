"""Observed Rekap document paths and selectors shared with the owner capture."""

from urllib.parse import urlsplit

DASHBOARD = "/merchant/app"
REPORT = "/merchant/app/transaction-report"
DETAIL = "/merchant/app/transaction-detail"
RECAP_QUERY = "mode=saleRecap"
REPORT_TILE = "icon-saleReport Laporan Penjualan"
DETAIL_TAB = "RINCIAN PENJUALAN"


def is_report_route(url: str, origin: tuple[str, str]) -> bool:
    """Tabs on the report may change client-side query and fragment state."""
    parsed = urlsplit(url)
    return (parsed.scheme, parsed.netloc) == origin and parsed.path == REPORT
