"""Print aggregate-only evidence from Rekap shadow pilot artifacts.

Run from the TaskBot folder after a run with `TASKBOT_REKAP_SHADOW=1`:

    uv run --locked python -m scripts.rekap_shadow_evidence
    uv run --locked python -m scripts.rekap_shadow_evidence --day 2026-12-09
    uv run --locked python -m scripts.rekap_shadow_evidence --run 20261209_080000_ab12

With no selection it prints the newest run that has a `rekap-shadow.json`.
It reads `reports/YYYY/MM/DD/<run>/operators/<operator>/rekap-shadow.json`
and prints counts, published reason codes, fixed field values (including the
reader's goto diagnostics from RS3), seconds, day totals and stock changes
only, never the stock levels. Artifact strings may hold customer values, so any string
outside a fixed vocabulary prints as `<unlisted>` or `<other>`, and no
customer number, name, event ID, report ID or receipt ID is printed.

Exit status: 0 when at least one artifact was found, 1 when none was, and 2
for an invalid selection.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path
from statistics import median
from typing import Any

from src.shared.rekap_shadow_summary import REASON_CODES
from src.shared.report_snapshot import SnapshotTooLargeError, read_report_snapshot

ARTIFACT = "rekap-shadow.json"
RUN_NAME = re.compile(r"^\d{8}_\d{6}_[0-9a-z]{2,16}$")
OPERATOR_NAME = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
CODE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
CODE_FIELD = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
FAILURE_CLASSES = frozenset({"TimeoutError", "TargetClosedError", "Error", "other"})
GUARD_REQUESTS = frozenset({"navigation", "ui_read", "rekap_read", "other"})
# RS3 (DEC-074): the reader's goto diagnostics. Kept here, not imported, so
# this printer's allow-lists are reviewed on their own; a test keeps them equal.
ABORT_BRANCHES = frozenset(
    {
        "blocked",
        "after_failure",
        "non_get",
        "method_override",
        "redirected",
        "subframe",
        "not_allowed",
    }
)
NAVIGATION_STOPS = ABORT_BRANCHES | {
    "guarded_request_failed",
    "reader_tab_refused",
    "unexpected_route",
    "redirect_blocked",
    "session_lost",
    "shop_throttled",
}
GOTO_ERRORS = frozenset(
    {
        "net_aborted",
        "net_failed",
        "net_blocked_by_client",
        "net_other",
        "ns_binding_aborted",
        "ns_error_failure",
        "ns_error_abort",
        "ns_other",
        "interrupted_by_navigation",
        "frame_detached",
        "target_closed",
        "timeout",
        "other",
    }
)
STATUS_CLASSES = frozenset({"2xx", "3xx", "4xx", "5xx", "other"})
DOCUMENT_KINDS = frozenset({"dashboard", "report", "detail"})
REQUEST_SOURCES = (
    "operator_main_frame",
    "operator_subframe",
    "reader_main_frame",
    "reader_subframe",
    "unknown",
)
REFUSED_NAVIGATION_SOURCES = frozenset(
    {"operator_main_frame", "reader_main_frame", "unknown"}
)
NAVIGATION_PHASES = frozenset({"before_goto", "in_goto", "drain"})
NAVIGATION_CLASSES = frozenset(
    {
        "shop_login_auth",
        "dashboard_variant",
        "sale_workflow",
        "sale_receipt",
        "report_variant",
        "detail_variant",
        "same_origin_other",
        "api_origin",
        "other_http_origin",
        "about:blank",
        "other_non_http",
        "unclassifiable",
    }
)
COMPARISON_STATUSES = frozenset({"unavailable"})
PUZZLE_BUCKETS = frozenset({"1", "2", "3+", "unknown"})
NOT_RECORDED = "(not recorded)"


def number(value: object) -> int | float | None:
    """A non-negative count or seconds; booleans are not numbers here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if value >= 0 else None


def signed(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def code(value: object) -> str:
    return value if isinstance(value, str) and CODE.match(value) else "<other>"


def listed(value: object, allowed: frozenset[str]) -> str:
    return value if isinstance(value, str) and value in allowed else "<other>"


def flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def sequence(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def reason(value: object) -> str:
    return value if isinstance(value, str) and value in REASON_CODES else "<unlisted>"


def count(value: object) -> int | None:
    """A non-negative integer count; a bool, a float or text is not one."""
    return value if type(value) is int and value >= 0 else None


def counts(value: object, key: Callable[[object], str]) -> dict[str, int | None]:
    return {key(k): count(v) for k, v in mapping(value).items()}


def optional(data: dict[str, Any], name: str, allowed: frozenset[str]) -> str:
    if name not in data:
        return NOT_RECORDED
    value = data[name]
    return "None" if value is None else listed(value, allowed)


def optional_flag(data: dict[str, Any], name: str) -> str:
    if name not in data:
        return NOT_RECORDED
    value = data[name]
    if value is None:
        return "None"
    return str(value) if isinstance(value, bool) else "<other>"


def print_goto_facts(data: dict[str, Any]) -> None:
    """The reader's goto diagnostics (DEC-074, F693): fixed codes and counts."""
    if "guard_aborts" not in data:
        print("guard_aborts:", NOT_RECORDED)
    else:
        branches = mapping(data["guard_aborts"])
        if not branches:
            print("guard_aborts: {}")
        for name, kinds in branches.items():
            print(
                f"guard_aborts.{listed(name, ABORT_BRANCHES)}:",
                counts(kinds, lambda k: listed(k, GUARD_REQUESTS)),
            )
    print(
        "first_navigation_stop:",
        optional(data, "first_navigation_stop", NAVIGATION_STOPS),
    )
    print("goto_error_category:", optional(data, "goto_error_category", GOTO_ERRORS))
    print("goto_error_detach_hint:", optional_flag(data, "goto_error_detach_hint"))
    print(
        "dashboard_status_class:",
        optional(data, "dashboard_status_class", STATUS_CLASSES),
    )
    print("dashboard_redirect:", optional_flag(data, "dashboard_redirect"))
    if "goto_navigations" not in data:
        print("goto_navigations:", NOT_RECORDED)
    else:
        print(
            "goto_navigations:",
            counts(data["goto_navigations"], lambda k: listed(k, DOCUMENT_KINDS)),
        )
    if "guard_aborts_by_source" in data:
        sources = mapping(data["guard_aborts_by_source"])
        print(
            "guard_aborts_by_source:",
            {name: count(sources.get(name)) for name in REQUEST_SOURCES},
        )
    else:
        print("guard_aborts_by_source:", NOT_RECORDED)
    for name, vocabulary in (
        ("first_refused_navigation_class", NAVIGATION_CLASSES),
        ("first_refused_navigation_source", REFUSED_NAVIGATION_SOURCES),
        ("first_refused_navigation_phase", NAVIGATION_PHASES),
        ("first_refused_reader_navigation_class", NAVIGATION_CLASSES),
        ("first_refused_reader_navigation_source", frozenset({"reader_main_frame"})),
        ("first_refused_reader_navigation_phase", NAVIGATION_PHASES),
        ("intended_dashboard_status_class", STATUS_CLASSES),
        ("comparison_status", COMPARISON_STATUSES),
    ):
        print(f"{name}:", optional(data, name, vocabulary))
    print("intended_dashboard_seen:", optional_flag(data, "intended_dashboard_seen"))


def run_folders(reports: Path) -> list[Path]:
    """Return run folders under `reports/YYYY/MM/DD/`, oldest first by run name."""
    folders = [
        path
        for path in reports.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9][0-9]/*")
        if path.is_dir() and RUN_NAME.match(path.name)
    ]
    return sorted(folders, key=lambda path: path.name)


def artifacts(run: Path) -> list[Path]:
    operators = run / "operators"
    if not operators.is_dir():
        return []
    return sorted(
        path / ARTIFACT
        for path in operators.iterdir()
        if path.is_dir() and (path / ARTIFACT).is_file()
    )


def select(reports: Path, day: date | None, run: str | None) -> list[Path]:
    runs = [folder for folder in run_folders(reports) if artifacts(folder)]
    if run is not None:
        return [folder for folder in runs if folder.name == run]
    if day is not None:
        prefix = day.strftime("%Y%m%d") + "_"
        return [folder for folder in runs if folder.name.startswith(prefix)]
    return runs[-1:]


def print_artifact(data: dict[str, Any]) -> None:
    verdicts = mapping(data.get("counts"))
    print(
        "verdicts:",
        {
            k: number(verdicts.get(k))
            for k in ("match", "no_match_yet", "ambiguous", "error")
        },
    )
    print("run reasons:", sorted({reason(r) for r in sequence(data.get("reasons"))}))
    step = data.get("failed_step")
    print("failed_step:", None if step is None else code(step))
    print("ui_reads_refused:", number(data.get("ui_reads_refused")))
    print("failure_class:", optional(data, "failure_class", FAILURE_CLASSES))
    print("step_failure_class:", optional(data, "step_failure_class", FAILURE_CLASSES))
    print(
        "guard_failure_request:",
        optional(data, "guard_failure_request", GUARD_REQUESTS),
    )
    print(
        "ui_reads_failed:",
        number(data["ui_reads_failed"]) if "ui_reads_failed" in data else NOT_RECORDED,
    )
    if "ui_reads_failed_by_class" in data:
        by_class = counts(
            data["ui_reads_failed_by_class"], lambda k: listed(k, FAILURE_CLASSES)
        )
        print("ui_reads_failed_by_class:", by_class)
    print_goto_facts(data)

    attempts = [a for a in sequence(data.get("attempts")) if isinstance(a, dict)]
    print("attempts:", len(attempts))
    tally = Counter(
        (
            reason(a.get("reason")),
            a.get("confirmed") is True,
        )
        for a in attempts
    )
    for (code_, confirmed), n in sorted(tally.items()):
        print(f"  {code_:<36} confirmed={confirmed!s:<5} x{n}")
    lags = sorted(
        x
        for x in (number(a.get("visible_after_seconds")) for a in attempts)
        if x is not None
    )
    if lags:
        print(
            f"visible_after_seconds: n={len(lags)} min={lags[0]}"
            f" median={median(lags)} max={lags[-1]}"
        )
    else:
        print("visible_after_seconds: none")
    for entry in sequence(data.get("days")):
        if isinstance(entry, dict):
            day = entry.get("day")
            row: dict[str, object] = {
                "day": day if isinstance(day, str) and DAY.match(day) else "<other>"
            }
            for key in (
                "rekap_rows",
                "earlier_explained",
                "matched",
                "unexplained",
                "rereads",
            ):
                row[key] = number(entry.get(key))
            print("day", row)

    pilot = data.get("pilot_evidence")
    if not isinstance(pilot, dict):
        print("pilot_evidence: missing")
        return
    receipts = mapping(pilot.get("receipts"))
    missing = mapping(pilot.get("receipts_missing"))
    stock = mapping(pilot.get("stock"))
    print("pilot_evidence:")
    print("  observer:", code(pilot.get("observer")))
    print("  attempts_observed:", number(pilot.get("attempts_observed")))
    print("  attempt_counts:", counts(pilot.get("attempt_counts"), code))
    print("  post_submit_other:", number(pilot.get("post_submit_other")))
    print("  unclassified_attempts:", number(pilot.get("unclassified_attempts")))
    if "fenced_attempts" in pilot:
        print("  fenced_attempts:", number(pilot.get("fenced_attempts")))
    print("  observation_complete:", pilot.get("observation_complete") is True)
    print("  receipt_attempts:", number(pilot.get("receipt_attempts")))
    print("  receipts.matches_confirmed:", flag(receipts.get("matches_confirmed")))
    if "receipts_missing" in pilot:
        print(
            "  receipts_missing.by_puzzle_attempts:",
            counts(
                missing.get("by_puzzle_attempts"), lambda k: listed(k, PUZZLE_BUCKETS)
            ),
        )
        print(
            "  receipts_missing.missing_only_after_retry:",
            flag(missing.get("missing_only_after_retry")),
        )
    else:
        print("  receipts_missing:", NOT_RECORDED)
    kinds = {
        code(kind): counts(value, code)
        for kind, value in mapping(pilot.get("receipt_kinds")).items()
        if isinstance(value, dict)
    }
    print("  receipt_kinds:", kinds)
    per_attempt = Counter(
        number(v) for v in mapping(receipts.get("by_attempt")).values()
    )
    print(
        "  receipts.navigations_per_attempt:",
        dict(sorted(per_attempt.items(), key=str)),
    )
    # Only the change and the match flags: `first` and `last` are the shop's
    # stock levels, which the guide asks the owner not to share.
    for name, field in sorted(mapping(stock.get("fields")).items()):
        if isinstance(field, dict) and CODE_FIELD.match(name):
            print(
                f"  stock.fields.{name}:",
                {
                    "delta": signed(field.get("delta")),
                    "matches_confirmed": flag(field.get("matches_confirmed")),
                    "matches_confirmed_and_unconfirmed": flag(
                        field.get("matches_confirmed_and_unconfirmed")
                    ),
                },
            )
    print("  stock.available:", stock.get("available") is True)
    for key in (
        "dropped_snapshots",
        "undecodable_snapshots",
        "snapshots_without_integers",
    ):
        print(f"  stock.{key}:", number(stock.get(key)))
    snapshots = stock.get("snapshots")
    print("  stock.snapshots:", len(snapshots) if isinstance(snapshots, list) else 0)
    print(
        "  stock.omitted_large_fields:",
        len(sequence(stock.get("omitted_large_fields"))),
    )


def parse_day(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("expected YYYY-MM-DD") from None


def parse_run(value: str) -> str:
    if not RUN_NAME.match(value):
        raise argparse.ArgumentTypeError(
            "expected a run folder name like 20261209_080000_ab12"
        )
    return value


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.rekap_shadow_evidence",
        description="Print aggregate-only Rekap shadow evidence. Default: the newest run.",
    )
    parser.add_argument(
        "--reports", type=Path, default=Path("reports"), help="reports folder"
    )
    which = parser.add_mutually_exclusive_group()
    which.add_argument(
        "--day", type=parse_day, help="every run started on this day (YYYY-MM-DD)"
    )
    which.add_argument("--run", type=parse_run, help="one run folder name")
    args = parser.parse_args(argv)

    found = 0
    for run in select(args.reports, args.day, args.run):
        for path in artifacts(run):
            operator = path.parent.name
            label = operator if OPERATOR_NAME.match(operator) else "<operator>"
            print(f"=== {run.name} {label}")
            found += 1
            try:
                data = read_report_snapshot(path, lambda payload: True)
            except SnapshotTooLargeError:
                data = None
            if data is None:
                print("unreadable artifact")
                continue
            print_artifact(data)
    print(f"artifacts: {found}")
    return 0 if found else 1


if __name__ == "__main__":
    sys.exit(main())
