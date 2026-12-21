"""Read a report JSON snapshot that another process may be rewriting.

Shared by the API's report readers and the reporter's Rekap shadow summary.
Moved from `src/api/run_totals.py` so services below the API can use it.
"""

import json
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024


class SnapshotTooLargeError(ValueError):
    """The report snapshot exceeds the live reader's size limit."""


def read_report_snapshot(
    path: Path, accepts: Callable[[dict[str, Any]], bool]
) -> dict[str, Any] | None:
    """Read a complete object, with a bounded buffer and the handle closed before parsing."""
    for attempt in range(3):
        try:
            with path.open("rb") as stream:
                if os.fstat(stream.fileno()).st_size > MAX_SNAPSHOT_BYTES:
                    raise SnapshotTooLargeError
                raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
            if len(raw) > MAX_SNAPSHOT_BYTES:
                raise SnapshotTooLargeError
            payload = json.loads(raw)
        except SnapshotTooLargeError:
            raise
        except OSError, UnicodeDecodeError, ValueError, RecursionError:
            payload = None
        if isinstance(payload, dict) and accepts(payload):
            return payload
        if attempt < 2:
            time.sleep(0.02)
    return None
