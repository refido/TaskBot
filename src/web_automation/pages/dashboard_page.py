"""The shop dashboard page object: locators, stock and profile, the zero-stock pop-up,
navigation back to the dashboard and helpers its mixins share (`Dashboard`).

The rest is split by job into mixins (Phase R8): customer entry
(`dashboard_customer_entry.py`), customer type (`dashboard_customer_type.py`),
customer-data prompts and the NIB reminder (`dashboard_customer_data_prompts.py`), the
precheck pop-ups (`dashboard_precheck_dialogs.py`) and the interaction debug probes
(`dashboard_interaction_debug.py`); the shop texts are in `dashboard_texts.py`. Used by
the browser session, the customer loop, the prechecks and the session export.
"""

import re

from playwright.sync_api import (
    Error as PlaywrightError,
)
from playwright.sync_api import (
    Locator,
    Page,
    TimeoutError,
    expect,
)

from src.shared.logging_utils import log_print
from src.web_automation.dialogs.simple_warning_modal import (
    SimpleWarningModal,
)
from src.web_automation.pages.base_page import BasePage
from src.web_automation.pages.dashboard_customer_data_prompts import (
    DashboardCustomerDataPrompts,
)
from src.web_automation.pages.dashboard_customer_entry import DashboardCustomerEntry
from src.web_automation.pages.dashboard_customer_type import DashboardCustomerType
from src.web_automation.pages.dashboard_interaction_debug import (
    DashboardInteractionDebug,
)
from src.web_automation.pages.dashboard_precheck_dialogs import (
    DashboardPrecheckDialogs,
)
from src.web_automation.pages.dashboard_texts import (
    _CANNOT_TRANSACT_AT_BASE_TITLE,
    _CANNOT_TRANSACT_MODAL_TITLE,
    _FAILED_PUZZLE_MODAL_TITLE,
    _FRAUD_MODAL_TITLE,
    _INVALID_REGISTERED_NIK_MESSAGE,
    _NIB_CONTINUE_LATER_BUTTON,
    _NIB_REMINDER_TITLE,
    _NIB_TUTUP_BUTTON,
    _NIK_UNDER_17_VALIDATION_TEXT,
    _REGISTRATION_REQUEST_LIMITED_MESSAGE_EXACT,
    _REGISTRATION_REQUEST_LIMITED_MODAL_TITLE,
    _REGISTRATION_REQUEST_LIMITED_TUTUP,
    _UNUSUAL_TRANSACTION_MESSAGE,
    _UNUSUAL_TRANSACTION_MODAL_TITLE,
)
from src.web_automation.pages.dashboard_texts import (
    _PERBARUI_DATA_NIB_PELANGGAN_MESSAGE as _PERBARUI_DATA_NIB_PELANGGAN_MESSAGE,  # noqa: PLC0414  # re-export: tests read it here
)
from src.web_automation.pages.sales_page import (
    TRANSACTION_BLOCKER_ALERT_RE,
)

_PROFILE_NAME_SELECTOR = "#__next .styles_wrapper__ASq0Q .mantine-Text-root"


class DashboardUnavailableError(RuntimeError):
    """The dashboard could not be made usable for customer entry."""


class Dashboard(
    DashboardCustomerEntry,
    DashboardCustomerType,
    DashboardCustomerDataPrompts,
    DashboardPrecheckDialogs,
    DashboardInteractionDebug,
    BasePage,
):
    _DASHBOARD_PROBE_TIMEOUT_MS = 800
    _DASHBOARD_READY_TIMEOUT_MS = 8000
    _PROFILE_NAME_READY_TIMEOUT_MS = 15000
    _PROFILE_NAME_STABILITY_TIMEOUT_MS = 5000

    def __init__(self, page: Page) -> None:
        super().__init__(page)
        self.profile_name = page.locator(_PROFILE_NAME_SELECTOR).first

        self.current_stock = page.get_by_text("Tabung").first

        self.catat_penjualan_tile = page.get_by_text(
            "Catat Penjualan", exact=True
        ).first

        self.zero_stock_modal = page.locator(
            "section[role='dialog']:has("
            "h6.mantine-Text-root.mantine-Title-root:"
            "has-text('Stok Tabung Kosong'))"
        ).first

        self.zero_stock_modal_title = (
            self.zero_stock_modal.locator("h6.mantine-Text-root.mantine-Title-root")
            .filter(
                has_text=re.compile(
                    r"^\s*Stok Tabung Kosong\s*$",
                    re.IGNORECASE,
                )
            )
            .first
        )

        self.zero_stock_modal_tutup = (
            self.zero_stock_modal.get_by_role("button")
            .filter(
                has_text=re.compile(
                    r"^\s*TUTUP\s*$",
                    re.IGNORECASE,
                )
            )
            .first
        )

        self.nik_input = page.get_by_placeholder(
            "Masukkan 16 digit NIK Pelanggan", exact=True
        )

        self.lanjutkan_penjualan_button = page.get_by_role(
            "button", name="LANJUTKAN PENJUALAN"
        )

        self.cek_pesanan_button = page.get_by_role("button", name="CEK PESANAN")

        self.nik_mismatch_modal = (
            page.locator("section")
            .filter(
                has=page.get_by_text("NIK Pelanggan Tidak Padan", exact=True).filter(
                    visible=True
                )
            )
            .filter(visible=True)
            .first
        )
        self.nik_mismatch_continue = (
            self.nik_mismatch_modal.get_by_role(
                "button", name="LANJUTKAN Penjualan", exact=True, include_hidden=True
            )
            .filter(visible=True)
            .first
        )
        self.nik_mismatch_tutup = (
            self.nik_mismatch_modal.get_by_role(
                "button", name="Tutup", exact=True, include_hidden=True
            )
            .filter(visible=True)
            .first
        )

        self.transaction_blocker_alert = (
            page.locator(
                ".styles_alertInfo__WvEN4 .styles_content__fqQml > "
                "span:nth-child(1):visible, div.mantine-Text-root:visible"
            )
            .filter(has_text=TRANSACTION_BLOCKER_ALERT_RE)
            .first
        )

        jenis_pelanggan_marker = re.compile(
            r"Jenis\s+Pelanggan|"
            r"Pelanggan\s+Terdaftar|"
            r"pilihan\s+jenis\s+pelanggan",
            re.IGNORECASE,
        )

        # Mantine portals may leave stale/aria-hidden dialog copies in the DOM.
        # Scope all interactions to the currently visible modal section.
        self.jenis_pelanggan_modal = (
            page.locator("section")
            .filter(has_text=jenis_pelanggan_marker)
            .filter(visible=True)
            .first
        )

        self.jenis_pelanggan_lanjutkan_penjualan_button = (
            self.jenis_pelanggan_modal.locator("button")
            .filter(
                has_text=re.compile(
                    r"^\s*LANJUTKAN\s+PENJUALAN\s*$",
                    re.IGNORECASE,
                )
            )
            .filter(visible=True)
            .first
        )

        self.pelanggan_tidak_terdaftar_title = (
            page.locator(
                "section[role='dialog'] h5.mantine-Text-root.mantine-Title-root"
            )
            .filter(
                has_text=re.compile(r"^\s*Pelanggan Tidak Terdaftar\s*$", re.IGNORECASE)
            )
            .first
        )

        self.pelanggan_tidak_terdaftar_modal = page.locator(
            "section[role='dialog']:has(h5.mantine-Text-root.mantine-Title-root:has-text('Pelanggan Tidak Terdaftar'))"
        ).first

        self.pelanggan_tidak_terdaftar_tutup = (
            self.pelanggan_tidak_terdaftar_modal.get_by_role("button")
            .filter(has_text=re.compile(r"^\s*tutup\s*$", re.IGNORECASE))
            .first
        )

        registration_request_limited_heading = (
            page.locator("h1, h2, h3, h4, h5, h6")
            .filter(has_text=_REGISTRATION_REQUEST_LIMITED_MODAL_TITLE)
            .filter(visible=True)
        )
        registration_request_limited_message = (
            page.locator("div.mantine-Text-root")
            .filter(has_text=_REGISTRATION_REQUEST_LIMITED_MESSAGE_EXACT)
            .filter(visible=True)
        )

        # The deployed Mantine portal can be visually displayed beneath an
        # aria-hidden wrapper. Use the visible modal section plus exact semantic
        # descendants instead of accessibility roles, which exclude that live
        # subtree. Visibility filters prevent stale portal copies from winning.
        self.registration_request_limited_modal = (
            page.locator("section")
            .filter(has=registration_request_limited_heading)
            .filter(has=registration_request_limited_message)
            .filter(visible=True)
            .first
        )

        self.registration_request_limited_title = (
            self.registration_request_limited_modal.locator("h1, h2, h3, h4, h5, h6")
            .filter(has_text=_REGISTRATION_REQUEST_LIMITED_MODAL_TITLE)
            .filter(visible=True)
            .first
        )

        self.registration_request_limited_message = (
            self.registration_request_limited_modal.locator("div.mantine-Text-root")
            .filter(has_text=_REGISTRATION_REQUEST_LIMITED_MESSAGE_EXACT)
            .filter(visible=True)
            .first
        )

        self.registration_request_limited_tutup = (
            self.registration_request_limited_modal.locator("button")
            .filter(has_text=_REGISTRATION_REQUEST_LIMITED_TUTUP)
            .filter(visible=True)
            .first
        )

        self.perbarui_data_pelanggan_modal = page.locator(
            'section[role="dialog"]:has(.mantine-Text-root:has-text("Perbarui Data Pelanggan"))'
        )

        self.perbarui_data_pelanggan_tutup = (
            self.perbarui_data_pelanggan_modal.get_by_role("button").filter(
                has_text=re.compile(r"^\s*tutup\s*$", re.IGNORECASE)
            )
        )

        nib_reminder_title = (
            page.locator("div.mantine-Text-root")
            .filter(has_text=_NIB_REMINDER_TITLE)
            .filter(visible=True)
        )

        self.perbarui_data_nib_pelanggan_modal = (
            page.locator("section")
            .filter(has=nib_reminder_title)
            .filter(visible=True)
            .first
        )

        self.perbarui_data_nib_pelanggan_title = (
            self.perbarui_data_nib_pelanggan_modal.locator("div.mantine-Text-root")
            .filter(has_text=_NIB_REMINDER_TITLE)
            .filter(visible=True)
            .first
        )

        self.perbarui_data_nib_pelanggan_lanjut_nanti = (
            self.perbarui_data_nib_pelanggan_modal.locator("button")
            .filter(has_text=_NIB_CONTINUE_LATER_BUTTON)
            .filter(visible=True)
            .first
        )

        self.perbarui_data_nib_pelanggan_tutup = (
            self.perbarui_data_nib_pelanggan_modal.locator("button")
            .filter(has_text=_NIB_TUTUP_BUTTON)
            .filter(visible=True)
            .first
        )

        self.nik_under_17_validation = (
            page.locator("div.mantine-Text-root")
            .filter(
                has_text=re.compile(
                    rf"^\s*{re.escape(_NIK_UNDER_17_VALIDATION_TEXT)}\s*$",
                    re.IGNORECASE,
                )
            )
            .first
        )

        self.invalid_registered_nik_modal = (
            page.get_by_role("dialog")
            .filter(
                has_text=re.compile(
                    re.escape(_INVALID_REGISTERED_NIK_MESSAGE), re.IGNORECASE
                )
            )
            .first
        )

        self.invalid_registered_nik_modal_title = (
            self.invalid_registered_nik_modal.locator(
                "h6.mantine-Text-root.mantine-Title-root"
            )
            .filter(
                has_text=re.compile(
                    rf"^\s*{re.escape(_CANNOT_TRANSACT_MODAL_TITLE)}\s*$",
                    re.IGNORECASE,
                )
            )
            .first
        )

        self.invalid_registered_nik_modal_message = (
            self.invalid_registered_nik_modal.locator("div.mantine-Text-root")
            .filter(
                has_text=re.compile(
                    rf"^\s*{re.escape(_INVALID_REGISTERED_NIK_MESSAGE)}\s*$",
                    re.IGNORECASE,
                )
            )
            .first
        )

        self.invalid_registered_nik_modal_tutup = (
            self.invalid_registered_nik_modal.get_by_role(
                "button",
                name=re.compile(r"^\s*tutup\s*$", re.IGNORECASE),
            ).first
        )

        self.cannot_transact_modal = (
            page.locator("section")
            .filter(
                has=page.locator("h6")
                .filter(
                    has_text=re.compile(
                        rf"^\s*{re.escape(_CANNOT_TRANSACT_MODAL_TITLE)}\s*$"
                    )
                )
                .filter(visible=True)
            )
            .filter(visible=True)
            .first
        )
        self.cannot_transact_modal_tutup = (
            self.cannot_transact_modal.get_by_role(
                "button", name="TUTUP", exact=True, include_hidden=True
            )
            .filter(visible=True)
            .first
        )

        self.fraud_modal = (
            page.locator("section")
            .filter(
                has=page.locator("h6")
                .filter(
                    has_text=re.compile(rf"^\s*{re.escape(_FRAUD_MODAL_TITLE)}\s*$")
                )
                .filter(visible=True)
            )
            .filter(visible=True)
            .first
        )
        self.fraud_modal_tutup = (
            self.fraud_modal.get_by_role(
                "button", name="TUTUP", exact=True, include_hidden=True
            )
            .filter(visible=True)
            .first
        )

        self.cannot_transact_at_base_modal = (
            page.get_by_role("dialog")
            .filter(
                has_text=re.compile(
                    re.escape(_CANNOT_TRANSACT_AT_BASE_TITLE), re.IGNORECASE
                )
            )
            .first
        )

        self.cannot_transact_at_base_modal_title = (
            self.cannot_transact_at_base_modal.locator(
                "h6.mantine-Text-root.mantine-Title-root"
            )
            .filter(
                has_text=re.compile(
                    rf"^\s*{re.escape(_CANNOT_TRANSACT_AT_BASE_TITLE)}\s*$",
                    re.IGNORECASE,
                )
            )
            .first
        )

        self.cannot_transact_at_base_modal_tutup = (
            self.cannot_transact_at_base_modal.get_by_role(
                "button",
                name=re.compile(r"^\s*tutup\s*$", re.IGNORECASE),
            ).first
        )

        self.unusual_transaction_modal = (
            page.get_by_role("dialog")
            .filter(
                has_text=re.compile(
                    re.escape(_UNUSUAL_TRANSACTION_MESSAGE), re.IGNORECASE
                )
            )
            .first
        )
        self.unusual_transaction_modal_title = (
            self.unusual_transaction_modal.locator(
                "h6.mantine-Text-root.mantine-Title-root"
            )
            .filter(
                has_text=re.compile(
                    rf"^\s*{re.escape(_UNUSUAL_TRANSACTION_MODAL_TITLE)}\s*$",
                    re.IGNORECASE,
                )
            )
            .first
        )

        self.unusual_transaction_modal_message = (
            self.unusual_transaction_modal.locator("div.mantine-Text-root")
            .filter(
                has_text=re.compile(
                    rf"^\s*{re.escape(_UNUSUAL_TRANSACTION_MESSAGE)}\s*$", re.IGNORECASE
                )
            )
            .first
        )

        self.unusual_transaction_modal_tutup = (
            self.unusual_transaction_modal.get_by_role(
                "button",
                name=re.compile(r"^\s*tutup\s*$", re.IGNORECASE),
            ).first
        )

        self.failed_puzzle_modal = (
            page.get_by_role("dialog")
            .filter(
                has_text=re.compile(
                    re.escape(_FAILED_PUZZLE_MODAL_TITLE), re.IGNORECASE
                )
            )
            .first
        )

        self.failed_puzzle_modal_title = (
            self.failed_puzzle_modal.get_by_role("heading")
            .filter(
                has_text=re.compile(
                    rf"^\s*{re.escape(_FAILED_PUZZLE_MODAL_TITLE)}\s*$", re.IGNORECASE
                )
            )
            .first
        )

    def _wait_for_profile_name(self, timeout_ms: int) -> str | None:
        # Capture the text in the same browser evaluation that qualifies it.
        try:
            value = self.page.wait_for_function(
                r"""selector => {
                    const profile = document.querySelector(selector);
                    if (!profile || getComputedStyle(profile).visibility !== "visible") {
                        return false;
                    }
                    const {width, height} = profile.getBoundingClientRect();
                    const name = profile.innerText;
                    return width > 0 && height > 0 && /[^\s\p{Dash}]/u.test(name)
                        ? name : false;
                }""",
                arg=_PROFILE_NAME_SELECTOR,
                timeout=timeout_ms,
            )
        except TimeoutError:
            log_print(
                "Dashboard profile name unavailable",
                level="WARNING",
                event="operator.profile_name.unavailable",
            )
            return None

        try:
            name = value.json_value()
        finally:
            value.dispose()
        assert isinstance(name, str)
        return name

    def get_profile_name(self) -> str | None:
        """Read the loaded profile text, or return None if it remains unavailable."""
        name = self._wait_for_profile_name(self._PROFILE_NAME_READY_TIMEOUT_MS)
        if name is not None:
            log_print("Profile name retrieved", name_length=len(name))
        return name

    def assert_profile_name_is(self, expected_name: str) -> None:
        name = self._wait_for_profile_name(self._PROFILE_NAME_STABILITY_TIMEOUT_MS)
        if name is not None and name.split() != expected_name.split():
            raise AssertionError("Dashboard profile name changed")

    def get_current_stock(self, timeout_ms: int = 5000) -> str:
        expect(self.current_stock).to_be_visible(timeout=timeout_ms)
        stock = self.current_stock.inner_text()
        log_print("Current stock retrieved:", stock)
        return stock

    def dismiss_zero_stock_modal(self) -> None:
        self.click_locator(
            self.zero_stock_modal_tutup,
            action_name="closing Stok Tabung Kosong modal",
            expected_text="TUTUP",
            timeout_ms=5000,
            load_state=None,
        )

        try:
            self.zero_stock_modal.wait_for(
                state="hidden",
                timeout=5000,
            )
        except TimeoutError:
            log_print(
                "Stok Tabung Kosong modal remained visible after TUTUP was clicked."
            )

        log_print("Stok Tabung Kosong modal closed")

    def reset_nik_input_or_return_to_dashboard(
        self,
        *,
        reset_action_name: str,
        reset_log: str,
        dashboard_log: str,
    ) -> None:
        try:
            self.nik_input.wait_for(state="visible", timeout=3000)
            self.fill_input(
                self.nik_input,
                "",
                action_name=reset_action_name,
            )
            log_print(reset_log)
        except TimeoutError:
            self.ensure_on_dashboard()
            log_print(dashboard_log)

    def ensure_on_dashboard(self, *, preserve_registration_limit: bool = False) -> None:
        """Restore an actionable dashboard or defer a registration limit to its detector."""
        try:
            self.catat_penjualan_tile.click(
                trial=True, timeout=self._DASHBOARD_PROBE_TIMEOUT_MS
            )
            return
        except PlaywrightError:
            log_print("Dashboard tile is not actionable", level="DEBUG")

        # Exact close/navigation labels only. Exclude controls that can submit a form.
        safe_button = self.page.locator(
            "button:not([type='submit']):not(form button:not([type='button']))"
            ":not([form]), [role='button']:not(button, input)"
        )
        tile_visible = self.catat_penjualan_tile.is_visible()
        for candidate in [
            self.page.get_by_role(
                "button", name=re.compile(r"^kembali ke halaman utama$", re.IGNORECASE)
            ).and_(safe_button),
            self.page.get_by_role(
                "button", name=re.compile(r"^kembali$", re.IGNORECASE)
            ).and_(safe_button),
            self.page.get_by_role("link", name=re.compile(r"^beranda$", re.IGNORECASE)),
            self.page.get_by_role(
                "link", name=re.compile(r"^dashboard$", re.IGNORECASE)
            ),
            self.page.get_by_role(
                "button", name=re.compile(r"^tutup$", re.IGNORECASE)
            ).and_(safe_button),
        ]:
            try:
                if preserve_registration_limit and self._is_visible(
                    self.registration_request_limited_modal
                ):
                    return
                if tile_visible and not candidate.is_visible():
                    continue
                candidate.click(timeout=700)
                self.catat_penjualan_tile.click(
                    trial=True, timeout=self._DASHBOARD_PROBE_TIMEOUT_MS
                )
                return
            except PlaywrightError:
                log_print(
                    "Dashboard navigation candidate was not usable", level="DEBUG"
                )

        if preserve_registration_limit and self._is_visible(
            self.registration_request_limited_modal
        ):
            return
        try:
            self.page.keyboard.press("Escape")
            self.catat_penjualan_tile.click(
                trial=True, timeout=self._DASHBOARD_READY_TIMEOUT_MS
            )
        except PlaywrightError as exc:
            raise DashboardUnavailableError(
                "Catat Penjualan is not actionable after dashboard recovery"
            ) from exc

    def _read_simple_warning_modal_reason_if_present(
        self,
        *,
        modal: Locator,
        detect_timeout: int,
        missing_log: str,
        title_locator: Locator | None = None,
        title_fallback: str = "",
        title_detect_log: str = "Detected modal title",
        message_locator: Locator | None = None,
        message_fallback: str = "",
        message_detect_log: str = "Detected modal message",
        missing_content_log: str = "Warning modal became visible without the expected title or message.",
    ) -> str | None:
        return SimpleWarningModal(modal).read_reason(
            log=log_print,
            detect_timeout=detect_timeout,
            missing_log=missing_log,
            title_locator=title_locator,
            title_fallback=title_fallback,
            title_detect_log=title_detect_log,
            message_locator=message_locator,
            message_fallback=message_fallback,
            message_detect_log=message_detect_log,
            missing_content_log=missing_content_log,
        )

    @staticmethod
    def _is_visible(locator: Locator) -> bool:
        try:
            try:
                return locator.is_visible(timeout=100)
            except TypeError:
                return locator.is_visible()
        except AttributeError, PlaywrightError:
            return False

    def _has_visible_dialog(self) -> bool:
        try:
            return self.page.locator("[role='dialog']:visible").count() > 0
        except PlaywrightError:
            return False

    def _has_visible_blocking_transaction_dialog(self) -> bool:
        """
        Compatibility guard used by is_transaction_form_ready().

        At this stage any visible dialog blocks interaction with the transaction
        form until the central modal handler resolves it.
        """
        return self._is_visible(self.fraud_modal) or self._has_visible_dialog()
