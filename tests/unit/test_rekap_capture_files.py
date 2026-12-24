"""The folders of a Rekap capture that the API started, on a scratch disk (parity P11)."""

import json
import shutil
import sys
import time
import uuid
from threading import Event, Thread
from typing import get_args

import pytest

from scripts.rekap_capture_browser import ClickFailureDetail, StopReason
from scripts.rekap_capture_privacy import LeakScan
from src.controllers import private_files
from src.controllers.rekap_capture_files import (
    LEAK_CATEGORIES,
    CaptureFiles,
    CaptureFilesError,
    ClickFailure,
    StoppedReason,
)

JOB = uuid.uuid4()
NAME = "20261224_101500_000001"
SECRET = "sentinel-customer-name"
NUMBER = "9900000000000001"


@pytest.fixture
def place(tmp_path):
    return tmp_path / "TaskBot"


@pytest.fixture
def files(place):
    return CaptureFiles(place)


def capture(folder):
    """What the capture's own process leaves when it works."""
    made = folder / "capture"
    made.mkdir()
    (made / "capture.json").write_text("{}")
    (made / "README.txt").write_text("text")
    (folder / "temporary" / "profile").mkdir(parents=True)
    (folder / "temporary" / "profile" / "cache").write_text(SECRET)


def left(place):
    return sorted(
        path.relative_to(place).as_posix()
        for path in place.rglob("*")
        if path.is_file() and path.name != "in-use.lock"
    )


def crash(files, job_id, fill=capture):
    """What stays of a job whose worker was killed."""
    kept = files.folder(job_id).with_name("copy")
    with files.draft(job_id) as draft:
        fill(draft.folder)
        shutil.copytree(draft.folder, kept)
    return kept.rename(files.folder(job_id))


def link(at, target):
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(at))
    else:
        at.symlink_to(target, target_is_directory=True)


def test_a_published_capture_lies_where_the_command_line_puts_it(files, place):
    with files.draft(JOB) as draft:
        assert draft.folder == files.folder(JOB)
        capture(draft.folder)
        draft.publish(NAME)

    assert left(place) == [
        f"rekap-capture/{NAME}/README.txt",
        f"rekap-capture/{NAME}/capture.json",
    ]


def test_a_capture_waits_a_moment_for_the_cleaning(files, place):
    """The owner has confirmed it already, so a purge of some milliseconds may not end it."""
    with files.draft(JOB):
        pass
    cleaning = Event()

    def clean():
        with private_files.alone(place / "rekap-capture-jobs") as alone:
            assert alone
            cleaning.set()
            time.sleep(0.5)

    thread = Thread(target=clean)
    thread.start()
    assert cleaning.wait(10)
    with files.draft(JOB) as draft:
        assert draft.folder.exists()
    thread.join(10)


def test_what_is_not_published_does_not_stay(files, place):
    with files.draft(JOB) as draft:
        capture(draft.folder)
    with pytest.raises(RuntimeError, match="synthetic"), files.draft(JOB) as draft:
        capture(draft.folder)
        draft.publish(NAME)
        raise RuntimeError("synthetic")

    assert left(place) == []


@pytest.mark.parametrize("problem", ["missing", "more", "folder", "none"])
def test_only_the_two_known_files_are_published(files, place, problem):
    with pytest.raises(CaptureFilesError), files.draft(JOB) as draft:
        if problem != "none":
            capture(draft.folder)
        made = draft.folder / "capture"
        if problem == "missing":
            (made / "README.txt").unlink()
        elif problem == "more":
            (made / "raw.json").write_text(SECRET)
        elif problem == "folder":
            (made / "README.txt").unlink()
            (made / "README.txt").mkdir()
        draft.publish(NAME)

    assert left(place) == []


def test_an_older_capture_is_never_replaced(files, place):
    older = place / "rekap-capture" / NAME
    older.mkdir(parents=True)
    (older / "capture.json").write_text("older")

    with pytest.raises(CaptureFilesError), files.draft(JOB) as draft:
        capture(draft.folder)
        draft.publish(NAME)

    assert left(place) == [f"rekap-capture/{NAME}/capture.json"]
    assert (older / "capture.json").read_text() == "older"


@pytest.mark.parametrize("linked", ["TaskBot", "rekap-capture-jobs", "rekap-capture"])
def test_a_link_leads_nothing_to_another_place(files, place, tmp_path, linked):
    behind = tmp_path / "behind"
    behind.mkdir()
    at = place if linked == "TaskBot" else place / linked
    at.parent.mkdir(exist_ok=True)
    link(at, behind)

    with pytest.raises(CaptureFilesError), files.draft(JOB) as draft:
        capture(draft.folder)
        draft.publish(NAME)

    assert left(behind) == []


def test_one_capture_at_a_time_uses_the_place(files):
    with files.draft(JOB), pytest.raises(CaptureFilesError):
        files.draft(uuid.uuid4()).__enter__()


@pytest.mark.parametrize("fill", [capture, lambda folder: None])
def test_what_a_crash_left_is_deleted_but_not_what_is_being_made(files, fill):
    crashed = crash(files, uuid.uuid4(), fill)

    with files.draft(JOB) as draft:
        capture(draft.folder)
        assert files.sweep() == 0
        assert draft.folder.exists() and crashed.exists()
    assert files.sweep() == 0

    assert not crashed.exists()


def test_a_crash_between_the_folder_and_its_first_file_leaves_nothing(files):
    crashed = files.folder(JOB)
    crashed.mkdir(parents=True)

    assert files.sweep() == 0

    assert not crashed.exists()


def test_a_folder_that_no_capture_made_is_never_deleted(files, place, tmp_path):
    """Its name may be an ID of something else, whatever it holds."""
    foreign = files.folder(uuid.uuid4())
    foreign.mkdir(parents=True)
    capture(foreign)
    (foreign / "result.json").write_text("{}")
    named = place / "rekap-capture-jobs" / "not a job"
    named.mkdir()
    (named / "file").write_text("other")
    behind = crash(files, uuid.uuid4()).rename(tmp_path / "behind")
    linked = files.folder(uuid.uuid4())
    link(linked, behind)
    before = left(place), left(behind)

    assert files.sweep() == 0
    with pytest.raises(CaptureFilesError):
        files.draft(uuid.UUID(foreign.name)).__enter__()

    assert (left(place), left(behind)) == before
    assert linked.exists()


def test_a_link_in_a_folder_goes_and_what_it_points_to_stays(files, tmp_path):
    behind = tmp_path / "behind"
    behind.mkdir()
    (behind / "file").write_text("other")

    with files.draft(JOB) as draft:
        link(draft.folder / "linked", behind)

    assert not files.folder(JOB).exists()
    assert left(behind) == ["file"]


def test_a_job_folder_that_became_a_link_is_left_alone(files, tmp_path):
    behind = tmp_path / "behind"
    with files.draft(JOB) as draft:
        capture(draft.folder)
        draft.folder.rename(behind)
        link(draft.folder, behind)
        before = left(behind)

    assert left(behind) == before != []


def test_a_file_in_use_is_deleted_later(files, place):
    crashed = crash(files, JOB)
    with (crashed / "temporary" / "profile" / "cache").open("rb"):
        if sys.platform == "win32":
            assert files.sweep() == 1

    assert files.sweep() == 0
    assert left(place) == []


def test_without_the_place_there_is_nothing_to_delete(files, place):
    assert files.sweep() == 0
    assert not place.exists()


# --- What the capture's process says -----------------------------------------------------

COUNTS = {
    "pages": 9,
    "requests": 14,
    "blocked_non_get": 2,
    "incomplete": 0,
    "stopped_reason": "none",
    "click_failure_detail": None,
    "search_rows": 1,
}


def test_the_result_of_the_process_is_read_back(files):
    with files.draft(JOB) as draft:
        files.record(JOB, {"counts": COUNTS, "leak_hits": {}})
        assert draft.result(leaked=False, searched=True) == {
            "counts": COUNTS,
            "leak_hits": {},
        }


def changed(**counts):
    return {"counts": {**COUNTS, **counts}, "leak_hits": {}}


@pytest.mark.parametrize(
    "result",
    [
        None,
        [],
        {"counts": COUNTS},
        {"counts": COUNTS, "leak_hits": {}, "more": SECRET},
        {"counts": {"pages": 1}, "leak_hits": {}},
        {"counts": SECRET, "leak_hits": {}},
        {"counts": COUNTS, "leak_hits": NUMBER},
        changed(pages=SECRET),
        changed(pages=[SECRET]),
        changed(pages=-1),
        changed(pages=True),
        changed(pages=float(NUMBER)),
        # A number of a customer, a telephone and a PIN are no counts.
        changed(pages=int(NUMBER)),
        changed(requests=62811111111),
        changed(blocked_non_get=100_000),
        changed(search_rows=int(NUMBER)),
        changed(search_rows=NUMBER),
        changed(stopped_reason=SECRET, incomplete=1),
        changed(stopped_reason={SECRET: 1}),
        changed(click_failure_detail=SECRET),
        changed(**{SECRET: 1}),
        changed(**{NUMBER: 1}),
        {"counts": COUNTS, "leak_hits": {SECRET: 1}},
        {"counts": COUNTS, "leak_hits": {NUMBER: 1}},
        {"counts": COUNTS, "leak_hits": {"raw_values": SECRET}},
        {"counts": COUNTS, "leak_hits": {"raw_values": int(NUMBER)}},
        {"counts": COUNTS, "leak_hits": {"raw_values": 0}},
        # What contradicts itself is not a result either.
        changed(incomplete=1),
        changed(incomplete=2, stopped_reason="browser_error"),
        changed(stopped_reason="browser_error"),
    ],
)
def test_a_result_with_anything_unknown_is_neither_written_nor_read(
    files, place, result
):
    with files.draft(JOB) as draft:
        before = left(place)
        with pytest.raises(CaptureFilesError) as not_written:
            files.record(JOB, result)
        assert left(place) == before
        (draft.folder / "result.json").write_text(json.dumps(result))
        with pytest.raises(CaptureFilesError) as not_read:
            draft.result(leaked=False, searched=True)

    for refused in (not_written, not_read):
        assert not {SECRET, NUMBER} & set(str(refused.value).split())
        assert refused.value.__cause__ is None


@pytest.mark.parametrize(
    ("hits", "rows", "leaked", "searched"),
    [
        ({"raw_values": 2}, None, False, False),  # It says success, and names a leak.
        ({}, None, True, False),
        ({}, 1, False, False),
    ],
)
def test_a_result_that_does_not_fit_to_its_job_is_refused(
    files, hits, rows, leaked, searched
):
    with files.draft(JOB) as draft:
        files.record(
            JOB, {"counts": {**COUNTS, "search_rows": rows}, "leak_hits": hits}
        )
        with pytest.raises(CaptureFilesError):
            draft.result(leaked=leaked, searched=searched)
        assert draft.result(leaked=bool(hits), searched=True)["leak_hits"] == hits


def test_a_process_that_said_nothing_has_no_result(files):
    with files.draft(JOB) as draft, pytest.raises(CaptureFilesError):
        draft.result(leaked=False, searched=False)


def test_the_known_words_are_those_of_the_capture():
    assert set(get_args(StoppedReason.__value__)) == {str(word) for word in StopReason}
    assert set(get_args(ClickFailure.__value__)) == {
        str(word) for word in ClickFailureDetail
    }
    assert LeakScan().hits("{}", "").keys() == LEAK_CATEGORIES
