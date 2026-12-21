"""Standalone run history (parity P12, G02): runs started with `main.py`, read-only.

**What it shows.** The run folders of the API's own `reports_root` (the repository's
`reports/`, where `main.py` of the same checkout writes) that are not linked to a run the API
queued. Each folder is shown as counts, statuses, times and operator labels only, through
`read_run_totals`. A `main.py` run from another checkout is not shown. Nothing here writes,
moves or deletes a file: report folders are the owner's files, so TaskBot deletes none.

**Bounds.** Only `<root>/YYYY/MM/DD/<YYYYMMDD_HHMMSS_xxxx>` folders whose date falls in the
last `days` calendar days (today included, at most 92) are looked at, and at most 1,000 of
them per request (`truncated` says more existed). No symbolic link, junction or other
reparse point is followed: every level is checked with `lstat`, and every resolved path must
stay under the resolved root. A `run_meta.json` above 64 KiB, more than 64 operator labels or a
duplicate label, a summary above 8 MiB, or a folder that cannot be read is listed with the status `unreadable` and no counts.

**Privacy.** Status values, times and operator labels pass an allow-list; every other text of
the files is dropped, so a customer number, name, email, path or `status_reason` in them never
reaches a response. A label that is not an operator id is shown as `operator_<n>`.

**Linkage.** One read-only query on `taskbot_app.run.report_run_id` for the examined names
decides which folders belong to a managed run; those keep their own routes.
"""

from __future__ import annotations

import json
import os
import re
import stat
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from src.api.run_totals import (
    OperatorTotals,
    RunNotFoundError,
    RunNotReadableError,
    RunTotals,
    read_run_totals,
)
from src.controllers import ControllerContext, InvalidInputError, NotFoundError
from src.controllers.errors import ConflictError
from src.controllers.operators import OPERATOR_ID_PATTERN

# `read_run_totals` is listed because tests replace `standalone_runs.read_run_totals` to
# plant a label swap between the check and the read (the strict list has no implicit
# re-exports).
__all__ = [
    "DEFAULT_DAYS",
    "FILTER_STATUSES",
    "FOLDER_CAP",
    "MAX_DAYS",
    "MAX_LABELS",
    "META_LIMIT",
    "STATUSES",
    "SUMMARY_LIMIT",
    "SWITCH",
    "UNREADABLE",
    "Folder",
    "Scan",
    "StandaloneList",
    "StandaloneRun",
    "get_run",
    "linked_ids",
    "list_runs",
    "read_folder",
    "read_run_totals",
    "scan_folders",
    "switch_enabled",
]

SWITCH = "TASKBOT_API_STANDALONE_RUNS"
DEFAULT_DAYS = 7
MAX_DAYS = 92
FOLDER_CAP = 1000
META_LIMIT = 64 * 1024
MAX_LABELS = 64
SUMMARY_LIMIT = 8 * 1024 * 1024
COUNT_LIMIT = 1_000_000_000

STATUSES = ("running", "completed", "completed_with_errors", "failed", "unknown")
UNREADABLE = "unreadable"
FILTER_STATUSES = (*STATUSES, UNREADABLE)
_OPERATOR_STATUSES = frozenset(
    {
        "running",
        "completed",
        "completed_with_errors",
        "failed",
        "needs_review",
        "cancelled",
    }
)
_RUN_NAME = re.compile(r"(\d{8})_\d{6}_[0-9a-f]{4}")
# What may appear in a path segment built from a label; anything else is never joined.
_SAFE_LABEL = re.compile(r"[^\\/:*?\"<>|\x00-\x1f]{1,64}")
_LINKED_SQL = (
    "SELECT report_run_id FROM taskbot_app.run WHERE report_run_id = ANY(%s::text[])"
)


@dataclass(frozen=True, slots=True)
class Folder:
    run_id: str
    path: Path


@dataclass(frozen=True, slots=True)
class Scan:
    folders: tuple[Folder, ...]
    examined: int
    truncated: bool


@dataclass(frozen=True, slots=True)
class StandaloneRun:
    """One folder as the API shows it; `totals` is `None` when it is unreadable."""

    report_run_id: str
    status: str
    started_at: str | None
    ended_at: str | None
    finished: bool
    operators: tuple[str, ...]
    completed: int | None
    skipped: int | None
    failed: int | None
    totals: RunTotals | None


@dataclass(frozen=True, slots=True)
class StandaloneList:
    window_days: int
    folders_examined: int
    truncated: bool
    total: int
    rows: tuple[StandaloneRun, ...]


def switch_enabled(source: Mapping[str, str]) -> bool:
    """`TASKBOT_API_STANDALONE_RUNS`: 0 (default), 1, TRUE or FALSE; read once at start-up."""
    value = source.get(SWITCH, "").strip().casefold() or "0"
    if value not in {"0", "1", "true", "false"}:
        raise ValueError(f"{SWITCH} must be 1, 0, TRUE or FALSE.")
    return value in {"1", "true"}


# --- Links and plain files ---------------------------------------------------------------


def _is_link(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    return stat.S_ISLNK(info.st_mode) or bool(
        attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _plain_dir(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and not _is_link(info)


def _plain_file_size(path: Path) -> int | None:
    """The size of a regular, non-link file, or `None`."""
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode) or _is_link(info):
        return None
    return info.st_size


def _day_folder(root: Path, name: str) -> Path | None:
    """`<root>/YYYY/MM/DD` for a run name when each level is a plain directory."""
    current = root
    for part in (name[:4], name[4:6], name[6:8]):
        current = current / part
        if not _plain_dir(current):
            return None
    return current


# --- Scan --------------------------------------------------------------------------------


def scan_folders(root: Path, *, days: int, today: date, cap: int = FOLDER_CAP) -> Scan:
    """The run folders of the last `days` days, newest first, at most `cap` of them."""
    found: list[Folder] = []
    truncated = False
    for offset in range(days):
        day = today - timedelta(days=offset)
        stamp = f"{day:%Y%m%d}"
        day_folder = _day_folder(root, stamp)
        if day_folder is None:
            continue
        names = _run_names(day_folder, stamp, cap + 1)
        room = cap - len(found)
        if len(names) > room:
            truncated = True
        found.extend(Folder(name, day_folder / name) for name in names[:room])
        if truncated:
            break
    return Scan(tuple(found), len(found), truncated)


def _run_names(day_folder: Path, stamp: str, limit: int) -> list[str]:
    names: list[str] = []
    try:
        with os.scandir(day_folder) as entries:
            for entry in entries:
                match = _RUN_NAME.fullmatch(entry.name)
                if match is None or match.group(1) != stamp:
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISDIR(info.st_mode) and not _is_link(info):
                    names.append(entry.name)
                    if len(names) >= limit:
                        break
    except OSError:
        return []
    return sorted(names, reverse=True)


# --- One folder --------------------------------------------------------------------------


def read_folder(root: Path, folder: Folder) -> StandaloneRun:
    """The folder's allow-listed totals, or an `unreadable` row with no counts."""
    try:
        totals = _read_totals(root, folder)
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        OverflowError,
        RecursionError,
        RunNotFoundError,
        RunNotReadableError,
    ):
        totals = None
    if totals is None:
        return StandaloneRun(
            folder.run_id, UNREADABLE, None, None, False, (), None, None, None, None
        )
    return StandaloneRun(
        report_run_id=folder.run_id,
        status=totals.status,
        started_at=totals.started_at,
        ended_at=totals.ended_at,
        finished=totals.finished,
        operators=tuple(operator.operator_id for operator in totals.operators),
        completed=totals.completed,
        skipped=totals.skipped,
        failed=totals.failed,
        totals=totals,
    )


def _read_totals(root: Path, folder: Folder) -> RunTotals | None:
    directory = folder.path
    if not directory.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
        return None
    meta_path = directory / "run_meta.json"
    size = _plain_file_size(meta_path)
    if size is None or size > META_LIMIT:
        return None
    # The file is read once here; `read_run_totals` reads it again, so its labels are
    # compared with these afterwards and a folder whose file changed in between is refused.
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if not isinstance(meta, dict) or meta.get("run_id") != folder.run_id:
        return None
    labels = meta.get("operators") or []
    if (
        not isinstance(labels, list)
        or len(labels) > MAX_LABELS
        or len(set(map(str, labels))) != len(labels)
        or not all(
            isinstance(label, str)
            and _SAFE_LABEL.fullmatch(label)
            and ".." not in label
            for label in labels
        )
    ):
        return None
    if not _operator_files_are_plain(directory, labels):
        return None
    totals = read_run_totals(folder.run_id, reports_root=root)
    if [operator.operator_id for operator in totals.operators] != labels:
        return None
    return _allow_listed(totals)


def _operator_files_are_plain(directory: Path, labels: Sequence[str]) -> bool:
    operators = directory / "operators"
    if not labels or not operators.exists() and not operators.is_symlink():
        return True
    if not _plain_dir(operators):
        return False
    for label in labels:
        operator = operators / label
        if operator.exists() or operator.is_symlink():
            if not _plain_dir(operator):
                return False
            summary = operator / "summary.json"
            if summary.exists() or summary.is_symlink():
                size = _plain_file_size(summary)
                if size is None or size > SUMMARY_LIMIT:
                    return False
    return True


def _allow_listed(totals: RunTotals) -> RunTotals:
    operators = tuple(
        OperatorTotals(
            operator_id=(
                operator.operator_id
                if OPERATOR_ID_PATTERN.fullmatch(operator.operator_id)
                else f"(hidden label {index})"
            ),
            status=operator.status if operator.status in _OPERATOR_STATUSES else None,
            completed=_count(operator.completed),
            skipped=_count(operator.skipped),
            failed=_count(operator.failed),
            requested=_optional_count(operator.requested),
            processed=_optional_count(operator.processed),
            remaining=_optional_count(operator.remaining),
            results_found=operator.results_found,
        )
        for index, operator in enumerate(totals.operators, start=1)
    )
    status = totals.status if totals.status in STATUSES else "unknown"
    return RunTotals(
        run_id=totals.run_id,
        status=status,
        started_at=_timestamp(totals.started_at),
        ended_at=_timestamp(totals.ended_at),
        finished=status != "running",
        completed=sum(operator.completed for operator in operators),
        skipped=sum(operator.skipped for operator in operators),
        failed=sum(operator.failed for operator in operators),
        operators=operators,
    )


def _count(value: int) -> int:
    return max(0, min(value, COUNT_LIMIT))


def _optional_count(value: int | None) -> int | None:
    return None if value is None else _count(value)


def _timestamp(value: str | None) -> str | None:
    if value is None or len(value) > 40:
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return None
    return value


# --- Listing and detail ------------------------------------------------------------------


def linked_ids(context: ControllerContext, names: Sequence[str]) -> set[str]:
    """Which of these report run names belong to a run the API queued (one query)."""
    if not names:
        return set()
    with context.transaction(readonly=True) as cursor:
        cursor.execute(_LINKED_SQL, (list(names),))
        return {str(row[0]) for row in cursor.fetchall()}


def list_runs(
    context: ControllerContext,
    *,
    days: int,
    status: str | None,
    limit: int,
    offset: int,
    today: date | None = None,
) -> StandaloneList:
    """Unlinked run folders of the window, newest first, one page of them."""
    if not 1 <= days <= MAX_DAYS or status not in {None, *FILTER_STATUSES}:
        raise InvalidInputError("The window or status filter is not allowed.")
    root = context.reports_root
    scan = scan_folders(root, days=days, today=today or date.today())
    linked = linked_ids(context, [folder.run_id for folder in scan.folders])
    unlinked = [folder for folder in scan.folders if folder.run_id not in linked]
    if status is None:
        total = len(unlinked)
        rows = [
            read_folder(root, folder) for folder in unlinked[offset : offset + limit]
        ]
    else:
        matching = [
            row
            for row in (read_folder(root, folder) for folder in unlinked)
            if row.status == status
        ]
        total = len(matching)
        rows = matching[offset : offset + limit]
    return StandaloneList(days, scan.examined, scan.truncated, total, tuple(rows))


def get_run(
    context: ControllerContext, report_run_id: str, *, today: date | None = None
) -> RunTotals:
    """One unlinked folder's totals; `NotFoundError` for anything else in or out of reach."""
    missing = NotFoundError(
        "No standalone run has this id in the window.", code="run_not_found"
    )
    match = _RUN_NAME.fullmatch(report_run_id)
    if match is None:
        raise missing
    earliest = (today or date.today()) - timedelta(days=MAX_DAYS - 1)
    folder_date = datetime.strptime(match.group(1), "%Y%m%d").date()
    if not earliest <= folder_date <= (today or date.today()):
        raise missing
    root = context.reports_root
    day_folder = _day_folder(root, report_run_id)
    if day_folder is None or not _plain_dir(day_folder / report_run_id):
        raise missing
    if report_run_id in linked_ids(context, [report_run_id]):
        raise missing
    row = read_folder(root, Folder(report_run_id, day_folder / report_run_id))
    if row.totals is None:
        raise ConflictError(
            "The standalone run's report cannot be read.", code="report_unreadable"
        )
    return row.totals
