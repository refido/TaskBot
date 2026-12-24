from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from time import sleep

import pytest
from playwright.sync_api import BrowserContext, Page, Route


@pytest.fixture(autouse=True)
def _own_private_values() -> Iterator[None]:
    """Forget the credentials a test registers, so they redact nothing in the next one.

    The application keeps them for the whole process on purpose. Tests share a process,
    and a dummy PIN of one test is part of a synthetic ID in another (F792).
    """
    # Imported here: test_synthetic_page loads this file without the repository root.
    from src.shared import privacy

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(privacy, "_private_values", set(privacy._private_values))
        yield


def _until_a_day_fits(now: datetime) -> float:
    """Seconds until a test that takes at most three minutes stays inside one day.

    The first 90 seconds are skipped too: these tests add sales up to a minute old, and
    one at 00:00 that must stay outside every attempt's window.
    """
    first = now.replace(hour=0, minute=1, second=30, microsecond=0)
    last = now.replace(hour=23, minute=57, second=0, microsecond=0)
    if now < first:
        return (first - now).total_seconds()
    if now >= last:
        return (first + timedelta(days=1) - now).total_seconds()
    return 0


@pytest.fixture
def away_from_midnight() -> None:
    """Wait out midnight in WIB before a test whose browser and shop use the real clock.

    A sale and its Rekap check on two different days are held for review, as they should
    be. Tests that can fix the clock use `settlement_run.fix_clock` instead.
    """
    sleep(_until_a_day_fits(datetime.now(timezone(timedelta(hours=7)))))


@pytest.fixture
def synthetic_page(new_context: Callable[..., BrowserContext]) -> Page:
    """Use inline HTML. Playwright's separate API request clients bypass routing."""
    return _new_synthetic_page(new_context(service_workers="block"))


def _new_synthetic_page(context: BrowserContext) -> Page:
    def handle_request(route: Route) -> None:
        if route.request.url.startswith(("about:", "data:")):
            route.continue_()
        else:
            route.abort()

    context.route("**/*", handle_request)
    # Reject before connecting, including on the initial document used by set_content.
    context.add_init_script(
        """globalThis.WebSocket = new Proxy(globalThis.WebSocket, {
            construct() {
                throw new DOMException("Synthetic pages disable WebSockets", "SecurityError");
            }
        });"""
    )
    return context.new_page()
