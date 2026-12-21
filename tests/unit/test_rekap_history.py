"""The local sale history that settlement reads back from the report folders."""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from settlement_run import OPERATOR, Run, Sale, write_run

from src.business_workflow.operator_run import rekap_history
from src.business_workflow.operator_run.rekap_day import (
    DayPolicy,
    check_days,
    collect_history,
)
from src.business_workflow.operator_run.rekap_history import ATTEMPT_LOG, ReportHistory
from src.business_workflow.operator_run.rekap_matching import WIB
from src.shared.transaction_outcome import SALE_UNCONFIRMED

FIRST = "9999000000000001"
SECOND = "9999000000000002"
NOON = datetime(2026, 12, 8, 12, 0, tzinfo=WIB)
DAY = date(2026, 12, 8)
POLICY = DayPolicy(skew=5, window_seconds=300, rereads=0, reread_seconds=1)


def _history(root: Path) -> ReportHistory:
    return ReportHistory(root, OPERATOR)


def _reason(root: Path, *days: date) -> str | None:
    wanted = days or (DAY,)
    return collect_history(wanted, _history(root).pages(OPERATOR, wanted)).reason


def test_a_held_attempt_is_read_back_with_its_click(tmp_path: Path) -> None:
    event = str(uuid4())
    held = Sale(FIRST, NOON, event)
    write_run(Run(tmp_path, NOON, [held]))
    sale = _history(tmp_path).sale(event)
    assert sale is not None
    assert (sale.event_id, sale.confirmed) == (event, False)
    assert (sale.started, sale.pre_click) == (NOON, held.clicked)
    # The report keeps whole seconds, so the attempt ends one second later.
    assert sale.finished == NOON + timedelta(seconds=21)
    assert FIRST not in repr(sale)
    assert _history(tmp_path).sale(str(uuid4())) is None


def test_every_run_of_the_day_is_in_the_history(tmp_path: Path) -> None:
    events = [str(uuid4()) for _ in range(3)]
    write_run(Run(tmp_path, NOON, [Sale(FIRST, NOON, events[0], confirmed=True)]))
    later = NOON + timedelta(hours=1)
    write_run(Run(tmp_path, later, [Sale(FIRST, later, events[1])], "beef"))
    # A run that started the day before and passed midnight.
    night = datetime(2026, 12, 7, 23, 50, tzinfo=WIB)
    crossing = Sale(SECOND, datetime(2026, 12, 8, 0, 5, tzinfo=WIB), events[2])
    write_run(Run(tmp_path, night, [crossing]))
    # Another day, and another operator of the same run, stay out.
    write_run(Run(tmp_path, NOON - timedelta(days=3), [Sale(FIRST, NOON)]))
    other = Run(tmp_path, NOON).folder.parent / "operator_02"
    other.mkdir()
    (other / "items.jsonl").write_text("not a row\n", encoding="utf-8")

    history = _history(tmp_path)
    found = collect_history([DAY], history.pages(OPERATOR, [DAY]))
    assert found.reason is None
    assert {sale.event_id for sale in found.sales} == set(events)
    attempts = history.customer_attempts(FIRST, DAY)
    assert [(a.event_id, a.confirmed) for a in attempts] == [
        (events[0], True),
        (events[1], False),
    ]


def test_a_sale_without_a_logged_click_holds_its_day(tmp_path: Path) -> None:
    event = str(uuid4())
    sales = [
        Sale(FIRST, NOON, event),
        Sale(SECOND, NOON + timedelta(minutes=5), None, confirmed=True),
    ]
    write_run(Run(tmp_path, NOON, sales))
    history = _history(tmp_path)
    found = collect_history([DAY], history.pages(OPERATOR, [DAY]))
    gate = check_days(object(), [DAY], found, POLICY)  # type: ignore[arg-type]
    held = history.sale(event)
    assert held is not None
    assert gate.hold_reason(held) == "attempt_boundary_unavailable"


def test_a_click_without_a_reported_outcome_makes_the_history_unavailable(
    tmp_path: Path,
) -> None:
    run = write_run(Run(tmp_path, NOON, [Sale(FIRST, NOON, str(uuid4()))]))
    lost = NOON + timedelta(minutes=5)
    rekap_history.log_pre_click(run.folder, str(uuid4()), lost.isoformat(), lost)
    assert _reason(tmp_path) == "history_unavailable"
    # The neighbouring day does not depend on it.
    assert _reason(tmp_path, DAY + timedelta(days=1)) is None


@pytest.mark.parametrize("name", ["items.jsonl", ATTEMPT_LOG])
@pytest.mark.parametrize("damage", ['{"nik": ', "[]", '{"started_at": 5}'])
def test_a_damaged_file_makes_the_history_unavailable(
    tmp_path: Path, name: str, damage: str
) -> None:
    if name == "items.jsonl" and damage.startswith('{"started'):
        damage = json.dumps({"status": "completed", "started_at": NOON.isoformat()})
    run = write_run(Run(tmp_path, NOON, [Sale(FIRST, NOON, str(uuid4()))]))
    with (run.folder / name).open("a", encoding="utf-8") as stream:
        stream.write(damage + "\n")
    assert _reason(tmp_path) == "history_unavailable"


@pytest.mark.parametrize(
    "change",
    [
        {"status": None},
        {"status": "done"},
        {"error_label": None},
        {"error_label": ""},
        {"error_label": "  "},
        {"status": "failed_corrupt"},
        {"status": "failed_puzzle_solve"},
        {"status": "failed_corrupt", "error_label": ""},
        {"status": "skipped_fraud"},
        {"status": "completed"},
    ],
)
def test_a_row_that_does_not_say_what_happened_is_refused(
    tmp_path: Path, change: dict[str, object]
) -> None:
    """Such a row could be an attempt of the same customer."""
    sales = [Sale(FIRST, NOON + timedelta(minutes=n), str(uuid4())) for n in range(2)]
    run = write_run(Run(tmp_path, NOON, sales))
    path = run.folder / "items.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows[0].update(change)
    if change.get("status", "") is None:
        del rows[0]["status"]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    assert _reason(tmp_path) == "history_unavailable"
    with pytest.raises(rekap_history.HistoryError):
        _history(tmp_path).customer_attempts(FIRST, DAY)


def test_a_held_sale_must_agree_with_the_journal(tmp_path: Path) -> None:
    event = str(uuid4())
    run = write_run(Run(tmp_path, NOON, [Sale(FIRST, NOON, event)]))
    history = _history(tmp_path)
    start = NOON.isoformat()
    assert history.held_sale(event, FIRST, start, run.run_id) == history.sale(event)
    assert history.held_sale(event, SECOND, start, run.run_id) is None
    later = (NOON + timedelta(minutes=2)).isoformat()
    assert history.held_sale(event, FIRST, later, run.run_id) is None
    assert history.held_sale(event, FIRST, None, run.run_id) is None
    assert history.held_sale(event, FIRST, start, "20261208_120000_beef") is None


def test_two_events_with_one_start_time_are_refused(tmp_path: Path) -> None:
    run = write_run(Run(tmp_path, NOON, [Sale(FIRST, NOON, str(uuid4()))]))
    rekap_history.log_pre_click(run.folder, str(uuid4()), NOON.isoformat(), NOON)
    assert _reason(tmp_path) == "history_unavailable"


@pytest.mark.parametrize(
    ("seconds", "reason"), [(1, None), (-1, "history_unavailable")]
)
def test_the_clicks_of_one_attempt_must_be_in_order(
    tmp_path: Path, seconds: int, reason: str | None
) -> None:
    event = str(uuid4())
    held = Sale(FIRST, NOON, event)
    run = write_run(Run(tmp_path, NOON, [held]))
    again = held.clicked + timedelta(seconds=seconds)
    rekap_history.log_pre_click(run.folder, event, held.started_at, again)
    assert _reason(tmp_path) == reason
    sale = _history(tmp_path).sale(event)
    assert (sale.pre_click if sale else None) == (None if reason else again)


def test_a_report_masked_number_keeps_the_customer(tmp_path: Path) -> None:
    event = str(uuid4())
    write_run(Run(tmp_path, NOON, [Sale("999900****000001", NOON, event)]))
    history = _history(tmp_path)
    held = history.sale(event)
    assert held is not None and held.mask == "999**********001"
    assert held.window(POLICY)
    (attempt,) = history.customer_attempts(FIRST, DAY)
    assert (attempt.event_id, attempt.number) == (event, FIRST)
    assert history.customer_attempts(SECOND, DAY) == []


@pytest.mark.parametrize("number", ["", "***", "9999****0001", "99990000000000010"])
def test_an_unreadable_number_holds_the_day(tmp_path: Path, number: str) -> None:
    event = str(uuid4())
    write_run(Run(tmp_path, NOON, [Sale(number, NOON, event)]))
    history = _history(tmp_path)
    found = collect_history([DAY], history.pages(OPERATOR, [DAY]))
    gate = check_days(object(), [DAY], found, POLICY)  # type: ignore[arg-type]
    held = history.sale(event)
    assert held is not None
    assert gate.hold_reason(held) == "attempt_identity_unavailable"


def test_the_attempt_log_has_no_customer_value(tmp_path: Path) -> None:
    run = write_run(Run(tmp_path, NOON, [Sale(FIRST, NOON, str(uuid4()))]))
    (record,) = (run.folder / ATTEMPT_LOG).read_text(encoding="utf-8").splitlines()
    assert set(json.loads(record)) == {"event_id", "started_at", "pre_click"}
    assert SALE_UNCONFIRMED not in record and FIRST not in record
