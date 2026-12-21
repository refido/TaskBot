"""The one status table (status plan P1) against every list that repeats it.

DEC-089 and DEC-090: the producers' skip types, the sync mapping, the queue SQL and the
settlement re-queue list must agree with `src/shared/status_rules.py`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

import src.reporting.transaction_report_coordinator as reporting
from src.database.app_store import batch_store
from src.database.operator_quota_store.report_payload_records import (
    _map_report_status,
    _normalize_status,
)
from src.reporting.run_summaries import classification
from src.reporting.run_summaries.console_summary import print_nik_statistics
from src.shared import nik_parser, status_rules

ROOT = Path(__file__).resolve().parents[2]
QUEUE_SQL = (ROOT / "db_query/queries/db2-customer-selection-preview.sql").read_text(
    encoding="utf-8"
)
_SKIP_CALL = re.compile(
    r"\.skip\(\s*nik,\s*started_at,\s*(?:\"([^\"]+)\"|(_[A-Z0-9_]+_SKIP_TYPE))"
)


def produced_skip_types() -> set[str]:
    """Every skip type a producer passes to `TransactionReportCoordinator.skip`."""
    found: set[str] = set()
    for path in (ROOT / "src").rglob("*.py"):
        for literal, constant in _SKIP_CALL.findall(path.read_text(encoding="utf-8")):
            found.add(literal or getattr(classification, constant))
    return found


def test_the_producers_are_found() -> None:
    assert produced_skip_types() >= {
        "nik_mismatch",
        "cannot_transact",
        "fraud",
        "registration_request_limited",
        "max_kuota",
        "out_of_stock",
        "not_registered",
        "nik_parsing_failed",
        classification._UNUSUAL_TRANSACTION_OTHER_BASE_SKIP_TYPE,
    }
    assert len(produced_skip_types()) == 13


@pytest.mark.parametrize("skip_type", sorted(produced_skip_types()))
def test_every_produced_skip_type_has_its_own_entry(skip_type: str) -> None:
    status = _normalize_status(f"skipped_{skip_type}")
    assert status_rules.fallback_of(status) is None
    assert _map_report_status(status).description != (
        status_rules.UNKNOWN_SKIP.description
    )


@pytest.mark.parametrize(
    "written",
    [
        "skipped_Customers Cannot Transact at This Base",
        "skipped_The registered customer's NIK is invalid",
        "SKIPPED_NIK_MISMATCH",
        "  Completed ",
    ],
)
def test_mixed_case_statuses_map_like_their_lowercase_form(written: str) -> None:
    status = _normalize_status(written)
    assert status == written.strip().lower()
    assert _map_report_status(status) == _map_report_status(written.strip().lower())
    assert status_rules.fallback_of(status) is None


@pytest.mark.parametrize("alias", ["success", "successful"])
def test_success_aliases_map_like_completed(alias: str) -> None:
    assert _map_report_status(alias) == _map_report_status("completed")


@pytest.mark.parametrize(
    ("status", "code", "description", "fallback"),
    [
        ("skipped_x_error", 400, "Unknown skip, needs owner check", "unknown_skip"),
        ("skipped_new_dialog", 400, "Unknown skip, needs owner check", "unknown_skip"),
        ("network error", 500, "Transaction error", "error_text"),
        ("error", 500, "Transaction error", None),
        ("stopped", 520, "Unknown transaction status", "unknown_status"),
        ("unknown", 520, "Unknown transaction status", "unknown_status"),
    ],
)
def test_fallback_precedence(
    status: str, code: int, description: str, fallback: str | None
) -> None:
    mapping = _map_report_status(status)
    assert (mapping.status_code, mapping.description) == (code, description)
    assert status_rules.fallback_of(status) == fallback


def test_owner_decisions_dec_089_and_status_q1_to_q3() -> None:
    rules = status_rules.ITEM_STATUSES
    unusual = _normalize_status(classification._UNUSUAL_TRANSACTION_OTHER_BASE_STATUS)
    assert rules[unusual].queue == "never"
    assert rules["skipped_nik_parsing_failed"].queue == "owner_review"
    assert rules["skipped_nik_mismatch"] == status_rules.StatusRule(
        400, "Consumer NIK mismatch", "never"
    )
    assert status_rules.UNKNOWN_SKIP.queue == "owner_review"
    # Stored rows keep their old description and stay out.
    assert status_rules.QUEUE_RULES["Transaction skipped"] == "never"
    assert status_rules.QUEUE_RULES[status_rules.NIK_PARSING_RELEASED.description] == (
        "next_day"
    )


def test_each_description_has_one_rule() -> None:
    seen: dict[str, str] = {}
    for rule in status_rules.ITEM_STATUSES.values():
        assert seen.setdefault(rule.description, rule.queue) == rule.queue
        assert status_rules.QUEUE_RULES[rule.description] == rule.queue


def _sql_strings(block: str) -> set[str]:
    return set(re.findall(r"'([^']*)'", block))


def test_the_queue_never_list_equals_the_never_rules() -> None:
    (block,) = re.findall(r"WHEN status IN \((.*?)\) THEN status", QUEUE_SQL, re.DOTALL)
    assert _sql_strings(block) == status_rules.descriptions("never")


def test_the_queue_holds_every_owner_review_description_with_a_reason() -> None:
    held = dict(re.findall(r"WHEN status = '([^']+)' THEN ('[^']+'|status)", QUEUE_SQL))
    assert set(held) == status_rules.descriptions("owner_review")
    assert held["NIK parsing failed"] == "'NIK parsing failed needs owner check'"


def test_the_queue_time_rules_match() -> None:
    month = set(
        re.findall(r"status = '([^']+)' AND updated_at >= month_start", QUEUE_SQL)
    )
    assert month == status_rules.descriptions("next_month")
    day_waits = set(
        re.findall(r"status = '([^']+)'\s+AND updated_at >= business_day", QUEUE_SQL)
    )
    assert day_waits <= status_rules.descriptions("next_day")


def test_the_requeue_list_equals_never_and_owner_review() -> None:
    assert set(batch_store.REQUEUE_BLOCKED_STATUSES) == (
        status_rules.descriptions("never") | status_rules.descriptions("owner_review")
    )
    assert len(batch_store.REQUEUE_BLOCKED_STATUSES) == len(
        set(batch_store.REQUEUE_BLOCKED_STATUSES)
    )


def test_fallback_counts_skip_known_statuses() -> None:
    counts = {"completed": 4, "Skipped_Odd": 2, "timeout error": 1, "": 1, "x": 2}
    assert status_rules.fallback_counts(counts) == {
        "unknown_skip": 2,
        "error_text": 1,
        "unknown_status": 3,
    }


def _console_reporter(statuses: list[str]) -> SimpleNamespace:
    return SimpleNamespace(
        rows=[SimpleNamespace(status=status) for status in statuses],
        get_successful_niks=list,
        get_failed_niks=list,
        get_failed_puzzle_solve_niks=list,
        get_skipped_niks_by_type=dict,
        get_unregistered_niks=list,
        get_puzzle_failed_niks=list,
    )


def test_the_console_summary_shows_fallbacks_only_when_present() -> None:
    lines: list[str] = []
    print_nik_statistics(_console_reporter(["completed", "error"]), lines.append)
    assert not any("own rule" in line for line in lines)
    lines.clear()
    print_nik_statistics(
        _console_reporter(["skipped_new", "skipped_new", "odd"]), lines.append
    )
    assert (
        "  Statuses without their own rule: unknown_skip 2, unknown_status 1" in lines
    )


def test_read_region_mapping_bypasses_the_cache(tmp_path: Path) -> None:
    path = tmp_path / "mapping.json"
    region: dict[str, list[dict[str, str]]] = {
        "provinces": [],
        "regencies": [],
        "districts": [],
    }
    path.write_text(json.dumps(region), encoding="utf-8")
    cached = nik_parser.load_region_mapping(path)
    region["provinces"] = [{"code": "35", "name": "Example"}]
    path.write_text(json.dumps(region), encoding="utf-8")
    assert nik_parser.load_region_mapping(path) is cached
    assert dict(nik_parser.read_region_mapping(path).provinces) == {"35": "Example"}


def _reporter(tmp_path: Path) -> reporting.TransactionReporter:
    return reporting.TransactionReporter(
        operator_id="operator_01",
        run_context=SimpleNamespace(
            run_id="fixed_run",
            started_at="2026-12-16T09:00:00+07:00",
            run_dir=tmp_path / "fixed_run",
        ),
    )


@pytest.mark.parametrize(
    ("statuses", "expected", "by_status"),
    [
        (["completed", "error", "skipped_out_of_stock", "SUCCESS"], None, None),
        (
            [
                "skipped_new_dialog",
                "skipped_new_dialog",
                "boom error",
                "odd",
                "completed",
            ],
            {"unknown_skip": 2, "error_text": 1, "unknown_status": 1},
            {"boom error": 1, "odd": 1, "skipped_new_dialog": 2},
        ),
    ],
)
def test_the_end_of_run_report_counts_statuses_without_their_own_rule(
    tmp_path: Path,
    statuses: list[str],
    expected: dict[str, int] | None,
    by_status: dict[str, int] | None,
) -> None:
    reporter = _reporter(tmp_path)
    numbers = [f"357305010100{201 + index:04d}" for index in range(len(statuses))]
    for number, status in zip(numbers, statuses, strict=True):
        reporter._record_row(
            reporting.TransactionRow(
                number,
                status,
                started_at="2026-12-16T09:00:00+07:00",
                finished_at="2026-12-16T09:00:01+07:00",
            )
        )
    # The sale path writes nothing new: the file appears only with the final files.
    assert not reporter.status_fallbacks_path.exists()
    reporter.write_files()
    # The metadata contract is unchanged.
    meta = json.loads(reporter.meta_path.read_text(encoding="utf-8"))
    assert "status_fallbacks" not in meta
    if expected is None:
        assert not reporter.status_fallbacks_path.exists()
        return
    text = reporter.status_fallbacks_path.read_text(encoding="utf-8")
    assert json.loads(text) == {
        "run_id": "fixed_run",
        "operator_id": "operator_01",
        "status_fallbacks": expected,
        "by_status": by_status,
    }
    assert not any(number in text for number in numbers)
