"""Shop texts, patterns, timing constants and outcome types of the dashboard page.

Moved word for word out of `dashboard_page.py` in Phase R8, so that the dashboard and
its mixins (`dashboard_precheck_dialogs.py`, `dashboard_interaction_debug.py`) share them.
"""

import re
from typing import Literal

_PERBARUI_DATA_PELANGGAN_CLOSED_REASON = (
    "Perbarui Data Pelanggan closed; transaction skipped."
)
_PERBARUI_DATA_PELANGGAN_CANNOT_CONTINUE_REASON = (
    "Perbarui Data Pelanggan cannot continue transaction; modal closed."
)
_PERBARUI_DATA_NIB_PELANGGAN_MESSAGE = re.compile(
    r"Pelanggan\s+Usaha\s+Mikro\s+diwajibkan\s+untuk\s+melengkapi\s+"
    r"Nomor\s+Induk\s+Berusaha\s*\(NIB\).*?"
    r'Tekan\s+["\u201c]LENGKAPI\s+NIB["\u201d]\s+untuk\s+dapat\s+melakukan\s+transaksi',
    re.IGNORECASE | re.DOTALL,
)
_NIB_REMINDER_TITLE = re.compile(
    r"^\s*Segera\s+Lengkapi\s+NIB\s*$",
    re.IGNORECASE,
)
_NIB_CONTINUE_LATER_BUTTON = re.compile(
    r"^\s*nanti\s+saja,\s*lanjut\s+(?:penjualan|transaksi)\s*$",
    re.IGNORECASE,
)
_NIB_TUTUP_BUTTON = re.compile(
    r"^\s*tutup\s*$",
    re.IGNORECASE,
)
_NIK_UNDER_17_VALIDATION_TEXT = "NIK belum 17 tahun"
_CANNOT_TRANSACT_MODAL_TITLE = "Tidak Dapat Melakukan Transaksi"
_FRAUD_MODAL_TITLE = "NIK pelanggan diblokir karena pelanggan terindikasi fraud"
_INVALID_REGISTERED_NIK_MESSAGE = "NIK pelanggan yang didaftarkan tidak valid."
_CANNOT_TRANSACT_AT_BASE_TITLE = "Pelanggan Tidak Dapat Transaksi di Pangkalan Ini"
_UNUSUAL_TRANSACTION_MODAL_TITLE = "Tidak Dapat Melanjutkan Transaksi"
_UNUSUAL_TRANSACTION_MESSAGE = "NIK pelanggan terindikasi transaksi tidak wajar di pangkalan lain dengan jarak tidak wajar dan waktu berdekatan."
_FAILED_PUZZLE_MODAL_TITLE = "Cocokan Gambar untuk Proses Keamanan Penjualan"
_REGISTRATION_REQUEST_LIMITED_MODAL_TITLE_TEXT = (
    "Tidak Dapat Melanjutkan Pendaftaran Pelanggan"
)
_REGISTRATION_REQUEST_LIMITED_MODAL_TITLE = re.compile(
    r"^\s*Tidak\s+Dapat\s+Melanjutkan\s+Pendaftaran\s+Pelanggan\s*$",
    re.IGNORECASE,
)
_REGISTRATION_REQUEST_LIMITED_MESSAGE_TEXT = (
    "Terlalu banyak melakukan permintaan pendaftaran untuk NIK pelanggan ini. "
    "Silakan coba lagi di hari berikutnya."
)
_REGISTRATION_REQUEST_LIMITED_MESSAGE_EXACT = re.compile(
    r"^\s*Terlalu\s+banyak\s+melakukan\s+permintaan\s+pendaftaran\s+untuk\s+"
    r"NIK\s+pelanggan\s+ini\.\s+Silakan\s+coba\s+lagi\s+di\s+hari\s+"
    r"berikutnya\.\s*$",
    re.IGNORECASE,
)
_REGISTRATION_REQUEST_LIMITED_TUTUP = re.compile(
    r"^\s*Tutup\s*$",
    re.IGNORECASE,
)

_ZERO_STOCK_CONFIRM_ATTEMPTS = 3
_ZERO_STOCK_RETRY_DELAY_MS = 2500

_CUSTOMER_TYPE_CONSENT_MARKER = re.compile(
    r"Pernyataan\s+Persetujuan",
    re.IGNORECASE,
)

_CUSTOMER_TYPE_UPDATE_REQUIRED_MARKER = re.compile(
    r"Data\s+Pelanggan\s+belum\s+lengkap",
    re.IGNORECASE,
)


_NIB_CONTINUE_ATTEMPTS = 2
_NIB_POST_CLICK_TIMEOUT_MS = 20000
_NIB_POST_CLICK_POLL_MS = 250
_NIB_TUTUP_CLICK_ATTEMPTS = 3

PerbaruiDataPelangganAction = Literal[
    "not_present", "continued", "close", "cannot_continue"
]

CatatPenjualanOutcome = Literal[
    "ready",
    "zero_stock",
    "registration_request_limited",
]

CustomerEntryOutcome = Literal[
    "transaction_ready",
    "transaction_blocked",
    "customer_type",
    "customer_type_selected",
    "under_17",
    "precheck_modal",
    "unknown",
]
PrecheckModalName = Literal[
    "not_registered",
    "registration_request_limited",
    "nib_reminder",
    "perbarui",
    "invalid_registered_nik",
    "cannot_transact",
    "fraud",
    "nik_mismatch",
    "cannot_transact_at_base",
    "unusual_transaction",
]
PostCustomerEntryOutcome = Literal["transaction_ready", "precheck_modal", "unknown"]
