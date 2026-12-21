"""Inspect and lease existing quota journals for one deduplication transaction."""

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path
from stat import S_ISDIR

from src.database.quota_delivery.quota_journal import QuotaJournal

type JournalDestination = tuple[str, int, str, str, str]


class JournalRefusal(Exception):
    def __init__(self, code: str, outstanding_folders: int = 0) -> None:
        super().__init__(code)
        self.code = code
        self.outstanding_folders = outstanding_folders


def _folders(root: Path) -> dict[str, Path]:
    if root.is_symlink() or root.is_junction():
        raise JournalRefusal("journal_unavailable")
    folders = {}
    for child in root.iterdir():
        if child.is_symlink() or child.is_junction():
            raise JournalRefusal("journal_unavailable")
        if S_ISDIR(child.lstat().st_mode):
            folders[child.name] = child
    return folders


def _database(path: Path, mode: str) -> sqlite3.Connection:
    if path.is_symlink() or not path.is_file():
        raise JournalRefusal("journal_unavailable")
    return sqlite3.connect(
        f"{path.resolve().as_uri()}?mode={mode}", uri=True, timeout=0
    )


def _pending(folder: Path) -> set[int]:
    with closing(_database(folder / "pending.sqlite3", "ro")) as database:
        numbers = set()
        for (payload,) in database.execute("SELECT payload FROM events"):
            nik = json.loads(payload)["nik"]
            if isinstance(nik, bool) or not isinstance(nik, (str, int)):
                raise JournalRefusal("journal_unavailable")
            numbers.add(int(nik))
        return numbers


def pending_numbers(root: Path) -> set[int]:
    """Read a preview of all event payloads without taking or creating a lease."""
    try:
        return set().union(*(_pending(folder) for folder in _folders(root).values()))
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError) as exc:
        raise JournalRefusal("journal_unavailable") from exc


@contextmanager
def hold_journal_leases(
    root: Path, destinations: tuple[JournalDestination, ...]
) -> Iterator[None]:
    """Take fail-fast leases before acquiring PostgreSQL locks."""
    with ExitStack() as leases:
        try:
            folders = _folders(root)
            registry = {
                hashlib.sha256(
                    json.dumps(destination).encode()
                ).hexdigest(): destination
                for destination in destinations
            }
            known = folders.keys() | registry.keys()
            outstanding = 0
            for name in sorted(known):
                folder = folders.get(name)
                if folder is None:
                    destination = registry[name]
                    # A CLI may have created this folder since enumeration. An
                    # existing folder always goes through the inspection-only path.
                    folder = root / name
                    try:
                        folder.mkdir()
                    except FileExistsError:
                        pass
                    else:
                        try:
                            journal = QuotaJournal(root, destination, destination[-1])
                        except RuntimeError as exc:
                            if isinstance(
                                exc.__cause__, sqlite3.OperationalError
                            ) and exc.__cause__.sqlite_errorcode in {
                                sqlite3.SQLITE_BUSY,
                                sqlite3.SQLITE_LOCKED,
                            }:
                                raise JournalRefusal("journal_busy") from exc
                            raise
                        leases.callback(journal.close)
                        outstanding += bool(_pending(folder))
                        continue
                if folder.is_symlink() or folder.is_junction():
                    raise JournalRefusal("journal_unavailable")
                lease = leases.enter_context(
                    closing(_database(folder / "owner.sqlite3", "rw"))
                )
                try:
                    lease.execute("BEGIN EXCLUSIVE")
                except sqlite3.OperationalError as exc:
                    if exc.sqlite_errorcode in {
                        sqlite3.SQLITE_BUSY,
                        sqlite3.SQLITE_LOCKED,
                    }:
                        raise JournalRefusal("journal_busy") from exc
                    raise
                outstanding += bool(_pending(folder))
            if _folders(root).keys() != known:
                raise JournalRefusal("journal_changed")
            if outstanding:
                raise JournalRefusal("journal_events_outstanding", outstanding)
        except (
            OSError,
            sqlite3.Error,
            ValueError,
            KeyError,
            TypeError,
            RuntimeError,
        ) as exc:
            raise JournalRefusal("journal_unavailable") from exc
        yield
