"""DEC-073: the sale page records where the return-home button was seen.

Every value is a fixed allow-listed class; no URL, path, query or text leaves the
page object. Browser cases use page-level routes on a reserved `.test` host, so
nothing leaves the process.
"""

from types import SimpleNamespace
from typing import get_args
from unittest.mock import Mock

import pytest
from playwright.sync_api import Page, Route

from src.shared.transaction_outcome import (
    ContainerClass,
    ReceiptWait,
    ReviewFlag,
    RouteClass,
    SaleRouteDiagnostics,
    TransactionOutcome,
    classify_sale_route,
    requires_receipt_review,
)
from src.web_automation.pages import sales_check_page as module

SHOP = "https://shop.test"
TRANSACTION = "trx-0000-synthetic"
RECEIPT = f"{SHOP}/merchant/app/sale/struk?transactionId={TRANSACTION}"
SALE = f"{SHOP}/merchant/app/sale"
DETAIL = (
    f"{SHOP}/merchant/app/transaction-detail?receipt=true&transactionId={TRANSACTION}"
)
CONFIRMED = TransactionOutcome("completed", evidence="KEMBALI KE HALAMAN UTAMA")


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (RECEIPT, "receipt"),
        (DETAIL, "receipt"),
        (f"{SHOP}/merchant/app/sale/struk", "other"),
        (f"{SHOP}/merchant/app/sale/struk?transactionId=", "other"),
        (f"{SHOP}/merchant/app/transaction-detail?transactionId=x", "other"),
        (SALE, "sale_page"),
        (SALE + "/", "sale_page"),
        (f"{SALE}?step=2", "sale_page"),
        (f"{SHOP}/merchant/app", "other"),
        ("http://127.0.0.1:9/submit", "other"),
        ("about:blank", "other"),
        (None, "not_read"),
        (Mock(), "not_read"),
    ],
)
def test_route_class(url: object, expected: str) -> None:
    assert classify_sale_route(url) == expected


def _diagnostics(settled: RouteClass) -> SaleRouteDiagnostics:
    return SaleRouteDiagnostics(settled, settled, "page", "none")


@pytest.mark.parametrize(
    ("settled", "attempts", "held"),
    [
        ("receipt", 1, False),
        ("sale_page", 1, True),
        ("other", 1, True),
        ("not_read", 1, True),
        ("sale_page", 0, True),
        # F696: after a puzzle retry the sale stands on any route.
        ("sale_page", 2, False),
        ("other", 3, False),
        ("receipt", 2, False),
    ],
)
def test_review_rule_holds_only_a_first_attempt_off_the_receipt_route(
    settled: RouteClass, attempts: int, held: bool
) -> None:
    outcome = TransactionOutcome(
        "completed",
        evidence="KEMBALI KE HALAMAN UTAMA",
        diagnostics=_diagnostics(settled),
    )
    assert requires_receipt_review(outcome, attempts) is held


@pytest.mark.parametrize(
    ("route", "settled", "held"),
    [
        # The rule reads the route the wait settled on, not the first one.
        ("sale_page", "receipt", False),
        ("receipt", "sale_page", True),
        ("other", "receipt", False),
    ],
)
def test_review_rule_reads_the_settled_route(
    route: RouteClass, settled: RouteClass, held: bool
) -> None:
    outcome = TransactionOutcome(
        "completed",
        evidence="KEMBALI KE HALAMAN UTAMA",
        diagnostics=SaleRouteDiagnostics(route, settled, "page", "le_500ms"),
    )
    assert requires_receipt_review(outcome, 1) is held


def test_outcome_without_diagnostics_is_never_held() -> None:
    assert requires_receipt_review(CONFIRMED, 1) is False


def test_diagnostics_do_not_change_outcome_equality() -> None:
    assert (
        TransactionOutcome(
            "completed",
            evidence="KEMBALI KE HALAMAN UTAMA",
            diagnostics=_diagnostics("sale_page"),
        )
        == CONFIRMED
    )


def test_log_fields_are_allow_listed() -> None:
    allowed = {
        "outcome_route": set(get_args(RouteClass)),
        "outcome_route_settled": set(get_args(RouteClass)),
        "return_home_container": set(get_args(ContainerClass)),
        "receipt_wait": set(get_args(ReceiptWait)),
        "review_flag": set(get_args(ReviewFlag)),
    }
    fields = SaleRouteDiagnostics(
        classify_sale_route(SALE),
        classify_sale_route(RECEIPT),
        "dialog",
        "le_500ms",
        "off_receipt_first_attempt",
    ).log_fields()
    assert set(fields) == set(allowed)
    for name, value in fields.items():
        assert value in allowed[name]


# Fake page: a fixed clock that advances only through page.wait_for_timeout.


@pytest.fixture
def fake_sale(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(module, "monotonic", lambda: clock[0])
    sale = module.CekPenjualan.__new__(module.CekPenjualan)
    routes = list[str]()

    def advance(ms):
        clock[0] += ms / 1000
        # The route changes when the clock passes the scheduled time.
        while routes and float(routes[0].split("|")[0]) <= clock[0] * 1000:
            sale.page.url = routes.pop(0).split("|", 1)[1]

    sale.page = SimpleNamespace(url=SALE, wait_for_timeout=Mock(side_effect=advance))
    sale.schedule = lambda at_ms, url: routes.append(f"{at_ms}|{url}")
    sale.clock = clock
    for name in (
        "customer_data_required_modal",
        "zero_stock_modal",
        "transaction_blocker_alert",
        "customer_update_success",
    ):
        setattr(
            sale,
            name,
            SimpleNamespace(is_visible=Mock(return_value=False), inner_text=Mock()),
        )
    button = SimpleNamespace(evaluate=Mock(return_value="page"))
    sale.kembali_button = SimpleNamespace(
        is_visible=Mock(return_value=True), first=button
    )
    return sale


def test_receipt_route_at_the_button_completes_without_waiting(fake_sale) -> None:
    fake_sale.page.url = RECEIPT
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome == CONFIRMED
    assert outcome.diagnostics == SaleRouteDiagnostics(
        "receipt", "receipt", "page", "none"
    )
    fake_sale.page.wait_for_timeout.assert_not_called()


def test_receipt_route_after_the_button_settles_within_the_wait(fake_sale) -> None:
    fake_sale.schedule(300, RECEIPT)
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome == CONFIRMED
    assert outcome.diagnostics == SaleRouteDiagnostics(
        "sale_page", "receipt", "page", "le_500ms"
    )
    assert fake_sale.clock[0] == pytest.approx(0.3)


def test_sale_page_that_never_turns_into_the_receipt_stops_after_two_seconds(
    fake_sale,
) -> None:
    fake_sale.kembali_button.first.evaluate.return_value = "dialog"
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome == CONFIRMED
    assert outcome.diagnostics == SaleRouteDiagnostics(
        "sale_page", "sale_page", "dialog", "timeout"
    )
    assert fake_sale.clock[0] == pytest.approx(2.0)


def test_the_wait_is_bounded_even_past_the_outcome_timeout(fake_sale) -> None:
    outcome = fake_sale.wait_for_transaction_outcome(timeout_ms=500)
    assert outcome.status == "completed"
    assert outcome.diagnostics is not None
    assert outcome.diagnostics.receipt_wait == "timeout"
    assert fake_sale.clock[0] == pytest.approx(2.0)


def test_button_hidden_during_the_wait_still_completes(fake_sale) -> None:
    fake_sale.kembali_button.is_visible.side_effect = [True] + [False] * 100
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome.status == "completed"
    assert outcome.diagnostics is not None
    assert outcome.diagnostics.route_settled == "sale_page"


def test_a_blocker_before_the_button_still_wins(fake_sale) -> None:
    fake_sale.zero_stock_modal.is_visible.return_value = True
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome == TransactionOutcome("blocked", "zero_stock", "Stok Tabung Kosong")
    fake_sale.kembali_button.is_visible.assert_not_called()


# Review RD73, coordinator option (b): once the button is seen, only the route
# is watched. An alert after the sale (for example empty stock) never turns the
# sale into a skip; the route rule alone decides whether it is held.
AFTER_SALE_ALERTS = (
    "zero_stock_modal",
    "customer_data_required_modal",
    "transaction_blocker_alert",
    "customer_update_success",
)


def _alert_after_the_button(fake_sale, alert: str) -> None:
    locator = getattr(fake_sale, alert)
    locator.is_visible.side_effect = [False] + [True] * 100
    locator.inner_text.return_value = "Tidak dapat transaksi, stok tabung kosong"


@pytest.mark.parametrize("alert", AFTER_SALE_ALERTS)
def test_an_alert_after_the_button_on_the_receipt_route_is_a_plain_sale(
    fake_sale, alert: str
) -> None:
    _alert_after_the_button(fake_sale, alert)
    fake_sale.schedule(300, RECEIPT)
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome == CONFIRMED
    assert outcome.diagnostics == SaleRouteDiagnostics(
        "sale_page", "receipt", "page", "le_500ms"
    )
    assert requires_receipt_review(outcome, 1) is False


@pytest.mark.parametrize("alert", AFTER_SALE_ALERTS)
@pytest.mark.parametrize(("attempts", "held"), [(1, True), (2, False)])
def test_an_alert_after_the_button_on_the_sale_page_follows_the_route_rule(
    fake_sale, alert: str, attempts: int, held: bool
) -> None:
    _alert_after_the_button(fake_sale, alert)
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome == CONFIRMED
    assert outcome.diagnostics == SaleRouteDiagnostics(
        "sale_page", "sale_page", "page", "timeout"
    )
    # Attempt 1 is held for review; a retry stays a plain sale (F696).
    assert requires_receipt_review(outcome, attempts) is held


def test_the_container_read_is_short(fake_sale) -> None:
    fake_sale.page.url = RECEIPT
    fake_sale.wait_for_transaction_outcome()
    ((_, kwargs),) = [
        (call.args, call.kwargs)
        for call in fake_sale.kembali_button.first.evaluate.call_args_list
    ]
    assert kwargs["timeout"] <= 100


def test_unreadable_route_and_container_do_not_wait(fake_sale) -> None:
    del fake_sale.page.url
    fake_sale.kembali_button.first.evaluate.side_effect = RuntimeError("detached")
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome == CONFIRMED
    assert outcome.diagnostics == SaleRouteDiagnostics(
        "not_read", "not_read", "not_read", "none"
    )
    fake_sale.page.wait_for_timeout.assert_not_called()


def test_unexpected_container_value_is_not_kept(fake_sale) -> None:
    fake_sale.page.url = RECEIPT
    fake_sale.kembali_button.first.evaluate.return_value = TRANSACTION
    outcome = fake_sale.wait_for_transaction_outcome()
    assert outcome.diagnostics is not None
    assert outcome.diagnostics.container == "not_read"


# Browser cases: the same page object on a real DOM.


def _serve(page: Page, body: str) -> None:
    def fulfill(route: Route) -> None:
        route.fulfill(
            content_type="text/html; charset=utf-8",
            body=f'<!doctype html><meta charset="utf-8">{body}',
        )

    page.route(f"{SHOP}/**", fulfill)


def test_browser_button_in_a_dialog_on_the_sale_page(synthetic_page: Page) -> None:
    _serve(
        synthetic_page,
        '<section role="dialog"><button>KEMBALI KE HALAMAN UTAMA</button></section>',
    )
    synthetic_page.goto(SALE)
    sale = module.CekPenjualan(synthetic_page)
    sale.RECEIPT_ROUTE_WAIT_MS = 300
    outcome = sale.wait_for_transaction_outcome(timeout_ms=1000)
    assert outcome == CONFIRMED
    assert outcome.diagnostics == SaleRouteDiagnostics(
        "sale_page", "sale_page", "dialog", "timeout"
    )


def test_browser_button_on_the_receipt_page(synthetic_page: Page) -> None:
    _serve(synthetic_page, "<main><button>KEMBALI KE HALAMAN UTAMA</button></main>")
    synthetic_page.goto(RECEIPT)
    outcome = module.CekPenjualan(synthetic_page).wait_for_transaction_outcome(
        timeout_ms=1000
    )
    assert outcome.diagnostics == SaleRouteDiagnostics(
        "receipt", "receipt", "page", "none"
    )


def test_browser_receipt_route_pushed_after_the_button(synthetic_page: Page) -> None:
    _serve(
        synthetic_page,
        "<main><button>KEMBALI KE HALAMAN UTAMA</button></main><script>"
        "setTimeout(() => history.pushState({}, '', "
        f"'/merchant/app/sale/struk?transactionId={TRANSACTION}'), 300)"
        "</script>",
    )
    synthetic_page.goto(SALE)
    outcome = module.CekPenjualan(synthetic_page).wait_for_transaction_outcome(
        timeout_ms=1000
    )
    assert outcome == CONFIRMED
    assert outcome.diagnostics is not None
    assert (outcome.diagnostics.route, outcome.diagnostics.route_settled) == (
        "sale_page",
        "receipt",
    )
    assert outcome.diagnostics.receipt_wait in {"le_500ms", "le_1000ms"}
