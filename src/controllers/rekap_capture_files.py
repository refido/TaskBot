"""The folders and the result of a Rekap capture that the API started (parity P11).

A capture that succeeds lies where the command line puts it, and stays until the owner
deletes it: `%LOCALAPPDATA%\\TaskBot\\rekap-capture\\<WIB time>` with `capture.json` and
`README.txt`. Both have passed the capture's own check for leaks.

While it is being made, everything else lies in a private folder of the job under
`rekap-capture-jobs`: the browser's profile and temporary files, which name customers, and
`result.json`, in which the capture's process says how it went. That folder is deleted at
the end, whatever happened. `sweep` deletes what a crash left there. A marker is the first
file of such a folder and goes last, so a folder that TaskBot did not make is left alone.

The result may have known words and counts only, and they must fit together. Anything else is
refused before it is written, and again when it is read. So nothing that a page showed can
reach a file, the database or an answer of the API.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, TypeGuard, get_args

from src.controllers import private_files
from src.controllers.private_files import PrivateFilesError, plain_directory
from src.database.quota_delivery.quota_journal import (
    _make_private_directory,
    recovery_directory,
)
from src.database.quota_delivery.recovery_reader import _plain_file

FILES = frozenset({"capture.json", "README.txt"})
# The words of `scripts/rekap_capture_browser.py` and `scripts/rekap_capture_privacy.py`.
# The API must not load a browser to know them; a test compares the two lists.
type StoppedReason = Literal[
    "none",
    "selector_not_found",
    "expected_page_not_reached",
    "unexpected_route",
    "date_range_not_verified",
    "invalid_search",
    "browser_error",
    "unread_responses",
]
type ClickFailure = Literal[
    "not_visible",
    "forbidden_name",
    "not_allowed",
    "click_error",
    "click_error_after_route_change",
]
LEAK_CATEGORIES = frozenset(
    {
        "private_values",
        "raw_values",
        "long_digit_runs",
        "masked_nik_patterns",
        "section_pages",
        "section_network",
        "section_blocked",
        "source_dom_text",
        "source_dom_attr",
        "source_dom_tag",
        "source_header_value",
        "source_header_name",
        "source_json_string",
        "source_json_number",
        "source_json_key",
        "source_query_key",
        "source_query_value",
        "source_path_segment",
        "source_body_text",
        "source_storage",
        "source_configuration",
        "source_search_input",
        "source_cookie",
        "source_observation",
    }
)
_COUNTS = ("pages", "requests", "blocked_non_get")
# A capture of ten minutes stays far below. A telephone number, a PIN and the number of a
# customer are all above, so none of them passes as a count.
MOST = 99_999
_MARKER, _RESULT, _CAPTURE = "capture-job.txt", "result.json", "capture"
_MARKED = b"TaskBot made this folder for one Rekap capture and deletes it.\n"


class CaptureFilesError(PrivateFilesError):
    """The folders or the result cannot be used. The text never names a path."""


class CaptureResultError(CaptureFilesError):
    """The capture's process said nothing that can be right. The text does not say what."""


def _unusable() -> CaptureFilesError:
    return CaptureFilesError("The folder of the Rekap captures cannot be used.")


@dataclass(slots=True)
class Draft:
    """The private folder of one job, and the capture once it is published."""

    folder: Path
    _place: Path
    _published: Path | None = field(default=None, init=False)

    def result(self, *, leaked: bool, searched: bool) -> Mapping[str, Any]:
        """What the capture's process said, with nothing in it that is not known.

        `leaked` is what the process's exit code says about leaks, and `searched` what the
        owner asked for. A result that says something else is refused.
        """
        try:
            value = json.loads((self.folder / _RESULT).read_bytes())
        except OSError, ValueError, RecursionError:
            value = None
        if (
            not _known(value)
            or bool(value["leak_hits"]) != leaked
            or (value["counts"]["search_rows"] is not None and not searched)
        ):
            raise _no_result()
        return dict(value)

    def publish(self, name: str) -> None:
        """Keep the capture. It must be complete, and nobody may write to it any more."""
        made, target = self.folder / _CAPTURE, self._place / name
        try:
            complete = (
                plain_directory(made)
                and {path.name for path in made.iterdir()} == FILES
                and all(_plain_file(made / file, True) for file in FILES)
            )
            if not complete:
                raise _unusable()
            if not private_files.exists(self._place):
                self._place.mkdir(parents=True, exist_ok=True)
            made.rename(target)
        except OSError:
            raise _unusable() from None
        self._published = target

    def withdraw(self) -> None:
        if self._published is not None:
            private_files.soon(_remove, self._published)


class CaptureFiles:
    def __init__(self, place: Path) -> None:
        self._captures = place / "rekap-capture"
        self._jobs = place / "rekap-capture-jobs"

    @classmethod
    def local(cls) -> CaptureFiles:
        return cls(recovery_directory().parent)

    def folder(self, job_id: uuid.UUID) -> Path:
        return self._jobs / str(job_id)

    @contextmanager
    def draft(self, job_id: uuid.UUID) -> Iterator[Draft]:
        """A new private folder. A capture that was published in it stays only if nothing
        fails afterwards."""
        folder = self.folder(job_id)
        with ExitStack() as held:
            try:
                private_files.exists(self._jobs)
                _make_private_directory(self._jobs)
                if not held.enter_context(
                    private_files.alone(self._jobs, private_files.LONGEST_PURGE_SECONDS)
                ):
                    raise CaptureFilesError("Another Rekap capture is being made.")
                folder.mkdir(mode=0o700)
                private_files.create_marker(folder / _MARKER, _MARKED)
            except OSError:
                raise _unusable() from None
            draft = Draft(folder, self._captures)
            try:
                yield draft
            except BaseException:
                with suppress(OSError):
                    draft.withdraw()
                raise
            finally:
                # What cannot be deleted now is deleted by `sweep`.
                with suppress(OSError):
                    private_files.soon(_remove, folder)

    def record(self, job_id: uuid.UUID, result: Mapping[str, object]) -> None:
        """Say how the capture went, from the capture's own process."""
        if not _known(result):
            raise _no_result()
        try:
            with (self.folder(job_id) / _RESULT).open("x", encoding="utf-8") as stream:
                json.dump(result, stream)
        except OSError:
            raise _unusable() from None

    def sweep(self) -> int:
        """Delete what a crash left. The answer is how many folders are still there."""
        try:
            if not private_files.exists(self._jobs):
                return 0
            with private_files.alone(self._jobs) as nobody_else:
                folders = list(self._jobs.iterdir()) if nobody_else else []
                return sum(not _deleted(path) for path in folders if _is_job(path))
        except OSError:
            raise _unusable() from None


def _no_result() -> CaptureResultError:
    return CaptureResultError("The capture has no usable result.")


def _is_job(path: Path) -> bool:
    """Whether this module made the folder. Its name may be the ID of something else."""
    try:
        named = str(uuid.UUID(path.name)) == path.name
    except ValueError:
        return False
    return named and plain_directory(path) and private_files.is_marked(path, _MARKER)


def _remove(folder: Path) -> None:
    if private_files.exists(folder.parent):  # No link leads to it.
        private_files.delete_folder(folder, last=_MARKER)


def _deleted(folder: Path) -> bool:
    try:
        _remove(folder)
    except OSError:
        return False
    return True


def _known(result: object) -> TypeGuard[dict[str, Any]]:
    if not isinstance(result, dict) or result.keys() != {"counts", "leak_hits"}:
        return False
    counts, hits = result["counts"], result["leak_hits"]
    return (
        isinstance(counts, dict)
        and counts.keys()
        == {
            *_COUNTS,
            "incomplete",
            "stopped_reason",
            "click_failure_detail",
            "search_rows",
        }
        and all(_is_count(counts[name]) for name in _COUNTS)
        and counts["stopped_reason"] in get_args(StoppedReason.__value__)
        and _is_count(counts["incomplete"])
        and counts["incomplete"] == (counts["stopped_reason"] != "none")
        and counts["click_failure_detail"] in (None, *get_args(ClickFailure.__value__))
        and (counts["search_rows"] is None or _is_count(counts["search_rows"]))
        and isinstance(hits, dict)
        and hits.keys() <= LEAK_CATEGORIES
        and all(_is_count(count) and count > 0 for count in hits.values())
    )


def _is_count(value: object) -> bool:
    return type(value) is int and 0 <= value <= MOST
