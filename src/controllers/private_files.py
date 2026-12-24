"""Careful steps in the folders that a shop login writes to (parity P10 and P11).

Such a login leaves files that can sign in to the shop or name a customer, so they lie in
folders under `%LOCALAPPDATA%\\TaskBot` that only this Windows account, the administrators
and the system may open. The modules that own such a folder decide what stays there. These
steps never follow a link or a junction, and no error here names a path to anybody.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread
from typing import Any

from src.controllers.worker_ownership import _lock
from src.database.quota_delivery.recovery_reader import (
    _is_reparse_point,
    _plain_file,
    _root_state,
)

_LOCK = "in-use.lock"
# Windows closes the files of a process a moment after the process has ended.
_CLOSING_SECONDS = 5.0
LONGEST_PURGE_SECONDS = 3.0  # A purge that still works then has much to delete.


class PrivateFilesError(RuntimeError):
    """A private folder cannot be used. The text never names a path."""


def exists(root: Path) -> bool:
    """Whether the place is there. Another account's folder or a link is an `OSError`.

    `TaskBot` comes first: behind a link there, the place would only look missing.
    """
    for path in (root.parent, root):
        state = _root_state(path, administrators=True)
        if state == "directory_missing":
            return False
        if state != "empty":
            raise OSError("This folder is not a plain one of this account.")
    return True


@contextmanager
def alone(root: Path, seconds: float = 0.0) -> Iterator[bool]:
    """Whether nobody else works in the place. The system ends this with the process.

    A login waits some `seconds` for a purge, because the owner has confirmed it already.
    """
    deadline = time.monotonic() + seconds
    with (root / _LOCK).open("a+b") as stream:
        while not (nobody_else := _lock(stream)) and time.monotonic() < deadline:
            time.sleep(0.05)
        yield nobody_else


def create_marker(path: Path, content: bytes) -> None:
    """Put the first file into a new folder, on the disk before anything secret is."""
    with path.open("xb") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def is_marked(folder: Path, marker: str) -> bool:
    """Whether TaskBot made a folder. A crash can leave one without its first file."""
    if _plain_file(folder / marker, True):
        return True
    try:
        return next(folder.iterdir(), None) is None
    except OSError:
        return False


def plain_directory(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return False
    return stat.S_ISDIR(info.st_mode) and not _is_reparse_point(info)


def soon(delete: Callable[[Path], None], folder: Path) -> None:
    """Delete a folder whose browser has just ended."""
    deadline = time.monotonic() + _CLOSING_SECONDS
    while True:
        try:
            return delete(folder)
        except NotADirectoryError:
            raise
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.1)


def delete_folder(folder: Path, last: str | None = None) -> None:
    """Delete a folder and its file `last` at the end, so what failed can be repeated."""
    if not os.path.lexists(folder):
        return
    if not plain_directory(folder):
        raise NotADirectoryError("A link leads to the folder.")
    failed: list[OSError] = []

    def retry(function: Any, path: str, error: BaseException) -> None:
        if isinstance(error, FileNotFoundError):
            return  # Another process deletes it too.
        try:
            if function not in (os.unlink, os.rmdir) or _is_reparse_point(
                os.lstat(path)
            ):
                raise error
            os.chmod(path, stat.S_IRWXU)  # A read-only file must not stay for ever.
            function(path)
        except FileNotFoundError:
            return
        except OSError as exc:
            failed.append(exc)

    def delete(path: Path) -> None:
        if plain_directory(path):
            shutil.rmtree(path, onexc=retry)
            return
        try:
            os.unlink(path)  # A link goes, never what it points to.
        except OSError as exc:
            retry(os.unlink, str(path), exc)

    try:
        for path in list(folder.iterdir()):
            if path.name != last:
                delete(path)
        if last is not None and not failed:
            delete(folder / last)
        if not failed:
            folder.rmdir()
    except FileNotFoundError:
        return
    if failed:
        raise failed[0]


@contextmanager
def temporary_files(folder: Path) -> Iterator[Path]:
    """Keep the temporary files of this process and its browser in the private folder."""
    temporary = folder / "temporary"
    try:
        temporary.mkdir()
    except OSError:
        raise PrivateFilesError("The job has no private folder.") from None
    os.environ.update(dict.fromkeys(("TEMP", "TMP", "TMPDIR"), str(temporary)))
    yield temporary
    shutil.rmtree(temporary, ignore_errors=True)


@contextmanager
def repeating(name: str, purge: Callable[[str], str], seconds: float) -> Iterator[None]:
    """Purge now, and again and again beside the runs of a worker.

    `purge` gets what it said the last time, so it can say the same thing only once.
    """
    first, ended = Event(), Event()

    def repeat() -> None:
        problem = ""
        while not ended.is_set():
            problem = purge(problem)
            first.set()
            ended.wait(seconds)

    Thread(target=repeat, name=name, daemon=True).start()
    first.wait(30)
    try:
        yield
    finally:
        ended.set()


def purged(what: str, purge: Callable[[], int], known: str) -> str:
    """Delete what may not stay; says once why some of it is still there."""
    try:
        left = purge()
        problem = f"{left} old {what} are still in use." if left else ""
    except Exception as exc:  # noqa: BLE001 - it must never end the sales.
        problem = f"Old {what} were not deleted: {type(exc).__name__}."
    if problem and problem != known:
        print(f"{problem} TaskBot tries again.", file=sys.stderr, flush=True)
    return problem
