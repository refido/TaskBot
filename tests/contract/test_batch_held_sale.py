"""Check the batch guard SQL and the DELETE HTTP contract without PostgreSQL."""

import sqlite3
from contextlib import nullcontext
from unittest.mock import Mock
from uuid import uuid4

import pytest
from test_api_http import TOKEN, _Server

from src.controllers import ConflictError, ControllerContext, batches
from src.database.app_store import batch_store
from src.database.app_store.connection import AppDatabase
from src.shared.transaction_outcome import SALE_UNCONFIRMED


class BatchCursor:
    """Execute the fixture's SQL, adapting PostgreSQL time and locking syntax."""

    def __init__(self, connection):
        self.cursor = connection.cursor()

    def execute(self, query, parameters=()):
        query = query.replace(" FOR UPDATE", "")
        query = query.replace("make_interval(days => %s)", "%s")
        self.cursor.execute(query.replace("%s", "?"), parameters)

    @property
    def rowcount(self):
        return self.cursor.rowcount

    def fetchall(self):
        return self.cursor.fetchall()

    def fetchone(self):
        return self.cursor.fetchone()


@pytest.fixture
def store(monkeypatch):
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.create_function("now", 0, lambda: 100)
    connection.executescript("""
        ATTACH DATABASE ':memory:' AS taskbot_app;
        PRAGMA foreign_keys = ON;
        CREATE TABLE taskbot_app.customer_batch (
            batch_id TEXT PRIMARY KEY, status TEXT, last_activity_at INTEGER,
            pending_count INTEGER, finished_at INTEGER
        );
        CREATE TABLE taskbot_app.batch_item (
            batch_id TEXT REFERENCES customer_batch(batch_id) ON DELETE CASCADE,
            state TEXT, outcome TEXT, customer_number TEXT, attempts INTEGER,
            last_run_id TEXT
        );
        CREATE TABLE taskbot_app.run (batch_id TEXT, status TEXT);
    """)
    cursor = BatchCursor(connection)
    database = Mock(spec=AppDatabase)
    database.transaction.side_effect = lambda **_: nullcontext(cursor)

    def get_batch(cursor, batch_id, *, for_update=False):
        cursor.execute(
            "SELECT status FROM taskbot_app.customer_batch WHERE batch_id = %s",
            (str(batch_id),),
        )
        return cursor.fetchone()

    monkeypatch.setattr(batch_store, "get_batch", get_batch)
    monkeypatch.setattr(batch_store, "refresh_counts", Mock())
    try:
        yield cursor, ControllerContext(database)
    finally:
        connection.close()


def add_batch(cursor, *, state="pending", outcome=SALE_UNCONFIRMED):
    batch, run = uuid4(), uuid4()
    cursor.execute(
        "INSERT INTO taskbot_app.customer_batch VALUES (%s, 'open', 0, 1, NULL)",
        (str(batch),),
    )
    cursor.execute(
        "INSERT INTO taskbot_app.batch_item VALUES (%s, %s, %s, 'synthetic', 1, %s)",
        (str(batch), state, outcome, str(run)),
    )
    return batch, run


@pytest.mark.parametrize("confirmed", [True, False])
@pytest.mark.parametrize("state", ["pending", "in_run"])
def test_delete_refuses_held_item_then_allows_deletion_after_settlement(
    store, confirmed, state
):
    cursor, context = store
    batch, run = add_batch(cursor, state=state)

    with pytest.raises(ConflictError) as stopped:
        batches.delete_batch(context, batch)
    assert stopped.value.code == "batch_has_held_sale"
    assert "recover_quota list" in str(stopped.value)
    assert "synthetic" not in str(stopped.value)

    batch_store.settle_review_item(cursor, batch, run, "synthetic", confirmed=confirmed)
    batches.delete_batch(context, batch)
    assert batch_store.get_batch(cursor, batch) is None


def test_retention_expires_ordinary_batches_and_keeps_held_batches(store):
    cursor, _ = store
    pending, _ = add_batch(cursor)
    in_run, _ = add_batch(cursor, state="in_run")
    technical, _ = add_batch(cursor, outcome="error")
    terminal, _ = add_batch(cursor, state="done")

    assert batch_store.apply_retention(cursor, retention_days=30) == {
        "expired": 2,
        "deleted": 0,
    }
    assert batch_store.get_batch(cursor, pending) == ("open",)
    assert batch_store.get_batch(cursor, in_run) == ("open",)
    assert batch_store.get_batch(cursor, technical) == ("expired",)
    assert batch_store.get_batch(cursor, terminal) == ("expired",)


def test_delete_batch_http_reports_held_sale_conflict(store, playwright):
    cursor, context = store
    batch, _ = add_batch(cursor)
    with _Server(context) as origin:
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            reply = request.delete(f"/v1/batches/{batch}")
            assert reply.status == 409
            assert reply.json()["error"]["code"] == "batch_has_held_sale"
            assert "recover_quota list" in reply.json()["error"]["message"]
            assert "synthetic" not in reply.text()
        finally:
            request.dispose()
