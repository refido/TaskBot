"""Correct the report of a run whose reporter is gone.

Moved unchanged from `src.controllers.rekap_recovery` (which re-exports it), so the quota
recovery command and the recovery worker can correct a stopped run's report without the
controller layer (manual correction plan, re-baseline RB5).
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from src.shared.rekap_settlement_projection import (
    SettlementEffect,
    read_effects,
    record_effect,
    settlement_block,
)
from src.shared.report_snapshot import read_report_snapshot
from src.shared.transaction_outcome import SALE_UNCONFIRMED


class StoppedRunReport:
    """Correct the report of a run whose reporter is gone (`ReportCorrector`).

    The rows stay as they were. The correction goes to `rekap-settlement.json`, and the
    block that the live reporter would have written replaces the one in `summary.json`.
    """

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def apply_settlement(self, effect: SettlementEffect) -> bool:
        rows = [
            row
            for row in self._rows()
            if row.get("started_at") == effect.item_started_at
        ]
        if len(rows) != 1:
            raise LookupError("The settled event has no unique report row")
        changed = record_effect(
            self._folder, effect, str(rows[0]["status"]), str(rows[0]["error_label"])
        )
        # Also on a replay: a crash can separate the correction from the summary.
        self._publish_summary()
        return changed

    def _rows(self) -> list[dict[str, Any]]:
        rows = []
        with (self._folder / "items.jsonl").open("rb") as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue  # a line cut off by a crash; its sale has no row
                if isinstance(row, dict):
                    rows.append(row)
        return rows

    def _publish_summary(self) -> None:
        path = self._folder / "summary.json"
        if not path.is_file():
            return  # the run died before its first summary
        summary = read_report_snapshot(
            path, lambda data: isinstance(data.get("counts"), dict)
        )
        stored = read_effects(self._folder)
        if summary is None or stored is None:
            raise RuntimeError("The run summary is unreadable")
        unconfirmed = sum(
            row.get("status") == "error" and row.get("error_label") == SALE_UNCONFIRMED
            for row in self._rows()
        )
        summary["rekap_settlement"] = settlement_block(
            summary["counts"], unconfirmed, stored
        )
        temporary = path.with_name(f".summary.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as stream:
                json.dump(summary, stream, indent=2, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
