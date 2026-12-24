"""Which customers another operator on this PC may already have sold to.

Every sale attempt is written to its operator's quota journal before the click, and leaves
the journal only after its quota is committed in the database, or after a decision that no
sale happened. So the journals show a sale that the database cannot show yet: one that is
in progress, one that a stopped run left uncertain, and one that waits for its delivery.

`JournalFence` remembers every customer it has seen there until the selling process ends.
That closes a gap the database check has alone: an old sale that is recorded while this
run sells leaves the journal, but its sale time is before this run, so a check for sales
since the start of the run does not find it.

It covers the operators of one database on one PC and one Windows account, as the journal
itself does (F278). It only reads, and no customer number leaves this module.

A journal counts only when this account or the PC's Administrators group owns it. With any
other owner, an unknown one, a link or a damaged file the run stops before the sale: such a
file cannot prove that a customer is free.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from threading import Lock

from src.database.quota_delivery.recovery_reader import (
    JournalLocation,
    read_fence_journal,
)

READ_SECONDS = 5.0
_READABLE = frozenset({"empty", "outstanding"})


class JournalFenceError(RuntimeError):
    """Another operator's journal cannot be read, so a sale could be repeated."""


class JournalFence:
    """Customers seen in the journals. Create it before the run chooses its customers."""

    def __init__(self, location: JournalLocation, tables: Mapping[str, str]) -> None:
        self._folders = {
            operator: location.folder(operator, table)
            for operator, table in tables.items()
        }
        self._seen: dict[str, set[str]] = {operator: set() for operator in tables}
        self._lock = Lock()
        self._look(tables)

    def held(self, operator_id: str, numbers: Iterable[str]) -> set[str]:
        """The numbers that another operator than `operator_id` had in its journal."""
        others = [operator for operator in self._folders if operator != operator_id]
        self._look(others)
        with self._lock:
            seen = set().union(*(self._seen[operator] for operator in others))
        return seen.intersection(numbers)

    def _look(self, operators: Iterable[str]) -> None:
        for operator in operators:
            found = self._read(operator)
            with self._lock:
                self._seen[operator] |= found

    def _read(self, operator: str) -> set[str]:
        """A writer's commit blocks a read for a moment, so a failed read is repeated."""
        deadline = time.monotonic() + READ_SECONDS
        while True:
            snapshot = read_fence_journal(self._folders[operator], operator)
            if snapshot.state in _READABLE:
                return {
                    event.customer_number
                    for event in snapshot.events
                    if event.customer_number is not None
                }
            if time.monotonic() >= deadline:
                raise JournalFenceError(
                    f"The quota journal of {operator} cannot be read ({snapshot.state})."
                )
            time.sleep(0.05)
