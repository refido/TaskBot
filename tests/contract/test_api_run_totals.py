"""Contract of the read-only API operation `read_run_totals` (Structure Phase R9, Q36).

Every run here is synthetic: dummy operator labels and made-up 16-digit numbers that stand
for customer numbers. The tests pin four promises: the counts follow the console's RUN
SUMMARY, missing and partial runs are handled, the response holds no customer data, and
reading a run changes no file.
"""

import dataclasses
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

import main as taskbot_main
from src.api import RunNotFoundError, RunNotReadableError, read_run_totals
from src.shared.config import Config

RUN_ID = "20261127_090000_beef"
DUMMY_NIKS = ("9999000000000001", "9999000000000002", "9999000000000003")
RUN_FIELDS = {
    "run_id",
    "status",
    "started_at",
    "ended_at",
    "finished",
    "completed",
    "skipped",
    "failed",
    "operators",
}
OPERATOR_FIELDS = {
    "operator_id",
    "status",
    "completed",
    "skipped",
    "failed",
    "requested",
    "processed",
    "remaining",
    "results_found",
}


def write_run(
    reports_root: Path,
    *,
    status: str = "completed_with_errors",
    operators: tuple[str, ...] = ("operator_01", "operator_02", "operator_03"),
    outcomes: dict[str, dict] | None = None,
    summaries: dict[str, dict] | None = None,
) -> Path:
    """Write a run folder the way the app lays it out, with synthetic content."""
    run_dir = reports_root / "2026" / "11" / "27" / RUN_ID
    run_dir.mkdir(parents=True)
    if outcomes is None:
        outcomes = {
            "operator_01": {
                "status": "completed_with_errors",
                "requested_nik_count": 9,
                "processed_nik_count": 7,
                "remaining_nik_count": 2,
                "counts": {
                    "completed": 3,
                    "error": 2,
                    "failed_puzzle_solve": 1,
                    "skipped_max_kuota": 1,
                    "skipped_out_of_stock": 2,
                    "total": 9,
                },
            }
        }
    if summaries is None:
        summaries = {
            "operator_02": {
                "counts": {"completed": 4, "skipped_not_registered": 3, "error": 1},
                "nik_lists": {"successful": list(DUMMY_NIKS)},
            }
        }
    for operator_id, summary in summaries.items():
        folder = run_dir / "operators" / operator_id
        folder.mkdir(parents=True)
        (folder / "summary.json").write_text(json.dumps(summary), encoding="utf-8")
        (folder / "items.jsonl").write_text(
            "".join(json.dumps({"nik": nik}) + "\n" for nik in DUMMY_NIKS),
            encoding="utf-8",
        )
    meta = {
        "run_id": RUN_ID,
        "started_at": "2026-11-27T09:00:00+07:00",
        "ended_at": None if status == "running" else "2026-11-27T09:30:00+07:00",
        "status": status,
        "operators": list(operators),
        "operator_summaries": {},
        "account_outcomes": outcomes,
    }
    (run_dir / "run_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return run_dir


def console_summary(monkeypatch, run_dir: Path, operators, outcomes) -> list[str]:
    lines: list[str] = []
    monkeypatch.setattr(
        taskbot_main, "log_print", lambda message, **fields: lines.append(message)
    )
    taskbot_main._print_run_summary(
        SimpleNamespace(run_dir=run_dir),
        # The summary reads only `operator_id` from each account configuration.
        cast(
            "list[Config]",
            [SimpleNamespace(operator_id=operator_id) for operator_id in operators],
        ),
        outcomes=outcomes,
    )
    return lines


def test_counts_equal_the_console_run_summary(monkeypatch, tmp_path):
    run_dir = write_run(tmp_path)
    meta = json.loads((run_dir / "run_meta.json").read_text(encoding="utf-8"))

    totals = read_run_totals(RUN_ID, reports_root=tmp_path)
    lines = console_summary(
        monkeypatch, run_dir, meta["operators"], meta["account_outcomes"]
    )

    api_lines = [
        f"{op.operator_id}: completed={op.completed} skipped={op.skipped} "
        f"failed={op.failed} status={op.status or 'unknown'} "
        f"remaining={'unknown' if op.remaining is None else op.remaining}"
        for op in totals.operators
    ]
    assert lines == ["\nRUN SUMMARY", *api_lines]
    assert (totals.completed, totals.skipped, totals.failed) == (7, 6, 4)
    assert [op.results_found for op in totals.operators] == [True, True, False]
    first = totals.operators[0]
    assert (first.requested, first.processed, first.remaining) == (9, 7, 2)


def test_finished_run_reports_status_and_times(tmp_path):
    write_run(tmp_path, status="completed")

    totals = read_run_totals(RUN_ID, reports_root=tmp_path)

    assert totals.run_id == RUN_ID
    assert totals.status == "completed"
    assert totals.finished is True
    assert totals.started_at == "2026-11-27T09:00:00+07:00"
    assert totals.ended_at == "2026-11-27T09:30:00+07:00"


def test_running_run_is_not_finished_and_keeps_counts_written_so_far(tmp_path):
    write_run(tmp_path, status="running", outcomes={})

    totals = read_run_totals(RUN_ID, reports_root=tmp_path)

    assert totals.finished is False
    assert totals.ended_at is None
    by_operator = {op.operator_id: op for op in totals.operators}
    assert by_operator["operator_02"].completed == 4
    assert by_operator["operator_02"].status is None
    assert not by_operator["operator_01"].results_found
    assert (
        by_operator["operator_01"].completed,
        by_operator["operator_01"].remaining,
    ) == (0, None)


def test_unreadable_summary_counts_as_no_results(tmp_path):
    run_dir = write_run(tmp_path, outcomes={})
    (run_dir / "operators" / "operator_02" / "summary.json").write_text(
        "{not json", encoding="utf-8"
    )

    operator_02 = read_run_totals(RUN_ID, reports_root=tmp_path).operators[1]

    assert operator_02.results_found is False
    assert (operator_02.completed, operator_02.skipped, operator_02.failed) == (0, 0, 0)


def test_missing_run_raises_run_not_found(tmp_path):
    with pytest.raises(RunNotFoundError):
        read_run_totals(RUN_ID, reports_root=tmp_path)


@pytest.mark.parametrize(
    "run_id",
    [
        "",
        "../20261127_090000_beef",
        "20261127_090000_BEEF",
        "20261127_090000_beef/..",
        "2026112_090000_beef",
    ],
)
def test_invalid_run_id_is_rejected_before_any_path_is_built(tmp_path, run_id):
    write_run(tmp_path)

    with pytest.raises(ValueError) as raised:
        read_run_totals(run_id, reports_root=tmp_path)

    assert not isinstance(raised.value, RunNotReadableError)


@pytest.mark.parametrize(
    "content",
    ["{not json", "[1, 2]", json.dumps({"run_id": "20261127_090000_ffff"})],
)
def test_unreadable_or_foreign_metadata_raises_run_not_readable(tmp_path, content):
    run_dir = write_run(tmp_path)
    (run_dir / "run_meta.json").write_text(content, encoding="utf-8")

    with pytest.raises(RunNotReadableError):
        read_run_totals(RUN_ID, reports_root=tmp_path)


def test_response_holds_only_the_approved_fields_and_no_customer_numbers(tmp_path):
    write_run(tmp_path)

    data = dataclasses.asdict(read_run_totals(RUN_ID, reports_root=tmp_path))
    text = json.dumps(data)

    assert set(data) == RUN_FIELDS
    assert all(set(operator) == OPERATOR_FIELDS for operator in data["operators"])
    assert not any(nik in text for nik in DUMMY_NIKS)


def test_reading_a_run_changes_no_file(tmp_path):
    write_run(tmp_path)

    def digests() -> dict[str, str]:
        return {
            path.relative_to(tmp_path).as_posix(): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in sorted(tmp_path.rglob("*"))
            if path.is_file()
        }

    before = digests()
    read_run_totals(RUN_ID, reports_root=tmp_path)

    assert digests() == before
