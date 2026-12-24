"""The private folders of the exported shop sessions (parity P10, Parity Q17).

A session export holds cookies that sign in to the shop, so it stays on this PC in one
fixed place: `%LOCALAPPDATA%\\TaskBot\\session-exports\\<operator>\\<WIB time>`. This module
decides alone what is kept there:

- Every export gets a new folder that only this Windows account, the administrators and the
  system may open. An existing folder is never used again.
- `export.json` in it says whether the export is finished. It is written before anything
  else and deleted last, so a crash can never leave files that nobody deletes.
- Only a published export is listed. One per operator stays, for 24 hours at most.
- Only folders with this layout are ever deleted. A link or a junction is not followed, and
  everything else in the place is left alone. That goes for `TaskBot` and everything below
  it. `%LOCALAPPDATA%` itself is Windows' own, and may lie anywhere.

The API process lists and deletes. The worker makes exports and purges. Nothing here opens
the exported files, and no name in an answer or an error comes from them.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.controllers import private_files
from src.controllers.operators import OPERATOR_ID_PATTERN
from src.controllers.private_files import PrivateFilesError, plain_directory
from src.database.quota_delivery.quota_journal import (
    _make_private_directory,
    recovery_directory,
)
from src.database.quota_delivery.recovery_reader import _plain_file

RETENTION = timedelta(hours=24)
# What the exporter writes, beside the profile of its browser.
FILES = (
    "cookies_enriched.json",
    "cookies_playwright.json",
    "cookies_cdp.json",
    "cookies_sqlite.json",
    "storage_state.json",
    "web_storage.json",
    "network_xhr.json",
    "session_summary.json",
)
COUNTS = (
    "cookie_count",
    "xhr_count",
    "local_storage_items",
    "session_storage_items",
    "storage_origins",
)
WIB = timezone(timedelta(hours=7))
_STAMP = "%Y%m%d-%H%M%S"
_STAMP_PATTERN = re.compile(r"[0-9]{8}-[0-9]{6}")
_MARKER = "export.json"
# An export from further in the future comes from a clock that was wrong.
_CLOCK_TOLERANCE = timedelta(minutes=5)


class ExportFilesError(PrivateFilesError):
    """The export folders cannot be used. The text never names a path."""


class ExportInUseError(ExportFilesError):
    """Another program still uses a file, so the export could not be deleted."""


@dataclass(frozen=True, slots=True)
class SessionExport:
    name: str
    operator_id: str
    created_at: datetime
    expires_at: datetime
    files: tuple[str, ...]
    counts: Mapping[str, int]


@dataclass(frozen=True, slots=True)
class _Marker:
    operator_id: str
    published: bool = False
    counts: Mapping[str, int] | None = None


@dataclass(frozen=True, slots=True)
class _Found:
    folder: Path
    created_at: datetime
    # None: the marker is damaged, so nobody can say what the folder holds.
    marker: _Marker | None

    def current(self, now: datetime) -> bool:
        return (
            self.marker is not None
            and self.marker.published
            and self.created_at - _CLOCK_TOLERANCE <= now < self.created_at + RETENTION
        )


@dataclass(slots=True)
class Draft:
    """A new folder. It disappears again, unless it is published and nothing fails."""

    folder: Path
    published: bool = False

    def publish(self) -> None:
        """Keep the export. It must be complete, and nobody may write to it any more."""
        marker = _read_marker(self.folder) if _in_place(self.folder) else None
        if marker is None or marker.counts is None or _saved(self.folder) != FILES:
            raise ExportFilesError("The session export is not complete.")
        _write_marker(self.folder, _Marker(marker.operator_id, True, marker.counts))
        self.published = True


def export_name(operator_id: str, started_at: datetime) -> str:
    # An operator ID has no dot, so the two parts can always be told apart.
    return f"{operator_id}.{_stamp(started_at)}"


def _stamp(moment: datetime) -> str:
    return moment.astimezone(WIB).strftime(_STAMP)


class SessionExports:
    def __init__(self, root: Path) -> None:
        self._root = root

    @classmethod
    def local(cls) -> SessionExports:
        return cls(recovery_directory().parent / "session-exports")

    def folder(self, operator_id: str, started_at: datetime) -> Path:
        return self._root / operator_id / _stamp(started_at)

    def listed(self, now: datetime) -> list[SessionExport]:
        """The exports that can be used, the newest first."""
        return [export for export, _ in self._listed(now)]

    def delete(self, name: str, now: datetime) -> bool:
        """Delete a listed export; False when there is none with this name."""
        for export, folder in self._listed(now):
            if export.name == name:
                try:
                    _remove(folder)
                except OSError:
                    raise ExportInUseError(
                        "A file of the session export is still in use."
                    ) from None
                return True
        return False

    @contextmanager
    def draft(self, operator_id: str, started_at: datetime) -> Iterator[Draft]:
        """A new private folder. Once it is published, the operator's older ones go."""
        folder = self.folder(operator_id, started_at)
        try:
            self._exists()
            _make_private_directory(self._root)
            folder.parent.mkdir(mode=0o700, exist_ok=True)
        except OSError:
            raise _unusable() from None
        if not _unlinked(folder.parent):
            raise _unusable()
        with self._alone(private_files.LONGEST_PURGE_SECONDS) as alone:
            if not alone:
                raise ExportFilesError("Another session export is being made.")
            draft = Draft(folder)
            try:
                folder.mkdir(mode=0o700)
                content = _content(_Marker(operator_id))
                private_files.create_marker(folder / _MARKER, content)
            except OSError:
                raise _unusable() from None
            kept = False
            try:
                yield draft
                kept = draft.published
            finally:
                if not kept:
                    # What cannot be deleted now stays unpublished, and `purge` tries again.
                    with suppress(OSError):
                        private_files.soon(_remove, folder)
            if kept:
                for found in self._found(folder.parent):
                    if found.folder != folder:
                        with suppress(OSError):
                            _remove(found.folder)

    def record(
        self, operator_id: str, started_at: datetime, counts: Mapping[str, int]
    ) -> None:
        """Store the counts of a draft that is ready to be published."""
        folder = self.folder(operator_id, started_at)
        marker = _read_marker(folder) if _in_place(folder) else None
        if marker != _Marker(operator_id) or not _valid(counts):
            raise ExportFilesError("The session export cannot be recorded.")
        _write_marker(folder, _Marker(operator_id, False, dict(counts)))

    def discard(self, operator_id: str, started_at: datetime) -> None:
        """Delete the export of a job that did not succeed, if it left one."""
        folder = self.folder(operator_id, started_at)
        if self._exists() and folder in {
            found.folder for found in self._found(folder.parent)
        }:
            with suppress(OSError):
                private_files.soon(_remove, folder)

    def purge(self, now: datetime) -> int:
        """Delete what may not stay. The answer is how many folders are still there."""
        if not self._exists():
            return 0
        left = 0
        with self._alone() as alone:
            for operator in self._operators():
                current = [
                    found.created_at
                    for found in self._found(operator)
                    if found.current(now)
                ]
                for found in self._found(operator):
                    if found.current(now) and found.created_at == max(current):
                        continue
                    if not alone and not (found.marker and found.marker.published):
                        continue  # It is being made right now.
                    try:
                        _remove(found.folder)
                    except OSError:
                        left += 1
        return left

    def _exists(self) -> bool:
        """Whether there is a place at all. Another account's folder or a link is refused."""
        try:
            return private_files.exists(self._root)
        except OSError:
            raise _unusable() from None

    @contextmanager
    def _alone(self, seconds: float = 0.0) -> Iterator[bool]:
        """Whether no export is being made."""
        with ExitStack() as held:
            try:
                nobody_else = held.enter_context(
                    private_files.alone(self._root, seconds)
                )
            except OSError:
                raise _unusable() from None
            yield nobody_else

    def _operators(self) -> list[Path]:
        try:
            entries = sorted(self._root.iterdir())
        except OSError:
            raise _unusable() from None
        return [
            path
            for path in entries
            if OPERATOR_ID_PATTERN.fullmatch(path.name) and plain_directory(path)
        ]

    def _found(self, operator: Path) -> Iterator[_Found]:
        """The folders of one operator that this module made."""
        try:
            folders = sorted(operator.iterdir())
        except OSError:
            return
        for folder in folders:
            if not _STAMP_PATTERN.fullmatch(folder.name):
                continue
            with suppress(ValueError):
                created_at = datetime.strptime(folder.name, _STAMP).replace(tzinfo=WIB)
                if plain_directory(folder) and private_files.is_marked(folder, _MARKER):
                    marker = _read_marker(folder)
                    if (
                        marker is not None
                        and marker.operator_id.casefold() != operator.name.casefold()
                    ):
                        marker = None
                    yield _Found(folder, created_at, marker)

    def _listed(self, now: datetime) -> list[tuple[SessionExport, Path]]:
        if not self._exists():
            return []
        listed = []
        for operator in self._operators():
            for found in self._found(operator):
                marker = found.marker
                if marker is None or marker.counts is None or not found.current(now):
                    continue
                export = SessionExport(
                    name=export_name(marker.operator_id, found.created_at),
                    operator_id=marker.operator_id,
                    created_at=found.created_at,
                    expires_at=found.created_at + RETENTION,
                    files=_saved(found.folder),
                    counts=marker.counts,
                )
                listed.append((export, found.folder))
        return sorted(listed, key=lambda item: item[0].created_at, reverse=True)


def _unusable() -> ExportFilesError:
    return ExportFilesError("The folder of the session exports cannot be used.")


def _unlinked(operator: Path) -> bool:
    """Whether an operator's folder, `session-exports` and `TaskBot` are real folders."""
    return all(plain_directory(path) for path in (operator, *operator.parents[:2]))


def _in_place(folder: Path) -> bool:
    """Whether no link leads to an export, so that nothing outside the place is changed."""
    return plain_directory(folder) and _unlinked(folder.parent)


def _saved(folder: Path) -> tuple[str, ...]:
    """Which of the exporter's files are there. It writes them to a folder of its own."""
    try:
        inner = [path for path in folder.iterdir() if plain_directory(path)]
    except OSError:
        return ()
    return tuple(
        name for name in FILES if any(_plain_file(path / name, True) for path in inner)
    )


def _valid(counts: object) -> bool:
    return (
        isinstance(counts, Mapping)
        and counts.keys() == set(COUNTS)
        and all(type(count) is int and count >= 0 for count in counts.values())
    )


def _read_marker(folder: Path) -> _Marker | None:
    try:
        value: Any = json.loads((folder / _MARKER).read_text(encoding="utf-8"))
        marker = _Marker(value["operator_id"], value["published"], value["counts"])
    except OSError, ValueError, TypeError, KeyError, RecursionError:
        return None
    if (
        not isinstance(marker.operator_id, str)
        or not OPERATOR_ID_PATTERN.fullmatch(marker.operator_id)
        or not isinstance(marker.published, bool)
        or not (
            _valid(marker.counts) or (marker.counts is None and not marker.published)
        )
    ):
        return None
    return marker


def _content(marker: _Marker) -> bytes:
    return json.dumps(
        {
            "operator_id": marker.operator_id,
            "published": marker.published,
            "counts": marker.counts,
        }
    ).encode()


def _write_marker(folder: Path, marker: _Marker) -> None:
    changed = folder / f"{_MARKER}.new"
    try:
        changed.write_bytes(_content(marker))
        changed.replace(folder / _MARKER)
    except OSError:
        raise _unusable() from None


def _remove(folder: Path) -> None:
    """Delete one export, its marker last, so that a deletion that failed is repeated."""
    if not os.path.lexists(folder):
        return
    if not _in_place(folder):
        raise NotADirectoryError("A link leads to the session export.")
    private_files.delete_folder(folder, last=_MARKER)
