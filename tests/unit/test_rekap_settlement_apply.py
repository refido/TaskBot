"""P1: exactly-once settlement application across crash and restart (fakes for P4/P5)."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import product

import pytest

from src.business_workflow.operator_run import rekap_settlement as rs
from src.business_workflow.operator_run.rekap_matching import (
    WIB,
    Attempt,
    RekapRow,
    instant,
)
from src.business_workflow.operator_run.rekap_settlement import (
    CustomerDay,
    DayResult,
    Detail,
    Local,
    Observation,
    PeerAttempt,
    Policy,
    Receipt,
    Search,
    Settlement,
    SettlementContext,
    SettlementDisabled,
    SettlementMismatch,
    Stock,
)
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.rekap_settlement_store import (
    Checkpoint,
    SettlementState,
    SettlementStore,
)

DESTINATION = ("127.0.0.1", 55432, "synthetic", "OPERATOR_1", "operator_01")
NOW = datetime(2026, 12, 8, 4, 0, tzinfo=UTC)  # 11:00 WIB
STARTED = datetime(2026, 12, 8, 10, 0, tzinfo=WIB)
SOLD_AT = datetime(2026, 12, 8, 10, 1, 2, 345678, tzinfo=WIB)
POLICY = Policy(version="positive-test")
CONTEXT = SettlementContext(
    operator_id="operator_01",
    destination="destination-key",
)


class Crash(BaseException):
    """A simulated process kill: nothing after it runs."""


class FakeJournal:
    """W2's journal as seen by settlement: durable across a simulated restart."""

    def __init__(self):
        self.events = {}
        self.delivered_ids = set()
        self.resolve_calls = []
        self.crash_after_resolve = False

    def add(self, event_id, **payload):
        self.events[event_id] = Checkpoint(
            event_id=event_id,
            state=0,
            deferred=True,
            nik=payload.get("nik", "3200000000000001"),
            operator_id=payload.get("operator_id", "operator_01"),
            started_at=payload.get("started_at", STARTED.isoformat()),
            source="synthetic-run",
        )

    def deferred_checkpoint(self, event_id):
        return self.events.get(event_id)

    def resolve_deferred(self, event_id, *, confirmed_at):
        self.resolve_calls.append((event_id, confirmed_at))
        del self.events[event_id]
        if confirmed_at is not None:
            self.delivered_ids.add(event_id)
        if self.crash_after_resolve:
            raise Crash

    def delivered(self, event_id):
        return event_id in self.delivered_ids


class FakeEffects:
    """P5's report and batch effects, durable and idempotent per event."""

    def __init__(self, journal):
        self.journal = journal
        self.published = {}
        self.publish_count = 0
        self.acknowledged = []
        self.crash_on = None
        self.publish_saw_journal_row = []

    def publish(self, command):
        if self.crash_on == "publish":
            raise Crash
        self.publish_saw_journal_row.append(command.event_id in self.journal.events)
        self.published[command.event_id] = command
        self.publish_count += 1

    def acknowledge(self, event_id):
        if self.crash_on == "acknowledge":
            raise Crash
        self.acknowledged.append(event_id)


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    journal = FakeJournal()
    effects = FakeEffects(journal)
    lease = QuotaJournal(tmp_path, DESTINATION, "operator_01", allow_deferrals=True)
    store = SettlementStore(lease)
    yield journal, effects, store
    store.close()
    lease.close()


WIB_OFFSET = timedelta(hours=7)


def engine(world, clock=NOW, host_offset=WIB_OFFSET, context=CONTEXT):
    journal, effects, store = world
    return Settlement(
        store,
        journal,
        effects,
        context=context,
        clock=lambda: clock,
        host_offset=lambda: host_offset,
    )


def row(timestamp=SOLD_AT, report_id="r" * 88):
    return RekapRow(
        report_id,
        "320**********001",
        "synthetic customer",
        "Rumah Tangga",
        timestamp.date(),
        instant(timestamp),
        1,
    )


def attempt(event_id, started=STARTED):
    return PeerAttempt(event_id, started.isoformat())


def day(rows=1, *, confirmed=0, attempts=("event-1",), distinct=True):
    return CustomerDay(
        rows_in_windows=rows,
        distinct_rows=distinct,
        confirmed_sales=confirmed,
        attempts=tuple(
            attempt(name, STARTED + timedelta(minutes=i))
            for i, name in enumerate(attempts)
        ),
    )


def sold_observation(**changes):
    values = {
        "search": Search.UNIQUE,
        "detail": Detail.MATCH,
        "stock": Stock.UNKNOWN,
        "receipt": Receipt.ABSENT,
        "day_safe": True,
        "shop_row": row(),
        "customer_day": day(),
    }
    values.update(changes)
    return Observation(**values)


def held_observation():
    return Observation(
        search=Search.EMPTY,
        detail=Detail.NONE,
        stock=Stock.UNKNOWN,
        receipt=Receipt.ABSENT,
        day_safe=True,
    )


def test_settlement_switch_defaults_off(world, monkeypatch):
    journal, effects, store = world
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT")
    journal.add("event-1")
    with pytest.raises(SettlementDisabled):
        engine(world).settle("event-1", sold_observation(), POLICY)
    assert store.get("event-1") is None
    assert (effects.published, journal.resolve_calls) == ({}, [])


def test_sold_applies_effects_then_resolves_with_the_shop_time(world):
    journal, effects, _store = world
    journal.add("event-1")
    record = engine(world).settle("event-1", sold_observation(), POLICY)
    assert record.state is SettlementState.COMPLETE
    assert record.command.verdict == "sold"
    # Report and batch effects were durable while the journal row still fenced.
    assert effects.publish_saw_journal_row == [True]
    assert journal.resolve_calls == [("event-1", SOLD_AT.isoformat())]
    assert effects.acknowledged == ["event-1"]
    assert journal.delivered("event-1")


def test_hold_publishes_effects_and_leaves_the_journal_fenced(world):
    journal, effects, store = world
    journal.add("event-1")
    record = engine(world).settle("event-1", held_observation(), POLICY)
    assert (record.command.verdict, record.command.row) == ("unverified_hold", 14)
    assert record.state is SettlementState.PUBLISHED
    assert "event-1" in journal.events
    assert journal.resolve_calls == []
    assert effects.acknowledged == []
    assert [r.command.event_id for r in store.pending()] == ["event-1"]


def test_a_hold_is_superseded_by_later_positive_evidence(world):
    journal, _effects, _store = world
    journal.add("event-1")
    engine(world).settle("event-1", held_observation(), POLICY)
    record = engine(world).settle("event-1", sold_observation(), POLICY)
    assert record.state is SettlementState.COMPLETE
    assert journal.resolve_calls == [("event-1", SOLD_AT.isoformat())]


@pytest.mark.parametrize("crash_on", ["publish", "acknowledge"])
def test_crash_replays_the_stored_decision_once(world, crash_on):
    journal, effects, _store = world
    journal.add("event-1")
    effects.crash_on = crash_on
    with pytest.raises(Crash):
        engine(world).settle("event-1", sold_observation(), POLICY)
    effects.crash_on = None
    if crash_on == "publish":
        # The journal row still fences the operator.
        assert "event-1" in journal.events
        assert journal.resolve_calls == []
    # Restart: replay must not need new evidence.
    states = engine(world).replay_pending()
    assert states == {"event-1": SettlementState.COMPLETE}
    assert journal.resolve_calls == [("event-1", SOLD_AT.isoformat())]
    assert effects.acknowledged == ["event-1"]


def test_crash_after_resolver_completes_from_the_settlement_record(world):
    journal, effects, store = world
    journal.add("event-1")
    journal.crash_after_resolve = True
    with pytest.raises(Crash):
        engine(world).settle("event-1", sold_observation(), POLICY)
    journal.crash_after_resolve = False
    assert "event-1" not in journal.events
    assert store.get("event-1").state is SettlementState.PUBLISHED
    # No new evidence: a contradictory observation must not change the outcome.
    record = engine(world).settle("event-1", held_observation(), POLICY)
    assert record.state is SettlementState.COMPLETE
    assert record.command.verdict == "sold"
    assert journal.resolve_calls == [("event-1", SOLD_AT.isoformat())]
    assert effects.acknowledged == ["event-1"]


def test_missing_journal_row_without_delivery_is_a_mismatch(world):
    journal, effects, store = world
    journal.add("event-1")
    effects.crash_on = "acknowledge"
    store_engine = engine(world)
    store.record(store_engine.plan("event-1", sold_observation(), POLICY))
    store.advance("event-1", SettlementState.PUBLISHED)
    del journal.events["event-1"]  # e.g. a manual dismissal outside settlement
    effects.crash_on = None
    with pytest.raises(SettlementMismatch):
        store_engine.replay("event-1")
    assert store.get("event-1").state is SettlementState.PUBLISHED


def test_missing_journal_row_with_a_delivery_contradicts_not_sold(world):
    journal, _effects, store = world
    journal.add("event-1")
    command = engine(world).plan("event-1", held_observation(), POLICY)
    not_sold = replace(
        command,
        verdict="not_sold",
        row=13,
        reason="no_sale_rule_met",
        effects=("report", "batch", "quota"),
    )
    store.record(not_sold)
    store.advance("event-1", SettlementState.PUBLISHED)
    del journal.events["event-1"]
    journal.delivered_ids.add("event-1")
    with pytest.raises(SettlementMismatch):
        engine(world).replay("event-1")


def test_two_unconfirmed_attempts_with_one_row_settle_one_and_hold_one(world):
    journal, _effects, _store = world
    journal.add("event-1")
    journal.add("event-2", started_at=(STARTED + timedelta(minutes=1)).isoformat())
    shared = day(1, attempts=("event-1", "event-2"))
    # The later attempt is decided first: it is not the earliest, so it holds.
    later = engine(world).settle(
        "event-2", sold_observation(customer_day=shared), POLICY
    )
    assert (later.command.verdict, later.command.reason) == (
        "unverified_hold",
        "count_exceeded",
    )
    first = engine(world).settle(
        "event-1", sold_observation(customer_day=shared), POLICY
    )
    assert (first.command.verdict, first.state) == ("sold", SettlementState.COMPLETE)
    # The held attempt stays held once the single row is spoken for.
    again = engine(world).settle(
        "event-2", sold_observation(customer_day=shared), POLICY
    )
    assert (again.command.verdict, again.command.reason) == (
        "unverified_hold",
        "count_exceeded",
    )
    assert "event-2" in journal.events
    assert journal.resolve_calls == [("event-1", SOLD_AT.isoformat())]


def test_a_counter_sale_outside_the_windows_is_not_counted(world):
    # Two Rekap rows exist for the customer, but only one lies inside the
    # attempt window; the staff counter sale three hours later is not counted.
    journal, _effects, _store = world
    journal.add("event-1")
    journal.add("event-2", started_at=(STARTED + timedelta(minutes=1)).isoformat())
    rows = [row(SOLD_AT, "a" * 88), row(SOLD_AT + timedelta(hours=3), "b" * 88)]
    attempts = [
        Attempt(
            name,
            "3200000000000001",
            "synthetic customer",
            "Rumah Tangga",
            started,
            started,
            started + timedelta(seconds=90),
            False,
        )
        for name, started in (
            ("event-1", STARTED),
            ("event-2", STARTED + timedelta(minutes=1)),
        )
    ]
    evidence = rs.customer_day_from_attempts(
        attempts, rows, day=STARTED.date(), skew=60, limit=600
    )
    assert evidence is not None and evidence.rows_in_windows == 1
    first = engine(world).settle(
        "event-1", sold_observation(customer_day=evidence), POLICY
    )
    assert first.command.verdict == "sold"
    second = engine(world).settle(
        "event-2",
        sold_observation(
            customer_day=evidence, shop_row=row(SOLD_AT + timedelta(minutes=1))
        ),
        POLICY,
    )
    assert (second.command.verdict, second.command.reason) == (
        "unverified_hold",
        "count_exceeded",
    )


def test_a_confirmed_sale_and_an_unconfirmed_attempt_with_two_rows_sell(world):
    journal, _effects, _store = world
    journal.add("event-1")
    confirmed = engine(world).settle(
        "confirmed-event",
        sold_observation(customer_day=day(2, confirmed=1)),
        POLICY,
        local=Local.CONFIRMED,
        customer_number="3200000000001",
        item_started_at=STARTED.isoformat(),
    )
    assert confirmed.command.verdict == "sold"
    record = engine(world).settle(
        "event-1", sold_observation(customer_day=day(2, confirmed=1)), POLICY
    )
    assert (record.command.verdict, record.state) == ("sold", SettlementState.COMPLETE)


def test_a_confirmed_sale_and_an_unconfirmed_attempt_with_one_row_hold(world):
    journal, _effects, _store = world
    journal.add("event-1")
    record = engine(world).settle(
        "event-1", sold_observation(customer_day=day(1, confirmed=1)), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "count_exceeded",
    )


def test_replay_after_restart_does_not_count_a_sold_event_twice(world):
    journal, effects, _store = world
    journal.add("event-1")
    journal.add("event-2", started_at=(STARTED + timedelta(minutes=1)).isoformat())
    shared = day(2, attempts=("event-1", "event-2"))
    effects.crash_on = "publish"
    with pytest.raises(Crash):
        engine(world).settle("event-1", sold_observation(customer_day=shared), POLICY)
    effects.crash_on = None
    # Restart: event-1 is sold in the store but not yet resolved. It must still
    # count once, so both rows are spoken for after event-2 sells.
    second = engine(world).settle(
        "event-2", sold_observation(customer_day=shared), POLICY
    )
    assert second.command.verdict == "sold"
    assert engine(world).replay_pending() == {"event-1": SettlementState.COMPLETE}
    # A third attempt finds N - M = 0 and holds, however often we replay.
    journal.add("event-3", started_at=(STARTED + timedelta(minutes=2)).isoformat())
    three = day(2, attempts=("event-1", "event-2", "event-3"))
    for _ in range(2):
        third = engine(world).settle(
            "event-3",
            sold_observation(
                customer_day=three, shop_row=row(SOLD_AT + timedelta(minutes=2))
            ),
            POLICY,
        )
        assert (third.command.verdict, third.command.reason) == (
            "unverified_hold",
            "count_exceeded",
        )
    assert sorted(call[0] for call in journal.resolve_calls) == ["event-1", "event-2"]


def settle_first_sale(world):
    journal, _effects, _store = world
    journal.add("event-1")
    first = engine(world).settle(
        "event-1", sold_observation(customer_day=day(1, attempts=("event-1",))), POLICY
    )
    assert first.command.verdict == "sold"


def test_a_stored_sale_missing_from_the_caller_list_holds(world):
    # The store knows event-1 sold this customer's day. A list without it
    # would undercount M and let event-3 sell the same row.
    journal, _effects, _store = world
    settle_first_sale(world)
    journal.add("event-3", started_at=(STARTED + timedelta(minutes=2)).isoformat())
    record = engine(world).settle(
        "event-3",
        sold_observation(
            customer_day=day(1, attempts=("event-3",)),
            shop_row=row(SOLD_AT + timedelta(minutes=3)),
        ),
        POLICY,
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "count_evidence_missing",
    )
    # With the complete list the same event holds on the count instead.
    full = engine(world).settle(
        "event-3",
        sold_observation(
            customer_day=day(1, attempts=("event-1", "event-3")),
            shop_row=row(SOLD_AT + timedelta(minutes=3)),
        ),
        POLICY,
    )
    assert full.command.reason == "count_exceeded"


def test_a_stored_sale_of_another_customer_or_day_need_not_be_listed(world):
    journal, _effects, _store = world
    journal.add("other-customer", nik="3200000000000002")
    journal.add("yesterday", started_at=(STARTED - timedelta(days=1)).isoformat())
    engine(world).settle(
        "other-customer",
        sold_observation(customer_day=day(1, attempts=("other-customer",))),
        POLICY,
    )
    engine(world).settle(
        "yesterday",
        sold_observation(
            customer_day=day(1, attempts=("yesterday",)),
            shop_row=row(SOLD_AT - timedelta(days=1)),
        ),
        POLICY,
    )
    journal.add("event-1")
    record = engine(world).settle("event-1", sold_observation(), POLICY)
    assert record.command.verdict == "sold"


def test_an_unconfirmed_event_without_customer_or_start_cannot_be_counted(world):
    record = engine(world).settle(
        "no-item",
        sold_observation(customer_day=day(1, attempts=("no-item",))),
        POLICY,
        local=Local.UNCONFIRMED,
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "count_evidence_missing",
    )


def test_a_stored_confirmed_sale_missing_from_the_count_holds(world):
    journal, _effects, _store = world
    engine(world).settle(
        "confirmed-event",
        sold_observation(customer_day=day(1, confirmed=1, attempts=())),
        POLICY,
        local=Local.CONFIRMED,
        customer_number="3200000000000001",
        item_started_at=STARTED.isoformat(),
    )
    journal.add("event-1")
    record = engine(world).settle(
        "event-1", sold_observation(customer_day=day(2, confirmed=0)), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "count_evidence_missing",
    )


def test_the_customer_day_lookup_uses_the_wib_date_of_a_utc_start(world):
    # 20:00 UTC on 7 December is 03:00 WIB on 8 December. Reading the start
    # time's own offset date would look up 7 December, find no stored sale and
    # let an attempt that omits it sell the same row.
    journal, _effects, _store = world
    clock = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)  # 08:00 WIB
    start_one = datetime(2026, 12, 7, 20, 0, tzinfo=UTC)
    start_three = start_one + timedelta(minutes=2)
    assert start_one.date() != start_one.astimezone(WIB).date()
    journal.add("event-1", started_at=start_one.isoformat())
    journal.add("event-3", started_at=start_three.isoformat())
    sale_one = start_one.astimezone(WIB) + timedelta(minutes=1)
    sale_three = start_three.astimezone(WIB) + timedelta(minutes=1)

    def listed(*names):
        starts = {"event-1": start_one, "event-3": start_three}
        return CustomerDay(
            rows_in_windows=1,
            distinct_rows=True,
            confirmed_sales=0,
            attempts=tuple(PeerAttempt(n, starts[n].isoformat()) for n in names),
        )

    first = engine(world, clock=clock).settle(
        "event-1",
        sold_observation(customer_day=listed("event-1"), shop_row=row(sale_one)),
        POLICY,
    )
    assert first.command.verdict == "sold"
    held = engine(world, clock=clock).settle(
        "event-3",
        sold_observation(customer_day=listed("event-3"), shop_row=row(sale_three)),
        POLICY,
    )
    assert (held.command.verdict, held.command.reason) == (
        "unverified_hold",
        "count_evidence_missing",
    )
    # With the complete list the count rule decides instead.
    full = engine(world, clock=clock).settle(
        "event-3",
        sold_observation(
            customer_day=listed("event-1", "event-3"), shop_row=row(sale_three)
        ),
        POLICY,
    )
    assert full.command.reason == "count_exceeded"


@pytest.mark.parametrize(
    ("rows", "verdict", "reason"),
    [(2, "sold", "exact_detail_match"), (1, "unverified_hold", "count_exceeded")],
)
def test_a_stored_confirmed_sale_is_not_an_unlisted_attempt(
    world, rows, verdict, reason
):
    # The store holds a confirmed sale of this customer and day. It is a
    # confirmed sale counted in M, not an unconfirmed attempt that the list
    # must name, so an unconfirmed attempt is decided by N - M alone.
    journal, _effects, store = world
    engine(world).settle(
        "confirmed-event",
        sold_observation(customer_day=day(rows, confirmed=1, attempts=())),
        POLICY,
        local=Local.CONFIRMED,
        customer_number="3200000000000001",
        item_started_at=STARTED.isoformat(),
    )
    stored = store.sold_for_customer_day("3200000000000001", STARTED.date())
    assert [item.local for item in stored] == ["confirmed"]
    journal.add("event-1")
    record = engine(world).settle(
        "event-1", sold_observation(customer_day=day(rows, confirmed=1)), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (verdict, reason)


def test_a_not_sold_attempt_does_not_use_up_the_row(world):
    journal, _effects, store = world
    journal.add("event-1")
    journal.add("event-2", started_at=(STARTED + timedelta(minutes=1)).isoformat())
    held = engine(world).plan("event-1", held_observation(), POLICY)
    store.record(
        replace(
            held,
            verdict="not_sold",
            row=13,
            reason="no_sale_rule_met",
            effects=("report", "batch", "quota"),
        )
    )
    record = engine(world).settle(
        "event-2",
        sold_observation(
            customer_day=day(1, attempts=("event-1", "event-2")),
            shop_row=row(SOLD_AT + timedelta(minutes=1)),
        ),
        POLICY,
    )
    assert (record.command.verdict, record.state) == ("sold", SettlementState.COMPLETE)


def test_fewer_rows_than_recorded_sales_is_an_audit_hold(world):
    journal, _effects, _store = world
    journal.add("event-1")
    record = engine(world).settle(
        "event-1", sold_observation(customer_day=day(0, confirmed=1)), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (
        "audit_hold",
        "count_below_recorded",
    )
    assert "event-1" in journal.events


def test_a_confirmed_sale_with_fewer_rows_than_recorded_is_an_audit_hold(world):
    record = engine(world).settle(
        "confirmed-event",
        sold_observation(customer_day=day(1, confirmed=2, attempts=())),
        POLICY,
        local=Local.CONFIRMED,
    )
    assert (record.command.verdict, record.command.reason) == (
        "audit_hold",
        "count_below_recorded",
    )


def test_rows_that_cannot_be_told_apart_hold(world):
    journal, _effects, _store = world
    journal.add("event-1")
    record = engine(world).settle(
        "event-1", sold_observation(customer_day=day(1, distinct=False)), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "count_rows_ambiguous",
    )


def test_an_attempt_missing_from_its_own_day_holds(world):
    journal, _effects, _store = world
    journal.add("event-1")
    record = engine(world).settle(
        "event-1", sold_observation(customer_day=day(1, attempts=("other",))), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "count_evidence_missing",
    )


def test_sold_without_customer_day_evidence_holds(world):
    journal, _effects, _store = world
    journal.add("event-1")
    record = engine(world).settle(
        "event-1", sold_observation(customer_day=None), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "count_evidence_missing",
    )
    assert journal.resolve_calls == []


def test_sold_without_a_shop_row_holds(world):
    journal, _effects, _store = world
    journal.add("event-1")
    record = engine(world).settle("event-1", sold_observation(shop_row=None), POLICY)
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "shop_row_missing",
    )


def test_same_start_attempts_order_by_event_id(world):
    journal, _effects, _store = world
    journal.add("event-1")
    journal.add("event-2")
    both = CustomerDay(1, True, 0, (attempt("event-2"), attempt("event-1")))
    first = engine(world).settle("event-2", sold_observation(customer_day=both), POLICY)
    assert first.command.reason == "count_exceeded"
    assert (
        engine(world)
        .settle("event-1", sold_observation(customer_day=both), POLICY)
        .command.verdict
        == "sold"
    )


def test_incomplete_legacy_event_holds(world):
    journal, _, _ = world
    journal.add("event-1", started_at=None)
    record = engine(world).settle("event-1", sold_observation(), POLICY)
    assert (record.command.verdict, record.command.row) == ("unverified_hold", 5)


def test_unknown_event_holds_without_effects_on_the_journal(world):
    journal, _, _ = world
    record = engine(world).settle("missing-event", sold_observation(), POLICY)
    assert (record.command.verdict, record.command.row) == ("unverified_hold", 5)
    assert journal.resolve_calls == []


def test_sale_in_an_earlier_wib_month_holds_until_approved(world):
    journal, _, _ = world
    journal.add(
        "event-1", started_at=datetime(2026, 11, 30, 23, 58, tzinfo=WIB).isoformat()
    )
    late = datetime(2026, 11, 30, 23, 59, 30, tzinfo=WIB)
    record = engine(world, clock=datetime(2026, 11, 30, 17, 5, tzinfo=UTC)).settle(
        "event-1", sold_observation(shop_row=row(late)), POLICY
    )
    # 17:05 UTC is 00:05 WIB on 1 December: the sale month has ended.
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "month_boundary_unsupported",
    )
    assert journal.resolve_calls == []


def test_confirmed_local_sale_only_gets_an_audit_record(world):
    journal, _effects, _store = world
    record = engine(world).settle(
        "confirmed-event",
        sold_observation(customer_day=day(1, confirmed=1, attempts=())),
        POLICY,
        local=Local.CONFIRMED,
    )
    assert record.state is SettlementState.COMPLETE
    assert record.command.effects == ("audit",)
    assert journal.resolve_calls == []


def test_unsafe_day_holds(world):
    journal, _, _ = world
    journal.add("event-1")
    record = engine(world).settle("event-1", sold_observation(day_safe=False), POLICY)
    assert record.command.reason == "day_unsafe"


def test_day_results_must_cover_every_touched_day():
    days = [date(2026, 12, 7), date(2026, 12, 8)]
    good = [DayResult(day, True, "complete") for day in days]
    assert rs.day_safe(good, days)
    assert not rs.day_safe(good[:1], days)
    assert not rs.day_safe([good[0], DayResult(days[1], False, "deficit")], days)
    assert not rs.day_safe([], [])


# Input mapping from W1 and the shadow comparison.


@pytest.mark.parametrize(
    ("verdict", "reason", "expected"),
    [
        ("match", "search_detail_matched", (Search.UNIQUE, Detail.MATCH)),
        # A masked snapshot match is not an exact search.
        ("match", "confirmed_matched", (Search.UNAVAILABLE, Detail.UNAVAILABLE)),
        ("no_match_yet", "search_missing", (Search.EMPTY, Detail.NONE)),
        ("no_match_yet", "confirmed_missing", (Search.EMPTY, Detail.NONE)),
        ("ambiguous", "detail_conflict", (Search.UNIQUE, Detail.CONFLICT)),
        ("ambiguous", "search_attribution_ambiguous", (Search.AMBIGUOUS, Detail.NONE)),
        ("ambiguous", "search_report_id_changed", (Search.AMBIGUOUS, Detail.NONE)),
        ("error", "timeout", (Search.UNAVAILABLE, Detail.UNAVAILABLE)),
    ],
)
def test_shadow_result_maps_to_search_and_detail(verdict, reason, expected):
    assert rs.search_detail_from_shadow(verdict, reason) == expected


def test_shadow_no_match_yet_never_settles_not_sold():
    search, detail = rs.search_detail_from_shadow("no_match_yet", "search_missing")
    for policy in (Policy(version="v"),):
        ruling = rs.decide(
            rs.Evidence(
                Local.UNCONFIRMED, search, detail, Stock.UNKNOWN, Receipt.ABSENT
            ),
            policy,
            day_safe=True,
        )
        assert ruling.verdict is rs.Verdict.HOLD


@pytest.mark.parametrize("count", [0, 1, 2, 5])
@pytest.mark.parametrize("local", list(Local))
def test_pilot_receipt_count_is_never_linked(count, local):
    receipt = rs.receipt_from_navigation_count(count, local=local)
    assert receipt is not Receipt.LINKED
    if count == 0 or count == 1 and local is not Local.NO_SALE:
        expected = Receipt.ABSENT
    else:
        expected = Receipt.UNLINKED
    assert receipt is expected


def test_observed_receipt_after_a_local_no_sale_is_an_audit_hold():
    # Review RQ1 nit 8: one observed receipt navigation must reach row 8.
    receipt = rs.receipt_from_navigation_count(1, local=Local.NO_SALE)
    ruling = rs.decide(
        rs.Evidence(
            Local.NO_SALE, Search.NOT_NEEDED, Detail.NONE, Stock.UNKNOWN, receipt
        ),
        Policy(version="v"),
        day_safe=True,
    )
    assert (ruling.row, ruling.verdict) == (8, rs.Verdict.AUDIT_HOLD)


def test_stock_is_unknown_without_an_approved_rule():
    pair = rs.StockPair(field="f", before=10, after=9, comparable=True)
    assert rs.stock_from_pair(pair, None) is Stock.UNKNOWN
    rule = rs.StockRule(field="f", version="s")
    assert rs.stock_from_pair(pair, rule) is Stock.DECREMENT
    assert rs.stock_from_pair(rs.StockPair("f", 9, 9, True), rule) is Stock.UNCHANGED
    assert rs.stock_from_pair(rs.StockPair("f", 9, 11, True), rule) is Stock.CONFLICT
    assert rs.stock_from_pair(rs.StockPair("f", 10, 9, False), rule) is Stock.UNKNOWN
    assert rs.stock_from_pair(rs.StockPair("g", 10, 9, True), rule) is Stock.UNKNOWN
    assert rs.stock_from_pair(None, rule) is Stock.UNKNOWN


def test_receipt_capture_links_only_to_the_same_detail_identity():
    detail = rs.DetailIdentity(transaction_id="uuid-1", receipt_number="LPG-1")
    capture = rs.ReceiptCapture(
        event_id="event-1", transaction_id="uuid-1", in_scope=True
    )
    assert rs.receipt_from_capture(None, detail, event_id="event-1") is Receipt.ABSENT
    assert (
        rs.receipt_from_capture(capture, detail, event_id="event-1") is Receipt.LINKED
    )
    assert (
        rs.receipt_from_capture(capture, None, event_id="event-1") is Receipt.UNLINKED
    )
    other = rs.DetailIdentity(transaction_id="uuid-2", receipt_number="LPG-2")
    assert (
        rs.receipt_from_capture(capture, other, event_id="event-1") is Receipt.CONFLICT
    )
    assert (
        rs.receipt_from_capture(capture, detail, event_id="event-2") is Receipt.CONFLICT
    )
    foreign = rs.ReceiptCapture(
        event_id="event-1", transaction_id="uuid-1", in_scope=False
    )
    assert (
        rs.receipt_from_capture(foreign, detail, event_id="event-1") is Receipt.CONFLICT
    )
    malformed = rs.ReceiptCapture(
        event_id="event-1", transaction_id=None, in_scope=True
    )
    assert (
        rs.receipt_from_capture(malformed, detail, event_id="event-1")
        is Receipt.UNLINKED
    )


def test_shop_time_comes_from_the_rekap_row_in_wib():
    assert rs.shop_time(row()) == SOLD_AT
    assert rs.shop_time(row()).utcoffset() == timedelta(hours=7)


# Review RQ1 follow-up.


def test_replay_after_the_wib_month_rolls_over_stops_fenced(world):
    # D2: decided sold in November, the process crashed at publish, and the
    # replay runs in December. The writer's month path is not proved.
    journal, effects, store = world
    journal.add(
        "event-1", started_at=datetime(2026, 11, 30, 23, 50, tzinfo=WIB).isoformat()
    )
    sale = datetime(2026, 11, 30, 23, 55, tzinfo=WIB)
    decided_at = datetime(2026, 11, 30, 23, 58, tzinfo=WIB).astimezone(UTC)
    effects.crash_on = "publish"
    with pytest.raises(Crash):
        engine(world, clock=decided_at).settle(
            "event-1", sold_observation(shop_row=row(sale)), POLICY
        )
    effects.crash_on = None
    assert store.get("event-1").command.verdict == "sold"
    december = datetime(2026, 12, 1, 9, 0, tzinfo=WIB).astimezone(UTC)
    with pytest.raises(rs.SettlementHeld, match="month_boundary_unsupported"):
        engine(world, clock=december).replay("event-1")
    assert journal.resolve_calls == []
    assert "event-1" in journal.events
    assert store.get("event-1").state is SettlementState.PUBLISHED
    assert engine(world, clock=december).replay_pending() == {
        "event-1": SettlementState.PUBLISHED
    }
    assert journal.resolve_calls == []
    approved = replace(CONTEXT, cross_month_approved=True)
    assert (
        engine(world, clock=december, context=approved).replay("event-1")
        is SettlementState.COMPLETE
    )
    assert journal.resolve_calls == [("event-1", sale.isoformat())]


@pytest.mark.parametrize("offset", [timedelta(0), timedelta(hours=8), None])
def test_non_wib_host_holds_at_plan(world, offset):
    journal, _effects, _store = world
    journal.add("event-1")
    record = engine(world, host_offset=offset).settle(
        "event-1", sold_observation(), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "host_offset_not_wib",
    )
    assert journal.resolve_calls == []


def test_non_wib_host_holds_at_resolve(world):
    journal, effects, store = world
    journal.add("event-1")
    effects.crash_on = "publish"
    with pytest.raises(Crash):
        engine(world).settle("event-1", sold_observation(), POLICY)
    effects.crash_on = None
    with pytest.raises(rs.SettlementHeld, match="host_offset_not_wib"):
        engine(world, host_offset=timedelta(0)).replay("event-1")
    assert journal.resolve_calls == []
    assert store.get("event-1").state is SettlementState.PUBLISHED
    assert engine(world).replay("event-1") is SettlementState.COMPLETE


@pytest.mark.parametrize(
    "sale",
    [
        STARTED - timedelta(seconds=30),
        NOW.astimezone(WIB) + timedelta(seconds=5),
    ],
)
def test_shop_time_outside_the_attempt_holds(world, sale):
    journal, _effects, _store = world
    journal.add("event-1")
    record = engine(world).settle(
        "event-1", sold_observation(shop_row=row(sale)), POLICY
    )
    assert (record.command.verdict, record.command.reason) == (
        "unverified_hold",
        "shop_time_outside_attempt",
    )
    assert journal.resolve_calls == []
    # A hold can still be replaced once the evidence fits the attempt.
    assert engine(world).settle("event-1", sold_observation(), POLICY).state is (
        SettlementState.COMPLETE
    )


def test_recorded_outcome_in_the_journal_holds_as_unknown(world):
    # Review RQ1 M2: a checkpoint with a recorded outcome (state 1) is not an
    # attempt that settlement may decide.
    journal, _effects, _store = world
    journal.add("event-1")
    journal.events["event-1"] = replace(journal.events["event-1"], state=1)
    record = engine(world).settle("event-1", sold_observation(), POLICY)
    assert (record.command.verdict, record.command.row) == ("unverified_hold", 5)
    assert journal.resolve_calls == []


def test_unchanged_hold_is_not_republished(world):
    journal, effects, _store = world
    journal.add("event-1")
    engine(world).settle("event-1", held_observation(), POLICY)
    later = NOW + timedelta(minutes=5)
    record = engine(world, clock=later).settle("event-1", held_observation(), POLICY)
    assert effects.publish_count == 1
    assert record.state is SettlementState.PUBLISHED
    assert record.command.evidence_time == NOW.isoformat()


def test_command_carries_the_item_for_the_fence_without_exposing_it(world):
    journal, effects, _store = world
    journal.add("event-1", nik="3200000000009999")
    record = engine(world).settle("event-1", held_observation(), POLICY)
    assert record.command.customer_number == "3200000000009999"
    assert record.command.item_started_at == STARTED.isoformat()
    assert "3200000000009999" not in repr(record.command)
    assert effects.published["event-1"].customer_number == "3200000000009999"


def test_confirmed_local_sale_takes_its_item_from_the_caller(world):
    record = engine(world).settle(
        "confirmed-event",
        sold_observation(),
        POLICY,
        local=Local.CONFIRMED,
        customer_number="3200000000008888",
        item_started_at=STARTED.isoformat(),
    )
    assert record.command.customer_number == "3200000000008888"
    assert record.command.item_started_at == STARTED.isoformat()


def test_observation_repr_hides_identities():
    text = repr(sold_observation())
    assert "r" * 88 not in text
    assert "synthetic customer" not in text


def test_vocabulary_covers_every_emitted_reason(world, monkeypatch):
    assert rs.VERDICTS == ("sold", "not_sold", "unverified_hold", "audit_hold")
    assert rs.FINAL_VERDICTS == frozenset({"sold", "not_sold"})
    monkeypatch.setenv("TASKBOT_REKAP_NO_SALE", "1")
    approved = Policy(
        version="v",
        stock_rule=rs.StockRule(field="f", version="s"),
        no_sale_rule=rs.NoSaleRule(
            visibility_horizon_seconds=1, exact_rechecks=1, version="n"
        ),
        no_sale_enabled=True,
    )
    negatives = [
        None,
        rs.NegativeChecks(0, True, 1),
        rs.NegativeChecks(9, False, 1),
        rs.NegativeChecks(9, True, 0),
        rs.NegativeChecks(9, True, 1),
    ]
    emitted = set()
    for values in product(Local, Search, Detail, Stock, Receipt):
        for policy in (Policy(version="v"), approved):
            for negative in negatives:
                for safe in (True, False):
                    emitted.add(
                        rs.decide(
                            rs.Evidence(*values),
                            policy,
                            day_safe=safe,
                            negative=negative,
                        ).reason
                    )
    emitted |= {
        "shop_row_missing",
        "count_exceeded",
        "count_below_recorded",
        "count_rows_ambiguous",
        "count_evidence_missing",
        "month_boundary_unsupported",
        "shop_time_outside_attempt",
        "host_offset_not_wib",
        "no_sale_switch_off",
        "no_sale_rule_unset",
        "detail_pagination_unverified",
    }
    assert emitted <= rs.REASON_CODES
    assert rs.REASON_CODES == emitted


def test_command_rejects_reasons_outside_the_vocabulary(world):
    journal, _effects, store = world
    journal.add("event-1")
    command = engine(world).plan("event-1", held_observation(), POLICY)
    with pytest.raises(ValueError, match="reason"):
        store.record(replace(command, reason="made_up"))
    with pytest.raises(ValueError, match="rule version"):
        store.record(replace(command, rule_version=""))
