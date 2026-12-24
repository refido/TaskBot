"""The Rekap check settings one run really had: written by the run, read for display (P4).

`write_run_policy` keeps the check's status and its seven limits in `rekap-policy.json` in
the operator's report folder when the account starts. `read_run_policy` gives them back
with `limits_used`, which the check itself leaves in `rekap-shadow.json` when it ends. Both
files are written once, so no reader can hold up a rewrite.

The reader never looks at the environment of its own process: an API that was restarted
with other settings still shows what the run had. No record means that nothing is known,
never that the check was off. A run writes none while the check and Rekap settlement are
both off, because its report files stay as they were before this record existed.

**Privacy.** Only a fixed status and the seven small numbers leave this module. A record
that is not exactly in the written shape, that belongs to another run or that a link brings
in from elsewhere is dropped whole. Any other key in the file is ignored.

It lives in `shared` because the sale workflow writes it and may not import the API.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, TypedDict, get_args

from src.shared.report_snapshot import SnapshotTooLargeError, read_report_snapshot

# `on`: the check runs after the last customer. `invalid_limits`: switched on, but a limit
# is not valid, so the check refuses to read. `not_started`: switched on, but the check
# could not start and the run sells without it. `off`: switched off.
PolicyStatus = Literal["on", "invalid_limits", "not_started", "off"]
STATUSES: tuple[PolicyStatus, ...] = get_args(PolicyStatus)
# The fields of `rekap_shadow.Settings`; `TASKBOT_REKAP_<NAME>` sets each one.
LIMIT_NAMES = (
    "seconds",
    "requests",
    "interval_ms",
    "rereads",
    "reread_seconds",
    "skew",
    "window_seconds",
)
# Far above every allowed limit and far below any customer number or receipt ID.
_MAX_LIMIT = 99_999
_FILE = "rekap-policy.json"
_CHECK_FILE = "rekap-shadow.json"


class RekapPolicy(TypedDict):
    status: PolicyStatus
    # The seven limits of an `on` check, otherwise None.
    limits: dict[str, int] | None
    # True when the check started to read with them, False when it ended before that, None
    # while that is not known: the run is not finished, or it was cut short.
    limits_used: bool | None


def write_run_policy(
    folder: Path,
    *,
    run_id: str,
    operator_id: str,
    status: PolicyStatus,
    limits: Mapping[str, int] | None,
) -> None:
    """Write the record in one step, so a reader sees all of it or nothing."""
    record = {
        "run_id": run_id,
        "operator_id": operator_id,
        "status": status,
        "limits": None if limits is None else dict(limits),
    }
    pending: Path | None = None
    try:
        with NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=folder,
            prefix=".rekap-policy-",
            delete=False,
        ) as stream:
            pending = Path(stream.name)
            json.dump(record, stream, indent=2)
            stream.write("\n")
        pending.replace(folder / _FILE)
    finally:
        if pending is not None:
            with suppress(OSError):
                pending.unlink(missing_ok=True)


def read_run_policy(
    folder: Path, *, run_id: str, operator_id: str
) -> RekapPolicy | None:
    """This run's record, or None when it has none that can be trusted."""
    record = _read(folder, _FILE)
    if (
        record is None
        or record.get("run_id") != run_id
        or record.get("operator_id") != operator_id
    ):
        return None
    status = next((known for known in STATUSES if known == record.get("status")), None)
    if status is None:
        return None
    if status != "on":
        # A run writes no limits beside these statuses.
        if record.get("limits") is not None:
            return None
        return {"status": status, "limits": None, "limits_used": None}
    limits = _limits(record.get("limits"))
    if limits is None:
        return None
    check = _read(folder, _CHECK_FILE)
    used = None if check is None else check.get("limits_used")
    return {
        "status": status,
        "limits": limits,
        "limits_used": used if isinstance(used, bool) else None,
    }


def _limits(value: object) -> dict[str, int] | None:
    if not isinstance(value, dict) or value.keys() != set(LIMIT_NAMES):
        return None
    if not all(
        type(limit) is int and 0 <= limit <= _MAX_LIMIT for limit in value.values()
    ):
        return None
    return {name: value[name] for name in LIMIT_NAMES}


def _read(folder: Path, name: str) -> dict[str, Any] | None:
    """A report file of this folder itself; a link that leads elsewhere is not read."""
    path = folder / name
    try:
        if not path.is_file() or path.resolve().parent != folder.resolve():
            return None
        return read_report_snapshot(path, lambda _: True)
    except OSError, RuntimeError, SnapshotTooLargeError:
        return None
