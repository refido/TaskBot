"""Read committed quota journal snapshots without opening the writer or its lease."""

from __future__ import annotations

import ctypes
import json
import os
import re
import sqlite3
import stat
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from ctypes import wintypes
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from src.database.quota_delivery.quota_journal import (
    LEASE_FILE,
    _journal_folder,
    review_event_filter,
)
from src.database.quota_delivery.rekap_settlement_store import STORE_FILE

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
    # A crash cut a write short, and nothing else is wrong. A writer that opens the file
    # undoes that write.
    needs_rollback: bool = False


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


@contextmanager
def _windows_owner_sid(path: Path) -> Iterator[ctypes.c_void_p]:
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    owner_sid = ctypes.c_void_p()
    descriptor = ctypes.c_void_p()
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
    try:
        yield owner_sid
    finally:
        kernel.LocalFree(descriptor)


@contextmanager
def _windows_user_sid() -> Iterator[ctypes.c_void_p]:
    """The Windows account of this process."""
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    token = wintypes.HANDLE()
    if not security.OpenProcessToken(wintypes.HANDLE(-1), 0x0008, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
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
        yield ctypes.c_void_p(
            ctypes.cast(information, ctypes.POINTER(ctypes.c_void_p))[0]
        )
    finally:
        kernel.CloseHandle(token)


def _windows_owner_is_current_user(path: Path) -> bool:
    """Compare the journal directory's owner SID to the API process token."""
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    with _windows_user_sid() as token_sid, _windows_owner_sid(path) as owner_sid:
        return bool(
            owner_sid.value
            and token_sid.value
            and security.EqualSid(token_sid, owner_sid)
        )


def _administrators_own(path: Path) -> bool:
    """Whether the built-in Administrators group owns it, as after an elevated start.

    Only an administrator of this PC can make that group the owner.
    """
    if os.name != "nt":
        return False
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    with _windows_owner_sid(path) as owner_sid:
        # 26 is WinBuiltinAdministratorsSid.
        return bool(owner_sid.value and security.IsWellKnownSid(owner_sid, 26))


def _is_reparse_point(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _expected_owner(path: Path, info: os.stat_result) -> bool:
    if os.name == "nt":
        return _windows_owner_is_current_user(path)
    return hasattr(os, "geteuid") and info.st_uid == os.geteuid()


def _trusted(path: Path, info: os.stat_result, administrators: bool) -> bool:
    return _expected_owner(path, info) or (administrators and _administrators_own(path))


def _parse_event(row: tuple[object, ...], operator: str | None) -> JournalEvent:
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
    if not isinstance(payload, dict) or (
        operator is not None and payload.get("operator_id") != operator
    ):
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
    folder: Path,
    operator: str | None,
    *,
    was_listed: bool,
    review_only: bool = False,
    state_only: bool = False,
    administrators: bool = False,
    unused_is_empty: bool = False,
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
        if not _trusted(folder, info, administrators):
            return JournalSnapshot("identity_mismatch")
        if unused_is_empty and _never_used(folder, administrators):
            return JournalSnapshot("empty")
        path = folder / "pending.sqlite3"
        file_info = path.lstat()
        if _is_reparse_point(file_info) or not stat.S_ISREG(file_info.st_mode):
            return JournalSnapshot("unreadable")
        if not _trusted(path, file_info, administrators):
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
            if state_only:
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
        return _failure(exc, path)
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


def _plain_file(path: Path, administrators: bool = False) -> bool:
    try:
        info = path.lstat()
        return (
            not _is_reparse_point(info)
            and stat.S_ISREG(info.st_mode)
            and _trusted(path, info, administrators)
        )
    except OSError:
        return False


def _never_used(folder: Path, administrators: bool) -> bool:
    """Whether a crash ended the very first opening, before anything was stored.

    The writer makes the folder, the lease and an empty file before its first commit.
    Without this a new operator could never start, and its journal would stop the others.
    """
    sizes: dict[str, int] = {}
    for path in folder.iterdir():
        if not _plain_file(path, administrators):
            return False
        sizes[path.name] = path.lstat().st_size
    if "pending.sqlite3" not in sizes:
        return sizes.keys() <= {LEASE_FILE}
    return sizes["pending.sqlite3"] == 0 and sizes.keys() <= {
        LEASE_FILE,
        "pending.sqlite3",
        "pending.sqlite3-journal",
    }


def _failure(error: sqlite3.Error, path: Path) -> JournalSnapshot:
    code = getattr(error, "sqlite_errorcode", 0)
    if code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return JournalSnapshot("busy")
    return JournalSnapshot(
        "unreadable",
        needs_rollback=code == sqlite3.SQLITE_READONLY_ROLLBACK
        and _plain_file(Path(f"{path}-journal")),
    )


def _root_state(root: Path, administrators: bool = False) -> JournalState:
    """`empty` when the recovery root is a plain folder of this Windows account."""
    try:
        info = root.lstat()
        if (
            not root.is_absolute()
            or _is_reparse_point(info)
            or not stat.S_ISDIR(info.st_mode)
        ):
            return "unreadable"
        trusted = _trusted(root, info, administrators)
        return "empty" if trusted else "identity_mismatch"
    except FileNotFoundError:
        # A missing journal must be distinguished from a completely read empty root.
        return "directory_missing"
    except OSError:
        return "unreadable"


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


def read_fence_journal(folder: Path, operator: str) -> JournalSnapshot:
    """Every event that another operator's sale must respect, read-only.

    The Administrators group may own the journal. TaskBot leaves one when it was started
    as administrator, and that operator's runs go on using it. Any other account's
    journal stays an `identity_mismatch`.
    """
    return _read(
        folder, operator, was_listed=False, administrators=True, unused_is_empty=True
    )


def read_every_journal(
    root: Path, go_on: Callable[[], None] = lambda: None
) -> dict[Path, JournalSnapshot] | None:
    """Every journal of this Windows account by its folder, read-only; None when unknown.

    For a program that must not miss an open sale and cannot tell whose journal has it. The
    folder's name hides the operator, table and database that it serves. A journal whose
    stored Rekap decisions are not a plain file of this account is `unreadable`. `go_on` runs
    before each folder and may raise to end the work.
    """
    state = _root_state(root, administrators=True)
    if state == "directory_missing":
        return {}
    if state != "empty":
        return None
    try:
        folders = [path for path in root.iterdir() if _FOLDER.fullmatch(path.name)]
    except OSError:
        return None
    found = {}
    for folder in folders:
        go_on()
        found[folder] = _read(
            folder, None, was_listed=True, administrators=True, unused_is_empty=True
        )
        decisions = folder / STORE_FILE
        if os.path.lexists(decisions) and not _plain_file(decisions, True):
            found[folder] = JournalSnapshot("unreadable")
    return found


def read_own_journal(
    location: JournalLocation,
    operator: str,
    table: str,
    *,
    administrators: bool = False,
) -> JournalSnapshot:
    """One operator's journal, for a process that then writes to it by itself.

    The recovery root is checked too, as in the inventory, and so are the lease and the
    stored Rekap decisions beside the journal. Write only when the state is `empty` or
    `outstanding`, or with `needs_rollback`.
    """
    state = _root_state(location.root, administrators)
    if state == "directory_missing":
        return JournalSnapshot("empty")
    if state != "empty":
        return JournalSnapshot(state)
    folder = location.folder(operator, table)
    snapshot = _read(
        folder,
        operator,
        was_listed=False,
        administrators=administrators,
        unused_is_empty=True,
    )
    if snapshot.state not in ("empty", "outstanding") and not snapshot.needs_rollback:
        return snapshot
    lease, decisions = folder / LEASE_FILE, folder / STORE_FILE
    for path in (lease, decisions):
        if os.path.lexists(path) and not _plain_file(path, administrators):
            return JournalSnapshot("unreadable")
    if decisions.exists():
        try:
            with closing(
                sqlite3.connect(f"{decisions.as_uri()}?mode=ro", uri=True, timeout=0)
            ) as db:
                db.execute("SELECT 1 FROM sqlite_master").fetchone()
        except sqlite3.Error as exc:
            return _failure(exc, decisions)
    return snapshot


def needs_owner_check(location: JournalLocation, operator: str, table: str) -> bool:
    """Whether the owner must check this journal before the operator's next run.

    The claim and the reason that a queued run shows both ask this. A run may go on with
    a journal of the Administrators group while nothing is open in it. Recovery by itself
    never writes to one.
    """
    own = read_own_journal(location, operator, table)
    if own.state not in ("identity_mismatch", "unreadable") or own.needs_rollback:
        return False
    shared = read_own_journal(location, operator, table, administrators=True)
    return shared.state not in ("empty", "busy")


def read_journals(
    location: JournalLocation, operators: dict[str, str]
) -> JournalInventory:
    root = location.root
    state = _root_state(root)
    try:
        if state == "empty":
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
        _read(folder, None, was_listed=True, state_only=True).state
        for folder in listed - set(expected.values())
    ]
    return JournalInventory(
        "present",
        snapshots,
        sum(state != "empty" for state in others),
        "outstanding" in others,
        any(state not in ("empty", "outstanding") for state in others),
    )
