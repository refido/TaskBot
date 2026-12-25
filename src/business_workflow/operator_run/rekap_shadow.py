"""Read-only comparison over a bounded Rekap reader."""

from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from os import getenv
from typing import Protocol, TypedDict

from src.business_workflow.operator_run.rekap_matching import (
    WIB,
    Attempt,
    RekapError,
    RekapRow,
    SaleNotSelectable,
    Verdict,
    detail_matches,
    instant,
    masked,
)


def enabled() -> bool:
    return getenv("TASKBOT_REKAP_SHADOW", "0").strip() == "1"


@dataclass(frozen=True)
class Settings:
    seconds: int = 120
    requests: int = 40
    interval_ms: int = 500
    rereads: int = 2
    reread_seconds: int = 30
    skew: int = 5
    window_seconds: int = 300

    @classmethod
    def from_environment(cls) -> Settings:
        values = {}
        for name, default, minimum, maximum in (
            ("seconds", 120, 1, 120),
            ("requests", 40, 3, 100),
            ("interval_ms", 500, 500, 5000),
            ("rereads", 2, 0, 2),
            ("reread_seconds", 30, 1, 120),
            ("skew", 5, 0, 60),
            ("window_seconds", 300, 1, 900),
        ):
            try:
                value = int(getenv("TASKBOT_REKAP_" + name.upper(), str(default)))
            except ValueError:
                raise RekapError("invalid_settings") from None
            if not minimum <= value <= maximum:
                raise RekapError("invalid_settings")
            values[name] = value
        return cls(**values)


class Reader(Protocol):
    def snapshot(self, day: date) -> list[RekapRow]: ...
    def search(self, day: date, number: str) -> list[RekapRow]: ...
    def detail(self, day: date, row: RekapRow) -> object: ...
    def wait(self, seconds: int) -> None: ...


class Result(TypedDict):
    event_id: str | None
    masked_number: str | None
    confirmed: bool
    verdict: Verdict
    reason: str
    visible_after_seconds: float | None


def set_result(
    result: Result,
    verdict: Verdict,
    reason: str,
    visible_after_seconds: float | None = None,
) -> None:
    result["verdict"] = verdict
    result["reason"] = reason
    result["visible_after_seconds"] = visible_after_seconds


def touched_days(start: datetime, end: datetime) -> list[date]:
    first = start.astimezone(WIB).date()
    last = end.astimezone(WIB).date()
    return [first + timedelta(days=days) for days in range((last - first).days + 1)]


class Comparison:
    def __init__(self, attempts: list[Attempt], settings: Settings) -> None:
        self.settings = settings
        self.attempts = attempts
        self.results: list[Result] = [
            {
                "event_id": attempt.event_id,
                "masked_number": masked(attempt.number),
                "confirmed": attempt.confirmed,
                "verdict": "error",
                "reason": "not_checked",
                "visible_after_seconds": None,
            }
            for attempt in attempts
        ]
        self.days: list[dict[str, object]] = []
        self.reasons: set[str] = set()

    def payload(self) -> dict[str, object]:
        counts = Counter(result["verdict"] for result in self.results)
        return {
            "counts": {
                key: counts[key]
                for key in ("match", "no_match_yet", "ambiguous", "error")
            },
            "reasons": sorted(
                self.reasons | {result["reason"] for result in self.results}
            ),
            "days": self.days,
            "attempts": self.results,
        }

    def run(self, reader: Reader, started: datetime, finished: datetime) -> None:
        snapshots: dict[date, list[RekapRow]] = {}
        windows: dict[int, tuple[datetime, datetime]] = {}
        claimed: set[str] = set()
        earliest = instant(started)
        days = set(touched_days(started, finished))
        for index, attempt in enumerate(self.attempts):
            try:
                window = attempt.window(
                    self.settings.skew, self.settings.window_seconds
                )
                attempt.candidates([], self.settings.skew, self.settings.window_seconds)
                windows[index] = window
                days.update(touched_days(*window))
                earliest = min(earliest, instant(window[0]))
            except RekapError as exc:
                set_result(self.results[index], verdict="ambiguous", reason=str(exc))

        for day in sorted(days):
            snapshots[day] = reader.snapshot(day)

        visible_pass = dict.fromkeys(snapshots, 0)
        for check in range(self.settings.rereads + 1):
            missing: set[date] = set()
            claimed.clear()
            candidates = {
                index: self._candidates(index, windows, snapshots) for index in windows
            }
            owners = Counter(
                row.report_id for rows in candidates.values() for row in rows
            )
            for index, rows in candidates.items():
                if not self.attempts[index].confirmed:
                    continue
                result = self.results[index]
                if not rows:
                    set_result(
                        result,
                        verdict="no_match_yet",
                        reason="confirmed_missing",
                        visible_after_seconds=None,
                    )
                    missing.update(touched_days(*windows[index]))
                elif (
                    len(rows) != 1
                    or owners[rows[0].report_id] != 1
                    or self._pre_click(index, rows[0])
                ):
                    set_result(
                        result,
                        verdict="ambiguous",
                        reason="confirmed_attribution_ambiguous",
                        visible_after_seconds=None,
                    )
                else:
                    row = rows[0]
                    claimed.add(row.report_id)
                    lag = result["visible_after_seconds"]
                    if lag is None and result["reason"] == "confirmed_missing":
                        lag = round(
                            max(
                                0, (instant(datetime.now(WIB)) - row.timestamp) / 10**9
                            ),
                            3,
                        )
                    set_result(
                        result,
                        verdict="match",
                        reason="confirmed_matched",
                        visible_after_seconds=lag,
                    )
            if not missing or check == self.settings.rereads:
                break
            self._reread(reader, snapshots, visible_pass, missing, check + 1)

        for index, window in windows.items():
            if not self.attempts[index].confirmed:
                self._check_unconfirmed(
                    reader, index, window, snapshots, owners, claimed
                )

        if not snapshots:
            self.reasons.add("no_days")
        for day, rows in snapshots.items():
            self.days.append(
                {
                    "day": day.isoformat(),
                    "rekap_rows": len(rows),
                    "earlier_explained": sum(row.timestamp < earliest for row in rows),
                    "matched": sum(row.report_id in claimed for row in rows),
                    "unexplained": sum(
                        row.timestamp >= earliest and row.report_id not in claimed
                        for row in rows
                    ),
                    "rereads": visible_pass[day],
                }
            )

    def _reread(
        self,
        reader: Reader,
        snapshots: dict[date, list[RekapRow]],
        visible_pass: dict[date, int],
        missing: set[date],
        check: int,
    ) -> None:
        reader.wait(self.settings.reread_seconds)
        for day in sorted(missing):
            snapshots[day] = reader.snapshot(day)
            visible_pass[day] = check

    def _candidates(
        self,
        index: int,
        windows: dict[int, tuple[datetime, datetime]],
        snapshots: dict[date, list[RekapRow]],
    ) -> list[RekapRow]:
        rows = [row for day in touched_days(*windows[index]) for row in snapshots[day]]
        return self.attempts[index].candidates(
            rows, self.settings.skew, self.settings.window_seconds
        )

    def _pre_click(self, index: int, row: RekapRow) -> bool:
        click = self.attempts[index].pre_click
        return click is None or row.timestamp < instant(click)

    def _check_unconfirmed(
        self,
        reader: Reader,
        index: int,
        window: tuple[datetime, datetime],
        snapshots: dict[date, list[RekapRow]],
        owners: Counter[str],
        claimed: set[str],
    ) -> None:
        attempt = self.attempts[index]
        result = self.results[index]
        try:
            day_list = touched_days(*window)
            rows = [
                row for day in day_list for row in reader.search(day, attempt.number)
            ]
            matches = attempt.candidates(
                rows, self.settings.skew, self.settings.window_seconds
            )
            if not matches:
                if any(
                    row.mask != masked(attempt.number)
                    or instant(window[0]) <= row.timestamp <= instant(window[1])
                    for row in rows
                ):
                    set_result(
                        result, verdict="ambiguous", reason="search_identity_conflict"
                    )
                else:
                    set_result(result, verdict="no_match_yet", reason="search_missing")
                return
            row = matches[0]
            if (
                len(matches) != 1
                or row.report_id in claimed
                or owners[row.report_id] != 1
                or row not in snapshots[row.day]
                or self._pre_click(index, row)
            ):
                # Diagnostic only (F806): the day lists this sale under another ID. The
                # day's own row cannot be opened again to compare the transaction, so
                # nothing proves that both are one sale and it stays ambiguous.
                renamed = len(matches) == 1 and row in (
                    replace(known, report_id=row.report_id)
                    for known in snapshots[row.day]
                    if known.report_id != row.report_id
                )
                set_result(
                    result,
                    verdict="ambiguous",
                    reason="search_report_id_changed"
                    if renamed and row not in snapshots[row.day]
                    else "search_attribution_ambiguous",
                )
            elif detail_matches(reader.detail(row.day, row), row):
                claimed.add(row.report_id)
                set_result(result, verdict="match", reason="search_detail_matched")
            else:
                set_result(result, verdict="ambiguous", reason="detail_conflict")
        except RekapError as exc:
            unproven = str(exc) == "detail_pagination_unverified"
            if unproven or isinstance(exc, SaleNotSelectable):
                set_result(result, verdict="ambiguous", reason=str(exc))
            else:
                set_result(result, verdict="error", reason=str(exc))
