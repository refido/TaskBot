from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock
from urllib.parse import quote

import pytest
from playwright.sync_api import Page, TimeoutError

from src.business_workflow.customer_transaction.transaction_prechecks import (
    TransactionPrechecksService,
)
from src.business_workflow.customer_transaction.transaction_processor import (
    TransactionProcessor,
)
from src.business_workflow.session_recovery.session_recovery import (
    SessionRecoveryService,
)
from src.shared.config import Config
from src.shared.customer_workflow import (
    CustomerState,
    PrecheckAction,
    UnexpectedCustomerStateError,
)
from src.shared.logging_utils import logger
from src.shared.privacy import artifact_nik
from src.web_automation.browser_session.session_state import is_login_page
from src.web_automation.pages.dashboard_page import Dashboard

TILE = """
<button onclick="document.body.dataset.opened = 'yes'">Catat Penjualan</button>
"""
OVERLAY = """
<section role="dialog" style="position: fixed; inset: 0; background: white">
  <h2>Shop notice</h2>
</section>
"""


def dashboard_url(html: str = TILE) -> str:
    return "data:text/html," + quote(html)


def recovery_for(page: Page, dashboard: Dashboard, url: str) -> SessionRecoveryService:
    return SessionRecoveryService(
        page=page,
        config=SimpleNamespace(url_application=url),
        dashboard=dashboard,
        login=SimpleNamespace(),
        load_state="load",
        logged_out_check_timeout_ms=100,
        session_probe_interval_ms=1000,
        login_page_detector=lambda *_args, **_kwargs: False,
    )


def test_visible_tile_blocked_after_customer_recovers_on_hard_navigation(
    synthetic_page: Page,
) -> None:
    page = synthetic_page
    page.set_content(TILE)
    dashboard = Dashboard(page)
    recovery = recovery_for(page, dashboard, dashboard_url())

    dashboard.catat_penjualan_tile.click(timeout=2500)
    assert page.locator("body").get_attribute("data-opened") == "yes"
    page.evaluate(
        """html => {
        delete document.body.dataset.opened;
        document.body.insertAdjacentHTML('beforeend', html);
    }""",
        OVERLAY,
    )

    assert dashboard.catat_penjualan_tile.is_visible()
    with pytest.raises(TimeoutError, match="intercepts pointer events"):
        dashboard.catat_penjualan_tile.click(timeout=1000)
    recovery.handle_session_recovery()
    # The next customer's real click must work, and the trial must not open the form.
    assert page.locator("body").get_attribute("data-opened") is None
    dashboard.catat_penjualan_tile.click(timeout=2500)
    assert page.locator("body").get_attribute("data-opened") == "yes"
    assert page.url == dashboard_url()


@pytest.mark.parametrize(
    "dismissal",
    [
        '<button onclick="this.parentElement.remove()">TUTUP</button>',
        """<script>document.addEventListener('keydown', event => {
            if (event.key === 'Escape') document.querySelector('[role=dialog]').remove();
        });</script>""",
    ],
    ids=["exact-close", "escape"],
)
def test_safe_overlay_dismissal_keeps_current_page(
    synthetic_page: Page, dismissal: str
) -> None:
    page = synthetic_page
    distractors = """
      <button onclick="document.body.dataset.bad = 'partial'">TUTUP DAN PROSES PENJUALAN</button>
      <button type="submit" onclick="document.body.dataset.bad = 'explicit-submit'">KEMBALI</button>
      <form><button onclick="document.body.dataset.bad = 'submit'; return false">KEMBALI</button></form>
    """
    page.set_content(
        TILE + OVERLAY.replace("</section>", distractors + dismissal + "</section>")
    )
    dashboard = Dashboard(page)

    recovery_for(page, dashboard, dashboard_url()).handle_session_recovery()

    assert page.url == "about:blank"
    assert not page.get_by_role("dialog").is_visible()
    assert page.locator("body").get_attribute("data-bad") is None
    assert page.locator("body").get_attribute("data-opened") is None
    dashboard.catat_penjualan_tile.click(timeout=2500)


def test_dashboard_check_preserves_registration_limit_for_prechecks(
    synthetic_page: Page,
) -> None:
    page = synthetic_page
    page.set_content(
        TILE
        + """
        <section role="dialog" style="position: fixed; inset: 0; background: white">
          <h2>Tidak Dapat Melanjutkan Pendaftaran Pelanggan</h2>
          <div class="mantine-Text-root">
            Terlalu banyak melakukan permintaan pendaftaran untuk NIK pelanggan ini.
            Silakan coba lagi di hari berikutnya.
          </div>
          <button onclick="this.parentElement.remove()">Tutup</button>
        </section>
        """
    )
    page.evaluate("""document.addEventListener('keydown', event => {
        if (event.key === 'Escape') document.querySelector('section').remove();
    });""")
    dashboard = Dashboard(page)

    dashboard.ensure_on_dashboard(preserve_registration_limit=True)

    assert dashboard.get_visible_precheck_modal() == "registration_request_limited"
    assert page.locator("body").get_attribute("data-opened") is None


def test_hard_navigation_still_reauthenticates(
    synthetic_page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = synthetic_page
    page.set_content(TILE + OVERLAY)
    dashboard = Dashboard(page)
    login_url = dashboard_url("<button>Masuk</button>")
    recovery = recovery_for(page, dashboard, login_url)

    recovery.login_page_detector = is_login_page
    recovery.config.email_user = "fixture@example.invalid"
    recovery.config.pin_user = "123456"
    recovery.login = SimpleNamespace(
        login=Mock(side_effect=lambda *_: page.set_content(TILE))
    )
    limiter = Mock()
    monkeypatch.setattr(recovery, "login_retry_rate_limiter", limiter)

    recovery.handle_session_recovery()

    limiter.wait_before_retry.assert_called_once()
    recovery.login.login.assert_called_once_with("fixture@example.invalid", "123456")
    dashboard.catat_penjualan_tile.click(timeout=2500)


QUEUE = ["9000000000000001", "9000000000000002", "9000000000000003", "9000000000000004"]


@pytest.fixture
def processor_factory(
    synthetic_page: Page, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str], tuple[TransactionProcessor, Mock]]:
    def create(html: str) -> tuple[TransactionProcessor, Mock]:
        page = synthetic_page
        reporter = Mock()
        config = SimpleNamespace(
            nik=QUEUE,
            url_application=dashboard_url(html),
            run_context=SimpleNamespace(run_dir=tmp_path),
        )
        processor = TransactionProcessor(cast(Config, config), page, reporter, Mock())

        def open_fixture_tile(_nik: str) -> str:
            processor.dashboard.catat_penjualan_tile.click(timeout=1000)
            return "ready"

        # Keep the real tile, actionability, recovery service and queue loop. The
        # fixture ends at customer entry and has no sale or puzzle controls.
        monkeypatch.setattr(processor.dashboard, "catat_penjualan", open_fixture_tile)
        return processor, reporter

    return create


@pytest.mark.parametrize("trigger", ["navigation", "unknown-state", "precheck-click"])
def test_persistent_overlay_stops_queue_after_three_customers(
    synthetic_page: Page,
    processor_factory: Callable[[str], tuple[TransactionProcessor, Mock]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    trigger: str,
) -> None:
    page = synthetic_page
    html = TILE + OVERLAY.replace("Shop notice", "Stok Tabung Kosong").replace(
        'role="dialog"', 'role="alertdialog"'
    )
    page.set_content(html)
    processor, reporter = processor_factory(html)
    if trigger != "navigation":
        monkeypatch.setattr(processor, "_navigate_to_transaction", lambda _nik: "ready")

        def fail_in_prechecks(*_args: Any, **_kwargs: Any) -> PrecheckAction:
            if trigger == "unknown-state":
                raise UnexpectedCustomerStateError(
                    "No known customer state became visible"
                )
            processor.dashboard.catat_penjualan_tile.click(timeout=1000)
            pytest.fail("The overlay should intercept the precheck")

        monkeypatch.setattr(processor, "_handle_pre_checks", fail_in_prechecks)
    monkeypatch.setattr(Dashboard, "_DASHBOARD_READY_TIMEOUT_MS", 250)
    hard_navigations: list[str] = []
    page.on("framenavigated", lambda frame: hard_navigations.append(frame.url))
    events: list[dict[str, Any]] = []
    sink = logger.add(lambda message: events.append(dict(message.record["extra"])))
    try:
        stop_reason = processor.process_all_niks()
    finally:
        logger.remove(sink)

    assert [call.args[0] for call in reporter.start_item.call_args_list] == QUEUE[:3]
    assert [call.args[0] for call in reporter.error.call_args_list] == QUEUE[:3]
    assert stop_reason == "dashboard_unusable"
    if trigger != "precheck-click":
        reporter.record_retry.assert_not_called()
    assert hard_navigations == [dashboard_url(html)] * 3
    assert [
        event["consecutive_failures"]
        for event in events
        if event.get("event") == "transaction.dashboard_unusable"
    ] == [3]
    screens = [
        event
        for event in events
        if event.get("event") == "transaction.navigation.dialog"
    ]
    expected_screens = 0 if trigger == "precheck-click" else 3
    assert [(screen["dialog_role"], screen["dialog_title"]) for screen in screens] == [
        ("alertdialog", "Stok Tabung Kosong")
    ] * expected_screens
    label = (
        "unknown_customer_state"
        if trigger == "unknown-state"
        else "customer_navigation_failed"
    )
    expected_artifacts = [
        f"{artifact_nik(nik)}_{label}.png" for nik in QUEUE[:expected_screens]
    ]
    assert sorted(
        artifact.name
        for artifact in tmp_path.glob("artifacts/screenshots/operator_01/*.png")
    ) == sorted(expected_artifacts)


@pytest.mark.parametrize("interruption", ["normal", "outer-error"])
def test_usable_dashboard_breaks_consecutive_failure_streak(
    synthetic_page: Page,
    processor_factory: Callable[[str], tuple[TransactionProcessor, Mock]],
    monkeypatch: pytest.MonkeyPatch,
    interruption: str,
) -> None:
    page = synthetic_page
    html = TILE + OVERLAY
    page.set_content(html)
    processor, reporter = processor_factory(html)
    later_customer = "9000000000000005"
    processor.config.nik = [*QUEUE, later_customer]
    monkeypatch.setattr(Dashboard, "_DASHBOARD_READY_TIMEOUT_MS", 250)
    monkeypatch.setattr(
        processor, "_handle_pre_checks", lambda *_args, **_kwargs: PrecheckAction.SKIP
    )
    reporter.start_item.side_effect = lambda nik: page.set_content(
        TILE if nik in {QUEUE[2], later_customer} else html
    )
    if interruption == "outer-error":
        process_customer = processor.process_single_nik

        def process_with_isolated_error(nik: str) -> None:
            if nik == QUEUE[2]:
                reporter.start_item(nik)
                raise LookupError("isolated customer error")
            process_customer(nik)

        monkeypatch.setattr(
            processor, "process_single_nik", process_with_isolated_error
        )
    events: list[dict[str, Any]] = []
    sink = logger.add(lambda message: events.append(dict(message.record["extra"])))
    try:
        processor.process_all_niks()
    finally:
        logger.remove(sink)

    assert [call.args[0] for call in reporter.start_item.call_args_list] == [
        *QUEUE,
        later_customer,
    ]
    assert [call.args[0] for call in reporter.error.call_args_list] == [
        *QUEUE[:2],
        QUEUE[3],
    ]
    assert all(
        event.get("event") != "transaction.dashboard_unusable" for event in events
    )


def test_unknown_screen_is_captured_before_recovery_and_queue_continues(
    synthetic_page: Page,
    processor_factory: Callable[[str], tuple[TransactionProcessor, Mock]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    page = synthetic_page
    page.set_content(
        TILE + OVERLAY.replace("Shop notice", "Shop notice private fixture name")
    )
    processor, reporter = processor_factory(TILE)
    monkeypatch.setattr(Dashboard, "_DASHBOARD_READY_TIMEOUT_MS", 250)
    service = processor._get_precheck_service()
    monkeypatch.setattr(service, "CUSTOMER_STATE_WAIT_TIMEOUT_MS", 1)
    monkeypatch.setattr(
        service,
        "resolve_customer_state",
        lambda **_kwargs: (
            CustomerState.UNKNOWN
            if page.get_by_role("dialog").is_visible()
            else CustomerState.TRANSACTION_READY
        ),
    )
    original_prechecks = TransactionPrechecksService.handle_pre_checks

    def before_sale(nik: str, started_at: str, **kwargs: Any) -> PrecheckAction:
        assert (
            original_prechecks(service, nik, started_at, **kwargs)
            is PrecheckAction.CONTINUE
        )
        return PrecheckAction.SKIP

    # Leave the first page on the unknown precheck screen and let later entries
    # use the real fixture tile once recovery has navigated away.
    navigate = processor._navigate_to_transaction
    monkeypatch.setattr(
        processor,
        "_navigate_to_transaction",
        lambda nik: (
            "ready" if page.get_by_role("dialog").is_visible() else navigate(nik)
        ),
    )
    monkeypatch.setattr(processor, "_handle_pre_checks", before_sale)
    events: list[dict[str, Any]] = []
    sink = logger.add(lambda message: events.append(dict(message.record["extra"])))
    try:
        processor.process_all_niks()
    finally:
        logger.remove(sink)

    assert [call.args[0] for call in reporter.start_item.call_args_list] == QUEUE
    reporter.error.assert_not_called()
    (artifact,) = tmp_path.glob(
        "artifacts/screenshots/operator_01/*_unknown_customer_state.png"
    )
    assert artifact.read_bytes().startswith(b"\x89PNG")
    (screen,) = [
        event
        for event in events
        if event.get("event") == "transaction.navigation.dialog"
    ]
    assert screen["dialog_role"] == "dialog"
    assert screen["dialog_title"] == "[redacted]"
    assert "private fixture name" not in str(screen)
