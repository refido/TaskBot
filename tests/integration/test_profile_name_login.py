import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock
from urllib.parse import quote

import pytest
from playwright.sync_api import Page

from src.shared.config import Config
from src.shared.logging_utils import logger
from src.web_automation.browser_session.playwright_session import PlaywrightSession
from src.web_automation.pages.dashboard_page import Dashboard

FIRST_VALUE = "A" * 12
SECOND_VALUE = "B" * 13
LOGIN = """
<div class="mantine-TextInput-root"><label>Email</label><input></div>
<div class="mantine-TextInput-root"><label>PIN</label><input></div>
<button>MASUK</button>
"""
HOME = """
<main id="__next">
  <div class="styles_wrapper__ASq0Q"><span class="mantine-Text-root"></span></div>
  <span>0 Tabung</span>
  <button>Catat Penjualan</button>
</main>
"""


def config_for(
    initial: str, *, delay: int | None = None, loaded: str = FIRST_VALUE
) -> Config:
    html = (
        LOGIN
        + f"""
    <script>
    document.querySelector('button').addEventListener('click', () => {{
      document.body.innerHTML = {json.dumps(HOME)};
      const profile = document.querySelector('.mantine-Text-root');
      profile.textContent = {json.dumps(initial)};
      const delay = {json.dumps(delay)};
      if (delay !== null) {{
        setTimeout(() => {{ profile.textContent = {json.dumps(loaded)}; }}, delay);
      }}
    }});
    </script>
    """
    )
    return cast(
        "Config",
        SimpleNamespace(
            url_application="data:text/html," + quote(html),
            email_user="fixture@example.invalid",
            pin_user="000000",
            headless=True,
        ),
    )


def initialize(page: Page, config: Config) -> PlaywrightSession:
    session = PlaywrightSession(config)
    session.page = page
    session.initialize_session()
    return session


def test_delayed_profile_is_real_before_stability_check(
    synthetic_page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert_profile = Dashboard.assert_profile_name_is

    def wait_for_arrival(dashboard: Dashboard, expected: str) -> None:
        # Force the profile response to arrive between the old read and assertion.
        dashboard.page.get_by_text(FIRST_VALUE, exact=True).wait_for(timeout=6000)
        assert_profile(dashboard, expected)

    monkeypatch.setattr(Dashboard, "assert_profile_name_is", wait_for_arrival)
    session = initialize(synthetic_page, config_for("-", delay=1500))
    assert session.profile_name == FIRST_VALUE


@pytest.mark.parametrize("initial", ["-", "–", " \t– — - − ", ""])
def test_unavailable_profile_warns_and_login_continues(
    synthetic_page: Page, monkeypatch: pytest.MonkeyPatch, initial: str
) -> None:
    monkeypatch.setattr(Dashboard, "_PROFILE_NAME_READY_TIMEOUT_MS", 250)
    assert_profile = Mock()
    monkeypatch.setattr(Dashboard, "assert_profile_name_is", assert_profile)
    events: list[tuple[str, str]] = []
    sink = logger.add(
        lambda message: events.append(
            (message.record["extra"]["event"], message.record["level"].name)
        ),
        filter=lambda record: "event" in record["extra"],
    )
    try:
        initialize(synthetic_page, config_for(initial))
    finally:
        logger.remove(sink)

    assert ("operator.profile_name.unavailable", "WARNING") in events
    assert ("operator.login.success", "INFO") in events
    assert_profile.assert_not_called()


def test_different_real_profile_is_fatal_without_logging_names(
    synthetic_page: Page, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert_profile = Dashboard.assert_profile_name_is

    def change_profile(dashboard: Dashboard, expected: str) -> None:
        dashboard.page.get_by_text(expected, exact=True).evaluate(
            "(profile, value) => { profile.textContent = value; }", SECOND_VALUE
        )
        assert_profile(dashboard, expected)

    monkeypatch.setattr(Dashboard, "assert_profile_name_is", change_profile)
    messages: list[str] = []
    sink = logger.add(
        lambda message: messages.append(
            f"{message.record['message']} {message.record['extra']}"
        )
    )
    try:
        with pytest.raises(AssertionError) as failure:
            initialize(synthetic_page, config_for(FIRST_VALUE))
    finally:
        logger.remove(sink)
    assert str(failure.value) == "Dashboard profile name changed"
    assert not any(
        FIRST_VALUE in message or SECOND_VALUE in message for message in messages
    )


def test_two_sessions_initialize_in_parallel_with_slow_profiles() -> None:
    ready = Barrier(2, timeout=30)

    def run(loaded: str) -> None:
        config = config_for("-", delay=2000, loaded=loaded)
        with PlaywrightSession(config, service_workers="block") as session:
            ready.wait()
            session.initialize_session()
            assert session.require_page().get_by_text(loaded, exact=True).is_visible()

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(run, FIRST_VALUE)
        second = pool.submit(run, SECOND_VALUE)
        first.result()
        second.result()
