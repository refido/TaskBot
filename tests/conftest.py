from collections.abc import Callable

import pytest
from playwright.sync_api import BrowserContext, Page, Route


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
