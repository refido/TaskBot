"""A database run names how many customers the three-month rule left out (DEC-097)."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.database.customer_anomalies import REVIEW_REASON
from src.database.customer_selection_preview import PreviewRow
from src.database.quota_delivery import report_syncer
from src.shared.logging_utils import logger

NUMBERS = (3573050101000001, 3573050101000002, 3573050101000003)


@pytest.mark.parametrize("held", [0, 2])
def test_a_database_run_logs_the_left_out_count_only(
    monkeypatch: pytest.MonkeyPatch, held: int
) -> None:
    rows: list[PreviewRow] = [(1, NUMBERS[0], "Example", "New customer")]
    rows += [(None, number, "Example", REVIEW_REASON) for number in NUMBERS[1:][:held]]
    rows.append((None, 3573050101000005, "Example", "Consumer is under 17"))
    monkeypatch.setenv("DB_PREVIEW_USER", "test_preview")
    monkeypatch.setattr(
        report_syncer, "capture_preview", lambda **_: (date(2027, 4, 1), rows)
    )
    syncer = report_syncer.DatabaseReportSyncer()
    syncer._journal = Mock()
    syncer._manager = Mock()
    syncer._manager.targets.resolve.return_value = SimpleNamespace(
        table_name="OPERATOR_1"
    )
    for method in ("_ensure_database", "_ensure_receipts", "_get_connection"):
        monkeypatch.setattr(syncer, method, Mock())
    messages: list[str] = []
    sink = logger.add(
        lambda message: messages.append(str(message)), format="{message} {extra}"
    )
    try:
        assert syncer.select_customer_numbers("operator_01") == [str(NUMBERS[0])]
    finally:
        logger.remove(sink)
    text = "".join(messages)
    assert ("wait for the owner" in text) is bool(held)
    assert ("'count': 2" in text) is bool(held)
    assert not any(str(number) in text for number in NUMBERS)
