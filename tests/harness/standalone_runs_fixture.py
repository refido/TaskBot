"""Synthetic run folders and a fake database seam for the standalone run history tests.

Shared by `tests/unit/test_standalone_runs.py` and
`tests/contract/test_api_standalone_runs.py`. Everything lives in a scratch folder; the real
`reports/` folder is never opened, and the numbers and emails are made-up sentinels.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

from src.controllers import ControllerContext

TODAY = date(2026, 12, 6)
SENTINEL_NUMBER = "9999000000000777"
SENTINEL_EMAIL = "sentinel.person@example.invalid"


def run_id(day: date, suffix: str = "beef", clock: str = "090000") -> str:
    return f"{day:%Y%m%d}_{clock}_{suffix}"


def run_dir(root: Path, name: str) -> Path:
    return root / name[:4] / name[4:6] / name[6:8] / name


def make_run(
    root: Path,
    name: str,
    *,
    status: str = "completed",
    operators: tuple[str, ...] = ("operator_01",),
    outcomes: dict[str, Any] | None = None,
    summaries: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    directory = run_dir(root, name)
    directory.mkdir(parents=True)
    meta: dict[str, Any] = {
        "run_id": name,
        "started_at": "2026-12-06T09:00:00+07:00",
        "ended_at": None if status == "running" else "2026-12-06T09:30:00+07:00",
        "status": status,
        "operators": list(operators),
        "account_outcomes": outcomes
        if outcomes is not None
        else {
            operator: {
                "status": "completed",
                "requested_nik_count": 5,
                "processed_nik_count": 5,
                "remaining_nik_count": 0,
                "counts": {
                    "completed": 3,
                    "error": 1,
                    "failed_puzzle_solve": 1,
                    "skipped_max_kuota": 2,
                },
            }
            for operator in operators
        },
    }
    meta.update(extra or {})
    (directory / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    for operator, summary in (summaries or {}).items():
        folder = directory / "operators" / operator
        folder.mkdir(parents=True)
        (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
    return directory


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        digest.update(str(path.relative_to(root)).encode())
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def make_junction(link: Path, target: Path) -> bool:
    """A Windows directory junction made with `mklink /J`; False if unavailable."""
    if sys.platform != "win32":
        return False
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        check=False,
    )
    return result.returncode == 0 and link.exists()


def make_symlink(link: Path, target: Path) -> bool:
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError, NotImplementedError:
        return False
    return True


class FakeCursor:
    def __init__(self, linked: set[str], log: list[tuple[str, Any]]) -> None:
        self.linked = linked
        self.log = log
        self.rows: list[tuple[str]] = []

    def execute(self, sql: str, params: Any = None) -> None:
        self.log.append((sql, params))
        names = set(params[0]) if params else set()
        self.rows = [(name,) for name in sorted(names & self.linked)]

    def fetchall(self) -> list[tuple[str]]:
        return self.rows


class FakeDatabase:
    def __init__(self, linked: set[str] | None = None) -> None:
        self.linked = linked or set()
        self.log: list[tuple[str, Any]] = []
        self.readonly: list[bool] = []

    @contextmanager
    def transaction(self, *, readonly: bool = False) -> Iterator[FakeCursor]:
        self.readonly.append(readonly)
        yield FakeCursor(self.linked, self.log)


def context_for(root: Path, linked: set[str] | None = None) -> ControllerContext:
    return ControllerContext(
        database=FakeDatabase(linked),  # type: ignore[arg-type]  # a stand-in with the same transaction() seam
        reports_root=root,
    )


def planted_run(root: Path) -> tuple[str, Path]:
    name = run_id(TODAY)
    directory = make_run(
        root,
        name,
        operators=("operator_01", f"{SENTINEL_EMAIL}"),
        outcomes={
            "operator_01": {
                "status": "completed",
                "status_reason": f"failed for {SENTINEL_NUMBER}",
                "counts": {"completed": 1},
            },
            SENTINEL_EMAIL: {"status": "completed", "counts": {"completed": 2}},
        },
        summaries={
            "operator_01": {
                "counts": {"completed": 1},
                "nik_lists": {"successful": [SENTINEL_NUMBER]},
                "status_reason": SENTINEL_EMAIL,
            }
        },
        extra={
            "status_reason": f"{SENTINEL_NUMBER} {SENTINEL_EMAIL}",
            "operator_summaries": {"x": {"note": SENTINEL_NUMBER}},
        },
    )
    return name, directory
