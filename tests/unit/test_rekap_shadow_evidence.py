"""Verify the aggregate-only Rekap shadow evidence printer."""

import json
from pathlib import Path

import pytest

from scripts import rekap_shadow_evidence
from src.business_workflow.operator_run import rekap_reader

# Synthetic values that must never appear in the output.
NUMBER = "3201999999999999"
EVENT_ID = "evt-synthetic-0001"
TRANSACTION_ID = "trx-synthetic-0001"


def artifact(**extra: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "counts": {"match": 3, "no_match_yet": 1, "ambiguous": 0, "error": 0},
        "reasons": ["confirmed_matched", "confirmed_missing", NUMBER],
        "days": [
            {
                "day": "2026-12-09",
                "rekap_rows": 4,
                "earlier_explained": 0,
                "matched": 3,
                "unexplained": 1,
                "rereads": 2,
            }
        ],
        "attempts": [
            {
                "event_id": EVENT_ID,
                "masked_number": NUMBER,
                "confirmed": True,
                "verdict": "match",
                "reason": "confirmed_matched",
                "visible_after_seconds": 12.5,
            },
            {
                "event_id": EVENT_ID,
                "masked_number": NUMBER,
                "confirmed": True,
                "verdict": "no_match_yet",
                "reason": TRANSACTION_ID,
                "visible_after_seconds": None,
            },
        ],
        "failed_step": None,
        "ui_reads_refused": 0,
        "ui_reads_failed": 2,
        "ui_reads_failed_by_class": {"TimeoutError": 1, "Error": 1, NUMBER: 9},
        "failure_class": "TimeoutError",
        "step_failure_class": "TargetClosedError",
        "guard_failure_request": "ui_read",
        "guard_aborts": {
            "non_get": {"navigation": 1, "ui_read": 0, "rekap_read": 0, "other": 2},
            "not_allowed": {"navigation": 0, "other": 5, NUMBER: 7},
            NUMBER: {"navigation": 9},
        },
        "first_navigation_stop": "non_get",
        "goto_error_category": "ns_binding_aborted",
        "goto_error_detach_hint": True,
        "dashboard_status_class": "3xx",
        "dashboard_redirect": False,
        "goto_navigations": {"dashboard": 0, "report": 1, "detail": 0, NUMBER: 4},
        "pilot_evidence": {
            "observer": "active",
            "attempts_observed": 5,
            "attempt_counts": {"confirmed": 4, "unconfirmed": 0},
            "post_submit_other": 0,
            "unclassified_attempts": 0,
            "observation_complete": True,
            "receipt_attempts": 3,
            "receipts": {
                "by_attempt": {EVENT_ID: 1, TRANSACTION_ID: 0},
                "matches_confirmed": False,
            },
            "receipts_missing": {
                "by_puzzle_attempts": {"1": 0, "2": 1, "3+": 0, "unknown": 0},
                "missing_only_after_retry": True,
            },
            "receipt_kinds": {"sale_struk": {"attempts": 3, "navigations": 3}},
            "stock": {
                "available": True,
                "fields": {
                    "stockAvailable": {
                        "first": 10,
                        "last": 6,
                        "delta": -4,
                        "matches_confirmed": True,
                    }
                },
                "snapshots": [{"value": NUMBER}],
            },
        },
    }
    payload.update(extra)
    return payload


def write(root: Path, day: str, run: str, operator: str, data: object) -> Path:
    folder = root / day[:4] / day[5:7] / day[8:10] / run / "operators" / operator
    folder.mkdir(parents=True)
    path = folder / "rekap-shadow.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def run_cli(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = rekap_shadow_evidence.main(list(args))
    return code, capsys.readouterr().out


def test_default_prints_only_the_newest_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, "2026-12-08", "20261208_085939_aaaa", "operator_01", artifact())
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", artifact())
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_02", artifact())

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    assert "20261209_080000_bbbb" in out
    assert "20261208_085939_aaaa" not in out
    assert out.count("=== ") == 2
    assert "artifacts: 2" in out


def test_day_and_run_select_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, "2026-12-08", "20261208_085939_aaaa", "operator_01", artifact())
    write(tmp_path, "2026-12-08", "20261208_120000_cccc", "operator_01", artifact())
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", artifact())

    code, out = run_cli(capsys, "--reports", str(tmp_path), "--day", "2026-12-08")
    assert code == 0
    assert "aaaa" in out and "cccc" in out and "bbbb" not in out

    code, out = run_cli(
        capsys, "--reports", str(tmp_path), "--run", "20261208_085939_aaaa"
    )
    assert code == 0
    assert "aaaa" in out and "cccc" not in out and "bbbb" not in out


def test_prints_rs2_fields_and_no_customer_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", artifact())

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    for needle in (
        "failure_class: TimeoutError",
        "step_failure_class: TargetClosedError",
        "guard_failure_request: ui_read",
        "ui_reads_failed: 2",
        "'TimeoutError': 1",
        "missing_only_after_retry: True",
        "'2': 1",
        "visible_after_seconds: n=1 min=12.5",
        "'delta': -4",
        "<unlisted>",
    ):
        assert needle in out, needle
    for secret in (NUMBER, EVENT_ID, TRANSACTION_ID):
        assert secret not in out
    # Stock levels stay private (guide: share only the change).
    assert "'first'" not in out and "'last'" not in out


RS3_FIELDS = (
    "guard_aborts",
    "first_navigation_stop",
    "goto_error_category",
    "goto_error_detach_hint",
    "dashboard_status_class",
    "dashboard_redirect",
    "goto_navigations",
)


def test_prints_rs3_fields_and_no_customer_values(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", artifact())

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    for needle in (
        "first_navigation_stop: non_get",
        "goto_error_category: ns_binding_aborted",
        "goto_error_detach_hint: True",
        "dashboard_status_class: 3xx",
        "dashboard_redirect: False",
        (
            "guard_aborts.non_get: {'navigation': 1, 'ui_read': 0, 'rekap_read': 0,"
            " 'other': 2}"
        ),
        "guard_aborts.not_allowed: {'navigation': 0, 'other': 5, '<other>': 7}",
        "guard_aborts.<other>: {'navigation': 9}",
        "goto_navigations: {'dashboard': 0, 'report': 1, 'detail': 0, '<other>': 4}",
    ):
        assert needle in out, needle
    assert NUMBER not in out


def test_counts_print_only_non_negative_integers(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Review RRS3: a count is an int; a bool, a float or text prints as None.
    data = artifact(
        guard_aborts={
            "non_get": {
                "navigation": True,
                "ui_read": 1.5,
                "rekap_read": "3",
                "other": -1,
            }
        },
        goto_navigations={"dashboard": 1.0, "report": False, "detail": 2},
        ui_reads_failed_by_class={"Error": 2.5, "TimeoutError": 1},
    )
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", data)

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    for needle in (
        (
            "guard_aborts.non_get: {'navigation': None, 'ui_read': None,"
            " 'rekap_read': None, 'other': None}"
        ),
        "goto_navigations: {'dashboard': None, 'report': None, 'detail': 2}",
        "ui_reads_failed_by_class: {'Error': None, 'TimeoutError': 1}",
    ):
        assert needle in out, needle


def test_artifact_from_before_rs3_shows_rs3_fields_as_absent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = artifact()
    for key in RS3_FIELDS:
        old.pop(key)
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", old)

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    for key in RS3_FIELDS:
        assert f"{key}: (not recorded)" in out, key


def test_rs3_values_outside_the_allowlists_print_as_other(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = artifact(
        guard_aborts=[NUMBER],
        first_navigation_stop=NUMBER,
        goto_error_category=f"Page.goto: NS_BINDING_ABORTED at {NUMBER}",
        goto_error_detach_hint=NUMBER,
        dashboard_status_class={"x": NUMBER},
        dashboard_redirect="true",
        goto_navigations=NUMBER,
    )
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", data)

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    for needle in (
        "first_navigation_stop: <other>",
        "goto_error_category: <other>",
        "goto_error_detach_hint: <other>",
        "dashboard_status_class: <other>",
        "dashboard_redirect: <other>",
        "guard_aborts: {}",
        "goto_navigations: {}",
    ):
        assert needle in out, needle
    assert NUMBER not in out and "Page.goto" not in out


def test_rs3_null_values_print_as_none(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = artifact(
        first_navigation_stop=None,
        goto_error_category=None,
        goto_error_detach_hint=None,
        dashboard_status_class=None,
        dashboard_redirect=None,
    )
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", data)

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    for key in RS3_FIELDS[1:-1]:
        assert f"{key}: None" in out, key


def test_allowlists_match_the_reader() -> None:
    script = rekap_shadow_evidence
    assert script.FAILURE_CLASSES == rekap_reader.FAILURE_CLASSES
    assert script.GUARD_REQUESTS == rekap_reader.GUARD_REQUESTS
    assert script.ABORT_BRANCHES == frozenset(rekap_reader.ABORT_BRANCHES)
    assert script.NAVIGATION_STOPS == rekap_reader.NAVIGATION_STOPS
    assert script.GOTO_ERRORS == rekap_reader.GOTO_ERRORS
    assert script.STATUS_CLASSES == rekap_reader.STATUS_CLASSES
    assert script.DOCUMENT_KINDS == frozenset(rekap_reader.DOCUMENT_KINDS)
    assert script.REQUEST_SOURCES == rekap_reader.REQUEST_SOURCES
    assert script.REFUSED_NAVIGATION_SOURCES == rekap_reader.REFUSED_NAVIGATION_SOURCES
    assert script.NAVIGATION_CLASSES == rekap_reader.NAVIGATION_CLASSES
    assert script.NAVIGATION_PHASES == rekap_reader.NAVIGATION_PHASES


def test_rs4_printer_checks_fields_and_count_types(capsys) -> None:
    sentinel = (
        "https://example.invalid/private-path?token=private-query#private-fragment"
    )
    rekap_shadow_evidence.print_goto_facts(
        {
            "guard_aborts_by_source": {
                sentinel: 24,
                "operator_main_frame": True,
                "reader_main_frame": 2,
            },
            "first_refused_navigation_class": sentinel,
            "first_refused_navigation_source": "reader_subframe",
            "first_refused_navigation_phase": sentinel,
            "first_refused_reader_navigation_class": sentinel,
            "first_refused_reader_navigation_source": "operator_main_frame",
            "first_refused_reader_navigation_phase": sentinel,
            "intended_dashboard_seen": sentinel,
            "intended_dashboard_status_class": sentinel,
            "comparison_status": sentinel,
        }
    )
    out = capsys.readouterr().out
    assert all(
        part not in out
        for part in ("private-path", "private-query", "private-fragment")
    )
    assert "'operator_main_frame': None" in out
    assert "'reader_main_frame': 2" in out
    for key in (
        "first_refused_navigation_class",
        "first_refused_navigation_source",
        "first_refused_navigation_phase",
        "first_refused_reader_navigation_class",
        "first_refused_reader_navigation_source",
        "first_refused_reader_navigation_phase",
        "intended_dashboard_seen",
        "intended_dashboard_status_class",
        "comparison_status",
    ):
        assert f"{key}: <other>" in out


def test_artifact_from_before_rs2_shows_fields_as_absent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    old = artifact()
    for key in (
        "ui_reads_failed",
        "ui_reads_failed_by_class",
        "failure_class",
        "step_failure_class",
        "guard_failure_request",
    ):
        old.pop(key)
    write(tmp_path, "2026-12-08", "20261208_085939_aaaa", "operator_01", old)

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    assert "failure_class: (not recorded)" in out


def test_unreadable_artifact_is_reported_without_content(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", {})
    path.write_text(NUMBER + " not json", encoding="utf-8")

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    assert "unreadable" in out
    assert NUMBER not in out


def test_malformed_fields_do_not_crash_or_leak(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = artifact(
        reasons=[{"nested": NUMBER}, NUMBER, 7],
        attempts=7,
        days={"day": NUMBER},
        counts=[NUMBER],
        failure_class={"x": NUMBER},
        ui_reads_failed_by_class=[NUMBER],
    )
    data["attempts"] = [{"reason": [NUMBER], "visible_after_seconds": True}]
    data["pilot_evidence"] = {"receipts": NUMBER, "receipts_missing": [NUMBER]}
    write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", data)

    code, out = run_cli(capsys, "--reports", str(tmp_path))

    assert code == 0
    assert "failure_class: <other>" in out
    assert "visible_after_seconds: none" in out
    assert NUMBER not in out


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--day", "2026-12-07"),
        ("--run", "20261209_080000_zzzz"),
    ],
)
def test_nothing_found_exits_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: tuple[str, ...]
) -> None:
    if args:
        write(tmp_path, "2026-12-09", "20261209_080000_bbbb", "operator_01", artifact())

    code, out = run_cli(capsys, "--reports", str(tmp_path), *args)

    assert code == 1
    assert "artifacts: 0" in out


@pytest.mark.parametrize(
    "args", [("--day", "2026-13-40"), ("--run", "../outside"), ("--run", "x")]
)
def test_invalid_selection_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: tuple[str, ...]
) -> None:
    with pytest.raises(SystemExit) as raised:
        rekap_shadow_evidence.main(["--reports", str(tmp_path), *args])
    assert raised.value.code == 2
