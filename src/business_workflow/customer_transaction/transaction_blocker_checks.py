"""The stock and quota checks on the sale page: `TransactionBlockerChecks`.

Reads the zero-stock and maximum-quota (*KUOTA*) alerts, records the skip and applies the
cool-down. Also defines `TransactionBlockerOutcome`. A mixin of
`TransactionPrechecksService` (`transaction_prechecks.py`), split out of it in Phase R8 with
no code change; the customer loop calls these checks on the prechecks service.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from playwright.sync_api import Page

    from src.business_workflow.pacing.rate_limiter import SkipRateLimiter
    from src.reporting.transaction_report_coordinator import TransactionReporter
    from src.web_automation.pages.sales_page import Penjualan


@dataclass(frozen=True)
class TransactionBlockerOutcome:
    should_skip: bool = False
    stop_reason: str | None = None


class TransactionBlockerChecks:
    """Prechecks methods for the stock and quota blockers; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        limiter: SkipRateLimiter
        log_func: Callable[..., None]
        max_kuota_timeout_ms: int
        page: Page
        post_skip_cooldown_ms: int
        reporter: TransactionReporter
        zero_stock_timeout_ms: int

    def check_transaction_blocker(
        self,
        penjualan: Penjualan,
        nik: str,
        started_at: str,
        stage: str,
        *,
        timeout_ms: int | None = None,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> TransactionBlockerOutcome:
        """Return the handling outcome for a visible transaction blocker alert."""
        alert = penjualan.read_transaction_blocker_alert(
            timeout=(
                timeout_ms
                if timeout_ms is not None
                else max(self.max_kuota_timeout_ms, self.zero_stock_timeout_ms)
            )
        )
        if alert is None:
            return TransactionBlockerOutcome()

        alert_kind, alert_text = alert
        self.log_func(
            "Transaction blocker detected:",
            alert_kind,
            alert_text,
            event="transaction.blocker.detected",
            nik=nik,
            blocker_kind=alert_kind,
            stage=stage,
            alert_text=alert_text,
            url=self.page.url,
        )
        if alert_kind == "zero_stock":
            stop_reason = self._record_zero_stock_skip(
                nik=nik,
                started_at=started_at,
                stage=stage,
                alert_text=alert_text,
                nama_pengguna=nama_pengguna,
                jenis_pengguna=jenis_pengguna,
            )
            return TransactionBlockerOutcome(stop_reason=stop_reason)

        self._record_max_kuota_skip(
            penjualan=penjualan,
            nik=nik,
            started_at=started_at,
            stage=stage,
            alert_text=alert_text,
            nama_pengguna=nama_pengguna,
            jenis_pengguna=jenis_pengguna,
        )
        return TransactionBlockerOutcome(should_skip=True)

    def check_max_kuota(
        self, penjualan: Penjualan, nik: str, started_at: str, stage: str
    ) -> bool:
        """Return True when the transaction must be skipped for max kuota."""
        if not penjualan.is_max_kuota_alert_present(timeout=self.max_kuota_timeout_ms):
            return False

        self._record_max_kuota_skip(
            penjualan=penjualan, nik=nik, started_at=started_at, stage=stage
        )
        return True

    def check_zero_stock(
        self, penjualan: Penjualan, nik: str, started_at: str, stage: str
    ) -> str | None:
        """Return a stop reason after recording the skip when stock is empty."""
        alert_text = penjualan.get_zero_stock_alert_text(
            timeout=self.zero_stock_timeout_ms
        )
        if not alert_text:
            return None

        if not penjualan.is_zero_stock_alert_text(alert_text):
            return None

        return self._record_zero_stock_skip(
            nik=nik,
            started_at=started_at,
            stage=stage,
            alert_text=alert_text,
        )

    def _record_max_kuota_skip(
        self,
        *,
        penjualan: Penjualan,
        nik: str,
        started_at: str,
        stage: str,
        alert_text: str = "",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        try:
            penjualan.ganti_pelanggan()
        except Exception as exc:  # noqa: BLE001 - customer switching is best effort.
            self.log_func(
                "Failed to switch customer after max-kuota alert:",
                exc,
                level="DEBUG",
            )

        reason = f"Max kuota {stage}"
        if alert_text:
            reason = f"{reason}: {alert_text}"

        self._record_skip_and_cooldown(
            nik=nik,
            started_at=started_at,
            skip_callback=lambda: self.reporter.skip_max_kuota(
                nik,
                started_at,
                url=self.page.url,
                reason=reason,
                nama_pengguna=nama_pengguna,
                jenis_pengguna=jenis_pengguna,
            ),
            message=f"Skipping NIK {nik} ({reason}).",
        )

    def _record_zero_stock_skip(
        self,
        *,
        nik: str,
        started_at: str,
        stage: str,
        alert_text: str,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> str:
        reason = f"Sellable stock empty {stage}: {alert_text}"
        self._record_skip_and_cooldown(
            nik=nik,
            started_at=started_at,
            skip_callback=lambda: self.reporter.skip_out_of_stock(
                nik,
                started_at,
                url=self.page.url,
                reason=reason,
                nama_pengguna=nama_pengguna,
                jenis_pengguna=jenis_pengguna,
            ),
            message=(
                f"Stopping account run for NIK {nik} because sellable stock "
                f"is empty ({stage})."
            ),
        )
        return reason

    def _record_skip_and_cooldown(
        self,
        *,
        nik: str,
        started_at: str,
        skip_callback: Callable[[], None],
        message: str,
    ) -> None:
        self.limiter.record_skip()
        skip_callback()
        self.log_func(message)
        self.page.wait_for_timeout(self.post_skip_cooldown_ms)
