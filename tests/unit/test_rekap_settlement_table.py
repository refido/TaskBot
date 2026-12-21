"""P1: the settlement decision table as a product test.

The oracle below is a direct transcription of the plan's "Settlement decision
table" (docs/plans/2026-12-06-plan-rekap-settlement-continuation.md). It is
written independently of `rekap_settlement.decide` so the product test does not
derive expected results from the code under test.
"""

from itertools import product

import pytest

from src.business_workflow.operator_run.rekap_settlement import (
    Detail,
    Evidence,
    Local,
    NegativeChecks,
    NoSaleRule,
    Policy,
    Receipt,
    Search,
    Stock,
    StockRule,
    Verdict,
    decide,
)

ANY = None
TABLE = (
    # row, local, search, detail, stock, receipt
    (1, ANY, ANY, ANY, ANY, {Receipt.CONFLICT}),
    (2, ANY, {Search.AMBIGUOUS}, ANY, ANY, ANY),
    (3, ANY, ANY, {Detail.CONFLICT}, ANY, ANY),
    (4, ANY, ANY, ANY, {Stock.CONFLICT}, ANY),
    (5, {Local.UNKNOWN}, ANY, ANY, ANY, ANY),
    (6, {Local.NO_SALE}, {Search.UNIQUE}, ANY, ANY, ANY),
    (7, {Local.NO_SALE}, ANY, {Detail.MATCH}, ANY, ANY),
    (8, {Local.NO_SALE}, ANY, ANY, ANY, {Receipt.LINKED, Receipt.UNLINKED}),
    (9, {Local.NO_SALE}, ANY, ANY, {Stock.DECREMENT}, ANY),
    (10, {Local.NO_SALE}, ANY, ANY, ANY, ANY),
    (
        11,
        {Local.CONFIRMED, Local.UNCONFIRMED},
        {Search.UNIQUE},
        {Detail.MATCH},
        {Stock.DECREMENT, Stock.UNKNOWN},
        {Receipt.LINKED, Receipt.ABSENT},
    ),
    (
        12,
        {Local.CONFIRMED, Local.UNCONFIRMED},
        {Search.UNIQUE},
        {Detail.MATCH},
        {Stock.UNCHANGED},
        {Receipt.LINKED, Receipt.ABSENT},
    ),
    (
        13,
        {Local.UNCONFIRMED},
        {Search.EMPTY},
        {Detail.NONE},
        {Stock.UNCHANGED},
        {Receipt.ABSENT},
    ),
    (
        14,
        {Local.UNCONFIRMED},
        {Search.EMPTY},
        {Detail.NONE},
        {Stock.DECREMENT, Stock.UNKNOWN},
        {Receipt.ABSENT},
    ),
    (15, ANY, ANY, ANY, ANY, ANY),
)
TERMINAL = {Local.CONFIRMED, Local.NO_SALE}
TUPLES = list(product(Local, Search, Detail, Stock, Receipt))

STOCK_RULE = StockRule(field="stock_field_under_test", version="stock-test-1")
NO_SALE_RULE = NoSaleRule(
    visibility_horizon_seconds=600, exact_rechecks=2, version="no-sale-test-1"
)
APPROVED = Policy(
    version="approved-test",
    stock_rule=STOCK_RULE,
    no_sale_rule=NO_SALE_RULE,
    no_sale_enabled=True,
)
SATISFIED = NegativeChecks(
    seconds_since_attempt=601, fresh_day_complete=True, exact_rechecks=2
)


def oracle_row(values):
    for row, *columns in TABLE:
        if all(
            allowed is ANY or value in allowed
            for allowed, value in zip(columns, values, strict=True)
        ):
            return row
    raise AssertionError("row 15 always matches")


def held(local: Local) -> Verdict:
    return Verdict.AUDIT_HOLD if local in TERMINAL else Verdict.HOLD


@pytest.fixture(autouse=True)
def no_sale_switch_on(monkeypatch):
    """The approved-policy cases run with `TASKBOT_REKAP_NO_SALE=1` explicitly."""
    monkeypatch.setenv("TASKBOT_REKAP_NO_SALE", "1")


def test_default_policy_assigns_every_tuple_one_result_and_never_settles_no_sale():
    policy = Policy(version="default")
    seen = set()
    for values in TUPLES:
        local, search, detail, stock, receipt = values
        ruling = decide(
            Evidence(local, search, detail, stock, receipt),
            policy,
            day_safe=True,
            negative=SATISFIED,
        )
        # Before the owner approves a stock rule every stock value is Unknown.
        expected = oracle_row((local, search, detail, Stock.UNKNOWN, receipt))
        assert ruling.row == expected, values
        assert ruling.rule_version == "default"
        if expected == 10:
            assert ruling.verdict is Verdict.NOT_SOLD
        elif expected == 11:
            assert ruling.verdict is Verdict.SOLD
        else:
            assert ruling.verdict is held(local), values
        assert ruling.row not in {4, 9, 12, 13}, values
        if local is not Local.NO_SALE:
            assert ruling.verdict is not Verdict.NOT_SOLD, values
        seen.add(ruling.row)
    assert seen == set(range(1, 16)) - {4, 9, 12, 13}


def test_approved_policy_follows_the_table_including_the_pilot_rows():
    seen = set()
    for values in TUPLES:
        local = values[0]
        ruling = decide(Evidence(*values), APPROVED, day_safe=True, negative=SATISFIED)
        expected = oracle_row(values)
        assert ruling.row == expected, values
        if expected == 10:
            assert ruling.verdict is Verdict.NOT_SOLD
        elif expected == 11:
            assert ruling.verdict is Verdict.SOLD
        elif expected == 13:
            assert ruling.verdict is Verdict.NOT_SOLD
        else:
            assert ruling.verdict is held(local), values
        seen.add(ruling.row)
    assert seen == set(range(1, 16))


ROW_13 = Evidence(
    Local.UNCONFIRMED, Search.EMPTY, Detail.NONE, Stock.UNCHANGED, Receipt.ABSENT
)


@pytest.mark.parametrize(
    ("policy", "negative", "reason"),
    [
        (
            Policy(version="v", stock_rule=STOCK_RULE, no_sale_rule=NO_SALE_RULE),
            SATISFIED,
            "no_sale_switch_off",
        ),
        (
            Policy(version="v", stock_rule=STOCK_RULE, no_sale_enabled=True),
            SATISFIED,
            "no_sale_rule_unset",
        ),
        (APPROVED, None, "no_sale_checks_missing"),
        (APPROVED, NegativeChecks(599, True, 2), "visibility_horizon_pending"),
        (APPROVED, NegativeChecks(None, True, 2), "visibility_horizon_pending"),
        (APPROVED, NegativeChecks(900, False, 2), "fresh_day_incomplete"),
        (APPROVED, NegativeChecks(900, True, 1), "exact_rechecks_incomplete"),
    ],
)
def test_row_13_holds_until_every_negative_condition_holds(policy, negative, reason):
    ruling = decide(ROW_13, policy, day_safe=True, negative=negative)
    assert (ruling.row, ruling.verdict, ruling.reason) == (13, Verdict.HOLD, reason)


def test_row_13_settles_not_sold_only_with_the_full_approved_rule():
    ruling = decide(ROW_13, APPROVED, day_safe=True, negative=SATISFIED)
    assert (ruling.row, ruling.verdict) == (13, Verdict.NOT_SOLD)
    assert ruling.rule_version == "approved-test/stock-test-1/no-sale-test-1"


@pytest.mark.parametrize("value", [None, "0", "", "true", " 2 "])
def test_approved_policy_holds_row_13_while_the_no_sale_switch_is_off(
    monkeypatch, value
):
    # Review RQ1 D1: an approved policy must not settle not sold with the
    # environment switch off.
    if value is None:
        monkeypatch.delenv("TASKBOT_REKAP_NO_SALE")
    else:
        monkeypatch.setenv("TASKBOT_REKAP_NO_SALE", value)
    ruling = decide(ROW_13, APPROVED, day_safe=True, negative=SATISFIED)
    assert (ruling.row, ruling.verdict, ruling.reason) == (
        13,
        Verdict.HOLD,
        "no_sale_switch_off",
    )


def test_approved_policy_never_settles_an_attempt_not_sold_with_the_switch_off(
    monkeypatch,
):
    monkeypatch.delenv("TASKBOT_REKAP_NO_SALE")
    for values in TUPLES:
        ruling = decide(Evidence(*values), APPROVED, day_safe=True, negative=SATISFIED)
        if values[0] is not Local.NO_SALE:
            assert ruling.verdict is not Verdict.NOT_SOLD, values


def test_no_sale_rule_has_no_enabling_default():
    with pytest.raises(TypeError):
        NoSaleRule()
    with pytest.raises(TypeError):
        StockRule()
    with pytest.raises(ValueError, match="horizon"):
        NoSaleRule(visibility_horizon_seconds=0, exact_rechecks=1, version="x")
    with pytest.raises(ValueError, match="recheck"):
        NoSaleRule(visibility_horizon_seconds=1, exact_rechecks=0, version="x")
    assert Policy(version="v").no_sale_enabled is False


POSITIVE = Evidence(
    Local.UNCONFIRMED, Search.UNIQUE, Detail.MATCH, Stock.UNCHANGED, Receipt.ABSENT
)


@pytest.mark.parametrize(
    ("unchanged", "row", "verdict"),
    [
        (None, 12, Verdict.HOLD),
        ("conflict", 4, Verdict.HOLD),
        ("unavailable", 11, Verdict.SOLD),
    ],
)
def test_row_12_follows_the_versioned_unchanged_rule(unchanged, row, verdict):
    rule = StockRule(field="f", version="s", unchanged_with_positive=unchanged)
    ruling = decide(POSITIVE, Policy(version="v", stock_rule=rule), day_safe=True)
    assert (ruling.row, ruling.verdict) == (row, verdict)


@pytest.mark.parametrize(
    ("local", "verdict"),
    [(Local.UNCONFIRMED, Verdict.HOLD), (Local.CONFIRMED, Verdict.AUDIT_HOLD)],
)
def test_unsafe_day_holds_positive_settlement(local, verdict):
    evidence = Evidence(
        local, Search.UNIQUE, Detail.MATCH, Stock.UNKNOWN, Receipt.LINKED
    )
    assert decide(evidence, Policy(version="v"), day_safe=True).verdict is Verdict.SOLD
    ruling = decide(evidence, Policy(version="v"), day_safe=False)
    assert (ruling.verdict, ruling.reason) == (verdict, "day_unsafe")


def test_unsafe_day_holds_the_approved_negative_rule():
    ruling = decide(ROW_13, APPROVED, day_safe=False, negative=SATISFIED)
    assert (ruling.verdict, ruling.reason) == (Verdict.HOLD, "day_unsafe")


def test_definitive_local_no_sale_keeps_its_outcome_when_rekap_is_unavailable():
    evidence = Evidence(
        Local.NO_SALE,
        Search.UNAVAILABLE,
        Detail.UNAVAILABLE,
        Stock.UNKNOWN,
        Receipt.ABSENT,
    )
    ruling = decide(evidence, Policy(version="v"), day_safe=False)
    assert (ruling.row, ruling.verdict) == (10, Verdict.NOT_SOLD)


@pytest.mark.parametrize(
    ("evidence", "row"),
    [
        # Exact hit with missing detail.
        (
            Evidence(
                Local.UNCONFIRMED,
                Search.UNIQUE,
                Detail.UNAVAILABLE,
                Stock.UNKNOWN,
                Receipt.ABSENT,
            ),
            15,
        ),
        # A local confirmation with an empty search.
        (
            Evidence(
                Local.CONFIRMED,
                Search.EMPTY,
                Detail.NONE,
                Stock.UNKNOWN,
                Receipt.ABSENT,
            ),
            15,
        ),
        # An unlinked receipt on otherwise sufficient positive evidence.
        (
            Evidence(
                Local.UNCONFIRMED,
                Search.UNIQUE,
                Detail.MATCH,
                Stock.UNKNOWN,
                Receipt.UNLINKED,
            ),
            15,
        ),
        # Search unavailable.
        (
            Evidence(
                Local.UNCONFIRMED,
                Search.UNAVAILABLE,
                Detail.NONE,
                Stock.UNKNOWN,
                Receipt.ABSENT,
            ),
            15,
        ),
        # Not needed is valid only for a local no sale.
        (
            Evidence(
                Local.UNCONFIRMED,
                Search.NOT_NEEDED,
                Detail.NONE,
                Stock.UNKNOWN,
                Receipt.ABSENT,
            ),
            15,
        ),
        # Receipt collision across runs.
        (
            Evidence(
                Local.UNCONFIRMED,
                Search.UNIQUE,
                Detail.MATCH,
                Stock.UNKNOWN,
                Receipt.CONFLICT,
            ),
            1,
        ),
        # Incomplete legacy event.
        (
            Evidence(
                Local.UNKNOWN,
                Search.UNIQUE,
                Detail.MATCH,
                Stock.UNKNOWN,
                Receipt.LINKED,
            ),
            5,
        ),
    ],
)
def test_named_hold_cases(evidence, row):
    ruling = decide(evidence, APPROVED, day_safe=True, negative=SATISFIED)
    assert ruling.row == row
    assert ruling.verdict in {Verdict.HOLD, Verdict.AUDIT_HOLD}
