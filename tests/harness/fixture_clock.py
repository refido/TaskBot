"""Set the Windows CLI fixture's local clock zone without changing the host."""

import ctypes
import os
from datetime import datetime, timedelta


def set_wib() -> None:
    # Windows CRT parses TZ with the offset west of UTC. Python's local-time
    # conversions and the product's no-argument astimezone() use that CRT.
    os.environ["TZ"] = "WIB-7"
    tzset = ctypes.CDLL("ucrtbase")._tzset
    tzset.argtypes = []
    tzset.restype = None
    tzset()
    boundary = datetime.fromisoformat("2026-12-01T00:05:00+07:00")
    if boundary.astimezone().utcoffset() != timedelta(hours=7):
        raise RuntimeError("Could not set the isolated month fixture clock to WIB")
