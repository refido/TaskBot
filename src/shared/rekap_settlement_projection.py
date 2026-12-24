"""Effective outcomes of Rekap settlement: one replayable correction per journal event.

Phase 2 (P5) keeps every original report row. A settlement decision is stored as a
correction keyed by the quota journal's delivery event ID in the operator's private
`rekap-settlement.json`, and readers derive exactly one effective outcome per event:

- `sold` projects `completed`, with the normal successful quota delivery;
- `not_sold` for an attempted sale projects the report-only `no_sale` status with the
  `rekap_no_sale` label, and a definitive local no-sale keeps its business status;
- `unverified_hold` keeps the legacy `error`/`sale_unconfirmed` row and projects an
  explicit hold; `audit_hold` flags a terminal local outcome for review and leaves it
  intact. Either hold verdict on the other kind of row projects the safe reading.

The verdicts, reason codes and string `rule_version` follow P1's settlement engine
(`SOURCE_MODULE`), which is canonical; this is a local copy until integration replaces
it with an import. A hold may be replaced by a later decision; a final `sold` or
`not_sold` decision is immutable.

An `event_id` is the journal's delivery event UUID. It is never a shop transaction or
receipt identity. The artifact and every projection hold only fixed codes, counts and
the original row's start time; no customer number, name, receipt or URL.

Everything here is behind `TASKBOT_REKAP_SETTLEMENT` (default 0). Callers check
`settlement_enabled()`; with the switch off no reader or writer in this module runs.
The owner's manual correction (`TASKBOT_REKAP_MANUAL_CORRECTION`, default 0, re-baseline
RB5 of the manual correction plan) writes the same artifact with its own reasons
(`OWNER_REASON_CODES`, rule version `owner/1`), and the report readers show corrections
when either switch is on (`corrections_visible`).
The module lives in `shared` so the reporter, the worker and the API can all use it.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime
from os import getenv
from pathlib import Path
from typing import Any, Literal, TypedDict, cast, get_args

from src.shared.report_snapshot import SnapshotTooLargeError, read_report_snapshot
from src.shared.transaction_outcome import SALE_UNCONFIRMED

SWITCH = "TASKBOT_REKAP_SETTLEMENT"
MANUAL_SWITCH = "TASKBOT_REKAP_MANUAL_CORRECTION"
ARTIFACT = "rekap-settlement.json"
ARTIFACT_VERSION = 1

# P1's settlement engine owns the vocabulary below (coordinator decision on RQ1).
SOURCE_MODULE = "src.business_workflow.operator_run.rekap_settlement"

# Exact copies of P1's exported `VERDICTS`, `FINAL_VERDICTS`, `HOLD_VERDICTS`,
# `REASON_CODES` and `RULE_VERSION_SEPARATOR`.
Outcome = Literal["sold", "not_sold", "unverified_hold", "audit_hold"]
VERDICTS: tuple[Outcome, ...] = get_args(Outcome)
FINAL_VERDICTS = frozenset({"sold", "not_sold"})
HOLD_VERDICTS = frozenset({"unverified_hold", "audit_hold"})
RULE_VERSION_SEPARATOR = "/"
OUTCOMES = VERDICTS
FINAL_OUTCOMES = FINAL_VERDICTS
HOLD_OUTCOMES = HOLD_VERDICTS

NO_SALE_STATUS = "no_sale"
REKAP_NO_SALE = "rekap_no_sale"
# The owner's decisions (DEC-062/063/064). They are not P1's: P1 never emits them, so
# they stay outside `REASON_CODES`, which must equal P1's set.
OWNER_NO_SALE = "owner_no_sale"
OWNER_SALE = "owner_sale"
OWNER_REASON_CODES = frozenset({OWNER_NO_SALE, OWNER_SALE})
OWNER_RULE_VERSION = "owner/1"
# The batch outcome of an item whose sale is still Unverified. It is never retried.
BATCH_UNVERIFIED = "unverified"

# P1's `REASON_CODES`: every reason its `plan` or `decide` can emit. Other codes are
# refused. P5 projects no per-day codes; if it ever
# does, it takes P4's whole DAY_REASON_CODES set.
P1_REASON_CODES = frozenset(
    [
        "count_below_recorded",
        "count_evidence_missing",
        "count_exceeded",
        "count_rows_ambiguous",
        "day_unsafe",
        "detail_conflict",
        "detail_pagination_unverified",
        "exact_detail_match",
        "exact_rechecks_incomplete",
        "fresh_day_incomplete",
        "host_offset_not_wib",
        "insufficient_evidence",
        "local_no_sale",
        "month_boundary_unsupported",
        "negative_rule_unsatisfied",
        "no_sale_checks_missing",
        "no_sale_detail_match",
        "no_sale_receipt_observed",
        "no_sale_rule_met",
        "no_sale_rule_unset",
        "no_sale_search_hit",
        "no_sale_stock_decrement",
        "no_sale_switch_off",
        "provenance_unknown",
        "receipt_conflict",
        "search_ambiguous",
        "shop_row_missing",
        "shop_time_outside_attempt",
        "stock_conflict",
        "unchanged_stock_undecided",
        "visibility_horizon_pending",
    ]
)
REASON_CODES = P1_REASON_CODES
_RULE_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,127}")


def settlement_enabled() -> bool:
    return getenv(SWITCH, "0").strip() == "1"


def manual_correction_enabled() -> bool:
    """Exactly `1` turns it on. The API refuses to start with any other non-off value."""
    return getenv(MANUAL_SWITCH, "0").strip() == "1"


def corrections_visible() -> bool:
    """Reports show stored corrections when either writer may have made one (F623)."""
    return settlement_enabled() or manual_correction_enabled()


class SettlementConflictError(RuntimeError):
    """A changed final decision, or a second event, for an already corrected row."""


@dataclass(frozen=True, slots=True)
class SettlementEffect:
    """P1's decided outcome for one journal event (the P1→P5 contract).

    `item_started_at` is the journal payload's `started_at`, which is also the original
    report row's `started_at`; it locates the row without a customer number.
    """

    event_id: str
    item_started_at: str
    outcome: Outcome
    reason: str
    rule_version: str

    def __post_init__(self) -> None:
        if str(uuid.UUID(self.event_id)) != self.event_id:
            raise ValueError("event_id must be a canonical UUID")
        if self.outcome not in OUTCOMES:
            raise ValueError("Unknown settlement outcome")
        if self.reason not in REASON_CODES | OWNER_REASON_CODES:
            raise ValueError("Unknown settlement reason")
        if not isinstance(self.rule_version, str) or not _RULE_VERSION.fullmatch(
            self.rule_version
        ):
            raise ValueError("rule_version must be a short version string")
        if datetime.fromisoformat(self.item_started_at).tzinfo is None:
            raise ValueError("item_started_at must carry a UTC offset")


@dataclass(frozen=True, slots=True)
class EffectiveOutcome:
    status: str
    error_label: str
    held: bool
    audit: bool


def _unconfirmed(status: str, error_label: str) -> bool:
    return status == "error" and error_label == SALE_UNCONFIRMED


def effective_outcome(
    status: str, error_label: str, outcome: Outcome | None, reason: str | None = None
) -> EffectiveOutcome:
    """Derive the one effective outcome of an original row and its decision, if any.

    `reason` only names the owner's no-sale (`owner_no_sale` label instead of
    `rekap_no_sale`). Raises `ValueError` for a verdict the decision table never assigns
    to that row.
    """
    unconfirmed = _unconfirmed(status, error_label)
    keep = EffectiveOutcome(status, error_label, held=False, audit=False)
    if outcome is None:
        return EffectiveOutcome(status, error_label, held=unconfirmed, audit=False)
    if outcome in HOLD_OUTCOMES:
        # Either hold keeps the row: an attempted sale stays fenced, a terminal
        # local outcome is flagged for review.
        return EffectiveOutcome(
            status, error_label, held=unconfirmed, audit=not unconfirmed
        )
    if outcome == "sold":
        if unconfirmed or status == "completed":
            return EffectiveOutcome("completed", "", held=False, audit=False)
        raise ValueError("A sold verdict needs an attempted or confirmed sale")
    if unconfirmed:
        label = OWNER_NO_SALE if reason == OWNER_NO_SALE else REKAP_NO_SALE
        return EffectiveOutcome(NO_SALE_STATUS, label, held=False, audit=False)
    if status in ("completed", "error", "failed_puzzle_solve"):
        raise ValueError("A not-sold verdict needs an attempted or local no-sale")
    return keep


def batch_outcome(status: str, error_label: str, outcome: Outcome | None) -> str:
    """The batch item outcome: a held sale is `unverified`, never a retryable error."""
    effective = effective_outcome(status, error_label, outcome)
    return BATCH_UNVERIFIED if effective.held else effective.status


@dataclass(frozen=True, slots=True)
class SettlementRecord:
    effect: SettlementEffect
    original_status: str
    original_error_label: str
    effective_status: str
    effective_error_label: str
    held: bool
    audit: bool


@dataclass(frozen=True, slots=True)
class StoredEffects:
    revision: int
    records: dict[str, SettlementRecord]


_STATUS_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


def _code(value: object) -> str:
    """Accept only lowercase status/label codes, never free text."""
    if not isinstance(value, str) or len(value) > 64 or not set(value) <= _STATUS_CHARS:
        raise ValueError("Unexpected status code")
    return value


def _record(event_id: str, raw: object) -> SettlementRecord:
    if not isinstance(raw, dict):
        raise TypeError("Unexpected record")
    effect = SettlementEffect(
        event_id=event_id,
        item_started_at=str(raw["item_started_at"]),
        outcome=cast(Outcome, raw["outcome"]),
        reason=str(raw["reason"]),
        rule_version=raw["rule_version"],
    )
    original = (_code(raw["original_status"]), _code(raw["original_error_label"]))
    derived = effective_outcome(*original, effect.outcome, effect.reason)
    record = SettlementRecord(
        effect,
        *original,
        derived.status,
        derived.error_label,
        derived.held,
        derived.audit,
    )
    if _serialize(record) != raw:
        raise ValueError("Stored record does not match its derivation")
    return record


def _serialize(record: SettlementRecord) -> dict[str, Any]:
    effect = asdict(record.effect)
    del effect["event_id"]
    return {
        **effect,
        "original_status": record.original_status,
        "original_error_label": record.original_error_label,
        "effective_status": record.effective_status,
        "effective_error_label": record.effective_error_label,
        "held": record.held,
        "audit": record.audit,
    }


def read_effects(folder: Path) -> StoredEffects | None:
    """Read the operator's corrections; `None` when absent, unreadable or invalid."""
    path = folder / ARTIFACT
    try:
        if not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
            return None
        payload = read_report_snapshot(
            path,
            lambda data: (
                data.get("version") == ARTIFACT_VERSION
                and isinstance(data.get("events"), dict)
            ),
        )
    except OSError, RuntimeError, SnapshotTooLargeError:
        return None
    if payload is None:
        return None
    try:
        records = {
            event_id: _record(event_id, raw)
            for event_id, raw in payload["events"].items()
        }
        revision = payload["revision"]
        if type(revision) is not int or revision < len(records):
            return None
    except KeyError, TypeError, ValueError:
        return None
    return StoredEffects(revision, records)


def record_effect(
    folder: Path, effect: SettlementEffect, original_status: str, original_label: str
) -> bool:
    """Durably add one correction; return False when the same decision is replayed.

    The file is replaced atomically, so a reader sees either the old or the new set.
    A hold may be replaced by any later decision. A recorded `sold` or `not_sold`
    decision is immutable: a different later decision for that event, or a second
    event for the same row, raises `SettlementConflictError` and changes nothing.
    `revision` counts every change, so a replacement also republishes the summary.
    """
    derived = effective_outcome(
        original_status, original_label, effect.outcome, effect.reason
    )
    record = SettlementRecord(
        effect,
        _code(original_status),
        _code(original_label),
        derived.status,
        derived.error_label,
        derived.held,
        derived.audit,
    )
    path = folder / ARTIFACT
    current = read_effects(folder)
    if current is None and path.exists():
        raise SettlementConflictError("The settlement artifact is unreadable")
    records = {} if current is None else dict(current.records)
    existing = records.get(effect.event_id)
    if existing is not None:
        if existing == record:
            return False
        if existing.effect.outcome in FINAL_OUTCOMES:
            raise SettlementConflictError("This event already has a final decision")
        if existing.effect.item_started_at != effect.item_started_at:
            raise SettlementConflictError("This event belongs to another report row")
    if any(
        other.effect.item_started_at == effect.item_started_at
        and other.effect.event_id != effect.event_id
        for other in records.values()
    ):
        raise SettlementConflictError("This report row already has a decision")
    records[effect.event_id] = record
    payload = {
        "version": ARTIFACT_VERSION,
        "revision": (0 if current is None else current.revision) + 1,
        "events": {event_id: _serialize(item) for event_id, item in records.items()},
    }
    temporary = path.with_name(f".{ARTIFACT}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return True


class SettlementBlock(TypedDict):
    revision: int
    publication: Literal["complete", "pending"]
    outcomes: dict[str, int]
    held: int
    audit_holds: int
    effective_counts: dict[str, int]
    reason_counts: dict[str, int]


def settlement_block(
    counts: dict[str, int], unconfirmed_rows: int, stored: StoredEffects
) -> SettlementBlock:
    """Aggregate-only projection of the original status counts and the corrections.

    `publication` is `pending` when the counts do not yet contain the corrected rows,
    for example while a summary is being rebuilt after an out-of-run settlement.
    """
    effective = Counter({key: value for key, value in counts.items()})
    outcomes = Counter(record.effect.outcome for record in stored.records.values())
    reasons = Counter(record.effect.reason for record in stored.records.values())
    settled_unconfirmed = 0
    consistent = True
    moves: Counter[str] = Counter()
    for record in stored.records.values():
        if _unconfirmed(record.original_status, record.original_error_label):
            settled_unconfirmed += not record.held
        if record.effective_status != record.original_status:
            moves[record.original_status] -= 1
            moves[record.effective_status] += 1
    for status, change in moves.items():
        if effective[status] + change < 0:
            consistent = False
    if consistent:
        for status, change in moves.items():
            effective[status] += change
    held = unconfirmed_rows - settled_unconfirmed
    if held < 0:
        consistent = False
        held = 0
    return {
        "revision": stored.revision,
        "publication": "complete" if consistent else "pending",
        "outcomes": {outcome: outcomes[outcome] for outcome in OUTCOMES},
        "held": held,
        "audit_holds": sum(record.audit for record in stored.records.values()),
        "effective_counts": {
            key: value
            for key, value in effective.items()
            if key in counts or value != 0
        },
        "reason_counts": dict(sorted(reasons.items())),
    }


def read_settlement_summary(
    folder: Path, snapshot: dict[str, Any]
) -> SettlementBlock | None:
    """Project the corrections against a written `summary.json` for the API.

    Omitted when both switches are off, the artifact is unreadable, or there is nothing
    to settle. `publication` is `pending` until the summary carries the artifact's
    revision, which tells a reader that the legacy fields are still being rebuilt.
    """
    if not corrections_visible():
        return None
    stored = read_effects(folder)
    if stored is None:
        path = folder / ARTIFACT
        if path.exists() or path.is_symlink():
            return None
        stored = StoredEffects(0, {})
    raw_counts = snapshot.get("counts")
    counts = {
        key: value
        for key, value in (raw_counts if isinstance(raw_counts, dict) else {}).items()
        if isinstance(key, str) and type(value) is int and value >= 0
    }
    analytics = snapshot.get("analytics")
    errors = analytics.get("error_analysis") if isinstance(analytics, dict) else None
    labels = errors.get("error_labels") if isinstance(errors, dict) else None
    unconfirmed = labels.get(SALE_UNCONFIRMED) if isinstance(labels, dict) else None
    unconfirmed = unconfirmed if type(unconfirmed) is int and unconfirmed >= 0 else 0
    if not stored.records and not unconfirmed:
        return None
    block = settlement_block(counts, unconfirmed, stored)
    published = snapshot.get("rekap_settlement")
    if not (
        isinstance(published, dict) and published.get("revision") == stored.revision
    ):
        block["publication"] = "pending"
    return block
