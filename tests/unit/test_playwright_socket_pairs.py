"""Proxied shop sockets are kept only while open, and never outlive the session (F747).

The routes are stand-ins for Playwright's sync ``WebSocketRoute``: Playwright reports a
closed side on the route's channel, which page and server endpoints share. The real
browser path is measured by ``tests/harness/socket_retention.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

import pytest
from playwright.sync_api import WebSocketRoute

from src.web_automation.browser_session.playwright_session import PlaywrightSession


class _Channel:
    def __init__(self) -> None:
        self.listeners: dict[str, list[Callable[..., None]]] = {}

    def on(self, event: str, callback: Callable[..., None]) -> None:
        self.listeners.setdefault(event, []).append(callback)

    def emit(self, event: str) -> None:
        for callback in list(self.listeners.get(event, [])):
            callback({"code": 1000, "reason": "", "wasClean": True})


class _Route:
    """A page endpoint; ``connect_to_server`` returns its server endpoint."""

    def __init__(
        self,
        name: str,
        log: list[str],
        *,
        channel: _Channel | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        self.name = name
        self.log = log
        self.channel = channel
        if channel is not None:
            self._impl_obj = SimpleNamespace(_channel=channel)
        self.fail_close = False
        self.after_close = on_close

    def connect_to_server(self) -> _Route:
        self.log.append(f"{self.name}.connect")
        return _Route(f"{self.name}.server", self.log, channel=self.channel)

    def close(self, code: int | None = None, reason: str | None = None) -> None:
        self.log.append(f"{self.name}.close")
        if self.after_close is not None:
            self.after_close()
        if self.fail_close:
            raise RuntimeError("synthetic close failure")

    # Either would replace Playwright's forwarding; the session must never call them.
    def on_close(self, handler: object) -> None:
        self.log.append(f"{self.name}.on_close")

    def on_message(self, handler: object) -> None:
        self.log.append(f"{self.name}.on_message")


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> PlaywrightSession:
    for name in ("DEBUG", "PWDEBUG", "TASKBOT_INTERACTION_DEBUG"):
        monkeypatch.delenv(name, raising=False)
    created = PlaywrightSession(
        cast(Any, SimpleNamespace(headless=True)), rekap_shadow=True
    )
    created._rekap_socket_guard = True  # As after a successful route_web_socket.
    return created


def _open(session: PlaywrightSession, route: _Route) -> None:
    session._route_shop_socket(cast(WebSocketRoute, route))


def _pages(session: PlaywrightSession) -> list[object]:
    return [pair[0] for pair in session._shop_sockets]


def test_closed_pairs_are_forgotten_and_forwarding_is_left_alone(
    session: PlaywrightSession,
) -> None:
    log: list[str] = []
    first = _Route("first", log, channel=_Channel())
    second = _Route("second", log, channel=_Channel())
    _open(session, first)
    _open(session, second)
    assert _pages(session) == [first, second]

    assert first.channel is not None and second.channel is not None
    first.channel.emit("closeServer")  # The shop closed it; Playwright tells the page.
    assert _pages(session) == [second]
    second.channel.emit("closePage")  # The page closed it, and then the server side.
    second.channel.emit("closeServer")
    assert session._shop_sockets == []
    # Nothing was closed, connected again or given a handler by the session.
    assert log == ["first.connect", "second.connect"]


def test_pairs_without_a_known_channel_stay_until_read_mode(
    session: PlaywrightSession,
) -> None:
    log: list[str] = []
    route = _Route("plain", log)  # No Playwright internals to listen on.
    _open(session, route)
    assert _pages(session) == [route]
    assert session.prepare_rekap_shadow() is True
    assert session._shop_sockets == []
    assert log == ["plain.connect", "plain.close", "plain.server.close"]


def test_read_mode_closes_each_open_endpoint_once_despite_failures(
    session: PlaywrightSession,
) -> None:
    log: list[str] = []
    channels = [_Channel() for _ in range(3)]
    routes = [
        _Route("a", log, channel=channels[0]),
        # Closing b makes Playwright report c's server side closed meanwhile.
        _Route(
            "b",
            log,
            channel=channels[1],
            on_close=lambda: channels[2].emit("closeServer"),
        ),
        _Route("c", log, channel=channels[2]),
    ]
    routes[0].fail_close = True
    for route in routes:
        _open(session, route)
    del log[:]
    assert session.prepare_rekap_shadow() is True
    assert session._shop_sockets == []
    expected = [f"{name}{side}.close" for name in "abc" for side in ("", ".server")]
    assert sorted(log) == sorted(expected)
    assert len(log) == len(expected)
    # A socket the page opens now stays unconnected, as before.
    late = _Route("late", log, channel=_Channel())
    _open(session, late)
    assert session._shop_sockets == []
    assert "late.connect" not in log


def test_teardown_forgets_open_pairs_without_closing_them_and_repeats_safely(
    session: PlaywrightSession,
) -> None:
    log: list[str] = []
    channel = _Channel()
    _open(session, _Route("open", log, channel=channel))
    _open(session, _Route("other", log, channel=_Channel()))
    session._cleanup(context_manager_failed=False)
    assert session._shop_sockets == []
    session._cleanup(
        context_manager_failed=True
    )  # A second cleanup, as after a failure.
    channel.emit("closePage")  # Playwright reports the close of the context late.
    assert session._shop_sockets == []
    # Closing the context ends them; the session never closes one by one at teardown.
    assert log == ["open.connect", "other.connect"]
