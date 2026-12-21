"""One WIB day's run evidence as aggregates: `GET /v1/run-evidence?day=` (P0).

Replaces the totals the owner copied by hand after each run (December 16 handoff, step 6):
each run's status, cause, outcome split, Rekap fence and settlement facts and Rekap shadow
verdicts, and their sums per operator. It reads the run table and the report files only;
it never contacts the shop. Counts that cannot be read are listed as unreadable and left
out of the sums, never added as zero; each Rekap sum says how many runs it covers. Every
value comes from the run's own operator (its row, `account_outcomes[operator]` and
`operators/<operator>/`), so a report folder shared by several operators is never mixed.
No customer number, name, free text, raw status reason or file name is returned.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

from src.api.run_diagnosis import OUTCOME_KEYS, diagnose
from src.api.run_summary import run_settlement
from src.controllers.context import ControllerContext
from src.controllers.errors import InvalidInputError
from src.controllers.rekap_holds import WIB
from src.database.app_store import run_store
from src.database.app_store.run_store import RunRecord

DAY_LIMIT = 500
FINISHED = frozenset({"completed", "completed_with_errors", "failed", "needs_review"})


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0), tzinfo=WIB)
    return start, start + timedelta(days=1)


@dataclass
class _Operator:
    """One operator's sums. Each Rekap sum names how many runs it covers (`*_runs`)."""

    operator_id: str
    runs: int = 0
    finished_runs: int = 0
    statuses: Counter[str] = field(default_factory=Counter)
    outcomes: Counter[str] = field(default_factory=Counter)
    read: set[str] = field(default_factory=set)
    unreadable: Counter[str] = field(default_factory=Counter)
    rekap_fence_runs: int = 0
    fence: Counter[str] = field(default_factory=Counter)
    settlement_states: Counter[str] = field(default_factory=Counter)
    rekap_shadow_runs: int = 0
    shadow: Counter[str] = field(default_factory=Counter)
    held_runs: int = 0
    held: int = 0

    def add(self, run: RunRecord, diagnosis: dict[str, Any], held: int | None) -> None:
        self.runs += 1
        self.statuses[run.status] += 1
        finished = run.status in FINISHED
        self.finished_runs += finished
        for key in OUTCOME_KEYS:
            value = diagnosis["outcomes"][key]
            if value is not None:
                self.outcomes[key] += value
                self.read.add(key)
            elif finished:
                self.unreadable[key] += 1
        fence = diagnosis["rekap_fence"]
        if fence is not None:
            self.rekap_fence_runs += 1
            for key in ("selection_held", "sale_step_held"):
                self.fence[key] += fence[key] or 0
            self.fence["fence_failed_runs"] += fence["fence_failed"] is True
            self.settlement_states[fence["settlement_state"] or "did_not_run"] += 1
        shadow = diagnosis["rekap_shadow"]
        if shadow is not None and None not in shadow.values():
            self.rekap_shadow_runs += 1
            # update(), not +: a Counter sum drops the zero verdicts.
            self.shadow.update(shadow)
        if held is not None:
            self.held_runs += 1
            self.held += held

    def payload(self) -> dict[str, Any]:
        fenced = self.rekap_fence_runs > 0
        return {
            "operator_id": self.operator_id,
            "runs": self.runs,
            "finished_runs": self.finished_runs,
            "statuses": dict(self.statuses),
            "outcomes": {
                key: self.outcomes[key] if key in self.read else None
                for key in OUTCOME_KEYS
            },
            "unreadable": dict(self.unreadable),
            "rekap_fence_runs": self.rekap_fence_runs,
            **{
                key: self.fence[key] if fenced else None
                for key in ("selection_held", "sale_step_held", "fence_failed_runs")
            },
            "settlement_states": dict(self.settlement_states),
            "rekap_shadow_runs": self.rekap_shadow_runs,
            "rekap_shadow": {key: self.shadow[key] for key in sorted(self.shadow)}
            if self.rekap_shadow_runs
            else None,
            "held_runs": self.held_runs,
            "held": self.held if self.held_runs else None,
        }


def _held(context: ControllerContext, run: RunRecord) -> int | None:
    settlement = run_settlement(context.reports_root, run)
    held = None if settlement is None else settlement.get("held")
    return held if type(held) is int else None


def run_evidence(context: ControllerContext, day: date) -> dict[str, Any]:
    try:
        start, end = day_bounds(day)
    except OverflowError as exc:
        raise InvalidInputError(
            "Enter a WIB day before 9999-12-31.", code="invalid_day"
        ) from exc
    with context.transaction(readonly=True) as cursor:
        runs = run_store.runs_submitted_between(cursor, start, end, limit=DAY_LIMIT + 1)
    partial = len(runs) > DAY_LIMIT
    runs = runs[:DAY_LIMIT]
    operators: dict[str, _Operator] = {}
    statuses: Counter[str] = Counter()
    causes: Counter[str] = Counter()
    items = []
    for run in runs:
        diagnosis = diagnose(context.reports_root, run)
        held = _held(context, run)
        statuses[run.status] += 1
        causes[diagnosis["cause"]] += 1
        operators.setdefault(run.operator_id, _Operator(run.operator_id)).add(
            run, diagnosis, held
        )
        items.append(
            {
                "run_id": run.run_id,
                "operator_id": run.operator_id,
                "status": run.status,
                "diagnosis": diagnosis,
                "held": held,
            }
        )
    return {
        "day": day,
        "runs": len(runs),
        "partial": partial,
        "statuses": dict(statuses),
        "causes": dict(causes),
        "operators": [operators[key].payload() for key in sorted(operators)],
        "items": items,
    }
