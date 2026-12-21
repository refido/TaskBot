"""The owner's manual correction of an unverified sale (W16, DEC-062/063/064).

`63602c2` already lets the owner answer an open quota event from the GUI, the API and
`recover_quota`: the journal row is removed (no sale) or delivered (sale), and the batch
item and Rekap hold follow DEC-083. This module adds what the manual correction plan
still asked for, behind `TASKBOT_REKAP_MANUAL_CORRECTION` (default 0, re-baseline RB5–RB7):

- a no-sale waits 60 minutes after the attempt, because the shop's report can show a
  sale late (Manual correction Q4);
- the stopped run's report gets the decision: the original row stays, the correction goes
  to `rekap-settlement.json` with reason `owner_no_sale` or `owner_sale` and rule
  version `owner/1`, and the `summary.json` block is rebuilt (`StoppedRunReport`).

The correction runs after the event was validated and approved and before the journal
row changes, so a failure leaves the event open and the operator fenced. Writing it again
is a no-op. It never changes quota, the customer row or another event, and it never
writes a customer number: the artifact holds the event ID, start time and fixed codes.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from src.database.quota_delivery.recovery_reader import review_report_reference
from src.shared.rekap_report_correction import StoppedRunReport
from src.shared.rekap_settlement_projection import (
    ARTIFACT,
    FINAL_OUTCOMES,
    OWNER_NO_SALE,
    OWNER_RULE_VERSION,
    OWNER_SALE,
    SettlementConflictError,
    SettlementEffect,
    manual_correction_enabled,
    read_effects,
)
from src.shared.transaction_outcome import SALE_UNCONFIRMED

MIN_WAIT = timedelta(minutes=60)

type Decision = Literal["no_sale", "sale"]
type ReportState = Literal[
    "found", "already_corrected", "missing", "ambiguous", "not_unconfirmed"
]
# The codes a refusal can carry. Each one leaves every store unchanged.
REFUSALS = frozenset(
    {
        "start_time_missing",
        "too_recent",
        "already_settled",
        "report_row_ambiguous",
        "report_unreadable",
    }
)


class CorrectionRefused(ValueError):
    """The correction cannot be applied now. Nothing was written."""

    def __init__(self, code: str, message: str) -> None:
        if code not in REFUSALS:
            raise ValueError("Unknown correction refusal")
        self.code = code
        super().__init__(message)


def enabled() -> bool:
    return manual_correction_enabled()


def instant(value: object) -> datetime | None:
    """An ISO time with its offset, or None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.utcoffset() is not None else None


def not_before(started: datetime, finishes: Iterable[datetime | None]) -> datetime:
    """The earliest time a no-sale may be recorded (Manual correction Q4).

    60 minutes after the latest known finish of the attempt, or after its start when no
    finish is known. A finish before the start is not trusted.
    """
    known = [finish for finish in finishes if finish is not None and finish >= started]
    return max([started, *known]) + MIN_WAIT


def report_folder(source: str | Path, operator: str) -> Path | None:
    """The operator's report folder of the run that wrote this event, or None.

    Only a path in the reports layout (`<run>/operators/<operator>/items.jsonl`) of this
    operator counts, and never through a link.
    """
    path = Path(source)
    if review_report_reference(str(path), operator) is None:
        return None
    try:
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
            return None
    except OSError:
        return None
    return path.parent


def _rows(folder: Path) -> list[dict[str, Any]]:
    rows = []
    with (folder / "items.jsonl").open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                continue  # a line cut off by a crash; its sale has no row
            if isinstance(row, dict):
                rows.append(row)
    return rows


@dataclass(frozen=True)
class ReportCorrection:
    """The report effect of one owner decision, prepared and checked before any write."""

    folder: Path | None
    effect: SettlementEffect
    report: ReportState
    original: tuple[str, str] | None
    row_finished_at: datetime | None
    # The earliest time a no-sale may be recorded (Manual correction Q4).
    earliest: datetime

    @classmethod
    def prepare(
        cls,
        source: str | Path,
        operator: str,
        event_id: str,
        payload: Mapping[str, Any],
        decision: Decision,
        *,
        now: datetime | None = None,
    ) -> ReportCorrection:
        """Check the decision against the report and the clock. Writes nothing.

        Raises `CorrectionRefused` with a fixed code when the decision must wait or
        conflicts with a stored one.
        """
        correction = cls.inspect(source, operator, event_id, payload, decision)
        moment = datetime.now(UTC) if now is None else now
        if decision == "no_sale" and moment < correction.earliest:
            raise CorrectionRefused(
                "too_recent",
                "Wait until 60 minutes after the attempt, then check Rekap Penjualan "
                f"again. Earliest: {correction.earliest.isoformat(timespec='seconds')}.",
            )
        return correction

    @classmethod
    def inspect(
        cls,
        source: str | Path,
        operator: str,
        event_id: str,
        payload: Mapping[str, Any],
        decision: Decision,
    ) -> ReportCorrection:
        """`prepare` without the clock, for the owner's review. Writes nothing."""
        started_at = payload.get("started_at")
        started = instant(started_at)
        if started is None or not isinstance(started_at, str):
            raise CorrectionRefused(
                "start_time_missing",
                "This event has no valid start time. Leave it open and review it with "
                "the owner. Never clear it with no sale.",
            )
        effect = SettlementEffect(
            event_id=event_id,
            item_started_at=started_at,
            outcome="not_sold" if decision == "no_sale" else "sold",
            reason=OWNER_NO_SALE if decision == "no_sale" else OWNER_SALE,
            rule_version=OWNER_RULE_VERSION,
        )
        folder = report_folder(source, operator)
        matched: list[dict[str, Any]] = []
        if folder is not None:
            try:
                matched = [
                    row for row in _rows(folder) if row.get("started_at") == started_at
                ]
            except OSError:
                folder = None
        stored = None
        if folder is not None:
            stored = read_effects(folder)
            path = folder / ARTIFACT
            if stored is None and (path.exists() or path.is_symlink()):
                raise CorrectionRefused(
                    "report_unreadable",
                    "The run's settlement file is unreadable. Nothing was changed.",
                )
        existing = stored.records.get(event_id) if stored is not None else None
        if (
            existing is not None
            and existing.effect.outcome in FINAL_OUTCOMES
            and existing.effect.outcome != effect.outcome
        ):
            raise CorrectionRefused(
                "already_settled",
                "Rekap settlement already decided this sale the other way. "
                "Nothing was changed.",
            )
        if stored is not None and any(
            record.effect.item_started_at == started_at and other != event_id
            for other, record in stored.records.items()
        ):
            raise CorrectionRefused(
                "report_row_ambiguous",
                "Another event already corrected the report row of this attempt. "
                "Nothing was changed.",
            )
        report: ReportState
        original = None
        finished = None
        if len(matched) > 1:
            report = "ambiguous"
        elif not matched or matched[0].get("nik") != payload.get("nik"):
            report = "missing"
        else:
            row = matched[0]
            status, label = row.get("status"), row.get("error_label") or ""
            finished = instant(row.get("finished_at"))
            if (status, label) != ("error", SALE_UNCONFIRMED):
                report = "not_unconfirmed"
            else:
                original = ("error", SALE_UNCONFIRMED)
                report = (
                    "already_corrected"
                    if existing is not None
                    and (existing.effect.outcome, existing.effect.reason)
                    == (effect.outcome, effect.reason)
                    else "found"
                )
        earliest = not_before(started, (instant(payload.get("finished_at")), finished))
        return cls(folder, effect, report, original, finished, earliest)

    def apply(self) -> bool:
        """Write the correction; True when it changed the artifact.

        A replay rebuilds the summary block again, because a crash can separate the two
        files. Only a found or already corrected row is written.
        """
        if self.folder is None or self.report not in ("found", "already_corrected"):
            return False
        try:
            return StoppedRunReport(self.folder).apply_settlement(self.effect)
        except SettlementConflictError as exc:
            raise CorrectionRefused(
                "already_settled", "The report already has another decision."
            ) from exc
        except LookupError as exc:
            raise CorrectionRefused(
                "report_row_ambiguous", "The report row changed. Nothing was changed."
            ) from exc


@dataclass
class ManualStep:
    """A `before_dismiss` or `before_confirm` callback that corrects the report first.

    `prepare` reads the open event from the caller's journal, under its writer lease.
    `result` keeps the prepared correction for the caller's audit.
    """

    load: Callable[[str], tuple[str, Mapping[str, Any]]]
    operator: str
    decision: Decision
    then: Callable[[str], None] | None = None
    result: ReportCorrection | None = None
    changed: bool = False

    def __call__(self, event_id: str) -> None:
        source, payload = self.load(event_id)
        self.result = ReportCorrection.prepare(
            source, self.operator, event_id, payload, self.decision
        )
        self.changed = self.result.apply()
        if self.then is not None:
            self.then(event_id)
