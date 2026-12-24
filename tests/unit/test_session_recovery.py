from __future__ import annotations

from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock, call

import pytest

from src.business_workflow.pacing.rate_limiter import LoginRetryRateLimiter
from src.business_workflow.session_recovery.session_recovery import (
    SessionRecoveryService,
)


def test_dashboard_locator_failure_falls_back_to_hard_navigation():
    events = []

    class Page:
        url = "https://app.test/update-data-customer"

        def goto(self, url):
            events.append(("goto", url))
            self.url = url

        def wait_for_load_state(self, state):
            events.append(("load", state))

    page = Page()

    class Dashboard:
        def ensure_on_dashboard(self):
            events.append("dashboard")
            if page.url.endswith("update-data-customer"):
                raise AssertionError("Locator expected to be visible: Catat Penjualan")

    service = SessionRecoveryService(
        page=page,
        config=SimpleNamespace(url_application="https://app.test/dashboard"),
        dashboard=Dashboard(),
        login=SimpleNamespace(),
        load_state="load",
        logged_out_check_timeout_ms=500,
        session_probe_interval_ms=1000,
        login_page_detector=lambda *_args, **_kwargs: False,
    )

    service.handle_session_recovery()

    assert events == [
        "dashboard",
        ("goto", "https://app.test/dashboard"),
        ("load", "load"),
        "dashboard",
    ]


def test_login_page_fallback_waits_via_retry_limiter_before_reauthentication() -> None:
    events: list[object] = []

    class FakePage:
        def goto(self, url: str) -> None:
            events.append(("goto", url))

        def wait_for_load_state(self, state: str) -> None:
            events.append(("load", state))

    class FakeDashboard:
        def ensure_on_dashboard(self) -> None:
            events.append("dashboard")

    class FakeLogin:
        def login(self, email: str, pin: str) -> None:
            events.append(("login", email, pin))

    class FakeLoginRetryRateLimiter:
        def wait_before_retry(self, page, account_key: str) -> None:
            events.append(("rate_limit", page, account_key))

    page = FakePage()
    service = SessionRecoveryService(
        page=page,
        config=SimpleNamespace(
            operator_id="operator_01",
            email_user="tester@example.com",
            pin_user="123456",
            url_application="https://app.test/",
        ),
        dashboard=FakeDashboard(),
        login=FakeLogin(),
        load_state="load",
        logged_out_check_timeout_ms=500,
        session_probe_interval_ms=1_000,
        login_page_detector=lambda *_args, **_kwargs: True,
        login_retry_rate_limiter=cast(
            LoginRetryRateLimiter, FakeLoginRetryRateLimiter()
        ),
    )

    service.handle_session_recovery()

    assert events == [
        ("rate_limit", page, "operator_01"),
        ("goto", "https://app.test/"),
        ("load", "load"),
        ("login", "tester@example.com", "123456"),
        ("load", "load"),
        "dashboard",
    ]


@pytest.mark.parametrize("stop_at", [None, "wait", "open"])
def test_login_after_a_hold_is_paced_and_stops_before_the_credentials(stop_at) -> None:
    shop = Mock()
    shop.limiter.wait_before_retry.return_value = stop_at != "wait"
    config = SimpleNamespace(
        operator_id="operator_01",
        email_user="tester@example.com",
        pin_user="123456",
        url_application="https://app.test/",
    )
    service = SessionRecoveryService(
        page=shop.page,
        config=config,
        dashboard=shop.dashboard,
        login=shop.login,
        load_state="load",
        logged_out_check_timeout_ms=500,
        session_probe_interval_ms=1_000,
        login_page_detector=lambda *_args, **_kwargs: True,
        login_retry_rate_limiter=shop.limiter,
    )

    def should_stop() -> bool:
        return stop_at == "open"

    assert service.login_after_hold(should_stop) is (stop_at is None)
    opened = [
        call.page.goto("https://app.test/"),
        call.page.wait_for_load_state("load"),
    ]
    signed_in = [
        call.login.login("tester@example.com", "123456"),
        call.page.wait_for_load_state("load"),
        call.dashboard.ensure_on_dashboard(),
    ]
    assert shop.mock_calls == [
        call.limiter.wait_before_retry(
            shop.page, "operator_01", should_stop=should_stop
        ),
        *([] if stop_at == "wait" else opened),
        *(signed_in if stop_at is None else []),
    ]
