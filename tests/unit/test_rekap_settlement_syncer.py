"""P1: the quota journal side of settlement, through `DatabaseReportSyncer`."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.business_workflow.operator_run.rekap_matching import WIB, RekapRow, instant
from src.business_workflow.operator_run.rekap_settlement import (
    CustomerDay,
    Detail,
    Observation,
    PeerAttempt,
    Policy,
    Receipt,
    Search,
    Settlement,
    SettlementContext,
    Stock,
)
from src.database.operator_quota_store.normalized_operator_store import (
    NormalizedOperatorDatabaseManager,
)
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import report_syncer
from src.database.quota_delivery.rekap_settlement_store import SettlementState

OPERATOR = "fixture"
# W2's resolver rejects a receipt time in the future, so use the real clock.
NOW = datetime.now(UTC)
SOLD_AT = (NOW - timedelta(minutes=1)).astimezone(WIB)
STARTED = SOLD_AT - timedelta(minutes=1)


class Crash(BaseException):
    pass


@pytest.fixture
def syncer(monkeypatch, tmp_path):
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    monkeypatch.setattr(report_syncer, "recovery_directory", lambda: tmp_path)
    config = DatabaseConfig("synthetic", 1, "synthetic", "fixture", "")
    targets = OperatorTargets(
        (OperatorTarget("OPERATOR_1", "Fixture", operator_id=OPERATOR),)
    )
    manager = SimpleNamespace(config=config, targets=targets)
    with closing(report_syncer.DatabaseReportSyncer()) as opened:
        opened.open_journal(OPERATOR, manager, allow_deferrals=True)
        yield opened


def defer(syncer, number="3200000000000001"):
    journal = syncer._journal
    journal.begin(number, STARTED.isoformat(), "synthetic-run")
    event = journal.active_id
    journal.defer(event)
    return event


def test_checkpoint_reflects_the_deferred_journal_row(syncer):
    event = defer(syncer)
    checkpoint = syncer.deferred_checkpoint(event)
    assert (checkpoint.state, checkpoint.deferred, checkpoint.operator_id) == (
        0,
        True,
        OPERATOR,
    )
    assert checkpoint.started_at == STARTED.isoformat()
    assert syncer.deferred_checkpoint("unknown-event") is None
    syncer.resolve_deferred(event, confirmed_at=None)
    assert syncer.deferred_checkpoint(event) is None


def test_settlement_store_shares_the_journal_folder_and_lease(syncer):
    with closing(syncer.open_settlement_store()) as store:
        assert store.path.parent == syncer._journal.folder


def test_settlement_store_requires_an_open_journal():
    with pytest.raises(RuntimeError, match="journal"):
        report_syncer.DatabaseReportSyncer().open_settlement_store()


def test_normalized_target_is_not_supported_for_settlement(syncer, monkeypatch):
    # Skip the constructor: it insists on the local rehearsal database.
    fake = object.__new__(NormalizedOperatorDatabaseManager)
    monkeypatch.setattr(syncer, "_manager", fake)
    with pytest.raises(RuntimeError, match="not supported"):
        syncer.open_settlement_store()


def sold(event, at=None):
    at = SOLD_AT if at is None else at
    return Observation(
        search=Search.UNIQUE,
        detail=Detail.MATCH,
        stock=Stock.UNKNOWN,
        receipt=Receipt.ABSENT,
        day_safe=True,
        shop_row=RekapRow(
            "r" * 88,
            "320**********001",
            "synthetic customer",
            "Rumah Tangga",
            at.date(),
            instant(at),
            1,
        ),
        customer_day=CustomerDay(
            rows_in_windows=1,
            distinct_rows=True,
            confirmed_sales=0,
            attempts=(PeerAttempt(event, STARTED.isoformat()),),
        ),
    )


def test_sale_delivers_once_with_the_shop_time_across_a_lost_acknowledgement(
    syncer, monkeypatch
):
    event = defer(syncer)
    deliveries = {}
    crash = {"after_commit": True}

    def deliver(event_id, source, payload):
        deliveries.setdefault(event_id, payload)  # the receipt makes replays no-ops
        if crash["after_commit"]:
            raise Crash

    monkeypatch.setattr(syncer, "_deliver_event", deliver)
    monkeypatch.setattr(syncer, "delivered", lambda event_id: event_id in deliveries)
    effects = Mock()
    context = SettlementContext(
        operator_id=OPERATOR,
        destination="destination-key",
    )
    with closing(syncer.open_settlement_store()) as store:
        engine = Settlement(
            store,
            syncer,
            effects,
            context=context,
            clock=lambda: NOW,
            host_offset=lambda: timedelta(hours=7),
        )
        with pytest.raises(Crash):
            engine.settle(event, sold(event), Policy(version="v"))
        # The receipt committed, the journal acknowledgement was lost.
        assert syncer.deferred_checkpoint(event).state == 1
        assert event in syncer.list_deferred()
        crash["after_commit"] = False
        assert engine.replay_pending() == {event: SettlementState.COMPLETE}
    assert list(deliveries) == [event]
    assert deliveries[event]["finished_at"] == SOLD_AT.isoformat()
    assert deliveries[event]["status"] == "completed"
    assert syncer.deferred_checkpoint(event) is None
    assert syncer.list_deferred() == ()
    effects.publish.assert_called_once()
    effects.acknowledge.assert_called_once_with(event)


def context():
    return SettlementContext(
        operator_id=OPERATOR,
        destination="destination-key",
    )


@pytest.mark.parametrize(
    "sale", [STARTED - timedelta(seconds=30), NOW + timedelta(seconds=30)]
)
def test_shop_time_outside_the_attempt_never_reaches_the_resolver(syncer, sale):
    # Review RQ1 D3: with the real journal and syncer, a shop time before the
    # attempt or in the future must hold, never record an unappliable sale.
    event = defer(syncer)
    with closing(syncer.open_settlement_store()) as store:
        engine = Settlement(
            store,
            syncer,
            Mock(),
            context=context(),
            clock=lambda: NOW,
            host_offset=lambda: timedelta(hours=7),
        )
        record = engine.settle(
            event, sold(event, sale.astimezone(WIB)), Policy(version="v")
        )
        assert (record.command.verdict, record.command.reason) == (
            "unverified_hold",
            "shop_time_outside_attempt",
        )
        assert record.state is SettlementState.PUBLISHED
        assert syncer.deferred_checkpoint(event).state == 0
        assert syncer.list_deferred() == (event,)


def test_end_of_run_includes_documented_stopping_event_only(syncer):
    journal = syncer._journal
    number = "3200000000000001"
    journal.begin(number, STARTED.isoformat(), "synthetic-run")
    event = journal.active_id
    syncer.prepare_run_settlement()
    assert syncer.list_deferred() == ()
    syncer._stage_row(
        SimpleNamespace(error_label="sale_unconfirmed", nik=number), "synthetic-run"
    )
    syncer.prepare_run_settlement()
    assert syncer.list_deferred() == (event,)
    syncer._check_finalized_journal()
    syncer.resolve_deferred(event, confirmed_at=None)
    assert syncer.review_count() == 0
    syncer._check_finalized_journal()
