"""All deduplication lease checks use a disposable recovery directory."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from src.database import deduplication_journals
from src.database.deduplication_journals import (
    JournalDestination,
    JournalRefusal,
    hold_journal_leases,
    pending_numbers,
)
from src.database.quota_delivery.quota_journal import QuotaJournal

DESTINATIONS: tuple[JournalDestination, ...] = (
    ("127.0.0.1", 55432, "taskbot_quota_test_00000000", "OPERATOR_1", "registry_one"),
    ("127.0.0.1", 55432, "taskbot_quota_test_00000000", "OPERATOR_2", "registry_two"),
)
CLI_ID: JournalDestination = (*DESTINATIONS[0][:-1], "other_cli_id")
UNRELATED: JournalDestination = (
    "127.0.0.1",
    55432,
    "taskbot_quota_test_ffffff00",
    "OPERATOR_1",
    "other_database",
)


def open_journal(root: Path, destination: JournalDestination) -> QuotaJournal:
    return QuotaJournal(root, destination, destination[-1])


def test_hold_existing_cli_lease_and_missing_registry_leases(tmp_path: Path) -> None:
    root = tmp_path / "quota-recovery"
    open_journal(root, CLI_ID).close()
    (db_path,) = root.glob("*/pending.sqlite3")
    original = db_path.read_bytes()
    with hold_journal_leases(root, DESTINATIONS):
        for destination in (*DESTINATIONS, CLI_ID):
            with pytest.raises(RuntimeError, match="locked"):
                open_journal(root, destination)
    assert db_path.read_bytes() == original
    for destination in (*DESTINATIONS, CLI_ID):
        open_journal(root, destination).close()


def test_journal_created_during_lease_acquisition_invalidates_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "quota-recovery"
    open_journal(root, CLI_ID).close()
    pending = deduplication_journals._pending

    def create_unseen_folder(folder: Path) -> set[int]:
        open_journal(root, UNRELATED).close()
        return pending(folder)

    monkeypatch.setattr(deduplication_journals, "_pending", create_unseen_folder)
    with (
        pytest.raises(JournalRefusal, match="journal_changed"),
        hold_journal_leases(root, DESTINATIONS),
    ):
        pytest.fail("Maintenance continued after the recovery folder inventory changed")


def test_busy_unrelated_lease_fails_closed(tmp_path: Path) -> None:
    root = tmp_path / "quota-recovery"
    with (
        closing(open_journal(root, UNRELATED)),
        pytest.raises(JournalRefusal, match="journal_busy"),
        hold_journal_leases(root, DESTINATIONS),
    ):
        pytest.fail("A locked destination was skipped")


def test_open_and_undelivered_events_count_folders_without_customer_data(
    tmp_path: Path,
) -> None:
    root = tmp_path / "quota-recovery"
    event_number = "9999000000000001"
    with closing(open_journal(root, CLI_ID)) as cli:
        cli.begin(event_number, "2026-12-02T07:00:00+07:00", "synthetic")
    with closing(open_journal(root, UNRELATED)) as unrelated:
        unrelated.stage(
            {"nik": "9999000000000002", "operator_id": UNRELATED[-1]},
            "synthetic",
        )
    assert pending_numbers(root) == {9999000000000001, 9999000000000002}
    with (
        pytest.raises(JournalRefusal, match="journal_events_outstanding") as refusal,
        hold_journal_leases(root, DESTINATIONS),
    ):
        pytest.fail("Outstanding event was skipped")
    assert refusal.value.outstanding_folders == 2
    assert event_number not in str(refusal.value)


@pytest.mark.parametrize("failure", ["missing", "unreadable", "incomplete"])
def test_unavailable_journal_is_never_treated_as_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    root = tmp_path / "quota-recovery"
    if failure != "missing":
        open_journal(root, CLI_ID).close()
        (pending_path,) = root.glob("*/pending.sqlite3")
        if failure == "incomplete":
            pending_path.unlink()
        else:
            real_connect = sqlite3.connect

            def denied(target: str, *, uri: bool, timeout: float) -> sqlite3.Connection:
                if target.startswith(pending_path.as_uri()):
                    raise sqlite3.OperationalError("synthetic access denied")
                return real_connect(target, uri=uri, timeout=timeout)

            monkeypatch.setattr(sqlite3, "connect", denied)
    with pytest.raises(JournalRefusal, match="journal_unavailable"):
        pending_numbers(root)
    with (
        pytest.raises(JournalRefusal, match="journal_unavailable"),
        hold_journal_leases(root, DESTINATIONS),
    ):
        pytest.fail("Unavailable journal was treated as empty")
