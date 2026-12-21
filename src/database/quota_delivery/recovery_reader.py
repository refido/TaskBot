"""Read committed quota journal snapshots without opening the writer or its lease."""

from __future__ import annotations

import ctypes
import json
import os
import re
import sqlite3
import stat
import uuid
from contextlib import closing
from ctypes import wintypes
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from src.database.quota_delivery.quota_journal import (
    _journal_folder,
    review_event_filter,
)

type JournalState = Literal[
    "empty",
    "outstanding",
    "busy",
    "unreadable",
    "directory_missing",
    "identity_mismatch",
]
_FOLDER = re.compile(r"[0-9a-f]{64}")
_RUN_ID = re.compile(r"[0-9]{8}_[0-9]{6}_[0-9a-f]{4}")


def review_report_reference(source: str, operator: str) -> str | None:
    path = Path(source)
    if (
        path.name == "items.jsonl"
        and path.parent.name == operator
        and path.parent.parent.name == "operators"
    ):
        run_id = path.parent.parent.parent.name
        if _RUN_ID.fullmatch(run_id):
            return run_id
    return None


@dataclass(frozen=True, slots=True)
class JournalEvent:
    event_id: uuid.UUID
    ready: int
    source: str
    customer_number: str | None
    started_at: str | None
    finished_at: str | None
    api_run_id: str | None = None
    # A mode 1 hold (deferred or marked for review), not the active checkpoint (F624).
    review: bool = False


@dataclass(frozen=True, slots=True)
class JournalSnapshot:
    state: JournalState
    events: tuple[JournalEvent, ...] = ()


@dataclass(frozen=True, slots=True)
class JournalInventory:
    directory_state: JournalState | Literal["present"]
    operators: dict[str, JournalSnapshot]
    other_journal_count: int | None
    other_outstanding: bool
    other_unreadable: bool


@dataclass(frozen=True, slots=True)
class JournalLocation:
    root: Path
    host: str
    port: int
    database: str

    def folder(self, operator: str, table: str) -> Path:
        return _journal_folder(
            self.root, (self.host.casefold(), self.port, self.database, table, operator)
        )


def _windows_owner_is_current_user(path: Path) -> bool:
    """Compare the journal directory's owner SID to the API process token."""
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    token = wintypes.HANDLE()
    if not security.OpenProcessToken(wintypes.HANDLE(-1), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    descriptor = ctypes.c_void_p()
    try:
        size = wintypes.DWORD()
        security.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        if not size.value:
            raise ctypes.WinError(ctypes.get_last_error())
        information = ctypes.create_string_buffer(size.value)
        if not security.GetTokenInformation(
            token, 1, information, size, ctypes.byref(size)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        token_sid = ctypes.cast(information, ctypes.POINTER(ctypes.c_void_p))[0]
        owner_sid = ctypes.c_void_p()
        code = security.GetNamedSecurityInfoW(
            ctypes.c_wchar_p(str(path)),
            1,
            1,
            ctypes.byref(owner_sid),
            None,
            None,
            None,
            ctypes.byref(descriptor),
        )
        if code:
            raise ctypes.WinError(code)
        return bool(
            owner_sid.value
            and token_sid
            and security.EqualSid(ctypes.c_void_p(token_sid), owner_sid)
        )
    finally:
        if descriptor.value:
            kernel.LocalFree(descriptor)
        kernel.CloseHandle(token)


def _is_reparse_point(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _expected_owner(path: Path, info: os.stat_result) -> bool:
    if os.name == "nt":
        return _windows_owner_is_current_user(path)
    return hasattr(os, "geteuid") and info.st_uid == os.geteuid()


def _parse_event(row: tuple[object, ...], operator: str) -> JournalEvent:
    raw_id, ready, source, raw_payload = row
    if not isinstance(raw_id, str) or not isinstance(source, str):
        raise TypeError
    event_id = uuid.UUID(raw_id)
    if str(event_id) != raw_id or event_id.version != 4:
        raise ValueError
    if (
        not isinstance(raw_payload, str)
        or not isinstance(ready, int)
        or ready not in (0, 1, 2)
    ):
        raise ValueError
    payload = json.loads(raw_payload)
    if not isinstance(payload, dict) or payload.get("operator_id") != operator:
        raise ValueError
    number = payload.get("nik")
    if not isinstance(number, str):
        raise TypeError
    start, finish = payload.get("started_at"), payload.get("finished_at")
    api_run = payload.get("api_run_id")
    return JournalEvent(
        event_id,
        ready,
        source,
        number if re.fullmatch(r"[0-9]{16}", number) else None,
        start if isinstance(start, str) else None,
        finish if isinstance(finish, str) else None,
        api_run if isinstance(api_run, str) else None,
    )


def _read(
    folder: Path, operator: str | None, *, was_listed: bool, review_only: bool = False
) -> JournalSnapshot:
    try:
        info = folder.lstat()
    except FileNotFoundError:
        return JournalSnapshot("unreadable" if was_listed else "empty")
    except OSError:
        return JournalSnapshot("unreadable")
    try:
        if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
            return JournalSnapshot("unreadable")
        if not _expected_owner(folder, info):
            return JournalSnapshot("identity_mismatch")
        path = folder / "pending.sqlite3"
        file_info = path.lstat()
        if _is_reparse_point(file_info) or not stat.S_ISREG(file_info.st_mode):
            return JournalSnapshot("unreadable")
        if not _expected_owner(path, file_info):
            return JournalSnapshot("identity_mismatch")
        with path.open("rb") as handle:
            header = handle.read(20)
        # TaskBot uses rollback journaling. Opening an unexpected WAL database
        # can create or update shared-memory files even with mode=ro.
        if header[:16] != b"SQLite format 3\x00" or header[18:20] != b"\x01\x01":
            return JournalSnapshot("unreadable")
        with closing(
            sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=0)
        ) as db:
            if operator is None:
                any_event = db.execute("SELECT 1 FROM events LIMIT 1").fetchone()
                return JournalSnapshot("outstanding" if any_event else "empty")
            review = review_event_filter(db)
            # json_extract fails the whole query on one malformed payload; that row is
            # reported unreadable below, so only valid payloads are classified.
            query = (
                "SELECT id, ready, source, payload, "
                f"CASE WHEN json_valid(payload) THEN ({review}) ELSE 0 END FROM events"
            )
            if review_only:
                query += f" WHERE {review} AND json_extract(payload, '$.operator_id')=?"
            rows = db.execute(
                query + " ORDER BY sequence", (operator,) if review_only else ()
            ).fetchall()
    except sqlite3.Error as exc:
        code = getattr(exc, "sqlite_errorcode", 0) & 0xFF
        return JournalSnapshot(
            "busy"
            if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
            else "unreadable"
        )
    except OSError:
        return JournalSnapshot("unreadable")
    events = []
    state: JournalState = "outstanding" if rows else "empty"
    for row in rows:
        try:
            events.append(replace(_parse_event(row[:4], operator), review=bool(row[4])))
        except ValueError, TypeError, RecursionError:
            state = "unreadable"
    return JournalSnapshot(state, tuple(events))


def operator_review_fenced(root: Path, operator: str) -> bool:
    """Fence a run without quota delivery when this operator has readable holds."""
    try:
        info = root.lstat()
        if (
            _is_reparse_point(info)
            or not stat.S_ISDIR(info.st_mode)
            or not _expected_owner(root, info)
        ):
            return False
        folders = tuple(path for path in root.iterdir() if _FOLDER.fullmatch(path.name))
    except OSError:
        return False
    return any(
        _read(folder, operator, was_listed=True, review_only=True).events
        for folder in folders
    )


def read_operator_review(
    location: JournalLocation, operator: str, table: str
) -> JournalSnapshot:
    return _read(
        location.folder(operator, table), operator, was_listed=False, review_only=True
    )


def read_operator_journal(folder: Path, operator: str) -> JournalSnapshot:
    """Every event of one operator's journal folder, read-only (manual correction)."""
    return _read(folder, operator, was_listed=False)


def read_journals(
    location: JournalLocation, operators: dict[str, str]
) -> JournalInventory:
    root = location.root
    state: JournalState = "empty"
    try:
        # A missing journal must be distinguished from a completely read empty root.
        info = root.lstat()
        if (
            not root.is_absolute()
            or _is_reparse_point(info)
            or not stat.S_ISDIR(info.st_mode)
        ):
            state = "unreadable"
        elif not _expected_owner(root, info):
            state = "identity_mismatch"
        else:
            folders = tuple(
                path for path in root.iterdir() if _FOLDER.fullmatch(path.name)
            )
    except FileNotFoundError:
        state = "directory_missing"
    except OSError:
        state = "unreadable"
    if state != "empty":
        return JournalInventory(
            state,
            dict.fromkeys(operators, JournalSnapshot(state)),
            None,
            False,
            True,
        )
    expected = {key: location.folder(key, table) for key, table in operators.items()}
    listed = set(folders)
    snapshots = {
        key: _read(folder, key, was_listed=folder in listed)
        for key, folder in expected.items()
    }
    others = [
        _read(folder, None, was_listed=True).state
        for folder in listed - set(expected.values())
    ]
    return JournalInventory(
        "present",
        snapshots,
        sum(state != "empty" for state in others),
        "outstanding" in others,
        any(state not in ("empty", "outstanding") for state in others),
    )
