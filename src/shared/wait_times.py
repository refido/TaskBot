"""The four configurable wait times (#25, DEC-107): names, defaults, ranges and checks.

`.env` (CLI), the database settings (API runs), the API and the page objects all use these
definitions. A wait can be made longer, never shorter than its default, and a longer wait
never proves that no sale happened (F836).

An invalid value never stops a run: the default is used and a `WaitWarning` says so. The
warning never repeats the value, because a wrong line can hold anything.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

WaitProblem = Literal["not_a_number", "out_of_range"]

# ASCII digits with an optional decimal point. `float()` alone also takes "1e1", "nan"
# and "1_0", and a decimal comma would be read differently from what was meant.
_SECONDS = re.compile(r"[0-9]+(?:\.[0-9]+)?", re.ASCII)


@dataclass(frozen=True, slots=True)
class WaitTime:
    """One wait. `slow_seconds` is the advice for a slow connection or a slow shop."""

    field: str
    default_seconds: float
    slow_seconds: tuple[float, float]
    maximum_seconds: float

    @property
    def variable(self) -> str:
        return f"TASKBOT_{self.field.upper()}"

    def problem(self, value: object) -> WaitProblem | None:
        """Why `value` cannot be used as seconds, or None when it can."""
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "not_a_number"
        if isinstance(value, float) and not math.isfinite(value):
            return "not_a_number"
        if self.default_seconds <= value <= self.maximum_seconds:
            return None
        return "out_of_range"


@dataclass(frozen=True, slots=True)
class WaitWarning:
    """An invalid value was replaced by the default. The value itself is not kept."""

    wait: WaitTime
    reason: WaitProblem


# After the slider is released, on every attempt: the puzzle must disappear.
PUZZLE_RESULT = WaitTime("wait_puzzle_result_seconds", 3.5, (6.0, 8.0), 10.0)
# Each of the first two pictures after PROSES PENJUALAN. Later attempts keep the default,
# because the retry loop asks for both pictures twice per attempt.
PUZZLE_IMAGE = WaitTime("wait_puzzle_image_seconds", 5.0, (10.0, 15.0), 20.0)
# After the puzzle: the return-home button, the only evidence of a sale.
SALE_RESULT = WaitTime("wait_sale_result_seconds", 10.0, (15.0, 20.0), 30.0)
# After the first login of a run: the stock figure on the dashboard.
LOGIN_STOCK = WaitTime("wait_login_stock_seconds", 5.0, (10.0, 20.0), 30.0)

WAIT_TIMES = (PUZZLE_RESULT, PUZZLE_IMAGE, SALE_RESULT, LOGIN_STOCK)
WAIT_FIELDS = tuple(wait.field for wait in WAIT_TIMES)


@dataclass(frozen=True, slots=True)
class WaitTimes:
    """The waits that one run was given, in milliseconds by field name."""

    chosen: tuple[tuple[str, int], ...] = ()
    warnings: tuple[WaitWarning, ...] = ()

    def ms(self, wait: WaitTime) -> int | None:
        """The chosen wait, or None: the page code keeps its own default."""
        return dict(self.chosen).get(wait.field)

    @classmethod
    def from_env(cls, source: Mapping[str, str]) -> WaitTimes:
        """Read the `TASKBOT_WAIT_*_SECONDS` lines. Missing or empty keeps the default."""
        chosen: list[tuple[str, int]] = []
        warnings: list[WaitWarning] = []
        for wait in WAIT_TIMES:
            text = source.get(wait.variable, "").strip()
            if not text:
                continue
            seconds = float(text) if _SECONDS.fullmatch(text) else math.nan
            reason = wait.problem(seconds)
            if reason is None:
                chosen.append((wait.field, round(seconds * 1000)))
            else:
                warnings.append(WaitWarning(wait, reason))
        return cls(tuple(chosen), tuple(warnings))


def waits_of(config: object) -> WaitTimes:
    """The waits of a run's configuration. One without them keeps every default."""
    waits = getattr(config, "waits", None)
    return waits if isinstance(waits, WaitTimes) else WaitTimes()


def log_wait_warnings(waits: WaitTimes, logger: Any) -> None:
    """Say in the run's log which waits use the default instead of an invalid value."""
    for warning in waits.warnings:
        wait = warning.wait
        problem = (
            "is not a number such as 7.5"
            if warning.reason == "not_a_number"
            else "is outside its range"
        )
        logger.bind(
            event="settings.wait_default_used",
            setting=wait.variable,
            reason=warning.reason,
            used_seconds=wait.default_seconds,
        ).warning(
            f"{wait.variable} {problem}. This run uses the default of "
            f"{wait.default_seconds:g} seconds (allowed: {wait.default_seconds:g} to "
            f"{wait.maximum_seconds:g})."
        )
