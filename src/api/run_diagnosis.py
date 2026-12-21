"""Explain why a run ended as it did, in fixed codes and aggregate counts (P0).

`diagnose(root, run)` builds the run detail's `diagnosis` block. It changes nothing and
keeps `status` and `status_reason` as they are; it only reads them, the run's stored
status counts, the report folder's `run_meta.json`, the operator's `summary.json` and the
Rekap shadow artifact. A value that cannot be read is None, never 0, so "unavailable" is
never shown as "none happened".

**Privacy rule.** Only fixed codes, an exception class name and counts leave this module:
no customer number, name, email, path or free error text.

Codes (`cause`):

- Not finished: `queued`, `running`.
- `cancelled`, `database_queue_disabled` (cancelled because the queue was switched off).
- `completed`: `all_completed`, `nothing_to_process`.
- `completed_with_errors`: `stopped_by_owner`, `dashboard_unusable`, or
  `customer_outcomes` (some customers were not completed; see `factors`).
- `failed`: `worker_error` (the worker process raised; `error_type` names it),
  `rekap_fence_failed` (the Rekap holds could not be read), `account_failed` (the
  account stopped, e.g. at login).
- `needs_review`: `preparation_failed` (nothing ran; `error_type` names it),
  `worker_stopped` (the worker stopped during the run), `previous_quota_recovered`,
  `sale_unconfirmed`, `review_required` (another reason).

`factors` lists, in this order, what kept a finished run from `completed`:
`transaction_errors`, `sale_unconfirmed`, `customers_skipped`, `out_of_stock`,
`queue_remaining`, `rekap_held`, `rekap_fence_failed`, and `outcomes_unavailable` when
the counts cannot be read.
"""

from __future__ import annotations

import re
from os import getenv
from pathlib import Path
from typing import Any

from src.api.run_totals import report_directory
from src.database.app_store.run_store import RunRecord
from src.shared.rekap_shadow_summary import VERDICTS
from src.shared.report_snapshot import SnapshotTooLargeError, read_report_snapshot
from src.shared.transaction_outcome import (
    DASHBOARD_UNUSABLE,
    SALE_UNCONFIRMED,
    STOPPED_BY_OWNER,
)

_ERROR_TYPE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,99}")
_OPERATOR = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,63}")
_FINAL = frozenset({"completed", "completed_with_errors", "failed", "needs_review"})
_SETTLEMENT_STATES = frozenset(
    {
        "nothing_held",
        "policy_unapproved",
        "read_failed",
        "settled",
        "apply_failed",
        "failed",
    }
)
OUTCOME_KEYS = (
    "requested",
    "processed",
    "remaining",
    "completed",
    "transaction_errors",
    "customers_skipped",
    "out_of_stock",
    "unconfirmed",
)


def _count(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _reason_parts(reason: str | None) -> tuple[str, str | None]:
    """Split `prefix:ErrorName`; an invalid name is dropped, never echoed."""
    if reason is None:
        return "", None
    prefix, _, name = reason.partition(":")
    return prefix, name if _ERROR_TYPE.fullmatch(name) else None


def _cause(run: RunRecord, fence: dict[str, Any] | None) -> tuple[str, str | None]:
    prefix, error_type = _reason_parts(run.status_reason)
    status = run.status
    if status in {"queued", "running"}:
        return status, None
    if status == "cancelled":
        return (
            "database_queue_disabled"
            if run.status_reason == "database_queue_disabled"
            else "cancelled"
        ), None
    if status == "completed":
        return (
            "nothing_to_process"
            if run.status_reason == "nothing_to_process"
            else "all_completed"
        ), None
    if status == "completed_with_errors":
        if run.status_reason in (STOPPED_BY_OWNER, DASHBOARD_UNUSABLE):
            return str(run.status_reason), None
        return "customer_outcomes", None
    if status == "failed":
        if prefix == "worker_error":
            return "worker_error", error_type
        if fence is not None and fence.get("fence_failed") is True:
            return "rekap_fence_failed", None
        return "account_failed", None
    if prefix == "preparation_failed":
        return "preparation_failed", error_type
    return {
        "worker_stopped_during_run": "worker_stopped",
        "previous_quota_recovered": "previous_quota_recovered",
        SALE_UNCONFIRMED: "sale_unconfirmed",
    }.get(run.status_reason or "", "review_required"), None


def _folder(root: Path, run: RunRecord) -> Path | None:
    if run.report_run_id is None or not _OPERATOR.fullmatch(run.operator_id):
        return None
    try:
        folder = report_directory(root, run.report_run_id)
        if not folder.resolve().is_relative_to(root.resolve()):
            return None
    except ValueError, OSError, RuntimeError:
        return None
    return folder


def _read(folder: Path, path: Path, accept: Any) -> dict[str, Any] | None:
    """A report file inside the run's folder; a link that leads elsewhere is not read."""
    try:
        if not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
            return None
        return read_report_snapshot(path, accept)
    except OSError, RuntimeError, SnapshotTooLargeError:
        return None


def _account_outcome(folder: Path, run: RunRecord) -> dict[str, Any] | None:
    meta = _read(
        folder,
        folder / "run_meta.json",
        lambda data: data.get("run_id") == run.report_run_id,
    )
    outcomes = None if meta is None else meta.get("account_outcomes")
    outcome = outcomes.get(run.operator_id) if isinstance(outcomes, dict) else None
    return outcome if isinstance(outcome, dict) else None


def _unconfirmed(folder: Path, run: RunRecord) -> int | None:
    summary = _read(
        folder,
        folder / "operators" / run.operator_id / "summary.json",
        lambda data: (
            data.get("run_id", run.report_run_id) == run.report_run_id
            and isinstance(data.get("analytics"), dict)
        ),
    )
    if summary is None:
        return None
    errors = summary["analytics"].get("error_analysis")
    labels = errors.get("error_labels") if isinstance(errors, dict) else None
    if not isinstance(labels, dict):
        return None
    return _count(labels.get(SALE_UNCONFIRMED, 0))


def _fence(outcome: dict[str, Any] | None) -> dict[str, Any] | None:
    """The account's Rekap facts, or None when absent or not exactly the written shape.

    A malformed block is dropped whole, never repaired with zeros.
    """
    block = None if outcome is None else outcome.get("rekap_fence")
    if not isinstance(block, dict):
        return None
    selection, sale_step = block.get("selection_held"), block.get("sale_step_held")
    failed, state = block.get("fence_failed"), block.get("settlement_state")
    if (
        _count(selection) is None
        or _count(sale_step) is None
        or not isinstance(failed, bool)
        or not (
            state is None or (isinstance(state, str) and state in _SETTLEMENT_STATES)
        )
    ):
        return None
    return {
        "selection_held": selection,
        "sale_step_held": sale_step,
        "fence_failed": failed,
        "settlement_state": state,
    }


def _status_counts(
    run: RunRecord, outcome: dict[str, Any] | None
) -> dict[str, int] | None:
    """The run's status counts; None when absent or when any count is malformed.

    A status missing from a valid map is 0 (the maps are sparse). A present value that is
    not a non-negative integer makes the whole map unreadable instead of a fabricated 0.
    """
    counts = run.counts if isinstance(run.counts, dict) else None
    if counts is None or "total" not in counts:
        # Before the database row has its counts, the report's own are the same counts.
        stored = None if outcome is None else outcome.get("counts")
        counts = stored if isinstance(stored, dict) else None
    if counts is None:
        return None
    statuses = {key: value for key, value in counts.items() if key != "review"}
    if "total" not in statuses or any(_count(v) is None for v in statuses.values()):
        return None
    return statuses


def _outcomes(
    run: RunRecord, outcome: dict[str, Any] | None, unconfirmed: int | None
) -> dict[str, int | None]:
    counts = _status_counts(run, outcome)

    def status(*names: str) -> int | None:
        return None if counts is None else sum(counts.get(name, 0) for name in names)

    skipped = (
        None
        if counts is None
        else sum(
            value
            for key, value in counts.items()
            if key.startswith("skipped_") and key != "skipped_out_of_stock"
        )
    )
    detail = outcome or {}
    return {
        "requested": _count(detail.get("requested_nik_count")),
        "processed": _count(detail.get("processed_nik_count")),
        "remaining": _count(detail.get("remaining_nik_count")),
        "completed": status("completed"),
        "transaction_errors": status("error", "failed_puzzle_solve"),
        "customers_skipped": skipped,
        "out_of_stock": status("skipped_out_of_stock"),
        "unconfirmed": unconfirmed,
    }


def _factors(
    run: RunRecord,
    outcomes: dict[str, int | None],
    fence: dict[str, Any] | None,
) -> list[str]:
    if run.status not in _FINAL:
        return []
    factors = [
        code
        for code, key in (
            ("transaction_errors", "transaction_errors"),
            ("sale_unconfirmed", "unconfirmed"),
            ("customers_skipped", "customers_skipped"),
            ("out_of_stock", "out_of_stock"),
            ("queue_remaining", "remaining"),
        )
        if (outcomes[key] or 0) > 0
    ]
    if fence is not None:
        held = (fence["selection_held"] or 0) + (fence["sale_step_held"] or 0)
        if held:
            factors.append("rekap_held")
        if fence["fence_failed"]:
            factors.append("rekap_fence_failed")
    if outcomes["completed"] is None and run.report_run_id is not None:
        factors.append("outcomes_unavailable")
    return factors


def diagnose(root: Path, run: RunRecord) -> dict[str, Any]:
    """The run's `diagnosis` block; reads files only for a finished, linked run."""
    folder = _folder(root, run) if run.status in _FINAL else None
    outcome = None if folder is None else _account_outcome(folder, run)
    fence = _fence(outcome)
    unconfirmed = None if folder is None else _unconfirmed(folder, run)
    shadow = None if folder is None else _shadow(folder, run.operator_id)
    cause, error_type = _cause(run, fence)
    outcomes = (
        _outcomes(run, outcome, unconfirmed)
        if run.status in _FINAL
        else dict.fromkeys(OUTCOME_KEYS)
    )
    return {
        "cause": cause,
        "error_type": error_type,
        "factors": _factors(run, outcomes, fence),
        "outcomes": outcomes,
        "rekap_fence": fence,
        "rekap_shadow": shadow,
    }


def _shadow(folder: Path, operator_id: str) -> dict[str, int | None] | None:
    """The shadow verdict counts; a missing or malformed verdict is None, never 0.

    The shared summary projection turns a bad count into 0, so the artifact's own counts
    are checked here. The switch check matches `rekap_shadow_summary.read_shadow_summary`.
    """
    if getenv("TASKBOT_REKAP_SHADOW", "0").strip() != "1":
        return None
    operator = folder / "operators" / operator_id
    try:
        if not operator.resolve().is_relative_to(folder.resolve()):
            return None
    except OSError, RuntimeError:
        return None
    artifact = _read(
        folder,
        operator / "rekap-shadow.json",
        lambda data: isinstance(data.get("counts"), dict),
    )
    if artifact is None:
        return None
    counts = artifact["counts"]
    return {verdict: _count(counts.get(verdict)) for verdict in VERDICTS}
