"""Where the shadow's "earlier" boundary falls relative to a same-mask decoy."""

from datetime import date, datetime, timedelta

import pytest

from src.business_workflow.operator_run.rekap_matching import (
    WIB,
    Attempt,
    RekapRow,
    instant,
    masked,
)
from src.business_workflow.operator_run.rekap_shadow import Comparison, Settings

NUMBER = "1234567890123456"
# The terminal reporter stores the attempt start in whole seconds.
START = datetime(2026, 12, 5, 18, 25, 3, tzinfo=WIB)


def row(key: str, name: str, when: datetime) -> RekapRow:
    return RekapRow(
        key * 88, masked(NUMBER) or "", name, "Rumah Tangga", when.date(),
        instant(when), 1,
    )  # fmt: skip


class Reader:
    def __init__(self, rows: list[RekapRow]) -> None:
        self.rows = rows

    def snapshot(self, day: date) -> list[RekapRow]:
        return self.rows

    def search(self, day: date, number: str) -> list[RekapRow]:
        return []

    def detail(self, day: date, row: RekapRow) -> object:
        raise AssertionError("a confirmed sale needs no detail read")

    def wait(self, seconds: int) -> None:
        pass


@pytest.mark.parametrize(
    "decoy_offset,earlier",
    (
        (-4.139, 1),  # observed passing run: decoy inside the skew
        (-5.0, 1),  # exactly at the window start
        (-5.001, 2),  # just outside the 5-second skew
        (-5.321, 2),  # observed failing run
    ),
)
def test_decoy_before_the_window_counts_as_earlier(
    decoy_offset: float, earlier: int
) -> None:
    sale = START + timedelta(seconds=3.4)
    decoy = START + timedelta(seconds=decoy_offset)
    rows = [
        row("a", "earlier shopper", START.replace(hour=0, minute=0, second=0)),
        row("b", "decoy shopper", decoy),
        row("c", "synthetic shopper", sale),
    ]
    finished = START + timedelta(seconds=5)
    attempt = Attempt(
        None, NUMBER, "Synthetic Shopper", "Rumah Tangga", START,
        sale - timedelta(seconds=0.1), finished, True,
    )  # fmt: skip
    comparison = Comparison([attempt], Settings())
    # In the integration test the run starts a few milliseconds after the decoy.
    comparison.run(Reader(rows), decoy + timedelta(milliseconds=15), finished)

    assert comparison.results[0]["verdict"] == "match"
    assert comparison.days[0]["earlier_explained"] == earlier
