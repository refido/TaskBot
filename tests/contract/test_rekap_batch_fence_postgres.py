"""P5: the Rekap settlement batch fence on a disposable PostgreSQL database.

Opt-in like `test_api_app_store_postgres.py`: runs only with `TASKBOT_QUOTA_TEST_DB` set
to a `taskbot_quota_test_` database on the test cluster (port 55432), and skips
otherwise. Migration 004 and then 007 are applied for every test. All customer numbers
are synthetic (9999...), and event IDs are random UUIDs.
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from typing import Any

import psycopg2
import pytest
from test_api_app_store_postgres import (
    _connect,
    _run_script,
    add_operator,
    number,
)
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture

from src.controllers import ConflictError, ControllerContext, batches, run_execution
from src.database.app_store import batch_store, dedupe_store
from src.database.app_store.connection import AppDatabase
from src.database.operator_quota_store import report_payload_records
from src.shared import status_rules

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "db_query" / "migrations" / "007-rekap-settlement.sql"
UNDO = ROOT / "db_query" / "migrations" / "007-rekap-settlement.undo.sql"


@pytest.fixture
def context(app_context: ControllerContext) -> Iterator[ControllerContext]:  # noqa: F811
    _run_script(os.environ["TASKBOT_QUOTA_TEST_DB"], MIGRATION)
    yield app_context


def _batch(context: ControllerContext, key: str, *indexes: int) -> uuid.UUID:
    raw = ",".join(number(index) for index in indexes)
    return batches.create_batch(
        context, "operator_01", raw, idempotency_key=key
    ).batch.batch_id


def _take(cursor, batch_id, run_id, *, settlement=True):
    return batch_store.take_items_for_run(
        cursor,
        batch_id,
        run_id,
        max_items=None,
        already_in_database=lambda values: set(),
        settlement=settlement,
    )


def _items(cursor, batch_id):
    return {
        item.customer_number: (item.state, item.skip_reason, item.outcome)
        for item in batch_store.list_items(
            cursor, batch_id, state=None, skip_reason=None, limit=100, offset=0
        )
    }


def _finish(cursor, batch_id, run_id, outcomes, holds):
    batch_store.record_run_results(
        cursor, batch_id, run_id, outcomes, max_attempts=3, settlement=True
    )
    batch_store.publish_holds(
        cursor,
        operator_id="operator_01",
        run_id=run_id,
        batch_id=batch_id,
        holds=holds,
    )


def test_held_item_survives_retry_finish_and_retention(context) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-retry", 1, 2, 3)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        assert _take(cursor, batch_id, run_id) == [number(1), number(2), number(3)]
        _finish(
            cursor,
            batch_id,
            run_id,
            {number(1): "completed", number(2): "unverified", number(3): "error"},
            {number(2): "unverified_hold"},
        )
        assert _items(cursor, batch_id)[number(2)] == ("held", None, "unverified")
        state = batch_store.get_batch(cursor, batch_id)
    assert state is not None
    assert state.counts["held"] == 1
    assert state.pending_count == 1  # only the technical retry waits
    # The unrelated technical error retries; the hold is never taken again.
    for _ in range(2):
        retry = uuid.uuid4()
        with context.transaction() as cursor:
            assert _take(cursor, batch_id, retry) == [number(3)]
            _finish(cursor, batch_id, retry, {number(3): "error"}, {})
    with context.transaction() as cursor:
        assert _take(cursor, batch_id, uuid.uuid4()) == []
        # Nothing is pending, but the held item keeps the batch and its items.
        assert batch_store.finish_if_done(cursor, batch_id) is False
        cursor.execute(
            "UPDATE taskbot_app.customer_batch "
            "SET last_activity_at = now() - interval '91 days'"
        )
        assert batch_store.apply_retention(cursor, retention_days=90) == {
            "expired": 0,
            "deleted": 0,
        }
        assert _items(cursor, batch_id)[number(2)][0] == "held"
        # Intake of the held customer in another batch is refused as queued.
        assert batch_store.queued_elsewhere(cursor, [number(2)]) == {number(2)}


def test_settlement_ends_a_sold_item_and_returns_a_no_sale_to_its_batch(
    context,
) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-settle", 1, 2)
    run_id = uuid.uuid4()
    event_sold, event_none = str(uuid.uuid4()), str(uuid.uuid4())
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        _finish(
            cursor,
            batch_id,
            run_id,
            {number(1): "unverified", number(2): "unverified"},
            {number(1): "unverified_hold", number(2): "unverified_hold"},
        )
    with context.transaction() as cursor:
        assert batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(1),
            event_id=event_sold,
            outcome="sold",
        )
        assert batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(2),
            event_id=event_none,
            outcome="not_sold",
        )
        # Replaying the same decisions changes nothing.
        assert not batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(2),
            event_id=event_none,
            outcome="not_sold",
        )
        with pytest.raises(ValueError):
            batch_store.apply_settlement(
                cursor,
                run_id=run_id,
                customer_number=number(2),
                event_id=event_none,
                outcome="sold",
            )
    with context.transaction() as cursor:
        # A final decision stays pending, and its item ineligible, until P1
        # acknowledges it after W2's resolver.
        assert _items(cursor, batch_id) == {
            number(1): ("held", None, "completed"),
            number(2): ("held", None, "no_sale"),
        }
        batch = batch_store.get_batch(cursor, batch_id)
        assert batch is not None and batch.status == "open"
        assert _take(cursor, batch_id, uuid.uuid4()) == []
        assert batch_store.acknowledge_settlement(cursor, event_id=event_sold)
        assert batch_store.acknowledge_settlement(cursor, event_id=event_none)
        assert not batch_store.acknowledge_settlement(cursor, event_id=event_none)
    with context.transaction() as cursor:
        finished = batch_store.get_batch(cursor, batch_id)
        cursor.execute(
            "SELECT customer_number, outcome, event_id::text FROM taskbot_app.rekap_hold "
            "ORDER BY customer_number"
        )
        holds = cursor.fetchall()
        items = _items(cursor, batch_id)
    # DEC-083: the not-sold customer waits for the batch's next run, the sold one is done.
    assert items == {
        number(1): ("done", None, "completed"),
        number(2): ("pending", None, None),
    }
    assert finished is not None and finished.status == "open"
    assert finished.pending_count == 1
    assert finished.counts["outcomes"] == {"completed": 1}
    assert "held" not in finished.counts
    assert holds == [
        (number(1), "sold", event_sold),
        (number(2), "not_sold", event_none),
    ]
    # The sold customer never enters a new batch, the waiting one is not queued twice.
    again = _batch(context, "fence-again", 1, 2, 3)
    retry = uuid.uuid4()
    with context.transaction() as cursor:
        assert _take(cursor, again, uuid.uuid4()) == [number(3)]
        assert _items(cursor, again)[number(1)] == ("skipped", "rekap_hold", None)
        assert _items(cursor, again)[number(2)] == ("skipped", "already_queued", None)
        # Its own batch sells it once more, and that result is final.
        assert _take(cursor, batch_id, retry) == [number(2)]
        _finish(cursor, batch_id, retry, {number(2): "completed"}, {})
        # A late replay of the old decision leaves the new attempt alone.
        assert not batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(2),
            event_id=event_none,
            outcome="not_sold",
        )
        assert not batch_store.acknowledge_settlement(cursor, event_id=event_none)
        assert _items(cursor, batch_id)[number(2)] == ("done", None, "completed")
        assert batch_store.finish_if_done(cursor, batch_id) is True


def _operator_row(cursor, customer: str, status: str, *, sold: bool) -> None:
    cursor.execute(
        'INSERT INTO public."OPERATOR_2" AS t '
        '("NIK", "STATUS_CODE_DESCRIPTION", "LAST_TRANSACTION_TIME") VALUES (%s, %s, '
        "CASE WHEN %s THEN now() AT TIME ZONE 'Asia/Jakarta' END) "
        'ON CONFLICT ("NIK") DO UPDATE SET "STATUS_CODE_DESCRIPTION" = '
        'EXCLUDED."STATUS_CODE_DESCRIPTION", "LAST_TRANSACTION_TIME" = '
        'EXCLUDED."LAST_TRANSACTION_TIME"',
        (int(customer), status, sold),
    )


@pytest.mark.parametrize("published", [True, False])
def test_a_returned_no_sale_is_sold_once_across_interrupted_runs(
    context, published
) -> None:
    """The first run and the new attempt are both interrupted, with the real row check."""
    add_operator(context)
    batch_id = _batch(context, "fence-interrupted", 1)
    first, event_id = uuid.uuid4(), str(uuid.uuid4())

    def take(cursor, run_id):
        return batch_store.take_items_for_run(
            cursor,
            batch_id,
            run_id,
            max_items=None,
            already_in_database=lambda values: batch_store.existing_in_operator_tables(
                cursor, batch_store.operator_tables(cursor), values
            ),
            settlement=True,
        )

    with context.transaction() as cursor:
        assert take(cursor, first) == [number(1)]
        if published:
            batch_store.publish_holds(
                cursor,
                operator_id="operator_01",
                run_id=first,
                batch_id=batch_id,
                holds={number(1): "unverified_hold"},
            )
        batch_store.release_run_items(cursor, first, settlement=True)
        for _ in range(2):  # a replay
            batch_store.apply_settlement(
                cursor,
                run_id=first,
                customer_number=number(1),
                event_id=event_id,
                outcome="not_sold",
            )
        batch_store.acknowledge_settlement(cursor, event_id=event_id)
        cursor.execute("SELECT attempts FROM taskbot_app.batch_item")
        assert cursor.fetchall() == [(1,)]  # the recovered attempt counts once
        # A row without a blocked status or a new sale does not stop the new attempt.
        _operator_row(cursor, number(1), "", sold=False)
        second = uuid.uuid4()
        assert take(cursor, second) == [number(1)]
        # It is interrupted before any sale, so it may run again.
        batch_store.release_run_items(cursor, second, settlement=True)
        third = uuid.uuid4()
        assert take(cursor, third) == [number(1)]
        # Now the sale is delivered before the worker dies.
        _operator_row(cursor, number(1), "Transaction successful", sold=True)
        batch_store.release_run_items(cursor, third, settlement=True)
        assert take(cursor, uuid.uuid4()) == []
        assert _items(cursor, batch_id)[number(1)][:2] == (
            "skipped",
            "already_in_database",
        )


@pytest.mark.parametrize(
    ("confirmed", "status", "state"),
    [
        (True, "", "done"),
        (False, "", "pending"),
        (False, "Consumer is under 17", "done"),
    ],
)
def test_manual_settlement_releases_a_held_item(
    context, confirmed, status, state
) -> None:
    add_operator(context)
    # A second item keeps the batch and its rows.
    batch_id = _batch(context, "fence-manual", 1, 2)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        _finish(
            cursor,
            batch_id,
            run_id,
            {number(1): "unverified"},
            {number(1): "unverified_hold"},
        )
        if status:
            _operator_row(cursor, number(1), status, sold=False)
        for _ in range(2):  # a replay after a crash
            batch_store.settle_review_item(
                cursor, batch_id, run_id, number(1), confirmed=confirmed
            )
        assert _items(cursor, batch_id)[number(1)][0] == state
        fenced = batch_store.held_customer_numbers(cursor, [number(1)])
        assert bool(fenced) is (state == "done")
        cursor.execute(
            "SELECT outcome, acknowledged_at IS NOT NULL FROM taskbot_app.rekap_hold"
        )
        assert cursor.fetchall() == [("sold" if confirmed else "not_sold", True)]


def test_manual_settlement_never_contradicts_a_rekap_decision(context) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-manual-conflict", 1)
    run_id, event_id = uuid.uuid4(), str(uuid.uuid4())
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(1),
            event_id=event_id,
            outcome="sold",
        )
        with pytest.raises(ValueError):
            batch_store.settle_review_item(
                cursor, batch_id, run_id, number(1), confirmed=False
            )
        batch_store.settle_review_item(
            cursor, batch_id, run_id, number(1), confirmed=True
        )
        assert _items(cursor, batch_id)[number(1)] == ("held", None, "completed")
        assert batch_store.acknowledge_settlement(cursor, event_id=event_id)
        batch = batch_store.get_batch(cursor, batch_id)
    assert batch is not None and batch.status == "finished"


@pytest.mark.parametrize("status", batch_store.REQUEUE_BLOCKED_STATUSES)
def test_a_no_sale_with_a_blocked_status_ends_the_item(context, status) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-blocked", 1)
    run_id, event_id = uuid.uuid4(), str(uuid.uuid4())
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        cursor.execute(
            'INSERT INTO public."OPERATOR_2" '
            '("NIK", "OPERATOR", "STATUS_CODE_DESCRIPTION") VALUES (%s, %s, %s)',
            (int(number(1)), "Second Operator", status),
        )
        batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(1),
            event_id=event_id,
            outcome="not_sold",
        )
        assert batch_store.acknowledge_settlement(cursor, event_id=event_id)
        batch = batch_store.get_batch(cursor, batch_id)
    assert batch is not None and batch.status == "finished"
    assert batch.counts["outcomes"] == {"no_sale": 1}


def _settled_no_sale(cursor, customer: str) -> None:
    run_id, event_id = uuid.uuid4(), str(uuid.uuid4())
    batch_store.publish_holds(
        cursor,
        operator_id="operator_01",
        run_id=run_id,
        batch_id=None,
        holds={customer: "unverified_hold"},
    )
    batch_store.apply_settlement(
        cursor,
        run_id=run_id,
        customer_number=customer,
        event_id=event_id,
        outcome="not_sold",
    )
    # The decision's effects are not final yet.
    assert batch_store.held_customer_numbers(cursor, [customer]) == {customer}
    assert batch_store.acknowledge_settlement(cursor, event_id=event_id)


# Every description a row can hold, so a new one needs a decision here. DEC-089 and
# DEC-090 moved `NIK parsing failed` and `Unusual transaction at another base` out of
# this set; the owner's release writes the description after the check.
ALLOWED_AGAIN = {
    "Transaction successful",
    "Max kuota reached",
    "Sellable stock unavailable",
    "Consumer registration request limit reached",
    "Puzzle solving failed",
    "NIK parsing failed, released after owner check",
    "Transaction error",
    "Unknown transaction status",
}


def test_a_no_sale_customer_queues_again_by_status(context) -> None:
    written = {
        mapping.description
        for mapping in (
            *report_payload_records._STATUS_MAPPINGS.values(),
            report_payload_records._DEFAULT_SKIPPED_MAPPING,
            report_payload_records._DEFAULT_ERROR_MAPPING,
            report_payload_records._DEFAULT_UNKNOWN_MAPPING,
        )
    } | set(status_rules.QUEUE_RULES)
    blocked = set(batch_store.REQUEUE_BLOCKED_STATUSES)
    assert (written - blocked, blocked - written) == (ALLOWED_AGAIN, set())
    add_operator(context)
    with context.transaction() as cursor:
        customer = number(1)
        _settled_no_sale(cursor, customer)
        assert batch_store.held_customer_numbers(cursor, [customer]) == set()
        cursor.execute(
            'INSERT INTO public."OPERATOR_2" ("NIK", "OPERATOR") VALUES (%s, %s)',
            (int(customer), "Second Operator"),
        )
        for status in sorted(written | {""}):
            cursor.execute(
                'UPDATE public."OPERATOR_2" SET "STATUS_CODE_DESCRIPTION" = %s',
                (status,),
            )
            fenced = batch_store.held_customer_numbers(cursor, [customer])
            assert fenced == ({customer} if status in blocked else set()), status
        # The queue trims the description; the re-queue fence reads it the same way.
        for status in sorted(blocked):
            cursor.execute(
                'UPDATE public."OPERATOR_2" SET "STATUS_CODE_DESCRIPTION" = %s',
                (f"  {status} ",),
            )
            fenced = batch_store.held_customer_numbers(cursor, [customer])
            assert fenced == {customer}, status
        # A newer Unverified sale fences the customer again, whatever the status.
        batch_store.publish_holds(
            cursor,
            operator_id="operator_01",
            run_id=uuid.uuid4(),
            batch_id=None,
            holds={customer: "unverified_hold"},
        )
        assert batch_store.held_customer_numbers(cursor, [customer]) == {customer}


def test_recovery_returns_a_settled_no_sale_customer_to_the_queue(context) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-no-sale-release", 1, 2)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        _settled_no_sale(cursor, number(1))
        assert _take(cursor, batch_id, run_id) == [number(1), number(2)]
        batch_store.release_run_items(cursor, run_id, settlement=True)
        items = _items(cursor, batch_id)
    assert {items[number(1)][0], items[number(2)][0]} == {"pending"}


def test_interrupted_run_keeps_holds_and_settlement_rebuilds_them(context) -> None:
    add_operator(context)
    earlier = uuid.uuid4()
    with context.transaction() as cursor:
        # A database-queue run left this customer Unverified (no batch item).
        batch_store.publish_holds(
            cursor,
            operator_id="operator_01",
            run_id=earlier,
            batch_id=None,
            holds={number(1): "unverified_hold"},
        )
    batch_id = _batch(context, "fence-crash", 1, 2)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        # The inherited hold is ineligible before selection.
        assert _take(cursor, batch_id, run_id) == [number(2)]
        # The worker dies; recovery keeps the item and a later settlement
        # reconstructs its hold from the journal event.
        assert batch_store.release_run_items(cursor, run_id, settlement=True) == [
            batch_id
        ]
        assert _items(cursor, batch_id)[number(2)][0] == "pending"
        assert batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(2),
            event_id=str(uuid.uuid4()),
            outcome="unverified_hold",
        )
        assert _items(cursor, batch_id)[number(2)] == ("held", None, "unverified")
        assert _take(cursor, batch_id, uuid.uuid4()) == []


def test_recovery_holds_an_in_run_item_with_a_published_hold(context) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-release", 1, 2)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        batch_store.publish_holds(
            cursor,
            operator_id="operator_01",
            run_id=run_id,
            batch_id=batch_id,
            holds={number(1): "unverified_hold"},
        )
        batch_store.release_run_items(cursor, run_id, settlement=True)
        items = _items(cursor, batch_id)
    assert items[number(1)][0] == "held"
    assert items[number(2)][0] == "pending"


def test_switch_off_paths_ignore_holds_and_keep_counts(context) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-off", 1)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        assert _take(cursor, batch_id, run_id, settlement=False) == [number(1)]
        batch_store.record_run_results(
            cursor, batch_id, run_id, {number(1): "error"}, max_attempts=3
        )
        state = batch_store.get_batch(cursor, batch_id)
    assert state is not None
    assert state.counts == {
        "pending": 1,
        "in_run": 0,
        "done": 0,
        "skipped": 0,
        "skip_reasons": {},
        "outcomes": {},
    }


def test_migration_undo_refuses_while_holds_exist(context) -> None:
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    add_operator(context)
    with context.transaction() as cursor:
        batch_store.require_settlement_schema(cursor)
        batch_store.publish_holds(
            cursor,
            operator_id="operator_01",
            run_id=uuid.uuid4(),
            batch_id=None,
            holds={number(1): "unverified_hold"},
        )
    with pytest.raises(psycopg2.Error):
        _run_script(database, UNDO)
    with context.transaction() as cursor:
        cursor.execute("DELETE FROM taskbot_app.rekap_hold")
    _run_script(database, UNDO)
    with context.transaction() as cursor, pytest.raises(RuntimeError):
        batch_store.require_settlement_schema(cursor)
    _run_script(database, MIGRATION)


def _needs_review_run(context: ControllerContext) -> uuid.UUID:
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        cursor.execute(
            "INSERT INTO taskbot_app.run (run_id, operator_id, source, "
            "first_processing_day, idempotency_key, request_digest, status, "
            "status_reason) VALUES (%s, 'operator_01', 'batch', false, %s, %s, "
            "'needs_review', 'worker_stopped_during_run')",
            (str(run_id), f"fence-{run_id.hex[:12]}", b"test"),
        )
    return run_id


def test_delete_refuses_a_batch_that_holds_a_fence(context, monkeypatch) -> None:
    add_operator(context)
    held_batch = _batch(context, "fence-delete-held", 1)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        _take(cursor, held_batch, run_id)
        _finish(
            cursor,
            held_batch,
            run_id,
            {number(1): "unverified"},
            {number(1): "unverified_hold"},
        )
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    # A held item blocks the delete even after the switch is turned off.
    with pytest.raises(ConflictError) as refused:
        batches.delete_batch(context, held_batch)
    assert refused.value.code == "batch_held"

    # Crash window: the interrupted run's item is pending and its hold unpublished.
    crashed = _batch(context, "fence-delete-crash", 2)
    stopped = _needs_review_run(context)
    with context.transaction() as cursor:
        _take(cursor, crashed, stopped)
        batch_store.release_run_items(cursor, stopped, settlement=True)
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    with pytest.raises(ConflictError) as refused:
        batches.delete_batch(context, crashed)
    assert refused.value.code == "batch_held"
    # Once settlement rebuilt and settled it, the batch can go.
    with context.transaction() as cursor:
        batch_store.apply_settlement(
            cursor,
            run_id=stopped,
            customer_number=number(2),
            event_id=str(uuid.uuid4()),
            outcome="not_sold",
        )
    plain = _batch(context, "fence-delete-plain", 3)
    batches.delete_batch(context, plain)
    with context.transaction() as cursor:
        assert batch_store.get_batch(cursor, plain) is None
        # The settled customer stays fenced after the batch finished.
        assert batch_store.held_customer_numbers(cursor, [number(2)]) == {number(2)}


def test_retention_keeps_a_batch_whose_hold_is_not_published(
    context, monkeypatch
) -> None:
    # The same crash window as the delete: only this item lets settlement rebuild it.
    add_operator(context)
    batch_id = _batch(context, "fence-retention-crash", 2)
    stopped = _needs_review_run(context)
    with context.transaction() as cursor:
        _take(cursor, batch_id, stopped)
        batch_store.release_run_items(cursor, stopped, settlement=True)
        cursor.execute(
            "UPDATE taskbot_app.customer_batch "
            "SET last_activity_at = now() - interval '2 years'"
        )
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    assert run_execution.apply_retention(context.database)["expired"] == 0
    with context.transaction() as cursor:
        batch_store.apply_settlement(
            cursor,
            run_id=stopped,
            customer_number=number(2),
            event_id=str(uuid.uuid4()),
            outcome="unverified_hold",
        )
        assert _items(cursor, batch_id)[number(2)][0] == "held"


def test_retention_ignores_unpublished_holds_with_the_switch_off(
    context, monkeypatch
) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-retention-off", 2)
    stopped = _needs_review_run(context)
    with context.transaction() as cursor:
        _take(cursor, batch_id, stopped)
        batch_store.release_run_items(cursor, stopped)
        cursor.execute(
            "UPDATE taskbot_app.customer_batch "
            "SET last_activity_at = now() - interval '2 years'"
        )
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    assert run_execution.apply_retention(context.database)["expired"] == 1


def test_deduplication_refuses_customers_with_an_open_hold(context) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-dedupe", 1, 2)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        _finish(
            cursor,
            batch_id,
            run_id,
            {number(1): "unverified", number(2): "completed"},
            {number(1): "unverified_hold"},
        )
        batch_store.publish_holds(
            cursor,
            operator_id="operator_01",
            run_id=uuid.uuid4(),
            batch_id=None,
            holds={number(3): "unverified_hold", number(4): "not_sold"},
        )
        affected = {
            index: dedupe_store.has_affected_batch_items(cursor, [int(number(index))])
            for index in (1, 2, 3, 4)
        }
        # The held item alone also refuses, without its hold row.
        cursor.execute(
            "DELETE FROM taskbot_app.rekap_hold WHERE customer_number = %s",
            (number(1),),
        )
        assert dedupe_store.has_affected_batch_items(cursor, [int(number(1))])
    # Held item, Unverified database-queue hold: refused. Done item and a
    # settled hold: the operator-table row no longer waits for settlement.
    assert affected == {1: True, 2: False, 3: True, 4: False}


def test_intake_reports_rekap_hold_when_enabled(context, monkeypatch) -> None:
    add_operator(context)
    with context.transaction() as cursor:
        batch_store.publish_holds(
            cursor,
            operator_id="operator_01",
            run_id=uuid.uuid4(),
            batch_id=None,
            holds={number(1): "not_sold"},
        )
    monkeypatch.delenv("TASKBOT_REKAP_SETTLEMENT", raising=False)
    off = _batch(context, "fence-intake-off", 1)
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    on = _batch(context, "fence-intake-on", 1, 5)
    with context.transaction() as cursor:
        assert _items(cursor, off)[number(1)] == ("pending", None, None)
        items = _items(cursor, on)
    assert items[number(1)] == ("skipped", "rekap_hold", None)
    assert items[number(5)] == ("pending", None, None)


@pytest.fixture
def api_context(context) -> Iterator[ControllerContext]:
    """The same database with the API login's own rights (004 and 007 grants)."""
    name = os.environ["TASKBOT_QUOTA_TEST_DB"]
    role = f"taskbot_test_intake_{uuid.uuid4().hex[:12]}"
    _run_script(name, MIGRATION.with_name("004-taskbot-app-grants.sql"))

    def connect() -> Any:
        connection = _connect(name)
        with connection.cursor() as cursor:
            cursor.execute(f"SET ROLE {role}")
        connection.commit()
        return connection

    with closing(_connect(name)) as admin:
        admin.autocommit = True
        with admin.cursor() as cursor:
            cursor.execute(f"CREATE ROLE {role} NOLOGIN")
            try:
                for grant in ("grant_access", "grant_rekap_settlement_access"):
                    cursor.execute(
                        f"SELECT taskbot_app.{grant}(%s, current_user::text)", (role,)
                    )
                yield replace(context, database=AppDatabase(connect))
            finally:
                cursor.execute(f"DROP OWNED BY {role}")
                cursor.execute(f"DROP ROLE {role}")


def test_the_api_login_queues_a_customer_after_a_no_sale(
    context, api_context, monkeypatch
) -> None:
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    add_operator(context)
    blocked = batch_store.REQUEUE_BLOCKED_STATUSES[0]
    with context.transaction() as cursor:
        _settled_no_sale(cursor, number(1))
        _settled_no_sale(cursor, number(2))
        cursor.execute(
            'INSERT INTO public."OPERATOR_2" '
            '("NIK", "OPERATOR", "STATUS_CODE_DESCRIPTION") VALUES (%s, %s, %s)',
            (int(number(2)), "Second Operator", blocked),
        )
        batch_store.publish_holds(
            cursor,
            operator_id="operator_01",
            run_id=uuid.uuid4(),
            batch_id=None,
            holds={number(3): "unverified_hold"},
        )
    batch_id = _batch(api_context, "fence-intake-api-login", 1, 2, 3)
    with context.transaction() as cursor:
        items = _items(cursor, batch_id)
        # The worker reads the status itself, and asks again before it takes a customer.
        assert _take(cursor, batch_id, uuid.uuid4()) == [number(1)]
    assert items == {
        number(1): ("pending", None, None),
        number(2): ("skipped", "already_in_database", None),
        number(3): ("skipped", "rekap_hold", None),
    }


def test_recovery_skips_a_customer_fenced_by_another_run(context) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-other-run", 1)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        # Another operator's database-queue run settled this customer meanwhile.
        batch_store.publish_holds(
            cursor,
            operator_id="operator_01",
            run_id=uuid.uuid4(),
            batch_id=None,
            holds={number(1): "sold"},
        )
        batch_store.release_run_items(cursor, run_id, settlement=True)
        assert _items(cursor, batch_id)[number(1)] == ("skipped", "rekap_hold", None)
        assert batch_store.finish_if_done(cursor, batch_id) is True


def test_concurrent_different_decisions_conflict(context) -> None:
    add_operator(context)
    # A second item keeps the batch, and the first item's row, after settlement.
    batch_id = _batch(context, "fence-race", 1, 2)
    run_id = uuid.uuid4()
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
    started = threading.Event()
    errors: list[BaseException] = []

    def second() -> None:
        try:
            with context.transaction() as other:
                started.set()
                batch_store.apply_settlement(
                    other,
                    run_id=run_id,
                    customer_number=number(1),
                    event_id=str(uuid.uuid4()),
                    outcome="not_sold",
                )
        except BaseException as exc:  # noqa: BLE001 - the thread reports to the test.
            errors.append(exc)

    with context.transaction() as cursor:
        # No hold row exists yet: both transactions insert one.
        batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(1),
            event_id=str(uuid.uuid4()),
            outcome="sold",
        )
        worker = threading.Thread(target=second)
        worker.start()
        started.wait(5)
        time.sleep(0.5)  # let the second insert block on the first one's row
    worker.join(10)
    assert not worker.is_alive()
    assert [type(error) for error in errors] == [ValueError]
    with context.transaction() as cursor:
        cursor.execute("SELECT outcome FROM taskbot_app.rekap_hold")
        assert cursor.fetchall() == [("sold",)]


def test_acknowledge_releases_only_a_published_final_decision(context) -> None:
    add_operator(context)
    batch_id = _batch(context, "fence-ack", 1, 2)
    run_id = uuid.uuid4()
    event_hold, event_sold = str(uuid.uuid4()), str(uuid.uuid4())
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        # Published in-run, before the worker records the run's results.
        assert batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(1),
            event_id=event_hold,
            outcome="unverified_hold",
        )
        assert batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(2),
            event_id=event_sold,
            outcome="sold",
        )
        _finish(cursor, batch_id, run_id, {number(1): "unverified"}, {})
        assert _items(cursor, batch_id) == {
            number(1): ("held", None, "unverified"),
            number(2): ("held", None, "completed"),
        }
        # A hold is never acknowledged; an event without a batch effect is a no-op.
        with pytest.raises(ValueError):
            batch_store.acknowledge_settlement(cursor, event_id=event_hold)
        assert not batch_store.acknowledge_settlement(
            cursor, event_id=str(uuid.uuid4())
        )
    with context.transaction() as cursor:
        assert batch_store.acknowledge_settlement(cursor, event_id=event_sold)
        assert _items(cursor, batch_id)[number(2)] == ("done", None, "completed")
        # The hold keeps the batch open and is still replaceable by a decision.
        batch = batch_store.get_batch(cursor, batch_id)
        assert batch is not None and batch.status == "open"
        cursor.execute(
            "SELECT event_id::text, acknowledged_at IS NOT NULL "
            "FROM taskbot_app.rekap_hold ORDER BY customer_number"
        )
        assert cursor.fetchall() == [(event_hold, False), (event_sold, True)]
        # The acknowledged customer stays fenced.
        assert batch_store.held_customer_numbers(cursor, [number(2)]) == {number(2)}
        # The schema refuses an acknowledged hold.
        cursor.execute("SAVEPOINT ack")
        with pytest.raises(psycopg2.IntegrityError) as refused:
            cursor.execute(
                "UPDATE taskbot_app.rekap_hold SET acknowledged_at = now() "
                "WHERE event_id = %s",
                (event_hold,),
            )
        assert refused.value.pgcode == "23514"  # check_violation
        cursor.execute("ROLLBACK TO SAVEPOINT ack")


def test_open_holds_lists_only_unverified_unsettled_rows_with_their_age(
    context, monkeypatch
) -> None:
    """P5b: Q25 / DEC-063. Only an Unverified, unsettled hold is open and can be overdue."""
    from src.controllers import rekap_holds

    NOW = datetime(2026, 12, 6, 10, 0, tzinfo=rekap_holds.WIB)
    HELD_YESTERDAY = datetime(2026, 12, 5, 23, 59, tzinfo=rekap_holds.WIB)
    HELD_TODAY = datetime(2026, 12, 6, 0, 0, tzinfo=rekap_holds.WIB)

    add_operator(context)
    batch_id = _batch(context, "fence-open", 1, 2, 3, 4)
    run_id = uuid.uuid4()
    event_sold = str(uuid.uuid4())
    with context.transaction() as cursor:
        _take(cursor, batch_id, run_id)
        _finish(
            cursor,
            batch_id,
            run_id,
            {number(i): "unverified" for i in (1, 2, 3, 4)},
            {number(i): "unverified_hold" for i in (1, 2, 3, 4)},
        )
        # 3 is settled and acknowledged, 4 is settled and waits for the acknowledgement.
        batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(3),
            event_id=event_sold,
            outcome="sold",
        )
        batch_store.acknowledge_settlement(cursor, event_id=event_sold)
        batch_store.apply_settlement(
            cursor,
            run_id=run_id,
            customer_number=number(4),
            event_id=str(uuid.uuid4()),
            outcome="not_sold",
        )
        # Hold 1 was made at 23:59 WIB on 5 Dec, hold 2 at 00:00 WIB on 6 Dec.
        cursor.execute(
            "UPDATE taskbot_app.rekap_hold SET created_at = %s WHERE customer_number = %s",
            (HELD_YESTERDAY, number(1)),
        )
        cursor.execute(
            "UPDATE taskbot_app.rekap_hold SET created_at = %s WHERE customer_number = %s",
            (HELD_TODAY, number(2)),
        )
    with context.transaction(readonly=True) as cursor:
        rows = batch_store.open_holds(cursor)
    assert [(row[0], row[1], row[2]) for row in rows] == [
        (run_id, "operator_01", number(1)),
        (run_id, "operator_01", number(2)),
    ]
    monkeypatch.setenv("TASKBOT_REKAP_SETTLEMENT", "1")
    result = rekap_holds.open_holds(context, now=NOW)
    (operator,) = result.operators
    assert (operator.open_count, operator.overdue_count) == (2, 1)
    assert [hold.overdue for hold in operator.holds] == [True, False]
    assert operator.oldest_age_seconds == 10 * 3600 + 60
    assert number(1) not in repr(result)
    # Without migration 007 there are no holds and no error.
    database = os.environ["TASKBOT_QUOTA_TEST_DB"]
    with context.transaction() as cursor:
        cursor.execute("DELETE FROM taskbot_app.rekap_hold")
        cursor.execute("DELETE FROM taskbot_app.batch_item WHERE state = 'held'")
    _run_script(database, UNDO)
    with context.transaction(readonly=True) as cursor:
        assert batch_store.open_holds(cursor) == []
    _run_script(database, MIGRATION)
