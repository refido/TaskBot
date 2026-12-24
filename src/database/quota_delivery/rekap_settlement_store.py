"""Durable Rekap settlement records for one operator destination.

The store lives in the quota journal's private folder and is opened only through
an open `QuotaJournal`, so it shares that destination's exclusive writer lease.
A settlement record is keyed by the journal event ID (a delivery event UUID, not
a shop identity). The records also answer which events were already settled as
sold, which the engine's count rule (DEC-062) needs to keep one shop row from
settling two events.

States advance in order: decided, published (report and batch effects are
durable), resolved (W2's resolver ran or was not needed), complete. A final
decision (sold or not sold) is immutable. A hold may be replaced by a later
decision, because a hold is not a conclusion.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from src.database.quota_delivery.quota_journal import QuotaJournal

# Settlement vocabulary. It is canonical for P5 (coordinator decision on
# review RQ1): import these names instead of restating them.
VERDICTS = ("sold", "not_sold", "unverified_hold", "audit_hold")
FINAL_VERDICTS = frozenset({"sold", "not_sold"})
HOLD_VERDICTS = frozenset({"unverified_hold", "audit_hold"})
REASON_CODES = frozenset(
    {
        # Decision table rows, in table order.
        "receipt_conflict",
        "search_ambiguous",
        "detail_conflict",
        "stock_conflict",
        "provenance_unknown",
        "no_sale_search_hit",
        "no_sale_detail_match",
        "no_sale_receipt_observed",
        "no_sale_stock_decrement",
        "local_no_sale",
        "exact_detail_match",
        "unchanged_stock_undecided",
        "negative_rule_unsatisfied",
        "insufficient_evidence",
        # Row 15 when the detail has more than one sale or page (Rekap pilot Q11).
        "detail_pagination_unverified",
        # Row 13, the negative rule.
        "no_sale_rule_met",
        "no_sale_switch_off",
        "no_sale_rule_unset",
        "no_sale_checks_missing",
        "visibility_horizon_pending",
        "fresh_day_incomplete",
        "exact_rechecks_incomplete",
        # Prerequisites that turn a final verdict into a hold.
        "day_unsafe",
        "shop_row_missing",
        # The count rule (DEC-062).
        "count_exceeded",
        "count_below_recorded",
        "count_rows_ambiguous",
        "count_evidence_missing",
        "month_boundary_unsupported",
        "shop_time_outside_attempt",
        "host_offset_not_wib",
    }
)
# `rule_version` is a non-empty string: the policy version, then the stock
# rule and no-sale rule versions when present, joined by this separator.
RULE_VERSION_SEPARATOR = "/"


class SettlementUnsupported(RuntimeError):
    """The destination's store path is not proved for settlement writes."""


class DecisionConflict(RuntimeError):
    """A different final decision is already recorded for this event."""


class SettlementState(StrEnum):
    DECIDED = "decided"
    PUBLISHED = "published"
    RESOLVED = "resolved"
    COMPLETE = "complete"


_ORDER = tuple(SettlementState)
_CHUNK = 500
_WIB = timezone(timedelta(hours=7))
STORE_FILE = "settlement.sqlite3"


@dataclass(frozen=True)
class SettlementCommand:
    """The persisted, replayable settlement command for one journal event.

    `shop_time` is the validated shop sale time (never the recovery time) and is
    set only for a sold verdict. `effects`
    names the effects the applier must make durable: `report`, `batch`, `quota`.
    `item_started_at` and `customer_number` identify the original item for
    P5's fence. The customer number is private: it is stored only in this
    private store, never in `repr`, and must never be logged.
    """

    event_id: str
    operator_id: str
    destination: str
    run_id: str | None
    item_ref: str | None
    local: str
    verdict: str
    row: int
    reason: str
    rule_version: str
    evidence_time: str
    shop_time: str | None
    effects: tuple[str, ...]
    item_started_at: str | None = None
    customer_number: str | None = field(default=None, repr=False)
    # Only for a sold verdict: the digest of the shop transaction that proves it.
    transaction_key: str | None = field(default=None, repr=False)

    def to_json(self) -> str:
        return json.dumps(asdict(self), sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> SettlementCommand:
        values: dict[str, Any] = json.loads(text)
        values["effects"] = tuple(values["effects"])
        return cls(**values)

    def validate(self) -> None:
        if self.verdict not in VERDICTS:
            raise ValueError("Unknown settlement verdict")
        if self.reason not in REASON_CODES:
            raise ValueError("Unknown settlement reason")
        if not isinstance(self.rule_version, str) or not self.rule_version:
            raise ValueError("A settlement needs a rule version")
        if not self.event_id:
            raise ValueError("A settlement needs an event ID")
        if self.verdict == "sold":
            if self.shop_time is None:
                raise ValueError("A sold settlement requires the shop time")
            try:
                offset = datetime.fromisoformat(self.shop_time).utcoffset()
            except ValueError:
                offset = None
            if offset is None:
                raise ValueError("The shop time must carry its time zone")
        elif self.shop_time is not None:
            raise ValueError("Only a sold settlement carries a shop time")


@dataclass(frozen=True)
class Checkpoint:
    """The quota journal's view of one deferred event, for settlement."""

    event_id: str
    state: int
    deferred: bool
    nik: str | None
    operator_id: str | None
    started_at: str | None
    source: str | None


@dataclass(frozen=True)
class SettlementRecord:
    command: SettlementCommand
    state: SettlementState


# The only states of an unverified hold that the owner's answer may follow.
_OWNER_STATES = frozenset({SettlementState.PUBLISHED, SettlementState.COMPLETE})


def waits_for_owner(record: SettlementRecord) -> bool:
    """Whether this stored decision leaves the sale to the owner's answer.

    An unverified hold stays `published` for good, because nothing resolves it
    (`Settlement.replay`); `complete` was always accepted. A hold that is still
    `decided` has effects to publish, and publishing it after the owner's answer could
    hold the customer again, so its own replay comes first (F805). `resolved` is not a
    state a hold should have, so it is refused too.
    """
    return record.command.verdict == "unverified_hold" and record.state in _OWNER_STATES


def _connect_read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def unfinished_events(folder: Path, run_id: str) -> tuple[str, ...]:
    """The final decisions of one run that still wait for their last steps, read-only.

    The journal row of such an event can already be gone, so the journal alone does not
    show them.
    """
    path = folder / STORE_FILE
    if not path.exists():
        return ()
    with closing(_connect_read_only(path)) as db:
        return tuple(
            str(event_id)
            for (event_id,) in db.execute(
                "SELECT event_id FROM settlements WHERE state<>'complete' "
                "AND verdict IN ('sold', 'not_sold') "
                "AND json_extract(command, '$.run_id')=? ORDER BY rowid",
                (run_id,),
            )
        )


def _records(
    folder: Path, where: str, values: tuple[str, ...]
) -> list[SettlementRecord]:
    path = folder / STORE_FILE
    if not path.is_file():
        return []
    with closing(_connect_read_only(path)) as db:
        return [
            SettlementRecord(SettlementCommand.from_json(text), SettlementState(state))
            for text, state in db.execute(
                f"SELECT command, state FROM settlements WHERE {where} ORDER BY rowid",
                values,
            )
        ]


def unfinished_records(folder: Path) -> list[SettlementRecord]:
    """The decisions that `Settlement.replay` can take further, read-only.

    A final decision has steps left until it is complete. A hold has one step, its
    publication; afterwards it waits for new evidence or the owner.
    """
    return _records(
        folder,
        "state='decided' OR (state<>'complete' AND verdict IN (?, ?))",
        ("sold", "not_sold"),
    )


def read_record(folder: Path, event_id: str) -> SettlementRecord | None:
    """One event's stored decision, read-only, without a journal or its lease.

    The manual correction's review reads it as evidence (re-baseline RB3). A missing
    store has no record. An unreadable one raises `sqlite3.Error`.
    """
    found = _records(folder, "event_id=?", (event_id,))
    return found[0] if found else None


def audit_records(folder: Path) -> list[SettlementRecord]:
    """The audit holds, read-only: local outcomes that Rekap contradicted (Q9)."""
    return _records(folder, "verdict=?", ("audit_hold",))


class SettlementStore:
    def __init__(self, journal: QuotaJournal, *, read_only: bool = False) -> None:
        """Open the store. `read_only`, for a dry run, never creates or changes it."""
        if not journal.allow_deferrals:
            raise RuntimeError("Rekap settlement requires quota deferrals")
        self.path: Path = journal.folder / STORE_FILE
        if read_only and self.path.exists():
            self._db = _connect_read_only(self.path)
            return
        self._db = sqlite3.connect(":memory:" if read_only else self.path)
        try:
            self._db.execute("PRAGMA synchronous=EXTRA")
            self._db.execute("PRAGMA secure_delete=ON")
            with self._db:
                self._db.execute("""
                    CREATE TABLE IF NOT EXISTS settlements (
                        event_id TEXT PRIMARY KEY,
                        verdict TEXT NOT NULL,
                        state TEXT NOT NULL CHECK (
                            state IN ('decided', 'published', 'resolved', 'complete')
                        ),
                        command TEXT NOT NULL
                    )
                """)
        except BaseException:
            self._db.close()
            raise

    def close(self) -> None:
        self._db.close()

    def get(self, event_id: str) -> SettlementRecord | None:
        row = self._db.execute(
            "SELECT command, state FROM settlements WHERE event_id=?", (event_id,)
        ).fetchone()
        if row is None:
            return None
        return SettlementRecord(
            SettlementCommand.from_json(row[0]), SettlementState(row[1])
        )

    def _verdict_among(self, verdict: str, event_ids: Iterable[str]) -> set[str]:
        ids = list(event_ids)
        found: set[str] = set()
        for start in range(0, len(ids), _CHUNK):
            chunk = ids[start : start + _CHUNK]
            marks = ",".join("?" * len(chunk))
            found.update(
                str(event_id)
                for (event_id,) in self._db.execute(
                    "SELECT event_id FROM settlements "
                    f"WHERE verdict=? AND event_id IN ({marks})",
                    [verdict, *chunk],
                )
            )
        return found

    def sold_among(self, event_ids: Iterable[str]) -> set[str]:
        """The events whose stored decision is sold, in any settlement state."""
        return self._verdict_among("sold", event_ids)

    def not_sold_among(self, event_ids: Iterable[str]) -> set[str]:
        """The events whose stored decision is not sold."""
        return self._verdict_among("not_sold", event_ids)

    def sold_for_customer_day(
        self, customer_number: str, day: date
    ) -> list[SettlementCommand]:
        """Stored sold decisions for one customer on one WIB day.

        The customer number and start time are already inside the stored
        command, so the lookup adds no new stored identity. The day is the WIB
        day of the attempt's start.
        """
        found = []
        for (text,) in self._db.execute(
            "SELECT command FROM settlements WHERE verdict='sold' "
            "AND json_extract(command, '$.customer_number')=? ORDER BY rowid",
            (customer_number,),
        ):
            command = SettlementCommand.from_json(text)
            if command.item_started_at is None:
                continue
            try:
                started = datetime.fromisoformat(command.item_started_at)
            except ValueError:
                continue
            if (
                started.utcoffset() is not None
                and started.astimezone(_WIB).date() == day
            ):
                found.append(command)
        return found

    def claimed(self, transaction_key: str | None, event_id: str) -> bool:
        """Whether another event was already settled with this shop transaction."""
        if transaction_key is None:
            return False
        row = self._db.execute(
            "SELECT 1 FROM settlements WHERE verdict='sold' AND event_id<>? "
            "AND json_extract(command, '$.transaction_key')=?",
            (event_id, transaction_key),
        ).fetchone()
        return row is not None

    def record(self, command: SettlementCommand) -> SettlementRecord:
        """Atomically persist a decision before any effect.

        One shop transaction can prove one sold event, whichever run decides.
        """
        command.validate()
        with self._db:
            current = self.get(command.event_id)
            if current is not None:
                if current.command == command:
                    return current
                if current.command.verdict in FINAL_VERDICTS:
                    raise DecisionConflict(
                        f"Settlement {command.event_id} already has a final decision"
                    )
            if self.claimed(command.transaction_key, command.event_id):
                raise DecisionConflict(
                    "Another settlement already used this shop transaction"
                )
            self._db.execute(
                "INSERT INTO settlements(event_id, verdict, state, command) "
                "VALUES (?, ?, 'decided', ?) ON CONFLICT(event_id) DO UPDATE SET "
                "verdict=excluded.verdict, state='decided', command=excluded.command",
                (command.event_id, command.verdict, command.to_json()),
            )
        return SettlementRecord(command, SettlementState.DECIDED)

    def advance(self, event_id: str, state: SettlementState) -> None:
        if state is SettlementState.COMPLETE:
            raise ValueError("Use complete() to finish a settlement")
        self._advance(event_id, state)

    def _advance(self, event_id: str, state: SettlementState) -> None:
        with self._db:
            current = self.get(event_id)
            if current is None:
                raise ValueError(f"Unknown settlement {event_id}")
            step = _ORDER.index(state) - _ORDER.index(current.state)
            if step == 0:
                return
            if step != 1:
                raise ValueError("Settlement states advance in order")
            self._db.execute(
                "UPDATE settlements SET state=? WHERE event_id=?",
                (state.value, event_id),
            )

    def complete(self, event_id: str) -> None:
        """Finish a settlement. The record stays: it is the count's durable sale."""
        self._advance(event_id, SettlementState.COMPLETE)

    def pending(self) -> list[SettlementRecord]:
        """Unfinished settlements, oldest first, for replay and recovery."""
        return [
            SettlementRecord(SettlementCommand.from_json(text), SettlementState(state))
            for text, state in self._db.execute(
                "SELECT command, state FROM settlements WHERE state<>'complete' "
                "ORDER BY rowid"
            )
        ]
