"""P4 day check through the guarded browser reader against the dummy Rekap ledger.

The ledger is the independent truth: the test seeds it directly and never
derives expected counts from the check's own output.
"""

from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Thread

import pytest
from playwright.sync_api import sync_playwright

from src.business_workflow.operator_run.rekap_day import (
    DayPolicy,
    HistoryPage,
    LocalSale,
    check_days,
    collect_history,
)
from src.business_workflow.operator_run.rekap_reader import BrowserReader
from src.business_workflow.operator_run.rekap_shadow import Settings

DEADLINE_SECONDS = 90

pytestmark = pytest.mark.usefixtures("away_from_midnight")


def run_check(case: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "harness"))
    from rekap_fixture import CUSTOMER_NAME, REPORT, SUMMARY, WIB, RekapLedger
    from worker_shop import OPERATORS, QUEUES, WorkerShop

    operator, other_operator = OPERATORS
    number = QUEUES[0][0]
    ledger = RekapLedger()
    now = datetime.now(WIB)
    day = now.date()
    started = now - timedelta(seconds=40)
    local = LocalSale.from_number(
        event_id="event-1",
        number=number,
        name=CUSTOMER_NAME,
        category="Rumah Tangga",
        started=started,
        pre_click=started + timedelta(seconds=10),
        finished=started + timedelta(seconds=20),
        confirmed=True,
    )
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    # An earlier sale outside every TaskBot window, and another operator's sale
    # that must stay outside this operator's scope.
    ledger.add(operator, "1000000000000001", "Earlier Shopper", when=midnight, lag=0)
    ledger.add(other_operator, number, when=started + timedelta(seconds=12), lag=0)
    if case not in {"deficit", "late"}:
        ledger.add(operator, number, when=started + timedelta(seconds=15), lag=0)
    if case == "surplus":
        walk_in = started + timedelta(seconds=5)
        ledger.add(operator, "1000000000000002", "Walk In", when=walk_in, lag=0)
    policy = DayPolicy(skew=5, window_seconds=300, rereads=2, reread_seconds=2)
    history = collect_history([day], [HistoryPage((local,), last=True)])
    outcome: dict[str, object] = {}

    with WorkerShop(0, rekap=ledger) as shop:
        worker = Thread(target=shop.serve_forever, daemon=True)
        worker.start()

        def browse() -> None:
            with sync_playwright() as playwright:
                browser = playwright.firefox.launch(
                    headless=True,
                    proxy={"server": "http://127.0.0.1:1", "bypass": "127.0.0.1"},
                )
                try:
                    context = browser.new_context(service_workers="block")
                    context.add_cookies(
                        [{"name": "phase1op", "value": operator, "url": shop.origin}]
                    )
                    page = context.new_page()
                    page.goto(shop.origin + "/merchant/app")
                    reader = BrowserReader(
                        page, shop.origin, Settings(seconds=60, requests=20)
                    )
                    reader.install()
                    if case == "late":
                        # Hidden during the first read, visible from the first reread.
                        sold = started + timedelta(seconds=15)
                        late = ledger.add(operator, number, when=sold, lag=3600)
                        first_read = reader.day_payloads

                        def reveal(day: date) -> tuple[object, object, object]:
                            payloads = first_read(day)
                            shown = replace(late, appears=0)
                            ledger.sales[operator] = [
                                shown if sale is late else sale
                                for sale in ledger.sales[operator]
                            ]
                            return payloads

                        reader.day_payloads = reveal  # type: ignore[method-assign]
                    gate = check_days(reader, [day], history, policy)
                    reader.finish()
                    outcome["gate"] = gate
                finally:
                    browser.close()

        # Sync Playwright refuses a thread with a running asyncio loop.
        run = Thread(target=browse, daemon=True)
        try:
            run.start()
            run.join(timeout=DEADLINE_SECONDS)
            assert not run.is_alive(), "day check exceeded its deadline"
        finally:
            shop.shutdown()
            worker.join()

    gate = outcome["gate"]
    requests = ledger.requests
    assert ledger.forbidden == 0
    assert not shop.events and not shop.receipts
    assert {request[0] for request in requests} == {operator}
    assert all(request[2] == "ordinary" for request in requests)
    assert [request[1] for request in requests[:3]] == [SUMMARY, REPORT, SUMMARY]
    return {"gate": gate, "day": day, "local": local, "requests": requests}


@pytest.mark.parametrize(
    "case,reason,rows,matched,outside,rereads",
    [
        ("complete", "complete", 2, 1, 1, 0),
        ("late", "complete", 2, 1, 1, 1),
        ("surplus", "unexplained_surplus", 0, 0, 0, 0),
        ("deficit", "confirmed_missing", 0, 0, 0, 2),
    ],
)
def test_day_check_against_the_dummy_ledger(
    case: str,
    reason: str,
    rows: int,
    matched: int,
    outside: int,
    rereads: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed = run_check(case, monkeypatch)
    gate = observed["gate"]
    (summary,) = gate.summary()["days"]  # type: ignore[attr-defined]
    assert summary["day"] == observed["day"].isoformat()  # type: ignore[attr-defined]
    assert summary["reason"] == reason
    assert summary["rekap_rows"] == rows
    assert summary["matched"] == matched
    assert summary["outside"] == outside
    assert summary["rereads"] == rereads
    assert gate.ready(observed["local"]) == (reason == "complete")  # type: ignore[attr-defined]
    reads = 3 * (1 + summary["rereads"])
    assert len(observed["requests"]) == reads  # type: ignore[arg-type]
