"""Compare pytest JUnit XML by classname and parametrized test name.

Run with two XML paths. Exit 1 for any ID, status or failure-message change,
including intentional repairs, and exit 2 for an unreadable or invalid report.
"""

from __future__ import annotations

import argparse
import re
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

TEMP_ROOT = re.compile(
    r"""(?ix)
    (?<![^\s'"(=])
    (?: [a-z]:[/\\] | / )
    [^\s'"<>]*?
    (?: [/\\]pytest-of-[^/\\\s'"<>]+[/\\]pytest-\d+
      | [/\\]verification[/\\][^/\\\s'"<>]+[/\\]
        (?:[^/\\\s'"<>]+-tmp|current|reference)
    )
    (?=[/\\'")\s<>]|$)
    """
)
MEMORY_ADDRESS = re.compile(r"(?<= at )0x[0-9a-fA-F]+\b")
SET_DIFF = re.compile(
    r"(?m)^(?P<heading> +Extra items in the (?:left|right) set:\n)"
    r"""(?P<items>^(?: +['"][^\n]+(?:\n|$))+)"""
)
FAILING_STATUSES = {"failure", "error"}


@dataclass(frozen=True, order=True)
class Outcome:
    status: str
    message: str = ""


type Results = dict[str, list[Outcome]]


def normalize_message(message: str) -> str:
    """Normalize pytest temp/snapshot roots and Python object repr addresses.

    Sort pytest's extra string set items within each side of the diff. Preserve
    the path suffix, exception text, line numbers and all other display order.
    """
    message = MEMORY_ADDRESS.sub("<address>", TEMP_ROOT.sub("<temp>", message))

    def sort_set_items(match: re.Match[str]) -> str:
        items = match["items"]
        trailing_newline = "\n" if items.endswith("\n") else ""
        return (
            match["heading"] + "\n".join(sorted(items.splitlines())) + trailing_newline
        )

    return SET_DIFF.sub(sort_set_items, message)


def read_results(path: Path) -> Results:
    root = ET.parse(path).getroot()
    if root.tag not in {"testsuite", "testsuites"}:
        raise ValueError(f"{path} is not a JUnit report")

    results: Results = defaultdict(list)
    for case in root.iter("testcase"):
        case_id = f"{case.get('classname', '')}::{case.attrib['name']}"
        outcomes = [
            Outcome(detail.tag, normalize_message(detail.get("message", "")))
            for detail in case
            if detail.tag in {"error", "failure", "skipped"}
        ]
        # Pytest can emit separate entries for call failure and teardown error.
        results[case_id].extend(outcomes or [Outcome("passed")])
    for outcomes in results.values():
        outcomes.sort()
    return results


def print_ids(label: str, case_ids: set[str]) -> None:
    print(f"{label} ({len(case_ids)}):")
    for case_id in sorted(case_ids):
        print(f"  {case_id}")


def outcome_ids(results: Results, statuses: set[str]) -> set[str]:
    return {
        case_id
        for case_id, outcomes in results.items()
        if any(outcome.status in statuses for outcome in outcomes)
    }


def compare(before: Results, after: Results) -> int:
    before_fail = outcome_ids(before, FAILING_STATUSES)
    after_fail = outcome_ids(after, FAILING_STATUSES)
    before_skips = outcome_ids(before, {"skipped"})
    after_skips = outcome_ids(after, {"skipped"})
    shared = before.keys() & after.keys()
    status_changes = {
        case_id
        for case_id in shared
        if [outcome.status for outcome in before[case_id]]
        != [outcome.status for outcome in after[case_id]]
    }
    message_changes = {
        case_id
        for case_id in before_fail & after_fail
        if [item for item in before[case_id] if item.status in FAILING_STATUSES]
        != [item for item in after[case_id] if item.status in FAILING_STATUSES]
    }
    for label, results in (("Before", before), ("After", after)):
        counts = Counter(
            outcome.status for outcomes in results.values() for outcome in outcomes
        )
        print(
            f"{label}: {len(results)} total, {counts['passed']} passed, "
            f"{counts['failure']} failed, {counts['error']} errors, {counts['skipped']} skipped"
        )

    print_ids("Before failing IDs", before_fail)
    print_ids("After failing IDs", after_fail)
    print_ids("New failures", after_fail - before_fail)
    print_ids(
        "Now passing",
        (before_fail & shared) - after_fail - after_skips,
    )
    print_ids("Vanished", before.keys() - after.keys())
    print_ids("Added", after.keys() - before.keys())
    print_ids("After skipped", after_skips)
    print_ids("New skips", after_skips - before_skips)
    print_ids("Changed status", status_changes)
    print_ids("Changed failure message", message_changes)
    return int(before.keys() != after.keys() or bool(status_changes or message_changes))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    try:
        before = read_results(args.before)
        after = read_results(args.after)
    except (OSError, ET.ParseError, KeyError, ValueError) as error:
        parser.error(str(error))
    return compare(before, after)


if __name__ == "__main__":
    raise SystemExit(main())
