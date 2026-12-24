"""DB2 preview use cases: gate parity, paging, masking, comparisons and their state (P9).

Every number is synthetic. The CLI's own comparison functions are the oracle for the
comparison counts, so the API cannot drift from them.
"""

from __future__ import annotations

import argparse
import builtins
import logging
import random
import re
import uuid
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import psycopg2.errors
import pytest

from src.controllers import db2_preview
from src.controllers.context import ControllerContext
from src.controllers.db2_preview import (
    COMPARISON_LIFETIME,
    WIB,
    Db2PreviewState,
    compare_day,
    compare_manual,
    eligible_fingerprints,
    parse_manual_list,
    resolve_outside_sales,
)
from src.controllers.errors import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
    UnavailableError,
)
from src.database import customer_selection_preview as cli
from src.database import db2_preview_views
from src.database.customer_selection_preview import OutsideSales, PreviewRow
from src.database.db2_preview_views import CustomerState, Db2Page, Db2Snapshot
from src.database.operator_customer_views import PreviewDatabase

BASE = 3_573_050_000_000_000
DAY = date(2026, 12, 1)
OUTSIDE_ARGS: dict[str, Any] = {
    "inside_sales": None,
    "outside_sales": None,
    "outside_state": None,
}


def number(index: int) -> int:
    return BASE + index


def rows_of(
    eligible: list[int], review: list[tuple[int, str]] | None = None
) -> list[PreviewRow]:
    result: list[PreviewRow] = [
        (position, number(index), f"Customer {index}", "Oldest update first")
        for position, index in enumerate(eligible, start=1)
    ]
    result += [
        (None, number(index), f"Customer {index}", reason)
        for index, reason in review or []
    ]
    return result


NOON_WIB = datetime(2026, 12, 1, 5, 0, tzinfo=UTC)


def fresh() -> Db2PreviewState:
    """A state whose clock agrees with the synthetic business day."""
    return Db2PreviewState(now=lambda: NOON_WIB)


@pytest.fixture
def logs(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    """Capture `uvicorn.error` directly: uvicorn's own logging setup stops it propagating."""
    logger = logging.getLogger("uvicorn.error")
    previous = logger.level
    logger.addHandler(caplog.handler)
    logger.setLevel(logging.DEBUG)
    caplog.set_level(logging.DEBUG)
    try:
        yield caplog
    finally:
        logger.removeHandler(caplog.handler)
        logger.setLevel(previous)


@pytest.fixture
def preview_database() -> PreviewDatabase:
    return PreviewDatabase("localhost", 5432, "synthetic", "preview_user")


@pytest.fixture
def context(preview_database: PreviewDatabase) -> ControllerContext:
    return ControllerContext(database=Mock(), preview_database=preview_database)


@pytest.fixture
def served(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Serve synthetic lists in place of the preview login; record every read."""
    served = SimpleNamespace(
        rows=rows_of([1, 2, 3]), day=DAY, mask=True, reads=[], states={}
    )

    def read_page(database: PreviewDatabase, **kwargs: Any) -> Db2Page:
        served.reads.append(("page", database, kwargs))
        return Db2Page(served.day, list(served.rows), served.states)

    def read_snapshot(database: PreviewDatabase, **kwargs: Any) -> Db2Snapshot:
        served.reads.append(("snapshot", database, kwargs))
        return Db2Snapshot(served.day, list(served.rows))

    monkeypatch.setattr(db2_preview, "read_page", read_page)
    monkeypatch.setattr(db2_preview, "read_snapshot", read_snapshot)
    monkeypatch.setattr(
        db2_preview,
        "_slot_and_mask",
        lambda _context, _operator_id: (1, served.mask),
    )
    monkeypatch.setattr(db2_preview, "_operator_slot", lambda _context, _operator_id: 1)
    return served


# --- Outside inputs and the gate ----------------------------------------------------------


def test_inside_area_refuses_outside_inputs() -> None:
    with pytest.raises(InvalidInputError) as raised:
        resolve_outside_sales("inside", 10, None, None)
    assert raised.value.code == "outside_inputs_not_allowed"
    assert [item["field"] for item in raised.value.items] == ["inside_sales"]


@pytest.mark.parametrize(
    ("given", "missing"),
    [
        ((None, None, None), ["inside_sales", "outside_sales", "outside_state"]),
        ((5, None, "open"), ["outside_sales"]),
        ((5, 2, None), ["outside_state"]),
    ],
)
def test_outside_area_requires_every_outside_input(
    given: tuple[int | None, int | None, Any], missing: list[str]
) -> None:
    with pytest.raises(InvalidInputError) as raised:
        resolve_outside_sales("outside", *given)
    assert raised.value.code == "outside_inputs_required"
    assert [item["field"] for item in raised.value.items] == missing


@pytest.mark.parametrize(
    ("inside", "outside", "state"),
    [
        (10, 0, "open"),
        (0, 0, "open"),
        (4, 4, "open"),
        (10, 2, "closed"),
        (3, 9, "open"),
    ],
)
def test_outside_gate_capacity_and_target_equal_the_cli_class(
    inside: int, outside: int, state: str
) -> None:
    sales = resolve_outside_sales("outside", inside, outside, state)  # type: ignore[arg-type]
    assert sales == OutsideSales(inside, outside, closed=state == "closed")
    assert sales is not None
    assert sales.gate == OutsideSales(inside, outside, state == "closed").gate


def test_resolve_matches_the_cli_argument_errors() -> None:
    """`_parse_arguments` rejects what resolve rejects, for the same combinations."""
    for argv in (
        ["--area", "outside"],
        ["--area", "outside", "--confirmed-monthly-sales", "1", "2"],
        ["--area", "inside", "--outside-state", "open"],
    ):
        with pytest.raises(SystemExit):
            cli._parse_arguments(
                ["--host", "h", "--port", "1", "--database", "d", "--user", "u"]
                + ["--operator", "1", *argv]
            )
    with pytest.raises(InvalidInputError):
        resolve_outside_sales("outside", 1, 2, None)
    with pytest.raises(InvalidInputError):
        resolve_outside_sales("inside", None, None, "open")


# --- Paging, counts, masking, token ------------------------------------------------------


def _page(
    context: ControllerContext,
    state: Db2PreviewState,
    **overrides: Any,
) -> db2_preview.Db2Preview:
    arguments: dict[str, Any] = {
        "area": "inside",
        "first_processing_day": False,
        "limit": 100,
        "offset": 0,
        **OUTSIDE_ARGS,
    }
    return db2_preview.preview_page(
        context, state, "operator_01", **(arguments | overrides)
    )


def test_page_counts_and_slice(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    served.rows = rows_of([1, 2, 3, 4], [(9, "Missing update time")])
    result = _page(context, fresh(), limit=2, offset=3)
    assert (result.eligible_count, result.review_count, result.total_count) == (4, 1, 5)
    assert [row.position for row in result.rows] == [4, None]
    assert (result.limit, result.offset) == (2, 3)
    assert result.outside_gate is None
    assert result.outside_target_reached is None


@pytest.mark.parametrize(
    ("mask", "shown"), [(True, "357305****000001"), (False, str(number(1)))]
)
def test_numbers_follow_mask_nik(
    context: ControllerContext, served: SimpleNamespace, mask: bool, shown: str
) -> None:
    served.mask = mask
    served.rows = rows_of([1])
    assert _page(context, fresh()).rows[0].nik == shown


def test_page_row_carries_state_fields_in_utc(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    served.rows = rows_of([1])
    updated = datetime(2026, 12, 1, tzinfo=WIB)
    served.states = {number(1): CustomerState(updated, "Max kuota reached", 0, None, 2)}
    row = _page(context, fresh()).rows[0]
    assert row.updated_at == updated
    assert row.updated_at is not None
    assert row.updated_at.utcoffset() == timedelta(0)
    assert (row.status_description, row.status_code, row.quota) == (
        "Max kuota reached",
        0,
        2,
    )


def test_outside_page_reports_gate_and_target(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    served.rows = rows_of([1, 2], [(7, "Eligible Lowokwaru customers remain")])
    result = _page(
        context,
        fresh(),
        area="outside",
        inside_sales=4,
        outside_sales=4,
        outside_state="open",
    )
    sales = OutsideSales(4, 4, closed=False)
    assert (
        result.outside_gate == sales.gate == "Outside selection closed for this month"
    )
    assert result.outside_target_reached is sales.reaches_target(2) is True
    _, _, read = served.reads[-1]
    assert read["outside_sales"] == sales


def test_page_outside_without_inputs_never_reads(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    with pytest.raises(InvalidInputError):
        _page(context, fresh(), area="outside")
    assert served.reads == []


@pytest.mark.parametrize(
    "overrides", [{"limit": 0}, {"limit": 201}, {"offset": -1}, {"offset": 100_001}]
)
def test_page_limits_are_enforced(
    context: ControllerContext, served: SimpleNamespace, overrides: dict[str, int]
) -> None:
    with pytest.raises(InvalidInputError):
        _page(context, fresh(), **overrides)


def test_order_token_is_stable_per_list_and_shows_changes(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    state = fresh()
    served.rows = rows_of([1, 2, 3])
    first = _page(context, state, limit=1, offset=0).order_token
    second = _page(context, state, limit=1, offset=1).order_token
    assert first == second
    served.rows = rows_of([1, 3, 2])
    assert _page(context, state, limit=1, offset=1).order_token != first
    served.rows = rows_of([1, 2, 3, 4])
    assert _page(context, state, limit=1, offset=1).order_token != first


def test_order_token_shows_a_change_of_reason_alone(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    state = fresh()
    served.rows = rows_of([1, 2, 3])
    before = _page(context, state).order_token
    position, customer, name, reason = served.rows[1]
    served.rows[1] = (position, customer, name, f"{reason} (changed)")
    assert _page(context, state).order_token != before


def test_order_token_is_keyed_and_hides_the_list(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    served.rows = rows_of([1, 2, 3])
    one = _page(context, fresh()).order_token
    other = _page(context, fresh()).order_token
    assert one != other  # the key lives in one process only
    assert re.fullmatch(r"[0-9a-f]{32}", one)


def test_missing_preview_login_is_preview_unavailable(
    served: SimpleNamespace,
) -> None:
    context = ControllerContext(database=Mock(), preview_database=None)
    with pytest.raises(UnavailableError) as raised:
        _page(context, fresh())
    assert raised.value.code == "preview_unavailable"


def test_preview_access_error_is_preview_unavailable(
    context: ControllerContext,
    served: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*_: Any, **__: Any) -> Any:
        raise cli.PreviewAccessError("writer role")

    monkeypatch.setattr(db2_preview, "read_page", refuse)
    with pytest.raises(UnavailableError) as raised:
        _page(context, fresh())
    assert raised.value.code == "preview_unavailable"
    assert "writer" not in str(raised.value)


@pytest.mark.parametrize("read", ["read_page", "read_snapshot"])
def test_a_cancelled_statement_is_a_timeout_and_not_a_login_problem(
    context: ControllerContext,
    served: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
    read: str,
) -> None:
    def cancelled(*_: Any, **__: Any) -> Any:
        # 57014 is what the server sends when `statement_timeout` cancels a read.
        raise psycopg2.errors.lookup("57014")("statement timeout")

    monkeypatch.setattr(db2_preview, read, cancelled)
    with pytest.raises(UnavailableError) as raised:
        if read == "read_page":
            _page(context, fresh())
        else:
            _open(context, fresh())
    assert raised.value.code == "preview_timeout"
    assert "10 seconds" in str(raised.value)
    assert "login" not in str(raised.value)


def test_reads_use_the_preview_login_with_a_timeout(
    preview_database: PreviewDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured: list[dict[str, Any]] = []

    def snapshot(**kwargs: Any) -> Any:
        captured.append(kwargs)
        cursor = Mock()
        cursor.fetchall.return_value = []
        cursor.fetchone.return_value = (False, False)  # No monthly history installed.
        return nullcontext((cursor, DAY))

    monkeypatch.setattr(db2_preview_views, "preview_snapshot", snapshot)
    db2_preview_views.read_snapshot(
        preview_database, operator=1, first_processing_day=False, outside_sales=None
    )
    db2_preview_views.read_page(
        preview_database,
        operator=2,
        first_processing_day=True,
        outside_sales=None,
        limit=5,
        offset=0,
    )
    assert len(captured) == 2
    for call in captured:
        assert call["user"] == "preview_user"
        assert call["host"] == "localhost"
        assert call["statement_timeout_ms"] == 10_000


# --- Manual comparison: equal to the CLI --------------------------------------------------


def _cli_manual(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    manual: list[str],
    rows: list[PreviewRow],
) -> dict[str, Any]:
    monkeypatch.setattr(cli, "getpass", lambda _prompt: ",".join(manual))
    args = argparse.Namespace(operator=1, area="inside")
    assert cli._compare_manual(args, DAY, rows) == 0
    text = capsys.readouterr().out
    entries, duplicates = re.search(
        r"Manual entries: (\d+) \| Duplicate entries: (\d+)", text
    ).groups()  # type: ignore[union-attr]
    eligible, prefix = re.search(
        r"Eligible preview: (\d+) \| Compared prefix: (\d+)", text
    ).groups()  # type: ignore[union-attr]
    shared, manual_only, preview_only = re.search(
        r"Shared: (\d+) \| Manual only: (\d+) \| Preview only: (\d+)", text
    ).groups()  # type: ignore[union-attr]
    reasons = [
        (reason, int(count))
        for reason, count in re.findall(r"^  (.+): (\d+)$", text, re.MULTILINE)
    ]
    return {
        "manual_entries": int(entries),
        "duplicate_entries": int(duplicates),
        "eligible_preview": int(eligible),
        "compared_prefix": int(prefix),
        "shared": int(shared),
        "manual_only": int(manual_only),
        "preview_only": int(preview_only),
        "reasons": reasons,
        "relative_order": "matches" if "order matches" in text else "differs",
        "exact_match": "Exact list match." in text,
    }


def _api_manual(manual: list[str], rows: list[PreviewRow]) -> dict[str, Any]:
    result = compare_manual(manual, rows, business_day=DAY, area="inside")
    return {
        "manual_entries": result.manual_entries,
        "duplicate_entries": result.duplicate_entries,
        "eligible_preview": result.eligible_preview,
        "compared_prefix": result.compared_prefix,
        "shared": result.shared,
        "manual_only": result.manual_only,
        "preview_only": result.preview_only,
        "reasons": [(item.reason, item.count) for item in result.manual_only_reasons],
        "relative_order": result.relative_order,
        "exact_match": result.exact_match,
    }


def _random_scenario(seed: int) -> tuple[list[str], list[PreviewRow]]:
    rng = random.Random(seed)
    eligible = rng.sample(range(1, 40), rng.randint(0, 15))
    pool = [n for n in range(1, 40) if n not in eligible]
    review = [
        (n, rng.choice(["Missing update time", "Effective quota exceeds 5"]))
        for n in rng.sample(pool, rng.randint(0, 6))
    ]
    candidates = [
        number(n) for n in range(1, 46)
    ]  # includes numbers absent from the area
    manual = [str(rng.choice(candidates)) for _ in range(rng.randint(1, 18))]
    if seed % 3 == 0:
        manual = [str(number(n)) for n in eligible[: rng.randint(1, 15)]] or manual
    return manual, rows_of(eligible, review)


@pytest.mark.parametrize("seed", range(40))
def test_manual_comparison_counts_equal_the_cli(
    seed: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    manual, rows = _random_scenario(seed)
    assert _api_manual(manual, rows) == _cli_manual(monkeypatch, capsys, manual, rows)


def test_manual_exact_match_and_reasons() -> None:
    rows = rows_of([1, 2, 3], [(8, "Missing update time")])
    exact = compare_manual(
        [str(number(n)) for n in (1, 2, 3)], rows, business_day=DAY, area="inside"
    )
    assert exact.exact_match and exact.relative_order == "matches"
    mixed = compare_manual(
        [str(number(1)), str(number(8)), str(number(99)), str(number(3))],
        rows,
        business_day=DAY,
        area="inside",
    )
    assert {item.reason: item.count for item in mixed.manual_only_reasons} == {
        "Missing update time": 1,
        "Absent from selected area": 1,
    }


def test_manual_list_parser_matches_cli_rules() -> None:
    assert parse_manual_list(" 12, ,34,,12 ") == ["12", "34", "12"]
    for bad in ("", " , ", "12,x4", "12,١٢", "12,1.5"):
        with pytest.raises(InvalidInputError):
            parse_manual_list(bad)


def test_manual_list_errors_never_carry_an_entry() -> None:
    secret = str(number(77))
    with pytest.raises(InvalidInputError) as raised:
        parse_manual_list(f"{number(5)},{secret}x,12")
    error = raised.value
    assert [item["position"] for item in error.items] == [2]
    assert secret not in repr(error.items) + str(error) + error.message
    assert str(number(5)) not in repr(error.items) + str(error)


def test_manual_list_has_an_entry_cap() -> None:
    parse_manual_list(",".join(["1"] * 50_000))
    with pytest.raises(InvalidInputError) as raised:
        parse_manual_list(",".join(["1"] * 50_001))
    assert raised.value.code == "manual_list_too_long"


def test_manual_use_case_never_stores_or_logs_the_list(
    context: ControllerContext,
    served: SimpleNamespace,
    logs: pytest.LogCaptureFixture,
) -> None:
    planted = str(number(1))
    result = db2_preview.manual_comparison(
        context,
        "operator_01",
        area="inside",
        first_processing_day=False,
        customer_numbers=f"{planted},{number(2)}",
        **OUTSIDE_ARGS,
    )
    assert planted not in repr(result)
    assert planted not in logs.text
    assert not any(planted in repr(value) for value in vars(db2_preview).values())
    assert served.reads[0][0] == "snapshot"


def test_manual_with_a_bad_list_does_not_read(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    with pytest.raises(InvalidInputError):
        db2_preview.manual_comparison(
            context,
            "operator_01",
            area="inside",
            first_processing_day=False,
            customer_numbers="abc",
            **OUTSIDE_ARGS,
        )
    assert served.reads == []


# --- Day comparison: equal to the CLI ----------------------------------------------------


def _cli_day(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    opening: list[PreviewRow],
    closing: list[PreviewRow],
) -> dict[str, Any]:
    monkeypatch.setattr(cli, "_capture_preview", lambda *_: (DAY, closing))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": "")
    args = argparse.Namespace(operator=1, area="inside")
    assert cli._compare_day(args, DAY, opening, None) == 0
    text = capsys.readouterr().out
    before, after = map(
        int,
        re.search(r"Eligible before and after: (\d+) → (\d+)", text).groups(),  # type: ignore[union-attr]
    )
    added, removed = map(
        int,
        re.search(r"Added: (\d+) \| Removed: (\d+)", text).groups(),  # type: ignore[union-attr]
    )
    changed = int(
        re.search(r"changed eligibility reason: (\d+)", text).group(1)  # type: ignore[union-attr]
    )
    order, stable = re.search(
        r"Relative order (\w+) among (\d+) retained", text
    ).groups()  # type: ignore[union-attr]
    return {
        "eligible_before": before,
        "eligible_after": after,
        "added": added,
        "removed": removed,
        "reasons": [
            (reason, int(count))
            for reason, count in re.findall(r"^  (.+): (\d+)$", text, re.MULTILINE)
        ],
        "reason_changed": changed,
        "retained_same_reason": int(stable),
        "relative_order": order,
    }


def _api_day(opening: list[PreviewRow], closing: list[PreviewRow]) -> dict[str, Any]:
    key = b"k" * 32
    result = compare_day(
        key,
        eligible_fingerprints(key, opening),
        closing,
        business_day=DAY,
        area="inside",
    )
    return {
        "eligible_before": result.eligible_before,
        "eligible_after": result.eligible_after,
        "added": result.added,
        "removed": result.removed,
        "reasons": [(item.reason, item.count) for item in result.removal_reasons],
        "reason_changed": result.reason_changed,
        "retained_same_reason": result.retained_same_reason,
        "relative_order": result.relative_order,
    }


def _random_list(rng: random.Random) -> list[PreviewRow]:
    population = list(range(1, 30))
    eligible = rng.sample(population, rng.randint(0, 18))
    rest = [n for n in population if n not in eligible]
    review = [
        (n, rng.choice(["Missing update time", "Outcome already recorded today"]))
        for n in rng.sample(rest, rng.randint(0, 5))
    ]
    reasons = ["Oldest update first", "New customer", "Stock retry"]
    return [
        (
            None if position is None else position,
            number_,
            name,
            rng.choice(reasons) if position is not None else reason,
        )
        for position, number_, name, reason in rows_of(eligible, review)
    ]


@pytest.mark.parametrize("seed", range(40))
def test_day_comparison_counts_equal_the_cli(
    seed: int, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rng = random.Random(1000 + seed)
    opening, closing = _random_list(rng), _random_list(rng)
    assert _api_day(opening, closing) == _cli_day(monkeypatch, capsys, opening, closing)


def test_day_comparison_stable_order_and_reason_change() -> None:
    opening = rows_of([1, 2, 3, 4])
    closing = rows_of([1, 3, 2], [(4, "Missing update time")])
    result = _api_day(opening, closing)
    assert result["relative_order"] == "changed"
    assert result["reasons"] == [("Missing update time", 1)]


# --- Day comparison state ----------------------------------------------------------------


def _open(
    context: ControllerContext, state: Db2PreviewState, operator: str = "operator_01"
) -> db2_preview.DayComparisonOpened:
    return db2_preview.open_day_comparison(
        context,
        state,
        operator,
        area="inside",
        first_processing_day=False,
        **OUTSIDE_ARGS,
    )


def _close(
    context: ControllerContext,
    state: Db2PreviewState,
    comparison_id: uuid.UUID,
    **kw: Any,
) -> db2_preview.DayComparison:
    return db2_preview.close_day_comparison(
        context, state, comparison_id, **(OUTSIDE_ARGS | kw)
    )


def test_open_and_close_return_the_aggregates(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    clock = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    state = Db2PreviewState(now=lambda: clock)
    served.rows = rows_of([1, 2, 3])
    opened = _open(context, state)
    assert (opened.business_day, opened.eligible_count) == (DAY, 3)
    served.rows = rows_of([2, 3, 4])
    result = _close(context, state, opened.comparison_id)
    assert (result.eligible_before, result.eligible_after) == (3, 3)
    assert (result.added, result.removed) == (1, 1)
    assert [(r.reason, r.count) for r in result.removal_reasons] == [
        ("Absent from selected area", 1)
    ]
    with pytest.raises(NotFoundError):  # closing discards it
        state.get(opened.comparison_id)


def test_one_open_comparison_per_operator(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    state = fresh()
    _open(context, state)
    with pytest.raises(ConflictError) as raised:
        _open(context, state)
    assert raised.value.code == "comparison_open"
    assert len(served.reads) == 1  # refused before a second read


def test_the_state_itself_refuses_a_second_open_comparison() -> None:
    """The use case checks first; the state's own check closes the race between two requests."""
    state = fresh()
    arguments: dict[str, Any] = {
        "operator": 1,
        "area": "inside",
        "first_processing_day": False,
        "snapshot_day": DAY,
        "rows": rows_of([1]),
    }
    state.open(**arguments)
    with pytest.raises(ConflictError) as raised:
        state.open(**arguments)
    assert raised.value.code == "comparison_open"


def test_two_operators_each_hold_one(
    context: ControllerContext,
    served: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = fresh()
    first = _open(context, state)
    monkeypatch.setattr(db2_preview, "_operator_slot", lambda *_: 2)
    second = _open(context, state, "operator_02")
    assert first.comparison_id != second.comparison_id


def test_close_on_another_wib_day_conflicts_and_discards(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    state = fresh()
    opened = _open(context, state)
    served.day = DAY + timedelta(days=1)
    with pytest.raises(ConflictError) as raised:
        _close(context, state, opened.comparison_id)
    assert raised.value.code == "wib_day_changed"
    with pytest.raises(NotFoundError):
        state.get(opened.comparison_id)
    _open(context, state)  # the operator slot is free again


def test_expires_after_twelve_hours(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    now = [datetime(2026, 12, 1, 0, 30, tzinfo=UTC)]  # 07:30 WIB
    state = Db2PreviewState(now=lambda: now[0])
    opened = _open(context, state)
    assert opened.expires_at == now[0] + COMPARISON_LIFETIME
    now[0] += COMPARISON_LIFETIME - timedelta(seconds=1)
    state.get(opened.comparison_id)
    now[0] += timedelta(seconds=1)
    with pytest.raises(NotFoundError) as raised:
        state.get(opened.comparison_id)
    assert raised.value.code == "comparison_not_found"
    assert not state.has_open(1)


def test_expires_at_the_end_of_the_wib_day(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    now = [datetime(2026, 12, 1, 14, 0, tzinfo=UTC)]  # 21:00 WIB, 3 hours to midnight
    state = Db2PreviewState(now=lambda: now[0])
    opened = _open(context, state)
    midnight = datetime(2026, 12, 2, 0, 0, tzinfo=WIB)
    assert opened.expires_at == midnight
    now[0] = midnight - timedelta(seconds=1)
    state.get(opened.comparison_id)
    now[0] = midnight
    with pytest.raises(NotFoundError):
        _close(context, state, opened.comparison_id)


def test_a_restart_loses_the_comparison(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    opened = _open(context, fresh())
    with pytest.raises(NotFoundError) as raised:
        _close(context, fresh(), opened.comparison_id)
    assert "start again" in raised.value.message


def test_opening_state_holds_only_keyed_fingerprints(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    served.rows = rows_of([1, 2])
    state = fresh()
    opened = _open(context, state)
    comparison = state.get(opened.comparison_id)
    dump = repr(
        [comparison.opening, comparison.key, comparison.area, comparison.business_day]
    )
    assert not any(str(number(n)) in dump for n in (1, 2))
    assert all(len(fp) == 32 for fp in comparison.opening)
    assert [pos for pos, _ in comparison.opening.values()] == [1, 2]
    other = _open(context, fresh())
    assert other.comparison_id != opened.comparison_id


def test_fingerprints_differ_per_comparison_key() -> None:
    rows = rows_of([1, 2])
    assert set(eligible_fingerprints(b"a" * 32, rows)).isdisjoint(
        eligible_fingerprints(b"b" * 32, rows)
    )


def test_failed_close_read_keeps_the_comparison(
    context: ControllerContext,
    served: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = fresh()
    opened = _open(context, state)

    def refuse(*_: Any, **__: Any) -> Any:
        raise cli.PreviewAccessError("x")

    # The context restores the fixture's fake reader when it ends.
    with monkeypatch.context() as patch:
        patch.setattr(db2_preview, "read_snapshot", refuse)
        with pytest.raises(UnavailableError):
            _close(context, state, opened.comparison_id)
    _close(context, state, opened.comparison_id)


def test_outside_close_needs_closing_inputs_and_inside_refuses_them(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    state = fresh()
    outside = db2_preview.open_day_comparison(
        context,
        state,
        "operator_01",
        area="outside",
        first_processing_day=False,
        inside_sales=10,
        outside_sales=1,
        outside_state="open",
    )
    with pytest.raises(InvalidInputError):
        _close(context, state, outside.comparison_id)
    state.get(outside.comparison_id)  # still open after the refusal
    _close(
        context,
        state,
        outside.comparison_id,
        inside_sales=10,
        outside_sales=2,
        outside_state="open",
    )
    inside = _open(context, state)
    with pytest.raises(InvalidInputError):
        _close(context, state, inside.comparison_id, inside_sales=1)


def test_discard_and_unknown_id(
    context: ControllerContext, served: SimpleNamespace
) -> None:
    state = fresh()
    opened = _open(context, state)
    db2_preview.discard_day_comparison(state, opened.comparison_id)
    with pytest.raises(NotFoundError):
        db2_preview.discard_day_comparison(state, opened.comparison_id)
    with pytest.raises(NotFoundError):
        _close(context, state, uuid.uuid4())


def test_comparison_logs_carry_counts_only(
    context: ControllerContext,
    served: SimpleNamespace,
    logs: pytest.LogCaptureFixture,
) -> None:
    served.rows = rows_of([1, 2])
    state = fresh()
    opened = _open(context, state)
    _close(context, state, opened.comparison_id)
    assert logs.records
    text = logs.text
    assert str(BASE)[:6] not in text
    assert "Customer " not in text
