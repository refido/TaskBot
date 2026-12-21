"""Read a finished run's totals: `read_run_totals(run_id)`, the first read-only API operation.

**Who may call it.** Only the owner's GUI, on the machine that ran TaskBot (Structure Q7).
It reads the run's files and changes nothing: no file, database row or log is written.

**What it returns.** A `RunTotals` with these fields, and nothing else:

- `run_id`, `status` (`running`, `completed`, `completed_with_errors`, `failed`), `started_at`,
  `ended_at` (`None` while the run is still marked as running) and `finished`.
- `completed`, `skipped`, `failed`: the sums over all operators.
- `operators`: one `OperatorTotals` per operator the run was configured with, in that order:
  `operator_id` (the label such as `operator_01`, never an email), `status`, `completed`,
  `skipped`, `failed`, `requested`, `processed`, `remaining` and `results_found`.

The numbers follow the console's RUN SUMMARY (`main.py`, `_print_run_summary`): an
operator's counts come from the run's account outcome, else from its `summary.json`;
`skipped` adds every `skipped_*` count, and `failed` adds `error` and `failed_puzzle_solve`.

**Privacy rule.** The response holds counts, statuses, times and operator labels only. It
never contains customer numbers (NIK), customer names, emails, PINs, file paths or error
texts, although the files it reads hold some of them.

**Missing and partial runs.**

- An id that is not of the form `YYYYMMDD_HHMMSS_xxxx` raises `ValueError`.
- A run without `run_meta.json` raises `RunNotFoundError`; an unreadable one raises
  `RunNotReadableError`.
- A run still marked `running` (in progress, or stopped before its last write) returns
  `finished=False` with the counts written so far.
- An operator with neither an account outcome nor a readable `summary.json` has
  `results_found=False`, zero counts and `None` for `status`, `requested`, `processed` and
  `remaining`, as the console prints `status=unknown remaining=unknown`.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.shared.report_snapshot import read_report_snapshot

_RUN_ID_PATTERN = re.compile(r"(\d{4})(\d{2})(\d{2})_\d{6}_[0-9a-f]{4}")
_DEFAULT_REPORTS_ROOT = Path(__file__).resolve().parents[2] / "reports"


class RunNotFoundError(LookupError):
    """No run with this id has a `run_meta.json` under the reports folder."""


class RunNotReadableError(ValueError):
    """The run's `run_meta.json` exists but cannot be read as this run's metadata."""


@dataclass(frozen=True, slots=True)
class OperatorTotals:
    """One operator's totals in a run; see the module docstring for each field."""

    operator_id: str
    status: str | None
    completed: int
    skipped: int
    failed: int
    requested: int | None
    processed: int | None
    remaining: int | None
    results_found: bool


@dataclass(frozen=True, slots=True)
class RunTotals:
    """A run's totals; see the module docstring for each field."""

    run_id: str
    status: str
    started_at: str | None
    ended_at: str | None
    finished: bool
    completed: int
    skipped: int
    failed: int
    operators: tuple[OperatorTotals, ...]


def read_run_totals(
    run_id: str,
    *,
    reports_root: Path | None = None,
    live_operator_id: str | None = None,
) -> RunTotals:
    """Return the totals of run `run_id` from the reports folder (default: `<project>/reports`)."""
    run_dir = report_directory(reports_root or _DEFAULT_REPORTS_ROOT, run_id)
    meta_path = run_dir / "run_meta.json"
    if not meta_path.is_file():
        raise RunNotFoundError(f"No finished or running run {run_id} was found.")
    try:
        meta = (
            read_report_snapshot(meta_path, lambda data: data.get("run_id") == run_id)
            if live_operator_id is not None
            else json.loads(meta_path.read_text(encoding="utf-8"))
        )
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RunNotReadableError(
            f"The metadata of run {run_id} cannot be read."
        ) from exc
    if not isinstance(meta, dict) or meta.get("run_id") != run_id:
        raise RunNotReadableError(f"The metadata of run {run_id} cannot be read.")

    outcomes = meta.get("account_outcomes")
    outcomes = outcomes if isinstance(outcomes, dict) else {}
    operators = tuple(
        _operator_totals(
            run_dir,
            str(operator_id),
            outcomes.get(operator_id),
            live=live_operator_id is not None,
        )
        for operator_id in meta.get("operators") or ()
        if live_operator_id is None or operator_id == live_operator_id
    )
    if live_operator_id is not None and not operators:
        raise RunNotReadableError("The operator's report is not ready.")
    status = str(meta.get("status") or "unknown")
    return RunTotals(
        run_id=run_id,
        status=status,
        started_at=_text_or_none(meta.get("started_at")),
        ended_at=_text_or_none(meta.get("ended_at")),
        finished=status != "running",
        completed=sum(operator.completed for operator in operators),
        skipped=sum(operator.skipped for operator in operators),
        failed=sum(operator.failed for operator in operators),
        operators=operators,
    )


def report_directory(root: Path, run_id: str) -> Path:
    match = _RUN_ID_PATTERN.fullmatch(run_id)
    if match is None:
        raise ValueError("A run id has the form YYYYMMDD_HHMMSS_xxxx.")
    year, month, day = match.groups()
    return root / year / month / day / run_id


def _operator_totals(
    run_dir: Path, operator_id: str, outcome: object, *, live: bool = False
) -> OperatorTotals:
    detail: Mapping[str, Any] = outcome if isinstance(outcome, dict) else {}
    path = run_dir / "operators" / operator_id / "summary.json"
    if live:
        summary = None
        if not isinstance(detail.get("counts"), dict):
            try:
                contained = path.resolve().is_relative_to(run_dir.resolve())
            except OSError, RuntimeError:
                contained = False
            if not contained:
                raise RunNotReadableError("The operator's report is not ready.")
            summary = read_report_snapshot(
                path,
                lambda data: (
                    isinstance(data.get("counts"), dict)
                    and data.get("run_id", run_dir.name) == run_dir.name
                    and data.get("operator_id", operator_id) == operator_id
                ),
            )
            if summary is None:
                raise RunNotReadableError("The operator's report is not ready.")
    else:
        summary = _read_summary(path)
    if "counts" in detail and (not live or isinstance(detail["counts"], dict)):
        counts = detail["counts"]
    elif summary is not None:
        counts = summary.get("counts", {})
    else:
        counts = {}
    if not isinstance(counts, dict):
        counts = {}
    return OperatorTotals(
        operator_id=operator_id,
        status=_text_or_none(detail.get("status")),
        completed=int(counts.get("completed", 0) or 0),
        skipped=sum(
            int(count or 0)
            for key, count in counts.items()
            if key.startswith("skipped_")
        ),
        failed=int(counts.get("error", 0) or 0)
        + int(counts.get("failed_puzzle_solve", 0) or 0),
        requested=_count_or_none(detail.get("requested_nik_count")),
        processed=_count_or_none(detail.get("processed_nik_count")),
        remaining=_count_or_none(detail.get("remaining_nik_count")),
        results_found=bool(detail) or summary is not None,
    )


def _read_summary(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except OSError, UnicodeDecodeError, json.JSONDecodeError:
        return None
    return summary if isinstance(summary, dict) else None


def _text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _count_or_none(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None
