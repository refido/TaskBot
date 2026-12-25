"""A held sale whose detail goes on after its first page, through both settlement callers.

TaskBot has no reader for the later pages, because nobody has seen them (Rekap pilot Q11),
so such a sale stays held. `connect` gives both callers the reader of the dummy shop. That
shows what the proof does with real journal, store, report and history files, and that a
detail which does not add up still leaves the sale held.
"""

from __future__ import annotations

import sys
import uuid
from collections.abc import Callable, Iterable, Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from itertools import islice
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from detail_pages import synthetic_pages
from settlement_run import NOW, OPERATOR, LedgerReader, Run, Sale
from test_rekap_settlement_run import FIRST, SETTINGS, World, _in_run, _record
from test_rekap_settlement_run import world as world  # noqa: PLC0414 - a fixture

from scripts import rekap_reconcile as command
from src.business_workflow.operator_run import rekap_in_run, rekap_observation
from src.business_workflow.operator_run.rekap_detail_pages import DetailPage
from src.business_workflow.operator_run.rekap_in_run import SettlementResult
from src.business_workflow.operator_run.rekap_matching import RekapError
from src.shared.rekap_settlement_projection import read_effects

type Pages = Iterable[DetailPage]

CALLERS = pytest.mark.parametrize("caller", ["command", "run"])
HELD = "detail_pagination_unverified"


def unchanged(pages: Pages) -> Pages:
    return pages


def connect(world: World, change: Callable[[Pages], Pages] = unchanged) -> None:
    """Give both callers the dummy shop's page reader. No caller has one in TaskBot."""
    gather = rekap_observation.gather_observation

    def connected(*args: Any, **options: Any) -> Any:
        pages = synthetic_pages(args[2])
        return gather(
            *args, detail_pages=lambda *first: change(pages(*first)), **options
        )

    for module in (rekap_observation, rekap_in_run):
        world.monkeypatch.setattr(module, "gather_observation", connected)


def busy_day(world: World, page_size: int = 1) -> str:
    """One held sale that the shop has, between three counter sales to the customer.

    The detail lists the newest sale first, so the held one is the third of four.
    """
    world.run = Run(world.reports, NOW - timedelta(hours=3))
    world.record = _record(world.run)
    world.ledger.detail_page_size = page_size
    for minutes in (-60, 60, 120):
        counter = world.run.started + timedelta(minutes=minutes)
        world.ledger.add(OPERATOR, FIRST, when=counter)
    (event,) = world.stopped((FIRST, True))
    return event


def settle(world: World, caller: str, reader: LedgerReader | None = None) -> str:
    """One session of the caller: `sold` when it left nothing open, else `held`."""
    if caller == "command":
        return "held" if world.reconcile("--apply") == command.EXIT_HELD else "sold"
    syncer = world.syncer()
    try:
        journal = syncer._require_journal()
        journal._run_deferrals.update(journal.deferred_event_ids())
        result = _in_run(world, syncer, write=False).settle(
            reader or LedgerReader(world.ledger), SETTINGS, None
        )
    finally:
        syncer.close()
    return "held" if left_open(result) else "sold"


def left_open(result: SettlementResult) -> bool:
    return result.state == "read_failed" or "unverified_hold" in result.verdicts


def finished(world: World) -> list[tuple[str, datetime]]:
    return [
        (row["nik"], datetime.fromisoformat(row["finished_at"])) for row in world.quota
    ]


def reasons(world: World) -> dict[str, str]:
    stored = read_effects(world.run.folder)
    records = {} if stored is None else stored.records
    return {event: record.effect.reason for event, record in records.items()}


@CALLERS
@pytest.mark.parametrize("page_size", [1, 2, 3])
def test_a_sale_on_a_later_page_is_settled_once(
    world: World, caller: str, page_size: int
) -> None:
    event = busy_day(world, page_size)
    connect(world)
    assert settle(world, caller) == "sold"
    sale = world.run.sales[0]
    assert finished(world) == [(FIRST, sale.sold_at)]
    assert world.batch == [(event, "sold")] and world.acknowledged == [event]
    assert len(world.ledger.later_pages) == 3 // page_size
    # A repeat has nothing left to decide, and reads nothing.
    world.ledger.requests.clear()
    assert settle(world, caller) == "sold"
    assert len(world.quota) == 1 and world.acknowledged == [event]
    assert world.ledger.requests == []


@CALLERS
def test_a_sale_that_taskbot_confirmed_is_not_taken_again(
    world: World, caller: str
) -> None:
    """The customer bought twice through TaskBot. Only the held one is settled."""
    world.run = Run(world.reports, NOW - timedelta(hours=1))
    world.record = _record(world.run)
    world.ledger.detail_page_size = 1
    later = world.run.started + timedelta(minutes=20)
    confirmed = Sale(FIRST, later, str(uuid.uuid4()), confirmed=True)
    world.run.sales.append(confirmed)
    world.ledger.add(OPERATOR, FIRST, when=confirmed.sold_at)
    (event,) = world.stopped((FIRST, True))
    connect(world)
    assert settle(world, caller) == "sold"
    assert world.acknowledged == [event]
    assert finished(world) == [(FIRST, world.run.sales[1].sold_at)]


@CALLERS
def test_without_a_page_reader_the_sale_stays_held(world: World, caller: str) -> None:
    """TaskBot as it is: it never asks for another page, and the owner decides."""
    event = busy_day(world)
    for _ in range(2):
        assert settle(world, caller) == "held"
    assert world.ledger.later_pages == []
    assert world.quota == [] and world.acknowledged == []
    assert {outcome for _, outcome in world.batch} == {"unverified_hold"}
    assert reasons(world) == {event: HELD}


def without(index: int) -> Callable[[Pages], Pages]:
    return lambda pages: [p for n, p in enumerate(pages) if n != index]


def twice(pages: Pages) -> Pages:
    return (page for page in pages for _ in range(2))


def never_ending(pages: Pages) -> Pages:
    return (replace(page, last=False) for page in pages)


def cancelled(pages: Pages) -> Pages:
    for index, page in enumerate(pages):
        (entry,) = page.transactions
        assert isinstance(entry, dict)
        yield replace(page, transactions=({**entry, "isCanceled": index == 2},))


def one_id(pages: Pages) -> Pages:
    first: str | None = None
    for page in pages:
        (entry,) = page.transactions
        assert isinstance(entry, dict)
        first = first or entry["transactionId"]
        yield replace(page, transactions=({**entry, "transactionId": first},))


@CALLERS
@pytest.mark.parametrize(
    "change",
    [
        without(0),
        without(1),
        without(2),
        without(3),
        lambda pages: islice(pages, 2),
        twice,
        never_ending,
        cancelled,
        one_id,
        lambda _: iter(()),
    ],
    ids=[
        "first-page-missing",
        "gap",
        "page-of-the-sale-missing",
        "last-page-missing",
        "stops-early",
        "pages-twice",
        "no-stated-end",
        "sale-cancelled",
        "one-transaction-id",
        "no-pages",
    ],
)
def test_pages_that_do_not_add_up_keep_the_sale_held(
    world: World, caller: str, change: Callable[[Pages], Pages]
) -> None:
    event = busy_day(world)
    connect(world, change)
    assert settle(world, caller) == "held"
    assert world.quota == [] and world.acknowledged == []
    assert world.batch == [(event, "unverified_hold")]
    assert reasons(world) == {event: HELD}


def failing(error: Exception, times: int = 1) -> Callable[[Pages], Pages]:
    left = [error] * times

    def change(pages: Pages) -> Iterator[DetailPage]:
        for index, page in enumerate(pages):
            if index == 2 and left:  # The page that holds the sale.
                raise left.pop()
            yield page

    return change


@CALLERS
@pytest.mark.parametrize("code", ["session_lost", "request_budget_exhausted"])
def test_a_failed_page_decides_nothing_and_a_later_session_starts_over(
    world: World, caller: str, code: str
) -> None:
    event = busy_day(world)
    connect(world, failing(RekapError(code)))
    assert settle(world, caller) == "held"
    # Not even a hold is stored: what was read before the error proves nothing.
    assert world.batch == [] and world.quota == [] and reasons(world) == {}
    world.ledger.later_pages.clear()
    assert settle(world, caller) == "sold"
    assert len(world.ledger.later_pages) == 3
    assert finished(world) == [(FIRST, world.run.sales[0].sold_at)]
    assert world.acknowledged == [event]


@pytest.mark.parametrize(("failures", "outcome"), [(1, "sold"), (2, "held")])
def test_the_one_retry_of_a_run_reads_every_page_again(
    world: World, failures: int, outcome: str
) -> None:
    """F807's single retry covers a slow page. A second failure ends the session."""

    class Restarting(LedgerReader):
        restarts = 0

        def restart(self) -> bool:
            self.restarts += 1
            self.ledger.later_pages.clear()
            return True

    busy_day(world)
    connect(world, failing(RekapError("expected_read_missing"), failures))
    reader = Restarting(world.ledger)
    assert settle(world, "run", reader) == outcome
    assert reader.restarts == 1
    assert len(world.quota) == (outcome == "sold")
    if outcome == "sold":
        assert len(world.ledger.later_pages) == 3


@CALLERS
def test_a_sale_that_appears_while_reading_keeps_the_sale_held(
    world: World, caller: str
) -> None:
    """The search and the pages agree, but the day that was checked is older."""
    event = busy_day(world)
    connect(world)
    read_day = LedgerReader.day_payloads

    def then_sold(reader: LedgerReader, day: Any) -> Any:
        payloads = read_day(reader, day)
        reader.ledger.add(OPERATOR, FIRST, when=NOW - timedelta(minutes=1))
        return payloads

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(LedgerReader, "day_payloads", then_sold)
        assert settle(world, caller) == "held"
    assert world.quota == [] and reasons(world) == {event: HELD}
    # The next session checks the day with that sale in it.
    assert settle(world, caller) == "sold"
    assert finished(world) == [(FIRST, world.run.sales[0].sold_at)]
