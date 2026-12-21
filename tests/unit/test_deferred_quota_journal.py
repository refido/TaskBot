"""Deferred quota checkpoints, migration and writer fencing."""

import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from src.database.quota_delivery.quota_journal import (
    JOURNAL_UNAVAILABLE,
    QuotaJournal,
    read_event_state,
)

DESTINATION = ("synthetic",)
STARTED = "2026-01-01T00:00:00+00:00"


def open_journal(root, *, enabled=True):
    return QuotaJournal(root, DESTINATION, "fixture", allow_deferrals=enabled)


def test_crash_between_durable_deferral_and_active_pointer_clear(tmp_path):
    script = """
import json
import os
import sys
from pathlib import Path
from src.database.quota_delivery.quota_journal import QuotaJournal

class InterruptedJournal(QuotaJournal):
    def __setattr__(self, key, value):
        if key == "active_id" and value is None and getattr(self, "active_id", None):
            os._exit(73)
        super().__setattr__(key, value)

path, destination, started = sys.argv[1:]
journal = InterruptedJournal(Path(path), tuple(json.loads(destination)), "fixture", allow_deferrals=True)
journal.begin("synthetic", started, "first")
journal.defer(journal.active_id)
"""
    run = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            script,
            str(tmp_path),
            json.dumps(DESTINATION),
            STARTED,
        ],
        cwd=Path(__file__).resolve().parents[2],
        timeout=30,
        check=False,
    )
    assert run.returncode == 73

    with closing(open_journal(tmp_path)) as reopened:
        event = reopened.unresolved_event_id()
        assert event is not None
        assert reopened.deferred_event_ids() == (event,)
        assert read_event_state(tmp_path, DESTINATION, event) == 0
        assert reopened.active_id is None
        with pytest.raises(RuntimeError, match="no recorded outcome"):
            reopened.begin("other-synthetic", STARTED, "second")


@pytest.mark.parametrize("enabled", [False, True])
def test_legacy_open_journal_file_replays(tmp_path, enabled):
    key = hashlib.sha256(json.dumps(DESTINATION).encode()).hexdigest()
    folder = tmp_path / key
    folder.mkdir()
    journal_file = folder / "pending.sqlite3"
    fixture = (
        Path(__file__).resolve().parents[1] / "fixtures" / "quota" / "legacy.sqlite3"
    )
    shutil.copyfile(fixture, journal_file)

    with closing(open_journal(tmp_path, enabled=enabled)) as journal:
        event = journal.unresolved_event_id()
        assert event
        assert journal.deferred_event_ids() == ()
        assert journal.open_item(event)["started_at"] == STARTED
        with pytest.raises(RuntimeError, match="no recorded outcome"):
            journal.begin("synthetic", STARTED, "second")
    if not enabled:
        assert journal_file.read_bytes() == fixture.read_bytes()

    with closing(open_journal(tmp_path, enabled=enabled)) as journal:
        journal.reconcile(event, confirmed_at=STARTED)
        deliveries = []
        assert journal.drain(lambda *delivery: deliveries.append(delivery)) == 1
        assert deliveries[0][0] == event
        assert deliveries[0][2]["status"] == "completed"
        journal.begin("synthetic", STARTED, "second")


def test_deferral_requires_opt_in_and_writer_lease(tmp_path):
    with closing(open_journal(tmp_path, enabled=False)) as legacy:
        legacy.begin("synthetic", STARTED, "first")
        with pytest.raises(RuntimeError, match="disabled"):
            legacy.defer(legacy.active_id)
        with pytest.raises(RuntimeError, match=JOURNAL_UNAVAILABLE):
            open_journal(tmp_path)

    with closing(open_journal(tmp_path)) as enabled:
        assert enabled.deferred_event_ids() == ()
        assert enabled.unresolved_event_id()
        with pytest.raises(RuntimeError, match=JOURNAL_UNAVAILABLE):
            open_journal(tmp_path, enabled=False)


def test_confirmed_active_checkpoint_cannot_be_replaced(tmp_path):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin("synthetic", STARTED, "first")
        journal.confirm("synthetic", STARTED, "", "")
        with pytest.raises(RuntimeError, match="active quota checkpoint"):
            journal.begin("other-synthetic", STARTED, "second")


@pytest.mark.parametrize("enabled", [False, True])
def test_sqlite_enforces_one_nondeferred_open_checkpoint(tmp_path, enabled):
    with closing(open_journal(tmp_path, enabled=False)) as legacy:
        legacy.begin("synthetic", STARTED, "first")
        legacy.reconcile(legacy.active_id, confirmed_at=None)

    with closing(open_journal(tmp_path, enabled=enabled)) as journal:
        journal.begin("synthetic", STARTED, "second")
        if enabled:
            journal.defer(journal.active_id)
            journal.begin("other-synthetic", STARTED, "third")

        path = next(tmp_path.glob("*/pending.sqlite3"))
        with (
            closing(sqlite3.connect(path)) as connection,
            pytest.raises(sqlite3.IntegrityError, match="UNIQUE"),
        ):
            connection.execute(
                "INSERT INTO events(id, ready, source, payload) VALUES (?, 0, ?, ?)",
                ("synthetic-checkpoint", "fixture", "{}"),
            )


def test_between_customers_rejects_a_run_hold_that_lost_its_deferral(tmp_path):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin("synthetic", STARTED, "first")
        held = journal.active_id
        journal.defer(held)
        path = next(tmp_path.glob("*/pending.sqlite3"))
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("UPDATE events SET deferred=0 WHERE id=?", (held,))
        payload = {"operator_id": "fixture", "nik": "other-synthetic"}
        with pytest.raises(RuntimeError, match="no recorded outcome"):
            journal.stage(payload, "second")
        assert [row["id"] for row in journal.entries()] == [held]


def test_deferred_delivery_requires_the_switch(tmp_path):
    with closing(open_journal(tmp_path)) as journal:
        journal.begin("synthetic", STARTED, "first")
        held = journal.active_id
        journal.defer(held)
        journal.reconcile(held, confirmed_at=STARTED)

    deliveries = []
    with closing(open_journal(tmp_path, enabled=False)) as journal:
        with pytest.raises(RuntimeError, match="disabled"):
            journal.deliver_deferred(held, lambda *event: deliveries.append(event))
        assert deliveries == []
        assert journal.deferred_event_ids() == (held,)
