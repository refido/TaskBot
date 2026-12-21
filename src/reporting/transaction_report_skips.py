"""Record a customer skipped for a known reason: `TransactionReportSkips`.

One method per skip reason (NIK parsing failed, maximum quota, out of stock, customer
update needed, under 17, invalid NIK, cannot transact at this base, unusual transaction at
another base, not registered), each recording through `TransactionReporter.skip`. A mixin
of `TransactionReporter` (`transaction_report_coordinator.py`), split out of it in Phase R8
with no code change; the prechecks and the customer loop call these methods.
"""

from typing import TYPE_CHECKING

from src.reporting.run_summaries.classification import (
    _CANNOT_TRANSACT_AT_BASE_REASON,
    _CANNOT_TRANSACT_AT_BASE_SKIP_TYPE,
    _INVALID_REGISTERED_NIK_REASON,
    _INVALID_REGISTERED_NIK_SKIP_TYPE,
    _NEEDS_UPDATE_REASON,
    _NEEDS_UPDATE_SKIP_TYPE,
    _NIK_PARSING_FAILED_SKIP_TYPE,
    _NIK_PARSING_FAILED_STATUS,
    _UNDER_17_REASON,
    _UNDER_17_SKIP_TYPE,
    _UNUSUAL_TRANSACTION_OTHER_BASE_REASON,
    _UNUSUAL_TRANSACTION_OTHER_BASE_SKIP_TYPE,
)
from src.shared.logging_utils import logger
from src.shared.nik_parser import NIKValidationError


class TransactionReportSkips:
    """Reporter methods for the specific skip reasons; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        operator_id: str
        run_id: str

        def skip(
            self,
            nik: str,
            started_at: str,
            skip_type: str,
            url: str = "",
            reason: str = "",
            nama_pengguna: str = "",
            jenis_pengguna: str = "",
        ) -> None: ...

    def skip_nik_parsing_failed(
        self,
        nik: str,
        started_at: str,
        *,
        exc: NIKValidationError,
        url: str = "",
    ) -> None:
        self.skip(
            nik,
            started_at,
            _NIK_PARSING_FAILED_SKIP_TYPE,
            url=url,
            reason=exc.reason,
        )
        logger.bind(
            event="nik.parsing.failed",
            run_id=self.run_id,
            operator_id=self.operator_id,
            nik=nik,
            status=_NIK_PARSING_FAILED_STATUS,
            stage="precheck",
            parsing_field=exc.field,
            exception_type=type(exc).__name__,
            reason=exc.reason,
            url=url,
        ).warning("NIK skipped after parsing failure")

    def skip_max_kuota(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        reason: str = "Max kuota alert",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record max kuota skip."""
        self.skip(
            nik,
            started_at,
            "max_kuota",
            url,
            reason,
            nama_pengguna,
            jenis_pengguna,
        )

    def skip_out_of_stock(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        reason: str = "Sellable stock is empty",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record out-of-stock stop."""
        self.skip(
            nik,
            started_at,
            "out_of_stock",
            url,
            reason,
            nama_pengguna,
            jenis_pengguna,
        )

    def skip_needs_update(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        reason: str = _NEEDS_UPDATE_REASON,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record needs update skip."""
        self.skip(
            nik,
            started_at,
            _NEEDS_UPDATE_SKIP_TYPE,
            url,
            reason,
            nama_pengguna,
            jenis_pengguna,
        )

    def skip_under_17(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        reason: str = _UNDER_17_REASON,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record under-17 NIK skip."""
        self.skip(
            nik,
            started_at,
            _UNDER_17_SKIP_TYPE,
            url,
            reason,
            nama_pengguna,
            jenis_pengguna,
        )

    def skip_invalid_registered_nik(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        reason: str = _INVALID_REGISTERED_NIK_REASON,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record invalid registered-customer NIK skip."""
        self.skip(
            nik,
            started_at,
            _INVALID_REGISTERED_NIK_SKIP_TYPE,
            url,
            reason,
            nama_pengguna,
            jenis_pengguna,
        )

    def skip_cannot_transact_at_base(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        reason: str = _CANNOT_TRANSACT_AT_BASE_REASON,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record base-restriction skip."""
        self.skip(
            nik,
            started_at,
            _CANNOT_TRANSACT_AT_BASE_SKIP_TYPE,
            url,
            reason,
            nama_pengguna,
            jenis_pengguna,
        )

    def skip_unusual_transaction_at_other_base(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        reason: str = _UNUSUAL_TRANSACTION_OTHER_BASE_REASON,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record unusual transaction at another base skip."""
        self.skip(
            nik,
            started_at,
            _UNUSUAL_TRANSACTION_OTHER_BASE_SKIP_TYPE,
            url,
            reason,
            nama_pengguna,
            jenis_pengguna,
        )

    def skip_not_registered(
        self,
        nik: str,
        started_at: str,
        url: str = "",
        reason: str = "Pelanggan Tidak Terdaftar",
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ) -> None:
        """Record not registered skip."""
        self.skip(
            nik,
            started_at,
            "not_registered",
            url,
            reason,
            nama_pengguna,
            jenis_pengguna,
        )
