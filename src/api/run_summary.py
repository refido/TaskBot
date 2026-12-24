"""Project an operator's existing report snapshot into the public run summary."""

import re
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime
from math import isfinite
from pathlib import Path
from typing import Any

from src.api.rekap_shadow_summary import read_shadow_summary
from src.api.run_totals import report_directory
from src.controllers import ConflictError, ControllerContext, NotFoundError
from src.controllers.batches import display_customer_number
from src.controllers.operators import OPERATOR_ID_PATTERN
from src.database.app_store import settings_store
from src.database.app_store.run_store import RunRecord
from src.reporting.run_summaries import classification as reasons
from src.shared.privacy import sanitize_text
from src.shared.rekap_policy import read_run_policy
from src.shared.rekap_settlement_projection import (
    NO_SALE_STATUS,
    read_settlement_summary,
    settlement_enabled,
)
from src.shared.report_snapshot import SnapshotTooLargeError, read_report_snapshot
from src.shared.transaction_outcome import DASHBOARD_UNUSABLE, SALE_UNCONFIRMED

_CUSTOMER = re.compile(r"[0-9]{6}(?:[0-9]{4}|\*{4}|x{4})[0-9]{6}")
_MAIN_METRICS = (
    "total_niks completed skipped failed customer_updates consent_encounters retries"
)
_ANALYTICS_METRICS = {
    "summary": (
        "total_transactions completed failed failed_puzzle_solve skipped unregistered "
        "success_rate_percent failed_rate_percent failed_puzzle_solve_rate_percent "
        "skip_rate_percent unregistered_rate_percent"
    ),
    "performance": (
        "total_runtime_seconds total_runtime_minutes throughput_per_minute "
        "avg_duration_seconds min_duration_seconds max_duration_seconds "
        "avg_completed_duration_seconds"
    ),
    "puzzle_metrics": (
        "total_puzzles puzzles_solved puzzles_failed puzzle_success_rate_percent "
        "puzzle_failure_rate_percent avg_attempts total_attempts retried_puzzles "
        "total_retries avg_solved_duration_seconds avg_failed_duration_seconds"
    ),
}
_SKIP_TYPES = {
    "not_registered": "not_registered",
    "nik_parsing_failed": "nik_parsing_failed",
    "cannot_transact": "cannot_transact",
    "fraud": "fraud",
    "nik_mismatch": "nik_mismatch",
    "quota": "quota",
    "max_kuota": "max_kuota",
    "out_of_stock": "out_of_stock",
    "registration_request_limited": "registration_request_limited",
    "need updated customer data": "customer_update_required",
    "nik is not yet 17 years old": "under_17",
    "the registered customer's nik is invalid": "invalid_registered_nik",
    "customers cannot transact at this base": "cannot_transact_at_base",
    (
        "the customer's nik indicates an unusual transaction at another base "
        "with an unusual distance and close time."
    ): "unusual_transaction_other_base",
}
_WORKFLOW_LISTS = {
    "workflow:updated": "updated_nik_values",
    "workflow:consent": "consent_nik_values",
    "workflow:update_failed": "update_failed_nik_values",
}
_ERROR_LABELS = {"application_level_error", "network_level_error", SALE_UNCONFIRMED}


def _not_ready() -> ConflictError:
    return ConflictError(
        "The run summary is not ready yet.", code="run_summary_not_ready"
    )


def _summary_path(root: Path, run: RunRecord) -> Path:
    report_id = run.report_run_id
    if report_id is None or not OPERATOR_ID_PATTERN.fullmatch(run.operator_id):
        raise _not_ready()
    try:
        path = (
            report_directory(root, report_id)
            / "operators"
            / run.operator_id
            / "summary.json"
        )
        if not path.resolve().is_relative_to(root.resolve()):
            raise _not_ready()
    except (ValueError, OSError, RuntimeError) as exc:
        raise _not_ready() from exc
    return path


def load_snapshot(root: Path, run: RunRecord) -> dict[str, Any]:
    """Close the shared read handle before decoding, retrying or projecting."""
    return _load_snapshot(_summary_path(root, run), run)


def _load_snapshot(path: Path, run: RunRecord) -> dict[str, Any]:
    report_id = run.report_run_id
    try:
        payload = read_report_snapshot(
            path,
            lambda payload: (
                payload.get("run_id", report_id) == report_id
                and payload.get("operator_id", run.operator_id) == run.operator_id
                and any(
                    key in payload
                    for key in (
                        "counts",
                        "analytics",
                        "total_niks",
                        "nik_lists",
                        "mapping_report",
                    )
                )
            ),
        )
    except SnapshotTooLargeError as exc:
        raise ConflictError(
            "The run summary exceeds the 8 MiB read limit.",
            code="run_summary_too_large",
        ) from exc
    if payload is None:
        raise _not_ready()
    return payload


def load_projected_summary(root: Path, run: RunRecord) -> dict[str, Any]:
    path = _summary_path(root, run)
    snapshot = _load_snapshot(path, run)
    payload = project_summary(run, snapshot)
    shadow = read_shadow_summary(path.parent)
    if shadow is not None:
        payload["rekap_shadow"] = shadow
    # What the run recorded, never what this process is set to (P4).
    policy = read_run_policy(
        path.parent, run_id=run.report_run_id or "", operator_id=run.operator_id
    )
    if policy is not None:
        payload["rekap_policy"] = policy
    if isinstance(review := (run.counts or {}).get("review"), dict):
        payload["review"] = review
    settlement = _settlement(path, snapshot)
    if settlement is not None:
        payload["rekap_settlement"] = settlement
    return payload


def _settlement(path: Path, snapshot: dict[str, Any]) -> dict[str, Any] | None:
    settlement = read_settlement_summary(path.parent, snapshot)
    if settlement is None:
        return None
    return {
        **settlement,
        "effective_counts": _counts(settlement["effective_counts"], _effective),
    }


def run_settlement(root: Path, run: RunRecord) -> dict[str, Any] | None:
    """The run detail's settlement block; None when off, not started or unreadable."""
    if not settlement_enabled() or run.report_run_id is None:
        return None
    try:
        path = _summary_path(root, run)
        return _settlement(path, _load_snapshot(path, run))
    except ConflictError:
        return None


def _effective(text: str) -> str:
    return text if text == NO_SALE_STATUS else _status(text)


def _object(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _numbers(source: object, keys: str) -> dict[str, int | float]:
    return {
        key: value
        for key, value in _object(source).items()
        if key in keys.split()
        and (type(value) is int or (type(value) is float and isfinite(value)))
    }


def _skip(text: str) -> str:
    return _SKIP_TYPES.get(sanitize_text(text).casefold(), "other")


def _status(text: str) -> str:
    if text.startswith("skipped_"):
        return "skipped_" + _skip(text.removeprefix("skipped_"))
    if text in {"total", "completed", "error", "failed_puzzle_solve"}:
        return text
    return "other"


def _skip_reason(text: str) -> str:
    text = sanitize_text(text)
    for code, matches in (
        ("not_registered", reasons.reason_indicates_unregistered),
        ("customer_update_required", reasons.reason_indicates_needs_update),
        ("under_17", reasons.reason_indicates_under_17),
        ("invalid_registered_nik", reasons.reason_indicates_invalid_registered_nik),
        ("cannot_transact_at_base", reasons.reason_indicates_cannot_transact_at_base),
        (
            "unusual_transaction_other_base",
            reasons.reason_indicates_unusual_transaction_at_other_base,
        ),
    ):
        if matches(text):
            return code
    for marker, code in (
        ("fraud", "fraud"),
        ("mismatch", "nik_mismatch"),
        ("tidak dapat melakukan transaksi", "cannot_transact"),
        ("max kuota", "max_kuota"),
        ("sellable stock is empty", "out_of_stock"),
    ):
        if marker in text.casefold():
            return code
    return _skip(text)


def _error_reason(text: str) -> str:
    return reasons.classify_error_label(RuntimeError(), sanitize_text(text), "")


def _error_label(text: str) -> str:
    return text if text in _ERROR_LABELS else "other"


def _counts(source: object, classify: Callable[[str], str]) -> dict[str, int]:
    counts: defaultdict[str, int] = defaultdict(int)
    for key, value in _object(source).items():
        if type(value) is int:
            counts[classify(key)] += value
    return dict(counts)


def _list_counts(source: object, classify: Callable[[str], str]) -> dict[str, int]:
    return _counts(
        {
            key: len(values)
            for key, values in _object(source).items()
            if isinstance(values, list)
        },
        classify,
    )


def _timestamp(value: object) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else None
        return parsed if parsed is not None and parsed.tzinfo is not None else None
    except ValueError:
        return None


def _grouped_lists(
    groups: defaultdict[str, list[Any]],
    prefix: str,
    source: object,
    classify: Callable[[str], str],
) -> None:
    for key, entries in _object(source).items():
        if isinstance(entries, list):
            groups[prefix + ":" + classify(key)].extend(entries)


def customer_groups(snapshot: dict[str, Any]) -> dict[str, list[Any]]:
    mapping = {
        **_object(snapshot.get("mapping_report")),
        **_object(snapshot.get("nik_lists")),
    }
    retry = _object(snapshot.get("retry_report"))
    workflow = _object(snapshot.get("workflow_summary"))
    groups: defaultdict[str, list[Any]] = defaultdict(list)
    for group, entries in {
        **{
            name: mapping.get(name)
            for name in ("successful", "failed", "failed_puzzle_solve", "unregistered")
        },
        "retried": mapping.get("retried", retry.get("retried_niks")),
        **{group: workflow.get(key) for group, key in _WORKFLOW_LISTS.items()},
    }.items():
        if isinstance(entries, list):
            groups[group] = entries
    _grouped_lists(groups, "skipped", mapping.get("skipped"), _skip)
    _grouped_lists(
        groups,
        "error",
        snapshot.get("mapping_error_report", mapping.get("errors_by_reason")),
        _error_reason,
    )
    _grouped_lists(groups, "error_label", mapping.get("errors_by_label"), _error_label)
    _grouped_lists(
        groups,
        "puzzle_error",
        snapshot.get(
            "mapping_failed_puzzle_report", mapping.get("mapping_failed_puzzle_report")
        ),
        _puzzle_reason,
    )
    _grouped_lists(groups, "other_status", mapping.get("other_statuses"), _status)
    _grouped_lists(groups, "retry_process", retry.get("by_process"), _retry_process)
    _grouped_lists(groups, "retry_trigger", retry.get("by_trigger"), _retry_trigger)
    _grouped_lists(
        groups,
        "parsing_failure",
        _object(snapshot.get("nik_parsing_failures")).get("by_reason"),
        _parsing_reason,
    )
    return dict(groups)


def _puzzle_reason(text: str) -> str:
    return (
        "captcha_failed"
        if reasons.reason_indicates_failed_puzzle_solve(sanitize_text(text))
        else "other"
    )


def _retry_process(text: str) -> str:
    return text if text in {"process_single_nik", "proses_penjualan"} else "other"


def _retry_trigger(text: str) -> str:
    return text if text in {"session_expired", "general_error"} else "other"


def _parsing_reason(_text: str) -> str:
    return "nik_parsing_failed"


def project_summary(run: RunRecord, snapshot: dict[str, Any]) -> dict[str, Any]:
    analytics = _object(snapshot.get("analytics"))
    errors = _object(analytics.get("error_analysis"))
    retry = _object(snapshot.get("retry_report"))
    parsing = _object(snapshot.get("nik_parsing_failures"))
    # Combine the counts of obsolete statuses that share a safe public code.
    breakdown: dict[str, dict[str, int | float]] = {}
    for raw, entry in _object(analytics.get("breakdown_by_status")).items():
        key = _status(raw)
        values = _numbers(entry, "count percentage avg_duration_seconds")
        if key in breakdown:
            previous = breakdown[key]
            count, extra = previous.get("count", 0), values.get("count", 0)
            average = (
                (
                    previous.get("avg_duration_seconds", 0) * count
                    + values.get("avg_duration_seconds", 0) * extra
                )
                / (count + extra)
                if count + extra
                else 0
            )
            values = {
                "count": count + extra,
                "percentage": round(
                    previous.get("percentage", 0) + values.get("percentage", 0), 2
                ),
                "avg_duration_seconds": round(average, 3),
            }
        breakdown[key] = values
    return {
        "run_id": run.run_id,
        "operator_id": run.operator_id,
        "status": run.status,
        "status_reason": (
            DASHBOARD_UNUSABLE if run.status_reason == DASHBOARD_UNUSABLE else None
        ),
        "running": run.status == "running",
        "started_at": _timestamp(
            snapshot.get("run_started_at", snapshot.get("started_at"))
        )
        or run.started_at,
        "last_updated_at": _timestamp(
            snapshot.get("run_ended_at", snapshot.get("ended_at"))
        ),
        "progress": _numbers(snapshot, _MAIN_METRICS),
        "counts": _counts(snapshot.get("counts"), _status),
        **{
            name: _numbers(analytics.get(name), keys)
            for name, keys in _ANALYTICS_METRICS.items()
        },
        "breakdown_by_status": breakdown,
        "skip_reasons": _counts(analytics.get("skip_reasons"), _skip_reason),
        "error_metrics": _numbers(errors, "total_errors unique_error_types"),
        "error_frequency": _counts(errors.get("error_frequency"), _error_reason),
        "error_labels": _counts(errors.get("error_labels"), _error_label),
        "retry_counts": _numbers(retry, "total_retry_events total_retried_niks"),
        "retry_by_process": _list_counts(retry.get("by_process"), _retry_process),
        "retry_by_trigger": _list_counts(retry.get("by_trigger"), _retry_trigger),
        "workflow_counts": _numbers(
            snapshot.get("workflow_summary"),
            (
                "total_events consent_niks update_required_niks updated_niks "
                "same_nik_restarts update_failures repeated_update_requests"
            ),
        ),
        "parsing_failures": _numbers(parsing, "total"),
        "parsing_failure_reasons": _list_counts(
            parsing.get("by_reason"), _parsing_reason
        ),
        "customer_groups": {
            name: sum(_is_customer(value) for value in entries)
            for name, entries in customer_groups(snapshot).items()
        },
    }


def _is_customer(value: object) -> bool:
    return isinstance(value, str) and bool(_CUSTOMER.fullmatch(value))


def summary_customer_page(
    context: ControllerContext, run: RunRecord, group: str, limit: int, offset: int
) -> dict[str, Any]:
    groups = customer_groups(load_snapshot(context.reports_root, run))
    if group not in groups and group not in {
        "successful",
        "failed",
        "failed_puzzle_solve",
        "unregistered",
        "retried",
        *_WORKFLOW_LISTS,
        *(f"skipped:{code}" for code in (*_SKIP_TYPES.values(), "other")),
    }:
        raise NotFoundError(
            "Unknown summary customer group.", code="summary_group_not_found"
        )
    entries = [value for value in groups.get(group, []) if _is_customer(value)]
    with context.transaction() as cursor:
        settings = settings_store.read_settings(cursor)
    return {
        "run_id": run.run_id,
        "group": group,
        "limit": limit,
        "offset": offset,
        "total": len(entries),
        "allows_reveal": not settings.mask_nik,
        "settings_version": settings.version,
        "customers": [
            display_customer_number(value, mask=settings.mask_nik)
            for value in entries[offset : offset + limit]
        ],
    }
