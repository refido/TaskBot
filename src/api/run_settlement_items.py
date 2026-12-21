"""Project each report row's effective Rekap settlement outcome for `GET /runs/{id}/items`.

Behind `TASKBOT_REKAP_SETTLEMENT` or `TASKBOT_REKAP_MANUAL_CORRECTION`; with both off the
rows are returned unchanged. The rows keep their original status; four additive fields
carry the effective view. A correction applies only to the row it was recorded for (same
start time, status and label). An unreadable artifact projects every unconfirmed sale as
held.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.shared.rekap_settlement_projection import (
    EffectiveOutcome,
    SettlementRecord,
    corrections_visible,
    effective_outcome,
    read_effects,
)


def project_items(folder: Path, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not corrections_visible():
        return rows
    stored = read_effects(folder)
    records: dict[object, SettlementRecord] = (
        {}
        if stored is None
        else {
            record.effect.item_started_at: record for record in stored.records.values()
        }
    )
    projected: list[dict[str, Any]] = []
    for row in rows:
        status, label = row.get("status"), row.get("error_label") or ""
        if not isinstance(status, str) or not isinstance(label, str):
            projected.append(row)
            continue
        record = records.get(row.get("started_at"))
        if record is not None and (
            record.original_status,
            record.original_error_label,
        ) == (status, label):
            effective = EffectiveOutcome(
                record.effective_status,
                record.effective_error_label,
                record.held,
                record.audit,
            )
        else:
            effective = effective_outcome(status, label, None)
        projected.append(
            {
                **row,
                "effective_status": effective.status,
                "effective_error_label": effective.error_label,
                "rekap_held": effective.held,
                "rekap_audit": effective.audit,
            }
        )
    return projected
