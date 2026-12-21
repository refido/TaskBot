"""P1: durable settlement records beside the quota journal."""

from contextlib import closing
from dataclasses import replace
from datetime import date

import pytest

from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.rekap_settlement_store import (
    DecisionConflict,
    SettlementCommand,
    SettlementState,
    SettlementStore,
)

DESTINATION = ("127.0.0.1", 55432, "synthetic", "OPERATOR_1", "operator_01")


def command(event_id="event-1", **changes):
    base = SettlementCommand(
        event_id=event_id,
        operator_id="operator_01",
        destination="destination-key",
        run_id="run-1",
        item_ref="item-1",
        local="unconfirmed",
        verdict="sold",
        row=11,
        reason="exact_detail_match",
        rule_version="v1",
        evidence_time="2026-12-08T10:05:00+07:00",
        shop_time="2026-12-08T10:01:02.345+07:00",
        effects=("report", "batch", "quota"),
    )
    return replace(base, **changes)


@pytest.fixture
def journal(tmp_path):
    with closing(
        QuotaJournal(tmp_path, DESTINATION, "operator_01", allow_deferrals=True)
    ) as opened:
        yield opened


def test_decision_survives_reopen(tmp_path, journal):
    with closing(SettlementStore(journal)) as store:
        store.record(command())
    journal.close()
    with (
        closing(
            QuotaJournal(tmp_path, DESTINATION, "operator_01", allow_deferrals=True)
        ) as again,
        closing(SettlementStore(again)) as store,
    ):
        record = store.get("event-1")
        assert record is not None
        assert record.command == command()
        assert record.state is SettlementState.DECIDED


def test_store_requires_the_deferral_journal(tmp_path):
    with (
        closing(QuotaJournal(tmp_path, DESTINATION, "operator_01")) as journal,
        pytest.raises(RuntimeError, match="deferr"),
    ):
        SettlementStore(journal)


def test_store_is_private_to_the_journal_folder(journal):
    with closing(SettlementStore(journal)) as store:
        assert store.path.parent == journal.folder


def test_final_decision_is_immutable(journal):
    with closing(SettlementStore(journal)) as store:
        store.record(command())
        store.record(command())  # identical replay is accepted
        with pytest.raises(DecisionConflict):
            store.record(command(verdict="not_sold", row=13, shop_time=None))
        with pytest.raises(DecisionConflict):
            store.record(command(verdict="unverified_hold", row=15, shop_time=None))
        assert store.get("event-1").command == command()


def test_hold_can_be_superseded_by_a_final_decision(journal):
    with closing(SettlementStore(journal)) as store:
        held = command(verdict="unverified_hold", row=15, shop_time=None)
        store.record(held)
        store.advance("event-1", SettlementState.PUBLISHED)
        store.record(command())
        record = store.get("event-1")
        assert (record.command, record.state) == (command(), SettlementState.DECIDED)


def test_sold_requires_a_shop_time(journal):
    with closing(SettlementStore(journal)) as store:
        with pytest.raises(ValueError, match="shop time"):
            store.record(command(shop_time=None))
        with pytest.raises(ValueError, match="shop time"):
            store.record(command(shop_time="2026-12-08T10:01:02"))


def test_states_advance_in_order_only(journal):
    with closing(SettlementStore(journal)) as store:
        store.record(command())
        with pytest.raises(ValueError, match="order"):
            store.advance("event-1", SettlementState.RESOLVED)
        store.advance("event-1", SettlementState.PUBLISHED)
        store.advance("event-1", SettlementState.PUBLISHED)  # replay is idempotent
        with pytest.raises(ValueError, match="order"):
            store.advance("event-1", SettlementState.DECIDED)
        with pytest.raises(ValueError, match="complete"):
            store.advance("event-1", SettlementState.COMPLETE)


def test_pending_lists_unfinished_settlements_for_recovery(journal):
    with closing(SettlementStore(journal)) as store:
        store.record(command())
        store.record(command("event-2"))
        for state in (SettlementState.PUBLISHED, SettlementState.RESOLVED):
            store.advance("event-2", state)
        store.complete("event-2")
        assert [record.command.event_id for record in store.pending()] == ["event-1"]


def test_sold_among_reports_only_sold_decisions_in_any_state(journal):
    with closing(SettlementStore(journal)) as store:
        store.record(command("event-1"))  # sold, still decided
        store.record(command("event-2"))
        for state in (SettlementState.PUBLISHED, SettlementState.RESOLVED):
            store.advance("event-2", state)
        store.complete("event-2")  # sold and complete
        store.record(command("event-3", verdict="not_sold", row=13, shop_time=None))
        store.record(
            command("event-4", verdict="unverified_hold", row=15, shop_time=None)
        )
        ids = ["event-1", "event-2", "event-3", "event-4", "event-5"]
        assert store.sold_among(ids) == {"event-1", "event-2"}
        assert store.sold_among([]) == set()


def test_sold_decision_survives_reopen_for_the_count(tmp_path, journal):
    with closing(SettlementStore(journal)) as store:
        store.record(command())
    journal.close()
    with (
        closing(
            QuotaJournal(tmp_path, DESTINATION, "operator_01", allow_deferrals=True)
        ) as again,
        closing(SettlementStore(again)) as store,
    ):
        assert store.sold_among(["event-1", "event-2"]) == {"event-1"}


def test_the_store_keeps_no_claim_table(journal):
    with closing(SettlementStore(journal)) as store:
        tables = {
            name
            for (name,) in store._db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        assert tables == {"settlements"}
        assert not hasattr(store, "claim_owner")
        assert not hasattr(store, "retire")
        assert not hasattr(store, "prune_claims")


def test_not_sold_among_reports_only_not_sold_decisions(journal):
    with closing(SettlementStore(journal)) as store:
        store.record(command("event-1"))
        store.record(command("event-2", verdict="not_sold", row=13, shop_time=None))
        store.record(
            command("event-3", verdict="unverified_hold", row=15, shop_time=None)
        )
        ids = ["event-1", "event-2", "event-3", "event-4"]
        assert store.not_sold_among(ids) == {"event-2"}
        assert store.not_sold_among([]) == set()


def test_sold_for_customer_day_filters_by_customer_and_wib_day(journal):
    def sale(event_id, number, started, **changes):
        return command(
            event_id,
            customer_number=number,
            item_started_at=started,
            **changes,
        )

    with closing(SettlementStore(journal)) as store:
        store.record(sale("a", "3200000000000001", "2026-12-08T10:00:00+07:00"))
        # 23:30 UTC on 7 December is 06:30 WIB on 8 December: the same WIB day.
        store.record(sale("b", "3200000000000001", "2026-12-07T23:30:00+00:00"))
        store.record(sale("c", "3200000000000001", "2026-12-07T23:59:00+07:00"))
        store.record(sale("d", "3200000000000002", "2026-12-08T10:00:00+07:00"))
        store.record(
            sale(
                "e",
                "3200000000000001",
                "2026-12-08T10:00:00+07:00",
                verdict="not_sold",
                row=13,
                shop_time=None,
            )
        )
        store.record(command("f"))  # no customer number or start time
        found = store.sold_for_customer_day("3200000000000001", date(2026, 12, 8))
        assert {item.event_id for item in found} == {"a", "b"}
        assert store.sold_for_customer_day("3200000000000009", date(2026, 12, 8)) == []


def test_sold_for_customer_day_adds_no_stored_identity(journal):
    with closing(SettlementStore(journal)) as store:
        store.record(command(customer_number="3200000000000001"))
        columns = {
            row[1] for row in store._db.execute("PRAGMA table_info(settlements)")
        }
        assert columns == {"event_id", "verdict", "state", "command"}
