"""The other operators' quota journals as a sale fence. Real SQLite, no database."""

from __future__ import annotations

import _winapi
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest

from src.database.quota_delivery import journal_fence, recovery_reader
from src.database.quota_delivery.journal_fence import JournalFence, JournalFenceError
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.recovery_reader import (
    JournalLocation,
    read_operator_journal,
)

TABLES = {"operator_01": "OPERATOR_1", "operator_02": "OPERATOR_2"}
SHARED, FREE = "9999000000000001", "9999000000000002"
STARTED = "2026-11-18T12:00:00+07:00"


@pytest.fixture
def location(tmp_path: Path) -> JournalLocation:
    return JournalLocation(tmp_path / "journal", "127.0.0.1", 55432, "synthetic")


def journal(location: JournalLocation, operator: str = "operator_01") -> QuotaJournal:
    destination = ("127.0.0.1", 55432, "synthetic", TABLES[operator], operator)
    return QuotaJournal(location.root, destination, operator, allow_deferrals=True)


def test_an_attempt_fences_the_other_operator_before_any_outcome(
    location: JournalLocation,
) -> None:
    fence = JournalFence(location, TABLES)
    with closing(journal(location)) as selling:
        assert fence.held("operator_02", [SHARED, FREE]) == set()
        selling.begin(SHARED, STARTED, "synthetic")
        assert fence.held("operator_02", [SHARED, FREE]) == {SHARED}
        # Its own journal guards an operator against itself.
        assert fence.held("operator_01", [SHARED, FREE]) == set()


@pytest.mark.parametrize("shared", [True, False], ids=["one process", "two processes"])
def test_two_operators_at_one_customer_never_both_sell(
    location: JournalLocation, shared: bool
) -> None:
    """A run stores its attempt first and asks the fence last, just before the click.

    So of two attempts at the same time at least one sees the other, in every order.
    """
    one = JournalFence(location, TABLES)
    two = one if shared else JournalFence(location, TABLES)
    with (
        closing(journal(location)) as first,
        closing(journal(location, "operator_02")) as second,
    ):
        # Neither attempt is stored yet, so both runs open the customer.
        assert one.held("operator_01", [SHARED]) == set()
        assert two.held("operator_02", [SHARED]) == set()

        first.begin(SHARED, STARTED, "synthetic")
        # The first one is at its click before the second one stored its attempt.
        assert one.held("operator_01", [SHARED]) == set()
        second.begin(SHARED, STARTED, "synthetic")
        assert two.held("operator_02", [SHARED]) == {SHARED}

        # Had the first one asked only now, neither would sell. That is the safe side.
        assert one.held("operator_01", [SHARED]) == {SHARED}


def test_a_customer_stays_fenced_after_its_event_left_the_journal(
    location: JournalLocation,
) -> None:
    """The old sale is recorded, with its old time, while this process sells."""
    with closing(journal(location)) as stopped:
        stopped.begin(SHARED, STARTED, "synthetic")
        event = stopped.active_id
        assert event is not None
        fence = JournalFence(location, TABLES)
        stopped.reconcile(event, confirmed_at=STARTED)
        assert stopped.drain(lambda *_: None) == 1
        assert stopped.event_state(event) is None
    assert fence.held("operator_02", [SHARED, FREE]) == {SHARED}
    assert JournalFence(location, TABLES).held("operator_02", [SHARED]) == set()


def test_a_short_write_is_waited_for(location: JournalLocation) -> None:
    with closing(journal(location)) as selling:
        selling.begin(SHARED, STARTED, "synthetic")
        path = selling.folder / "pending.sqlite3"
    fence = JournalFence(location, TABLES)
    with closing(sqlite3.connect(path, check_same_thread=False)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        timer = threading.Timer(0.3, writer.rollback)
        timer.start()
        assert fence.held("operator_02", [SHARED]) == {SHARED}
        timer.join()


def test_an_unreadable_journal_stops_the_sale(
    location: JournalLocation, monkeypatch: pytest.MonkeyPatch
) -> None:
    with closing(journal(location)) as selling:
        path = selling.folder / "pending.sqlite3"
    fence = JournalFence(location, TABLES)
    path.write_bytes(b"not a database")
    monkeypatch.setattr(journal_fence, "READ_SECONDS", 0.1)
    with pytest.raises(JournalFenceError, match="unreadable"):
        fence.held("operator_02", [SHARED])
    # The damaged journal is its own operator's problem, not a reason to stop it here.
    assert fence.held("operator_01", [SHARED]) == set()


def test_a_journal_that_an_elevated_process_created_still_fences(
    location: JournalLocation, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its own run writes to that file, so it must fence and must not stop the others."""
    with closing(journal(location)) as selling:
        selling.begin(SHARED, STARTED, "synthetic")
        folder = selling.folder
    monkeypatch.setattr(recovery_reader, "_expected_owner", lambda *_: False)
    monkeypatch.setattr(recovery_reader, "_administrators_own", lambda _: True)
    assert read_operator_journal(folder, "operator_01").state == "identity_mismatch"
    assert JournalFence(location, TABLES).held("operator_02", [SHARED]) == {SHARED}


@pytest.mark.parametrize(
    ("problem", "state"),
    [
        ("another account", "identity_mismatch"),
        ("owner unknown", "unreadable"),
        ("link", "unreadable"),
    ],
)
def test_a_journal_that_cannot_be_verified_stops_the_sale(
    location: JournalLocation,
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
    state: str,
) -> None:
    """Such a file cannot prove that the customer is free."""
    with closing(journal(location)) as selling:
        folder = selling.folder
    fence = JournalFence(location, TABLES)
    if problem == "link":
        moved = folder.parent.parent / "moved"
        folder.rename(moved)
        _winapi.CreateJunction(str(moved), str(folder))
    else:

        def owner(*_: object) -> bool:
            if problem == "owner unknown":
                raise PermissionError("synthetic")
            return False

        monkeypatch.setattr(recovery_reader, "_expected_owner", owner)
        monkeypatch.setattr(recovery_reader, "_administrators_own", lambda _: False)
    monkeypatch.setattr(journal_fence, "READ_SECONDS", 0.1)
    with pytest.raises(JournalFenceError, match=state):
        fence.held("operator_02", [SHARED])
    with pytest.raises(JournalFenceError, match=state):
        JournalFence(location, TABLES)


def test_windows_names_the_real_owner(tmp_path: Path) -> None:
    """A new file belongs to this account, or to the Administrators when elevated."""
    file = tmp_path / "new"
    file.touch()
    own = recovery_reader._expected_owner(file, file.lstat())
    assert own is not recovery_reader._administrators_own(file)
    system = Path(os.environ["SYSTEMROOT"], "System32", "ntoskrnl.exe")
    assert not recovery_reader._expected_owner(system, system.lstat())
    assert not recovery_reader._administrators_own(system)
    with pytest.raises(OSError):
        recovery_reader._administrators_own(tmp_path / "missing")
