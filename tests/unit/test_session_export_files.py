"""The private folders of the session exports, on a scratch disk (parity P10)."""

import json
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta

import pytest

from src.controllers import session_export_files
from src.controllers.session_export_files import (
    FILES,
    ExportFilesError,
    SessionExports,
)

NOW = datetime(2026, 12, 23, 14, 45, tzinfo=UTC)
COUNTS = {
    "cookie_count": 3,
    "xhr_count": 4,
    "local_storage_items": 1,
    "session_storage_items": 2,
    "storage_origins": 1,
}
SECRET = "sentinel-cookie-value"


@pytest.fixture
def exports(tmp_path):
    return SessionExports(tmp_path / "TaskBot" / "session-exports")


def write_files(folder):
    """What the exporter leaves: its files and the browser profile, in a folder of its own."""
    made = folder / "the-operator"
    (made / "profile" / "Default").mkdir(parents=True)
    (made / "profile" / "Default" / "Cookies").write_text(SECRET)
    for name in FILES:
        (made / name).write_text(SECRET)


def make(exports, operator_id="operator_01", at=NOW, *, publish=True):
    with exports.draft(operator_id, at) as draft:
        write_files(draft.folder)
        exports.record(operator_id, at, COUNTS)
        if publish:
            draft.publish()
    return draft.folder


def names(exports, now=NOW):
    return [export.name for export in exports.listed(now)]


def link(at, target):
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(at))
    else:
        at.symlink_to(target, target_is_directory=True)


def test_a_published_export_is_listed_with_its_name_its_files_and_its_counts(exports):
    make(exports)

    (export,) = exports.listed(NOW)

    assert export.name == "operator_01.20261223-214500"  # WIB
    assert export.operator_id == "operator_01"
    assert export.created_at == NOW
    assert export.expires_at == NOW + timedelta(hours=24)
    assert export.counts == COUNTS
    assert export.files == (
        "cookies_enriched.json",
        "cookies_playwright.json",
        "cookies_cdp.json",
        "cookies_sqlite.json",
        "storage_state.json",
        "web_storage.json",
        "network_xhr.json",
        "session_summary.json",
    )
    assert SECRET not in repr(export)


def test_without_any_export_the_list_is_empty_and_nothing_is_made(exports, tmp_path):
    assert exports.listed(NOW) == []
    assert exports.purge(NOW) == 0
    assert list(tmp_path.iterdir()) == []


def test_a_new_export_replaces_the_older_one_of_its_operator_only(exports):
    older = make(exports, at=NOW - timedelta(hours=2))
    other = make(exports, "operator_02", NOW - timedelta(hours=3))

    newer = make(exports)

    assert names(exports) == [
        "operator_01.20261223-214500",
        "operator_02.20261223-184500",
    ]
    assert not older.exists()
    assert newer.exists() and other.exists()


@pytest.mark.parametrize(
    ("age", "stays"),
    [
        (timedelta(hours=24) - timedelta(seconds=1), True),
        (timedelta(hours=24), False),
        # The clock of the PC was a little, or far, ahead when the export was made.
        (timedelta(minutes=-5), True),
        (timedelta(minutes=-6), False),
    ],
)
def test_an_export_is_gone_after_24_hours(exports, age, stays):
    folder = make(exports)

    assert bool(names(exports, NOW + age)) is stays
    assert folder.exists()  # Listing deletes nothing.
    assert exports.purge(NOW + age) == 0
    assert folder.exists() is stays


def test_an_export_that_fails_leaves_nothing_and_the_older_one_stays(exports):
    older = make(exports, at=NOW - timedelta(hours=1))
    folder = exports.folder("operator_01", NOW)

    with (
        pytest.raises(KeyError, match="after the last step"),
        exports.draft("operator_01", NOW) as draft,
    ):
        write_files(draft.folder)
        exports.record("operator_01", NOW, COUNTS)
        draft.publish()
        raise KeyError("after the last step")
    make(exports, publish=False)

    assert not folder.exists()
    assert names(exports) == [f"operator_01.{older.name}"]


@pytest.mark.parametrize("missing", ["counts", "network_xhr.json"])
def test_an_incomplete_export_cannot_be_published(exports, missing):
    with exports.draft("operator_01", NOW) as draft:
        write_files(draft.folder)
        if missing == "counts":
            pass
        else:
            exports.record("operator_01", NOW, COUNTS)
            (draft.folder / "the-operator" / missing).unlink()
        with pytest.raises(ExportFilesError, match="not complete"):
            draft.publish()

    assert not draft.folder.exists()


@pytest.mark.parametrize(
    "counts",
    [
        {**COUNTS, "cookie_count": SECRET},
        {**COUNTS, "cookie_count": True},
        {**COUNTS, "cookie_count": -1},
        {**COUNTS, SECRET: 1},
        {},
    ],
)
def test_only_the_five_counts_are_ever_stored(exports, counts):
    with exports.draft("operator_01", NOW) as draft:
        with pytest.raises(ExportFilesError) as refused:
            exports.record("operator_01", NOW, counts)

        assert SECRET not in str(refused.value)
        assert SECRET not in (draft.folder / "export.json").read_text()


def test_an_export_in_progress_is_not_listed_deleted_or_disturbed(exports, tmp_path):
    published = make(exports, "operator_02", NOW - timedelta(hours=25))
    # The API process and the purge have an object of their own.
    second = SessionExports(tmp_path / "TaskBot" / "session-exports")

    with exports.draft("operator_01", NOW) as draft:
        write_files(draft.folder)

        assert names(second) == []
        assert not second.delete("operator_01.20261223-214500", NOW)
        assert second.purge(NOW) == 0
        assert draft.folder.exists() and not published.exists()
        with (
            pytest.raises(ExportFilesError, match="Another session export"),
            second.draft("operator_03", NOW),
        ):
            pass
        exports.record("operator_01", NOW, COUNTS)
        draft.publish()

    assert names(second) == ["operator_01.20261223-214500"]


def abandon(exports, damage=None):
    """Leave what a worker leaves that was killed during an export."""
    folder = make(exports)
    marker = folder / "export.json"
    if damage is None:
        marker.write_text(json.dumps({**json.loads(marker.read_text()), **UNFINISHED}))
    elif damage == "empty folder":
        for name in FILES:
            (folder / "the-operator" / name).unlink()
        (folder / "the-operator" / "profile" / "Default" / "Cookies").unlink()
        for path in ("the-operator/profile/Default", "the-operator/profile"):
            (folder / path).rmdir()
        (folder / "the-operator").rmdir()
        marker.unlink()
    else:
        marker.write_text(damage)
    return folder


UNFINISHED = {"published": False, "counts": None}


@pytest.mark.parametrize(
    "damage",
    [
        None,
        "empty folder",
        "",
        "[]",
        '{"operator_id": "operator_02", "published": true, "counts": null}',
        json.dumps({"operator_id": "operator_02", "published": True, "counts": COUNTS}),
        json.dumps({"operator_id": "../x", "published": True, "counts": COUNTS}),
        json.dumps(
            {"operator_id": "operator_01", "published": True, "counts": {SECRET: 1}}
        ),
    ],
)
def test_what_a_crash_left_is_never_listed_and_the_next_purge_deletes_it(
    exports, damage
):
    folder = abandon(exports, damage)

    assert names(exports) == []
    assert exports.purge(NOW) == 0
    assert not folder.exists()


def test_the_export_of_a_job_that_did_not_succeed_is_discarded(exports):
    folder = make(exports)
    other = make(exports, "operator_02")

    exports.discard("operator_01", NOW)
    exports.discard("operator_03", NOW)

    assert not folder.exists() and other.exists()


def test_files_that_are_not_an_export_are_never_touched(exports):
    make(exports, at=NOW - timedelta(days=3))
    root = exports.folder("operator_01", NOW).parent.parent
    kept = [
        root / "notes.txt",
        root / "operator_01" / "notes.txt",
        root / "operator_01" / "my folder" / "export.json",
        root / "operator_01" / "20261220-000000-copy" / "export.json",
        root / "operator_01" / "20261220-000000" / "without a marker.txt",
        root / "operator_01" / "20261231-999999" / "export.json",
        root / "two words" / "20261220-000000" / "export.json",
        root / "operator_04" / "20261220-000000" / "export.json" / "a folder.txt",
    ]
    for path in kept:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")

    assert exports.purge(NOW) == 0

    assert [path for path in kept if not path.exists()] == []
    assert not (root / "operator_01" / "20261220-214500").exists()


@pytest.mark.parametrize("where", ["operator", "export", "inside", "marker"])
def test_a_link_is_never_followed(exports, tmp_path, where):
    outside = tmp_path / "outside"
    target = outside / "20261220-214500"
    target.mkdir(parents=True)
    (target / "export.json").write_text(json.dumps({"operator_id": "x", **UNFINISHED}))
    (target / "keep.txt").write_text("keep")
    root = exports.folder("operator_01", NOW).parent.parent
    old = make(exports, at=NOW - timedelta(days=3))
    if where == "operator":
        link(root / "operator_09", outside)
    elif where == "export":
        link(root / "operator_01" / "20261219-000000", target)
    elif where == "inside":
        link(old / "the-operator" / "profile" / "link", target)
    else:
        (old / "export.json").unlink()
        link(old / "export.json", target)

    assert exports.purge(NOW) == 0

    assert (target / "keep.txt").read_text() == "keep"
    assert (target / "export.json").exists()
    assert old.exists() is (where == "marker")


@pytest.mark.parametrize("which", ["session-exports", "TaskBot"])
def test_a_place_behind_a_link_is_refused_and_left_alone(exports, tmp_path, which):
    folder = make(exports)
    linked = next(path for path in folder.parents if path.name == which)
    moved = tmp_path / "moved"
    behind = moved / folder.relative_to(linked)
    linked.rename(moved)
    link(linked, moved)

    for use in (
        lambda: exports.listed(NOW),
        lambda: exports.delete("operator_01.20261223-214500", NOW),
        lambda: exports.purge(NOW + timedelta(days=9)),
        lambda: exports.discard("operator_01", NOW),
        lambda: exports.draft("operator_02", NOW).__enter__(),
    ):
        with pytest.raises(ExportFilesError) as refused:
            use()
        assert str(tmp_path) not in str(refused.value)
    assert (behind / "export.json").exists()
    assert (behind / "the-operator" / "storage_state.json").read_text() == SECRET


def test_nothing_is_made_behind_a_link_before_the_first_export(exports, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link(tmp_path / "TaskBot", outside)

    for use in (
        lambda: exports.listed(NOW),
        lambda: exports.purge(NOW),
        lambda: exports.discard("operator_01", NOW),
        lambda: exports.draft("operator_01", NOW).__enter__(),
    ):
        with pytest.raises(ExportFilesError):
            use()

    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("which", ["operator_01", "session-exports", "TaskBot"])
def test_a_deletion_looks_at_the_whole_way_itself(exports, tmp_path, which):
    """The link can come after the place was looked at, so the last step looks again."""
    folder = make(exports)
    linked = next(path for path in folder.parents if path.name == which)
    moved = tmp_path / "moved"
    behind = moved / folder.relative_to(linked)
    linked.rename(moved)
    link(linked, moved)

    with pytest.raises(NotADirectoryError):
        session_export_files._remove(folder)

    assert (behind / "the-operator" / "storage_state.json").read_text() == SECRET


def replace_by_a_link(folder, tmp_path):
    """Somebody moves the operator's folder away and puts a link to it in its place."""
    moved = tmp_path / "moved"
    folder.parent.rename(moved)
    link(folder.parent, moved)
    return moved / folder.name


def test_a_discard_does_not_go_through_a_link(exports, tmp_path):
    moved = replace_by_a_link(make(exports), tmp_path)

    exports.discard("operator_01", NOW)
    assert exports.purge(NOW + timedelta(days=9)) == 0

    assert (moved / "the-operator" / "storage_state.json").read_text() == SECRET
    assert (moved / "export.json").exists()


@pytest.mark.parametrize("ending", ["fails", "is recorded", "is published"])
def test_an_export_whose_place_became_a_link_changes_nothing_behind_it(
    exports, tmp_path, ending
):
    make(exports, at=NOW - timedelta(hours=1))
    expected = ZeroDivisionError if ending == "fails" else ExportFilesError

    with pytest.raises(expected), exports.draft("operator_01", NOW) as draft:
        write_files(draft.folder)
        if ending == "is published":
            exports.record("operator_01", NOW, COUNTS)
        before = (draft.folder / "export.json").read_text()
        moved = replace_by_a_link(draft.folder, tmp_path)
        if ending == "is recorded":
            exports.record("operator_01", NOW, COUNTS)
        if ending == "is published":
            draft.publish()
        raise ZeroDivisionError

    assert (moved / "export.json").read_text() == before
    assert (moved / "the-operator" / "storage_state.json").read_text() == SECRET
    assert (moved.parent / "20261223-204500" / "export.json").exists()


@pytest.mark.parametrize("where", ["TaskBot", "TaskBot/session-exports/operator_01"])
def test_a_place_that_cannot_be_made_is_reported_without_its_path(
    exports, tmp_path, where
):
    (tmp_path / where).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / where).write_text("not a folder")

    with (
        pytest.raises(ExportFilesError) as refused,
        exports.draft("operator_01", NOW),
    ):
        pass

    assert str(tmp_path) not in str(refused.value)


def test_a_crash_between_two_exports_leaves_only_the_newer_one(exports):
    older = make(exports, at=NOW - timedelta(hours=1))
    kept = older.with_name("kept")
    older.rename(kept)
    newer = make(exports)
    kept.rename(older)

    assert exports.purge(NOW) == 0

    assert not older.exists() and newer.exists()


def test_an_operator_folder_that_is_a_link_gets_no_export(exports, tmp_path):
    make(exports, "operator_02")
    outside = tmp_path / "outside"
    outside.mkdir()
    link(exports.folder("operator_01", NOW).parent, outside)

    with pytest.raises(ExportFilesError), exports.draft("operator_01", NOW):
        pass

    assert list(outside.iterdir()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX deletes an open file")
def test_an_open_file_is_deleted_later(exports):
    folder = make(exports)
    name = "operator_01.20261223-214500"

    with (folder / "the-operator" / "storage_state.json").open("rb"):
        with pytest.raises(ExportFilesError, match="still in use"):
            exports.delete(name, NOW)
        assert names(exports) == [name]  # The owner can try again.
        assert exports.purge(NOW + timedelta(days=1)) == 1

    assert exports.delete(name, NOW)
    assert not folder.exists()
    assert not exports.delete(name, NOW)


@pytest.mark.skipif(sys.platform != "win32", reason="POSIX deletes an open file")
def test_a_file_that_an_ended_browser_still_holds_goes_a_moment_later(exports):
    """Windows closes the files of a process a little after it says that it has ended."""

    def close_soon(folder):
        held = (folder / "the-operator" / "storage_state.json").open("rb")
        threading.Timer(0.5, held.close).start()

    with exports.draft("operator_01", NOW) as draft:
        write_files(draft.folder)
        close_soon(draft.folder)
    assert not draft.folder.exists()

    left = make(exports)
    close_soon(left)
    exports.discard("operator_01", NOW)  # What a dead worker left.
    assert not left.exists()


def test_a_read_only_file_does_not_outlive_its_export(exports):
    folder = make(exports)
    os.chmod(folder / "the-operator" / "storage_state.json", 0o400)

    assert exports.purge(NOW + timedelta(days=1)) == 0

    assert not folder.exists()


def test_only_this_account_may_open_an_export(exports, tmp_path):
    """Also below a folder that lets everybody in, as a shared or a sandboxed PC has."""
    if sys.platform != "win32":
        folder = make(exports)
        assert [path.stat().st_mode & 0o077 for path in (folder, folder.parent)] == [
            0,
            0,
        ]
        return
    everybody = "*S-1-1-0:(OI)(CI)F"
    subprocess.run(
        ["icacls", str(tmp_path), "/grant", everybody], check=True, capture_output=True
    )
    folder = make(exports)

    secret = next(folder.rglob(FILES[0]))
    for path in (folder.parent.parent, folder, secret):
        rights = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "(Get-Acl $env:SHOWN).Sddl"],
            env={**os.environ, "SHOWN": str(path)},
            check=True,
            capture_output=True,
            text=True,
        ).stdout.partition("D:")[2]
        # Nothing comes from the folder above the exports.
        assert rights.startswith("P") or path == secret
        allowed = {
            part.partition(")")[0].split(";")[5] for part in rights.split("(")[1:]
        }
        assert allowed == {"SY", "BA", "OW"}
