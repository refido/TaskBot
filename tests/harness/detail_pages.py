"""The dummy shop's later detail pages, decoded for the tests only.

The request and the meaning of its cursor are invented (`RekapLedger.detail_page_size`).
The shop's own later pages have never been seen, so TaskBot has no such reader (Rekap
pilot Q11). These tests judge what the decoded pages must prove, never the wire format.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from typing import Any

import pytest
from rekap_fixture import DETAIL
from settlement_run import LedgerReader

from src.business_workflow.operator_run import rekap_in_run, rekap_observation
from src.business_workflow.operator_run.rekap_detail_pages import DetailPage, PageSource
from src.business_workflow.operator_run.rekap_matching import RekapRow

type Pages = Iterable[DetailPage]


def synthetic_pages(reader: LedgerReader) -> PageSource:
    """Read on from the first page through the fixture's own cursor."""

    def pages(first: object, row: RekapRow) -> Iterator[DetailPage]:
        payload: Any = first
        while True:
            body = payload["data"]
            page = DetailPage(tuple(body["data"]), last=not body["meta"]["endCursor"])
            yield page
            if page.last:
                return
            payload = reader.read(
                DETAIL,
                row.day,
                customerReportId=row.report_id,
                cursor=body["meta"]["pageCursor"],
            )

    return pages


def connect_pages(
    monkeypatch: pytest.MonkeyPatch, change: Callable[[Pages], Pages] = iter
) -> None:
    """Give both settlement callers the dummy shop's pages. TaskBot has no caller that
    passes a page reader. `change` breaks the pages on their way."""
    gather = rekap_observation.gather_observation

    def connected(*args: Any, **options: Any) -> Any:
        pages = synthetic_pages(args[2])
        return gather(
            *args, detail_pages=lambda *first: change(pages(*first)), **options
        )

    for module in (rekap_observation, rekap_in_run):
        monkeypatch.setattr(module, "gather_observation", connected)
