"""The wait that keeps a real-clock browser test inside one WIB day."""

from datetime import datetime, timedelta, timezone

import pytest
from conftest import _until_a_day_fits

WIB = timezone(timedelta(hours=7))


@pytest.mark.parametrize(
    ("clock", "seconds"),
    [
        ("00:00:00", 90),
        ("00:01:29", 1),
        ("00:01:30", 0),
        ("12:00:00", 0),
        ("23:56:59", 0),
        ("23:57:00", 270),
        ("23:59:58", 92),
    ],
)
def test_a_test_starts_only_when_its_day_has_room(clock: str, seconds: int) -> None:
    now = datetime.fromisoformat(f"2026-12-31T{clock}").replace(tzinfo=WIB)
    assert _until_a_day_fits(now) == seconds
