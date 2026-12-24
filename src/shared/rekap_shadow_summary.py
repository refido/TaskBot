"""Read the private Rekap artifact as a fixed, aggregate-only projection.

Shared by the reporter (`summary.json`) and the API run summary. It lives in
`shared` because the reporting service may not import the API.
"""

from collections import Counter
from os import getenv
from pathlib import Path
from typing import TypedDict

from src.shared.report_snapshot import (
    MAX_SNAPSHOT_BYTES,
    SnapshotTooLargeError,
    read_report_snapshot,
)

VERDICTS = ("match", "no_match_yet", "ambiguous", "error")
# An elapsed time between Python datetimes is always below this bound.
_MAX_VISIBILITY_SECONDS = 10**12
# Artifact strings may contain customer values. Only published reason codes
# from the shadow runner, reader and matcher may become public keys.
REASON_CODES = frozenset(
    [
        "attempt_boundary_unavailable",
        "attempt_identity_unavailable",
        "attempt_window_exceeded",
        "confirmed_attribution_ambiguous",
        "confirmed_matched",
        "confirmed_missing",
        "dashboard_unusable",
        "detail_conflict",
        "detail_pagination_unverified",
        "diagnostics_or_guard_unavailable",
        "duplicate_report_id",
        "duplicate_summary_category",
        "expected_read_missing",
        "guarded_request_failed",
        "invalid_category",
        "invalid_mask",
        "invalid_quantity",
        "invalid_receipt",
        "invalid_report_id",
        "invalid_response_json",
        "invalid_settings",
        "invalid_shape",
        "invalid_timestamp",
        "navigation_control_missing",
        "no_days",
        "no_session",
        "not_checked",
        "pre_click_evidence_unavailable",
        "read_http_error",
        "reader_tab_close_failed",
        "reader_tab_open_failed",
        "reader_tab_refused",
        "redirect_blocked",
        "report_category_mismatch",
        "report_count_mismatch",
        "report_date_mismatch",
        "request_budget_exhausted",
        "review_outcome_in_flight",
        "run_crashed",
        "search_attribution_ambiguous",
        "search_detail_matched",
        "search_identity_conflict",
        "search_missing",
        "search_report_id_changed",
        "session_lost",
        "shadow_artifact_write_failed",
        "shadow_failed",
        "shop_throttled",
        "stopped_by_owner",
        "summary_category_mismatch",
        "summary_count_mismatch",
        "time_budget_exhausted",
        "unexpected_route",
        "unmapped_customer_type",
        "unsafe_browser_context",
        "unstable_summary",
        "unsuccessful_response",
        "unsupported_origin",
    ]
)


class RekapShadowSummary(TypedDict):
    counts: dict[str, int]
    reason_counts: dict[str, int]
    rereads: int
    max_visible_after_seconds: float | None


def _count(value: object) -> int:
    # No count in a valid artifact can exceed the byte limit on the artifact.
    return value if type(value) is int and 0 <= value <= MAX_SNAPSHOT_BYTES else 0


def read_shadow_summary(folder: Path) -> RekapShadowSummary | None:
    """Omit the block when disabled or when this operator has no readable artifact."""
    # Keep this check aligned with rekap_shadow.enabled. The API cannot import
    # the sale workflow for a report read.
    if getenv("TASKBOT_REKAP_SHADOW", "0").strip() != "1":
        return None
    path = folder / "rekap-shadow.json"
    try:
        if not path.is_file() or not path.resolve().is_relative_to(folder.resolve()):
            return None
        artifact = read_report_snapshot(
            path, lambda data: isinstance(data.get("counts"), dict)
        )
    except OSError, RuntimeError, SnapshotTooLargeError:
        return None
    if artifact is None:
        return None

    reasons: Counter[str] = Counter()
    max_lag: float | None = None
    attempts = artifact.get("attempts")
    if isinstance(attempts, list):
        for attempt in attempts:
            if not isinstance(attempt, dict):
                continue
            reason = attempt.get("reason")
            if isinstance(reason, str) and reason in REASON_CODES:
                reasons[reason] += 1
            lag = attempt.get("visible_after_seconds")
            if (
                isinstance(lag, (int, float))
                and not isinstance(lag, bool)
                and 0 <= lag <= _MAX_VISIBILITY_SECONDS
            ):
                max_lag = max(max_lag if max_lag is not None else 0.0, float(lag))

    # The writer emits a union of run- and attempt-level codes. Count codes
    # with no corresponding attempt once, without counting the union twice.
    listed = artifact.get("reasons")
    if isinstance(listed, list):
        for reason in listed:
            if isinstance(reason, str) and reason in REASON_CODES:
                reasons.setdefault(reason, 1)

    days = artifact.get("days")
    rereads = (
        sum(_count(day.get("rereads")) for day in days if isinstance(day, dict))
        if isinstance(days, list)
        else 0
    )
    return {
        "counts": {
            verdict: _count(artifact["counts"].get(verdict)) for verdict in VERDICTS
        },
        "reason_counts": dict(sorted(reasons.items())),
        "rereads": rereads,
        "max_visible_after_seconds": max_lag,
    }
