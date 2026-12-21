"""Standalone run history (parity P12, G02): `src/api/standalone_runs.py`.

Every folder here is synthetic and lives in `tmp_path`; the real `reports/` folder is
never opened. Customer numbers and emails are made-up sentinels that must never be read
back out of a response.
"""

from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from standalone_runs_fixture import (  # the harness folder is not a package
    SENTINEL_EMAIL,
    SENTINEL_NUMBER,
    TODAY,
    FakeDatabase,
    context_for,
    make_junction,
    make_run,
    make_symlink,
    planted_run,
    run_dir,
    run_id,
    tree_digest,
)

from src.api import standalone_runs as sr
from src.controllers import NotFoundError
from src.controllers.errors import ConflictError

# --- Window, names and the folder cap -----------------------------------------------------


def scanned(root: Path, days: int = 7, cap: int = sr.FOLDER_CAP) -> list[str]:
    return [
        folder.run_id
        for folder in sr.scan_folders(root, days=days, today=TODAY, cap=cap).folders
    ]


def test_limits_are_the_owner_approved_values() -> None:
    assert (sr.DEFAULT_DAYS, sr.MAX_DAYS, sr.FOLDER_CAP) == (7, 92, 1000)
    assert sr.META_LIMIT == 64 * 1024
    assert sr.MAX_LABELS == 64


def test_window_counts_today_and_the_days_before_it(tmp_path: Path) -> None:
    names = {
        offset: run_id(date.fromordinal(TODAY.toordinal() - offset), f"{offset:04x}")
        for offset in (0, 1, 6, 7, 8, 91, 92, 120)
    }
    for name in names.values():
        make_run(tmp_path, name)
    assert scanned(tmp_path, days=7) == [names[0], names[1], names[6]]
    assert scanned(tmp_path, days=1) == [names[0]]
    assert scanned(tmp_path, days=92) == [
        names[offset] for offset in (0, 1, 6, 7, 8, 91)
    ]


def test_future_dated_folders_are_not_listed(tmp_path: Path) -> None:
    make_run(tmp_path, run_id(date(2026, 12, 7)))
    make_run(tmp_path, run_id(date(2026, 12, 6)))
    assert scanned(tmp_path) == [run_id(date(2026, 12, 6))]


def test_newest_folder_comes_first(tmp_path: Path) -> None:
    early = run_id(TODAY, "aaaa", "080000")
    late = run_id(TODAY, "bbbb", "100000")
    older = run_id(date(2026, 12, 5), "cccc", "230000")
    for name in (early, older, late):
        make_run(tmp_path, name)
    assert scanned(tmp_path) == [late, early, older]


@pytest.mark.parametrize(
    "bad",
    [
        "20261206_090000_ZZZZ",
        "20261206_09000_beef",
        "20261206_090000_beef.bak",
        "latest",
        "..",
        "20261205_090000_beef",  # right shape, wrong day folder
    ],
)
def test_names_that_do_not_match_are_ignored(tmp_path: Path, bad: str) -> None:
    day = tmp_path / "2026" / "12" / "06"
    day.mkdir(parents=True)
    if bad != "..":
        (day / bad).mkdir()
    assert scanned(tmp_path) == []


def test_a_file_with_a_run_name_is_not_a_folder(tmp_path: Path) -> None:
    day = tmp_path / "2026" / "12" / "06"
    day.mkdir(parents=True)
    (day / run_id(TODAY)).write_text("not a folder", encoding="utf-8")
    assert scanned(tmp_path) == []


def test_missing_root_gives_an_empty_scan(tmp_path: Path) -> None:
    result = sr.scan_folders(tmp_path / "missing", days=7, today=TODAY)
    assert (result.folders, result.examined, result.truncated) == ((), 0, False)


def test_cap_stops_the_scan_and_marks_it_truncated(tmp_path: Path) -> None:
    for number in range(5):
        make_run(tmp_path, run_id(TODAY, f"{number:04x}", f"09{number:04d}"))
    result = sr.scan_folders(tmp_path, days=7, today=TODAY, cap=3)
    assert (result.examined, result.truncated) == (3, True)
    exact = sr.scan_folders(tmp_path, days=7, today=TODAY, cap=5)
    assert (exact.examined, exact.truncated) == (5, False)


def test_default_cap_is_one_thousand_folders(tmp_path: Path) -> None:
    day = tmp_path / "2026" / "12" / "06"
    day.mkdir(parents=True)
    for number in range(1001):
        (
            day
            / run_id(TODAY, f"{number:04x}", f"{number // 60:02d}{number % 60:02d}00")
        ).mkdir()
    result = sr.scan_folders(tmp_path, days=7, today=TODAY)
    assert (result.examined, result.truncated) == (1000, True)
    assert len(result.folders) == 1000


# --- Links, junctions and traversal -------------------------------------------------------


def outside_tree(tmp_path: Path) -> tuple[Path, Path]:
    """A synthetic reports tree outside the root, with one run in today's day folder."""
    outside = tmp_path / "outside"
    make_run(outside, run_id(TODAY, "dead"))
    return outside, outside / "2026" / "12" / "06"


@pytest.mark.parametrize(
    "maker", [make_junction, make_symlink], ids=["junction", "symlink"]
)
def test_a_linked_day_folder_is_not_followed(tmp_path: Path, maker: Any) -> None:
    _, outside_day = outside_tree(tmp_path)
    root = tmp_path / "reports"
    (root / "2026" / "12").mkdir(parents=True)
    if not maker(root / "2026" / "12" / "06", outside_day):
        pytest.skip(f"{maker.__name__} is not available here")
    assert scanned(root) == []


@pytest.mark.parametrize(
    "maker", [make_junction, make_symlink], ids=["junction", "symlink"]
)
def test_a_linked_year_folder_is_not_followed(tmp_path: Path, maker: Any) -> None:
    outside, _ = outside_tree(tmp_path)
    root = tmp_path / "reports"
    root.mkdir()
    if not maker(root / "2026", outside / "2026"):
        pytest.skip(f"{maker.__name__} is not available here")
    assert scanned(root) == []


@pytest.mark.parametrize(
    "maker", [make_junction, make_symlink], ids=["junction", "symlink"]
)
def test_a_linked_run_folder_is_not_followed(tmp_path: Path, maker: Any) -> None:
    root = tmp_path / "reports"
    day = root / "2026" / "12" / "06"
    day.mkdir(parents=True)
    real = make_run(tmp_path / "other", run_id(TODAY, "beef"))
    if not maker(day / run_id(TODAY, "beef"), real):
        pytest.skip(f"{maker.__name__} is not available here")
    assert scanned(root) == []


@pytest.mark.parametrize(
    "maker", [make_junction, make_symlink], ids=["junction", "symlink"]
)
def test_a_linked_operator_folder_makes_the_run_unreadable(
    tmp_path: Path, maker: Any
) -> None:
    root = tmp_path / "reports"
    name = run_id(TODAY)
    directory = make_run(root, name)
    secret = tmp_path / "elsewhere" / "operator_01"
    secret.mkdir(parents=True)
    (secret / "summary.json").write_text(
        json.dumps({"counts": {"completed": 41}}), encoding="utf-8"
    )
    (directory / "operators").mkdir()
    if not maker(directory / "operators" / "operator_01", secret):
        pytest.skip(f"{maker.__name__} is not available here")
    run = sr.read_folder(root, sr.Folder(name, directory))
    assert run.status == "unreadable"
    assert run.completed is None


@pytest.mark.parametrize("target", ["run_meta.json", "summary.json"])
def test_a_file_that_is_a_reparse_point_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """File-level link refusal without needing symlink privilege: the file reports the
    Windows reparse-point attribute, as a link would."""
    root = tmp_path / "reports"
    name = run_id(TODAY)
    directory = make_run(
        root, name, outcomes={}, summaries={"operator_01": {"counts": {"completed": 1}}}
    )
    real_lstat = Path.lstat

    def lstat(self: Path, *args: Any, **kwargs: Any) -> Any:
        info = real_lstat(self, *args, **kwargs)
        if self.name != target:
            return info
        return SimpleNamespace(
            st_mode=info.st_mode, st_size=info.st_size, st_file_attributes=0x400
        )

    assert sr.read_folder(root, sr.Folder(name, directory)).status == "completed"
    monkeypatch.setattr(Path, "lstat", lstat)
    assert sr.read_folder(root, sr.Folder(name, directory)).status == "unreadable"


@pytest.mark.parametrize(
    "label", ["..", "../..", "..\\..\\outside", "C:\\elsewhere", "a/b", "x\x00y", ""]
)
def test_traversal_labels_are_not_followed(tmp_path: Path, label: str) -> None:
    root = tmp_path / "reports"
    name = run_id(TODAY)
    directory = make_run(root, name, operators=(label,), outcomes={})
    planted = directory / "summary.json"
    planted.write_text(json.dumps({"counts": {"completed": 77}}), encoding="utf-8")
    run = sr.read_folder(root, sr.Folder(name, directory))
    assert run.status == "unreadable"
    assert run.completed is None


# --- Reading one folder -------------------------------------------------------------------


def test_totals_follow_the_console_summary(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(
        tmp_path,
        name,
        operators=("operator_01", "operator_02"),
        outcomes={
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
                },
            }
        },
        summaries={"operator_02": {"counts": {"completed": 4, "error": 1}}},
        status="completed_with_errors",
    )
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert (run.status, run.finished) == ("completed_with_errors", True)
    assert (run.completed, run.skipped, run.failed) == (7, 3, 4)
    assert run.operators == ("operator_01", "operator_02")
    assert run.started_at == "2026-12-06T09:00:00+07:00"
    assert run.totals is not None
    assert [(o.operator_id, o.completed) for o in run.totals.operators] == [
        ("operator_01", 3),
        ("operator_02", 4),
    ]


def test_a_running_folder_is_not_finished(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(tmp_path, name, status="running", outcomes={})
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert (run.status, run.finished, run.ended_at) == ("running", False, None)


def test_oversized_meta_is_unreadable_without_counts(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(tmp_path, name)
    (directory / "run_meta.json").write_text(
        json.dumps({"run_id": name, "pad": "x" * sr.META_LIMIT}), encoding="utf-8"
    )
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert run.status == "unreadable"
    assert (run.completed, run.skipped, run.failed) == (None, None, None)
    assert run.totals is None


def test_meta_exactly_at_the_limit_is_still_read(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(tmp_path, name)
    base = json.loads((directory / "run_meta.json").read_text(encoding="utf-8"))
    base["pad"] = ""
    room = sr.META_LIMIT - len(json.dumps(base).encode())
    base["pad"] = "x" * room
    text = json.dumps(base)
    assert len(text.encode()) == sr.META_LIMIT
    (directory / "run_meta.json").write_text(text, encoding="utf-8")
    assert sr.read_folder(tmp_path, sr.Folder(name, directory)).status == "completed"


@pytest.mark.parametrize(
    "content",
    [b"{not json", b"[1, 2]", b"\xff\xfe\x00", b'{"run_id": "other"}', b"null", b""],
)
def test_corrupt_meta_is_unreadable(tmp_path: Path, content: bytes) -> None:
    name = run_id(TODAY)
    directory = make_run(tmp_path, name)
    (directory / "run_meta.json").write_bytes(content)
    assert sr.read_folder(tmp_path, sr.Folder(name, directory)).status == "unreadable"


def test_missing_meta_is_unreadable(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(tmp_path, name)
    (directory / "run_meta.json").unlink()
    assert sr.read_folder(tmp_path, sr.Folder(name, directory)).status == "unreadable"


def test_junk_counts_make_the_run_unreadable_not_an_error(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(
        tmp_path,
        name,
        outcomes={"operator_01": {"counts": {"completed": "many", "error": [1]}}},
    )
    assert sr.read_folder(tmp_path, sr.Folder(name, directory)).status == "unreadable"


def test_oversized_operator_summary_is_unreadable(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(tmp_path, name, outcomes={}, summaries={"operator_01": {}})
    (directory / "operators" / "operator_01" / "summary.json").write_text(
        json.dumps({"pad": "x" * sr.SUMMARY_LIMIT}), encoding="utf-8"
    )
    assert sr.read_folder(tmp_path, sr.Folder(name, directory)).status == "unreadable"


# --- Masking ------------------------------------------------------------------------------


def everything(run: sr.StandaloneRun) -> str:
    return repr(run)


def test_planted_numbers_emails_and_reasons_are_not_returned(tmp_path: Path) -> None:
    name, directory = planted_run(tmp_path)
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    text = everything(run)
    assert SENTINEL_NUMBER not in text
    assert SENTINEL_EMAIL not in text
    assert "status_reason" not in text
    assert str(directory) not in text
    assert run.completed == 3


def test_labels_that_are_not_operator_ids_are_numbered(tmp_path: Path) -> None:
    name, directory = planted_run(tmp_path)
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert run.operators == ("operator_01", "(hidden label 2)")
    assert run.totals is not None
    assert [o.operator_id for o in run.totals.operators] == [
        "operator_01",
        "(hidden label 2)",
    ]


def test_free_text_status_becomes_unknown(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(tmp_path, name, status=f"done for {SENTINEL_NUMBER}")
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert run.status == "unknown"
    assert SENTINEL_NUMBER not in everything(run)


def test_free_text_times_and_operator_status_are_dropped(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(
        tmp_path,
        name,
        extra={"started_at": SENTINEL_EMAIL, "ended_at": SENTINEL_NUMBER},
        outcomes={
            "operator_01": {"status": SENTINEL_EMAIL, "counts": {"completed": 1}}
        },
    )
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert (run.started_at, run.ended_at) == (None, None)
    assert run.totals is not None
    assert run.totals.operators[0].status is None
    assert SENTINEL_EMAIL not in everything(run)


# --- Listing: linkage, filters, paging, detail -------------------------------------------


def three_runs(root: Path) -> list[str]:
    names = [
        run_id(TODAY, "aaaa", "080000"),
        run_id(TODAY, "bbbb", "090000"),
        run_id(date(2026, 12, 5), "cccc", "090000"),
    ]
    make_run(root, names[0], status="completed")
    make_run(root, names[1], status="failed")
    make_run(root, names[2], status="completed")
    return names


def test_linked_folders_are_excluded_and_never_read(tmp_path: Path) -> None:
    names = three_runs(tmp_path)
    (run_dir(tmp_path, names[1]) / "run_meta.json").write_text(
        "{broken", encoding="utf-8"
    )
    context = context_for(tmp_path, linked={names[1]})
    result = sr.list_runs(context, days=7, status=None, limit=50, offset=0, today=TODAY)
    assert [row.report_run_id for row in result.rows] == [names[0], names[2]]
    assert (result.folders_examined, result.total, result.truncated) == (3, 2, False)


def test_one_readonly_query_covers_only_the_examined_names(tmp_path: Path) -> None:
    names = three_runs(tmp_path)
    make_run(tmp_path, run_id(date(2026, 10, 1), "dddd"))  # outside the 7-day window
    context = context_for(tmp_path)
    sr.list_runs(context, days=7, status=None, limit=50, offset=0, today=TODAY)
    database: FakeDatabase = context.database  # type: ignore[assignment]  # the fake from context_for
    assert database.readonly == [True]
    assert len(database.log) == 1
    sql, params = database.log[0]
    assert "report_run_id" in sql
    assert sorted(params[0]) == sorted(names)
    assert not any(word in sql.upper() for word in ("INSERT", "UPDATE", "DELETE"))


def test_no_query_when_no_folder_is_examined(tmp_path: Path) -> None:
    context = context_for(tmp_path)
    result = sr.list_runs(context, days=7, status=None, limit=50, offset=0, today=TODAY)
    assert (result.total, result.rows, result.folders_examined) == (0, (), 0)
    assert context.database.log == []  # type: ignore[attr-defined]  # the fake from context_for


def test_status_filter_and_paging(tmp_path: Path) -> None:
    names = three_runs(tmp_path)
    context = context_for(tmp_path)
    failed = sr.list_runs(
        context, days=7, status="failed", limit=50, offset=0, today=TODAY
    )
    assert [row.report_run_id for row in failed.rows] == [names[1]]
    assert failed.total == 1
    page = sr.list_runs(context, days=7, status=None, limit=1, offset=1, today=TODAY)
    assert [row.report_run_id for row in page.rows] == [names[0]]
    assert page.total == 3
    beyond = sr.list_runs(context, days=7, status=None, limit=5, offset=9, today=TODAY)
    assert (beyond.rows, beyond.total) == ((), 3)


def test_unreadable_folders_are_listed_and_filterable(tmp_path: Path) -> None:
    names = three_runs(tmp_path)
    (run_dir(tmp_path, names[0]) / "run_meta.json").write_text(
        "{broken", encoding="utf-8"
    )
    context = context_for(tmp_path)
    result = sr.list_runs(
        context, days=7, status="unreadable", limit=50, offset=0, today=TODAY
    )
    assert [row.report_run_id for row in result.rows] == [names[0]]
    assert result.rows[0].completed is None


def test_window_applies_to_listing(tmp_path: Path) -> None:
    make_run(tmp_path, run_id(date(2026, 11, 20), "eeee"))
    context = context_for(tmp_path)
    narrow = sr.list_runs(context, days=7, status=None, limit=50, offset=0, today=TODAY)
    wide = sr.list_runs(context, days=30, status=None, limit=50, offset=0, today=TODAY)
    assert (narrow.total, wide.total) == (0, 1)


def test_listing_changes_nothing_on_disk(tmp_path: Path) -> None:
    three_runs(tmp_path)
    before = tree_digest(tmp_path)
    sr.list_runs(
        context_for(tmp_path), days=7, status="failed", limit=5, offset=0, today=TODAY
    )
    assert tree_digest(tmp_path) == before


def test_detail_returns_the_run_totals_shape(tmp_path: Path) -> None:
    name = run_id(TODAY)
    make_run(tmp_path, name)
    totals = sr.get_run(context_for(tmp_path), name, today=TODAY)
    assert totals.run_id == name
    assert (totals.completed, totals.skipped, totals.failed) == (3, 2, 2)
    assert totals.operators[0].operator_id == "operator_01"


def test_detail_of_a_linked_folder_is_not_found(tmp_path: Path) -> None:
    name = run_id(TODAY)
    make_run(tmp_path, name)
    with pytest.raises(NotFoundError):
        sr.get_run(context_for(tmp_path, linked={name}), name, today=TODAY)


def test_detail_outside_the_window_or_missing_is_not_found(tmp_path: Path) -> None:
    old = run_id(date(2026, 8, 1))
    make_run(tmp_path, old)
    context = context_for(tmp_path)
    with pytest.raises(NotFoundError):
        sr.get_run(context, old, today=TODAY)
    with pytest.raises(NotFoundError):
        sr.get_run(context, run_id(TODAY, "0000"), today=TODAY)


@pytest.mark.parametrize(
    "bad", ["../etc", "20261206_090000_beef/..", "x", "20261206_090000_BEEF"]
)
def test_detail_with_a_bad_name_is_not_found_and_reads_nothing(
    tmp_path: Path, bad: str
) -> None:
    context = context_for(tmp_path)
    with pytest.raises(NotFoundError):
        sr.get_run(context, bad, today=TODAY)
    assert context.database.log == []  # type: ignore[attr-defined]  # the fake from context_for


def test_detail_of_an_unreadable_folder_is_a_conflict(tmp_path: Path) -> None:
    name = run_id(TODAY)
    directory = make_run(tmp_path, name)
    (directory / "run_meta.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ConflictError) as raised:
        sr.get_run(context_for(tmp_path), name, today=TODAY)
    assert raised.value.code == "report_unreadable"


def test_detail_window_reaches_back_91_days(tmp_path: Path) -> None:
    name = run_id(date.fromordinal(TODAY.toordinal() - 91), "9999")
    make_run(tmp_path, name)
    assert sr.get_run(context_for(tmp_path), name, today=TODAY).run_id == name


def test_switch_values() -> None:
    assert sr.switch_enabled({}) is False
    assert sr.switch_enabled({"TASKBOT_API_STANDALONE_RUNS": "0"}) is False
    assert sr.switch_enabled({"TASKBOT_API_STANDALONE_RUNS": " 1 "}) is True
    assert sr.switch_enabled({"TASKBOT_API_STANDALONE_RUNS": "TRUE"}) is True
    with pytest.raises(ValueError, match="TASKBOT_API_STANDALONE_RUNS"):
        sr.switch_enabled({"TASKBOT_API_STANDALONE_RUNS": "yes"})


# --- Label bounds, single read, stand-in labels ------------------------------------------


def labelled(root: Path, labels: list[str]) -> tuple[str, Path]:
    name = run_id(TODAY)
    directory = make_run(root, name, operators=tuple(labels), outcomes={})
    return name, directory


def test_a_folder_with_too_many_labels_is_unreadable_and_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name, directory = labelled(
        tmp_path, [f"operator_{n:02d}" for n in range(sr.MAX_LABELS + 1)]
    )

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("read_run_totals must not run")

    monkeypatch.setattr(sr, "read_run_totals", refuse)
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert (run.status, run.completed) == ("unreadable", None)


def test_the_maximum_label_count_is_still_read(tmp_path: Path) -> None:
    name, directory = labelled(
        tmp_path, [f"operator_{n:02d}" for n in range(sr.MAX_LABELS)]
    )
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert (run.status, len(run.operators)) == ("completed", sr.MAX_LABELS)


def test_duplicate_labels_are_unreadable(tmp_path: Path) -> None:
    name, directory = labelled(tmp_path, ["operator_01", "operator_01"])
    assert sr.read_folder(tmp_path, sr.Folder(name, directory)).status == "unreadable"


def test_labels_swapped_between_the_checks_and_the_read_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name, directory = labelled(tmp_path, ["operator_01"])
    real = sr.read_run_totals
    meta = directory / "run_meta.json"

    def swapped(*args: Any, **kwargs: Any) -> Any:
        planted = json.loads(meta.read_text(encoding="utf-8"))
        planted["operators"] = ["operator_77"]
        meta.write_text(json.dumps(planted), encoding="utf-8")
        return real(*args, **kwargs)

    monkeypatch.setattr(sr, "read_run_totals", swapped)
    assert sr.read_folder(tmp_path, sr.Folder(name, directory)).status == "unreadable"


def test_a_hidden_label_cannot_equal_a_real_label(tmp_path: Path) -> None:
    name, directory = labelled(tmp_path, [SENTINEL_EMAIL, "operator_2", "9bad"])
    run = sr.read_folder(tmp_path, sr.Folder(name, directory))
    assert run.operators == ("(hidden label 1)", "operator_2", "(hidden label 3)")
    assert len(set(run.operators)) == 3
