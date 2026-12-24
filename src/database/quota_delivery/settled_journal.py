"""Hold an operator's quota journal while a saved report is synchronized.

A sale that still waits in the journal would be counted at its delivery, and a report could
count it as well. So both the worker's **Re-sync report** and the `sync-report` command
work only while they hold the operator's lease and nothing in the journal is open.
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Literal

from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.quota_delivery import recover_quota
from src.database.quota_delivery.journal_fence import READ_SECONDS
from src.database.quota_delivery.recovery_reader import read_every_journal
from src.database.quota_delivery.rekap_settlement_store import audit_records
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer

type JournalCode = Literal[
    "journal_busy", "journal_events_outstanding", "journal_unavailable"
]


class JournalNotSettled(Exception):
    """The journal cannot prove that every sale of the operator was delivered."""

    def __init__(self, code: JournalCode) -> None:
        super().__init__(code)
        self.code = code

    @property
    def may_pass(self) -> bool:
        """Whether waiting can help: another program works, or a sale is still open."""
        return self.code != "journal_unavailable"


@contextmanager
def settled_journal(
    manager: OperatorDatabaseManager, operator_id: str, *, may_be_new: bool = False
) -> Iterator[Path]:
    """Hold the operator's journal lease, with nothing in the journal still to deliver.

    Gives the journal's folder.
    A run, the CLI and a recovery all take this lease first. Its files may be anybody's, so
    they are verified before they are opened for writing. A journal that does not exist is
    refused, unless `may_be_new`: then it is created, as the operator's next run would do.
    """
    found = recover_quota.verified_journal(manager, operator_id)
    if found.needs_rollback or found.state == "busy":
        raise JournalNotSettled("journal_busy")  # The recovery lane undoes a cut write.
    missing = recover_quota.JournalFormat.MISSING
    if found.state not in ("empty", "outstanding") or (
        not may_be_new and recover_quota.probe_journal(manager, operator_id) == missing
    ):
        raise JournalNotSettled("journal_unavailable")
    with closing(DatabaseReportSyncer()) as syncer:
        try:
            journal = recover_quota.open_recovery_journal(
                syncer,
                operator_id,
                manager,
                allow_deferrals=recover_quota.opens_unchanged(manager, operator_id),
            )
        except recover_quota.JournalUnavailable:
            raise JournalNotSettled("journal_busy") from None
        if recover_quota.verified_journal(manager, operator_id).state != "empty":
            raise JournalNotSettled("journal_events_outstanding")
        yield journal.folder


def contradicted_attempts(folder: Path) -> frozenset[datetime]:
    """When the attempts began whose sale Rekap contradicted.

    The decision is stored beside the journal before it reaches the report, so this holds
    also when a crash or a lost file kept it out of there.
    """
    try:
        records = audit_records(folder)
        return frozenset(
            datetime.fromisoformat(record.command.item_started_at)
            for record in records
            if record.command.item_started_at
        )
    except sqlite3.Error, ValueError, TypeError, KeyError:
        raise JournalNotSettled("journal_unavailable") from None


@dataclass(frozen=True, slots=True)
class JournalTraces:
    """What every journal of this Windows account says about sales, whoever sold."""

    # Customers with a sale that still waits.
    waiting: frozenset[int]
    # When the attempts began whose sale Rekap contradicted.
    contradicted: frozenset[datetime]
    # False when a journal, or the customer of a sale in it, cannot be read. Then any sale
    # may be in there.
    complete: bool


def journal_traces(
    root: Path, go_on: Callable[[], None] = lambda: None
) -> JournalTraces:
    """Look into every journal, for a report whose own journal is not certain.

    The report's operator can be gone, or have another table or database host name now. Its
    journal is then under a name that no setting leads to. Nothing is written and no lease is
    taken, so runs go on meanwhile. `go_on` runs before each folder and may raise.

    Look here first, then read the report's corrections, then the database. A sale leaves its
    journal only when one of these two knows its outcome.
    """
    deadline = time.monotonic() + READ_SECONDS
    while True:  # Nobody can read a file for a moment while it is written or created.
        found, readable = _look(root, go_on)
        if readable or time.monotonic() >= deadline:
            return found
        time.sleep(0.05)


def _look(root: Path, go_on: Callable[[], None]) -> tuple[JournalTraces, bool]:
    """One look into every journal, and whether each file could be read."""
    journals = read_every_journal(root, go_on)
    readable = journals is not None
    named = True
    waiting: set[int] = set()
    contradicted: set[datetime] = set()
    for folder, snapshot in (journals or {}).items():
        go_on()
        for event in snapshot.events:
            if event.customer_number is None:
                named = False
            else:
                waiting.add(int(event.customer_number))
        if snapshot.state not in ("empty", "outstanding"):
            readable = False
            continue
        try:
            contradicted |= contradicted_attempts(folder)
        except JournalNotSettled:
            readable = False
    traces = JournalTraces(
        frozenset(waiting), frozenset(contradicted), readable and named
    )
    return traces, readable
