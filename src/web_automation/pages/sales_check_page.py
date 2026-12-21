"""The order check page (*Cek Penjualan* page object): submit the sale and read its outcome.

Used by the customer loop (`src/business_workflow/customer_transaction/transaction_processor.py`). The module
was `cek_penjualan_page.py` before Phase R6 (Structure Q2).
"""

import re
from time import monotonic

from playwright.sync_api import Page

from src.shared.logging_utils import log_print
from src.shared.transaction_outcome import (
    ContainerClass,
    ReceiptWait,
    RouteClass,
    SaleRouteDiagnostics,
    TransactionOutcome,
    classify_sale_route,
    receipt_wait_bucket,
)
from src.web_automation.dialogs.update_success_modal import (
    UpdateSuccessModal,
)
from src.web_automation.pages.base_page import BasePage, ClickNotSentError
from src.web_automation.pages.sales_page import (
    TRANSACTION_BLOCKER_ALERT_RE,
    classify_transaction_blocker_text,
)

_CUSTOMER_DATA_REQUIRED_TITLE = re.compile(
    r"Terlalu\s+banyak\s+permintaan", re.IGNORECASE
)
_CUSTOMER_DATA_REQUIRED_MESSAGE = re.compile(
    r"Terdapat\s+beberapa\s+data\s+yang\s+belum\s+lengkap\.\s*"
    r"Lengkapi\s+data\s+dahulu\s+untuk\s+melanjutkan\s+transaksi\.?",
    re.IGNORECASE,
)
# The return-home button sits in a dialog when an ancestor is one (DEC-073).
_CONTAINER_SCRIPT = (
    '(element) => element.closest(\'[role="dialog"], [role="alertdialog"], '
    "[aria-modal=\"true\"], [class*=\"mantine-Modal\"]') ? 'dialog' : 'page'"
)
# Positive evidence of a sale: the receipt's only approved control (F535). The
# Rekap receipt recorder accepts a receipt only with exactly this evidence.
CONFIRMATION_EVIDENCE = "KEMBALI KE HALAMAN UTAMA"


class CekPenjualan(BasePage):
    # How long a return-home button off the receipt route waits for that route
    # (DEC-073). On the receipt route there is no wait.
    RECEIPT_ROUTE_WAIT_MS: int = 2000
    # The button is already visible, so its container reads at once; a short
    # timeout keeps a detached button from delaying a receipt-route sale.
    CONTAINER_READ_TIMEOUT_MS: int = 100

    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.proses_penjualan_button = page.get_by_role(
            "button", name="PROSES PENJUALAN"
        )
        self.kembali_button = page.get_by_role(
            "button", name="KEMBALI KE HALAMAN UTAMA"
        )
        # Title AND body identify the observed business rejection, not a generic
        # rate-limit warning. Reuse the application's visible-dialog convention.
        self.customer_data_required_modal = (
            page.get_by_role("dialog")
            .filter(has_text=_CUSTOMER_DATA_REQUIRED_TITLE)
            .filter(has_text=_CUSTOMER_DATA_REQUIRED_MESSAGE)
            .filter(visible=True)
            .first
        )
        self.zero_stock_modal = (
            page.get_by_role("dialog")
            .filter(has_text="Stok Tabung Kosong")
            .filter(visible=True)
            .first
        )
        self.transaction_blocker_alert = (
            page.locator("div.mantine-Text-root, span")
            .filter(has_text=TRANSACTION_BLOCKER_ALERT_RE)
            .filter(visible=True)
            .first
        )
        self.customer_update_success = UpdateSuccessModal(page)

    def wait_for_transaction_outcome(
        self, timeout_ms: int = 10_000
    ) -> TransactionOutcome:
        """Wait for positive sale evidence or a known rejection; never submit.

        Blockers win until the return-home button is seen. From then on only the
        route is watched (review RD73, option b): an alert after the sale, such
        as empty stock, never turns it into a skip. Off the receipt route the
        route is watched for up to `RECEIPT_ROUTE_WAIT_MS`, even past
        `timeout_ms`, and where the button was seen is recorded (DEC-073).
        """
        deadline = monotonic() + timeout_ms / 1000
        while True:
            # Blockers take precedence over any stale success element underneath.
            if self.customer_data_required_modal.is_visible():
                return TransactionOutcome(
                    "blocked",
                    "customer_data_required",
                    self.customer_data_required_modal.inner_text(timeout=1000).strip(),
                )
            if self.zero_stock_modal.is_visible():
                return TransactionOutcome("blocked", "zero_stock", "Stok Tabung Kosong")
            if self.transaction_blocker_alert.is_visible():
                text = self.transaction_blocker_alert.inner_text(timeout=1000).strip()
                kind = classify_transaction_blocker_text(text)
                if kind is not None:
                    return TransactionOutcome("blocked", kind, text)
            # This separate workflow uses the same return-home button; it is
            # positive evidence of a customer update, not of a sale.
            if self.customer_update_success.is_visible():
                return TransactionOutcome(
                    "unknown", "customer_update_result", "Data Pelanggan berhasil"
                )
            if self.kembali_button.is_visible():
                break
            remaining_ms = (deadline - monotonic()) * 1000
            if remaining_ms <= 0:
                return TransactionOutcome("unknown", "confirmation_timeout")
            self.page.wait_for_timeout(min(100, remaining_ms))
        seen = (monotonic(), self._route_class(), self._button_container())
        if seen[1] in ("receipt", "not_read"):
            # No route to wait for: on the receipt route, or unreadable.
            return self._completed(seen, seen[1], "none")
        while True:
            waited_ms = (monotonic() - seen[0]) * 1000
            if waited_ms >= self.RECEIPT_ROUTE_WAIT_MS:
                return self._completed(seen, self._route_class(), "timeout")
            self.page.wait_for_timeout(min(100, self.RECEIPT_ROUTE_WAIT_MS - waited_ms))
            if (route := self._route_class()) == "receipt":
                waited_ms = (monotonic() - seen[0]) * 1000
                return self._completed(seen, route, receipt_wait_bucket(waited_ms))

    @staticmethod
    def _completed(
        seen: tuple[float, RouteClass, ContainerClass],
        route: RouteClass,
        receipt_wait: ReceiptWait,
    ) -> TransactionOutcome:
        _, first_route, container = seen
        return TransactionOutcome(
            "completed",
            evidence=CONFIRMATION_EVIDENCE,
            diagnostics=SaleRouteDiagnostics(
                first_route, route, container, receipt_wait
            ),
        )

    def _route_class(self) -> RouteClass:
        """Classify the current route; the URL itself is never kept."""
        try:
            url = self.page.url
        except Exception:  # noqa: BLE001 - an unreadable route is recorded as not_read.
            return "not_read"
        return classify_sale_route(url)

    def _button_container(self) -> ContainerClass:
        """Return whether the return-home button sits in a dialog or on the page."""
        try:
            value = self.kembali_button.first.evaluate(
                _CONTAINER_SCRIPT, timeout=self.CONTAINER_READ_TIMEOUT_MS
            )
        except Exception:  # noqa: BLE001 - diagnostics never change the outcome.
            return "not_read"
        if value == "dialog":
            return "dialog"
        if value == "page":
            return "page"
        return "not_read"

    def receipt_location(self) -> str:
        """Return the page's current main-frame URL for private receipt recording.

        ``Page.url`` is a property Playwright keeps from navigation events, so
        reading it sends nothing to the browser: no request, click or wait.
        """
        return self.page.url

    def proses_penjualan(self) -> None:
        """Submit the sale. Only `ClickNotSentError` proves that nothing was submitted."""
        action_name = "clicking 'PROSES PENJUALAN'"
        try:
            self._require_clickable(
                self.proses_penjualan_button,
                action_name=action_name,
                expected_text="PROSES PENJUALAN",
                timeout_ms=10000,
                allow_login_page=False,
            )
        except Exception as exc:
            raise ClickNotSentError(exc) from exc
        self._click_ready(
            self.proses_penjualan_button,
            action_name=action_name,
            timeout_ms=10000,
            load_state="networkidle",
            allow_login_page=False,
        )
        log_print("Proses Penjualan button clicked")

    def kembali_ke_dashboard(self) -> None:
        self.click_button_and_wait(
            self.kembali_button,
            "KEMBALI KE HALAMAN UTAMA",
            timeout_ms=10000,
        )
        log_print("Kembali ke Dashboard button clicked")
