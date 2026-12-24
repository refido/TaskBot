from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.business_workflow.session_recovery.sale_session_health import SaleSessionHealth
from src.business_workflow.session_recovery.session_recovery import (
    DashboardRecoveryError,
    SessionRecoveryService,
)
from src.web_automation.browser_session.session_state import SessionExpiredError
from src.web_automation.pages.dashboard_page import DashboardUnavailableError

SHOP = "http://127.0.0.1:9"


@pytest.fixture
def shop():
    page = Mock()
    page.url = f"{SHOP}/sale"
    page.is_closed.return_value = False
    page.context.browser.is_connected.return_value = True
    page.evaluate.return_value = "complete"
    page.get_by_role.return_value.is_visible.return_value = False
    page.get_by_role.return_value.first.is_visible.return_value = False
    page.get_by_text.return_value.first.is_visible.return_value = False
    page.locator.return_value.is_visible.return_value = False
    dashboard = Mock()
    dashboard.registration_request_limited_modal.is_visible.return_value = False
    dashboard.zero_stock_modal.is_visible.return_value = False
    return page, dashboard


@pytest.mark.parametrize(
    ("signal", "expected"),
    [
        ("signed_out", "shop_signed_out"),
        ("closed", "shop_page_closed"),
        ("crashed", "shop_page_crashed"),
        ("disconnected", "shop_browser_disconnected"),
        ("error_heading", "shop_error_page"),
        ("http_error", "shop_error_page"),
        ("throttled", "shop_throttled"),
        ("throttle_text", "shop_throttled"),
    ],
)
def test_original_shop_health_veto_survives_later_dashboard(shop, signal, expected):
    page, dashboard = shop
    health = SaleSessionHealth(page, dashboard, SHOP)
    health.start()
    callbacks = dict(call.args for call in page.on.call_args_list)
    if signal == "signed_out":
        page.url = f"{SHOP}/login"
    elif signal == "closed":
        page.is_closed.return_value = True
    elif signal == "crashed":
        callbacks["crash"](page)
    elif signal == "disconnected":
        page.context.browser.is_connected.return_value = False
    elif signal == "error_heading":
        page.get_by_role.return_value.first.is_visible.return_value = True
    elif signal == "throttle_text":
        page.get_by_text.return_value.first.is_visible.return_value = True
    else:
        callbacks["response"](
            SimpleNamespace(
                request=SimpleNamespace(resource_type="xhr"),
                url=f"{SHOP}/response",
                status=429 if signal == "throttled" else 503,
            )
        )
    assert health.inspect() == expected
    page.url = f"{SHOP}/dashboard"
    page.is_closed.return_value = False
    page.context.browser.is_connected.return_value = True
    page.get_by_role.return_value.first.is_visible.return_value = False
    page.get_by_text.return_value.first.is_visible.return_value = False
    assert health.inspect() == expected
    health.close()
    assert page.remove_listener.call_count == len(callbacks)


@pytest.mark.parametrize("login_url", [f"{SHOP}/login", "http://127.0.0.1:8/login"])
@pytest.mark.parametrize(
    ("later", "problem"),
    [
        (None, None),
        (401, None),
        (429, "shop_throttled"),
        (503, "shop_error_page"),
        ("throttle_text", "shop_throttled"),
        ("closed", "shop_page_closed"),
    ],
)
def test_a_problem_after_the_sign_out_is_still_seen(shop, login_url, later, problem):
    """DEC-094: only a plain sign-out may be followed by a login."""
    page, dashboard = shop
    health = SaleSessionHealth(page, dashboard, SHOP)
    health.start()
    callbacks = dict(call.args for call in page.on.call_args_list)
    page.url = login_url
    page.main_frame.url = login_url
    callbacks["framenavigated"](page.main_frame)
    if later == "closed":
        page.is_closed.return_value = True
    elif later == "throttle_text":
        page.get_by_text.return_value.first.is_visible.return_value = True
    elif later is not None:
        callbacks["response"](
            SimpleNamespace(
                request=SimpleNamespace(resource_type="xhr"),
                url=f"{SHOP}/response",
                status=later,
            )
        )
    assert health.inspect() == "shop_signed_out"
    assert health.problem_besides_sign_out() == problem
    assert health.inspect() == "shop_signed_out"


@pytest.mark.parametrize("signed_out", [True, False])
def test_hard_navigation_never_reauthenticates_a_timed_out_sale(shop, signed_out):
    page, dashboard = shop
    login = Mock()
    detector = Mock(side_effect=[False, signed_out])
    dashboard.ensure_on_dashboard.side_effect = DashboardUnavailableError("synthetic")
    service = SessionRecoveryService(
        page=page,
        config=SimpleNamespace(url_application=SHOP),
        dashboard=dashboard,
        login=login,
        load_state="load",
        logged_out_check_timeout_ms=1,
        session_probe_interval_ms=1,
        login_page_detector=detector,
    )
    with pytest.raises(SessionExpiredError if signed_out else DashboardRecoveryError):
        service.recover_dashboard_without_login()
    login.login.assert_not_called()
    page.goto.assert_called_once_with(SHOP)
