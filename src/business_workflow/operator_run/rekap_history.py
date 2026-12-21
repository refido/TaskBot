"""TaskBot's own sale attempts, read back from the report folders for Rekap settlement.

The day check (`rekap_day`) and the count rule (`rekap_settlement`) need every attempt that
touched a WIB day, from this run and earlier ones. The report rows hold the customer, the
times and the outcome, but not the instant before the sale click or the quota event ID.
`log_pre_click` keeps those two beside the rows, in `rekap-attempts.jsonl`, so that a run
that stopped can still be checked later. The log has no customer number, name or receipt.

With masking on (`MASK`), a row keeps only the first and last six digits. That still gives
the shop's shorter mask for the day check. For the count rule the caller brings the full
number, and a row whose mask fits it counts as that customer.

Everything fails closed. A sale without a logged click holds its day, and an unreadable
file, or a click whose outcome was never reported, makes the whole history unavailable.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from src.business_workflow.operator_run.rekap_day import HistoryPage, LocalSale
from src.business_workflow.operator_run.rekap_matching import WIB, Attempt, masked
from src.shared.path_utils import build_dated_dir
from src.shared.transaction_outcome import SALE_UNCONFIRMED

ATTEMPT_LOG = "rekap-attempts.jsonl"
ROWS = "items.jsonl"
_FAILED_PUZZLE = "failed_puzzle_solve"
_REPORT_MASK = re.compile(r"([0-9]{6})\*{4}([0-9]{6})")


class HistoryError(RuntimeError):
    """The local history cannot be trusted. The message never names a customer."""


def log_pre_click(
    folder: Path, event_id: str, started_at: str, clicked: datetime
) -> None:
    """Append one attempt. `started_at` is the report row's own start time."""
    line = json.dumps(
        {
            "event_id": event_id,
            "started_at": started_at,
            "pre_click": clicked.isoformat(),
        }
    )
    with (folder / ATTEMPT_LOG).open("a", encoding="utf-8") as stream:
        stream.write(line + "\n")


@dataclass(frozen=True)
class _Click:
    event_id: str
    at: datetime


def _moment(value: object) -> datetime:
    if not isinstance(value, str):
        raise HistoryError("A report time is missing")
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        raise HistoryError("A report time is invalid") from None
    if moment.utcoffset() is None:
        raise HistoryError("A report time has no time zone")
    return moment


def _lines(path: Path) -> list[dict[str, Any]]:
    """Every record of a file that must be whole; a cut or foreign line is an error."""
    records = []
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        raise HistoryError(f"{path.name} is unreadable") from exc
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            raise HistoryError(f"{path.name} has a damaged line") from None
        if not isinstance(record, dict):
            raise HistoryError(f"{path.name} has a damaged line")
        records.append(record)
    return records


def _clicks(folder: Path) -> dict[str, _Click]:
    """The last click per attempt start. One start time never has two events."""
    found: dict[str, _Click] = {}
    for record in _lines(folder / ATTEMPT_LOG):
        started, event_id = record.get("started_at"), record.get("event_id")
        if not isinstance(started, str) or not isinstance(event_id, str):
            raise HistoryError("An attempt record is incomplete")
        known = found.get(started)
        if known is not None and known.event_id != event_id:
            raise HistoryError("Two attempts started at the same time")
        clicked = _moment(record.get("pre_click"))
        if known is not None and clicked < known.at:
            raise HistoryError("The clicks of an attempt are out of order")
        found[started] = _Click(event_id, clicked)
    return found


class ReportHistory:
    """The attempts of one operator. Implements the reconcile command's `HistorySource`."""

    def __init__(self, reports_root: Path, operator_id: str) -> None:
        self._root = reports_root
        self._operator = operator_id

    def sale(self, event_id: str) -> LocalSale | None:
        """The held attempt, or `None` without exactly one click and row for it.

        This trusts the attempt log. To settle, use `held_sale`.
        """
        return self._logged_sale(event_id, "*")

    def held_sale(
        self, event_id: str, number: str, started_at: object, run_id: str
    ) -> LocalSale | None:
        """The held attempt, proved to be the one that the quota journal recorded.

        Only the attempt log links an event to its report row. The journal was written
        separately, so the run, customer and start must all agree with it.
        """
        sale = self._logged_sale(event_id, run_id)
        try:
            started = _moment(started_at)
        except HistoryError:
            return None
        if sale is None or sale.started != started:
            return None
        return sale if sale.mask and sale.mask == masked(number) else None

    def _logged_sale(self, event_id: str, run: str) -> LocalSale | None:
        found: list[LocalSale] = []
        # The attempt log exists only for runs that had the Rekap check on.
        logs = self._root.glob(f"*/*/*/{run}/operators/{self._operator}/{ATTEMPT_LOG}")
        for log in sorted(logs, reverse=True):
            try:
                clicks = _clicks(log.parent)
                if all(click.event_id != event_id for click in clicks.values()):
                    continue
                attempts = self._attempts(log.parent, clicks)
            except HistoryError:
                continue
            found.extend(
                _local_sale(attempt, event_id)
                for attempt in attempts
                if attempt.event_id == event_id
            )
        return found[0] if len(found) == 1 else None

    def pages(self, operator_id: str, days: Sequence[date]) -> Iterable[HistoryPage]:
        """One page with every attempt that can touch `days`, across runs."""
        if operator_id != self._operator:
            raise HistoryError("This history belongs to another operator")
        sales = tuple(
            _local_sale(attempt, attempt.event_id or f"{folder.parent.parent.name}/{n}")
            for folder in self._folders(days)
            for n, attempt in enumerate(self._day_attempts(folder, days))
        )
        yield HistoryPage(sales, last=True)

    def customer_attempts(self, number: str, day: date) -> list[Attempt]:
        """One customer's attempts near `day`, with the full number, for the count rule."""
        return [
            replace(attempt, number=number)
            for folder in self._folders([day])
            for attempt in self._day_attempts(folder, [day])
            if attempt.number in (number, f"{number[:6]}****{number[-6:]}")
        ]

    def _folders(self, days: Sequence[date]) -> Iterator[Path]:
        """Run folders are dated by the run's start, so a run can reach the next day."""
        if not days:
            return
        first, last = min(days) - timedelta(days=1), max(days) + timedelta(days=1)
        for offset in range((last - first).days + 1):
            day = datetime.combine(first + timedelta(days=offset), datetime.min.time())
            for run in sorted(build_dated_dir(self._root, day).glob("*/operators")):
                folder = run / self._operator
                if folder.is_dir():
                    yield folder

    def _day_attempts(self, folder: Path, days: Sequence[date]) -> list[Attempt]:
        clicks = _clicks(folder)
        reported = {row.get("started_at") for row in _lines(folder / ROWS)}
        for started, click in clicks.items():
            if started not in reported and click.at.astimezone(WIB).date() in days:
                # The process died after this click. Its outcome is unknown.
                raise HistoryError("An attempt has no reported outcome")
        return self._attempts(folder, clicks)

    def _attempts(self, folder: Path, clicks: dict[str, _Click]) -> list[Attempt]:
        attempts = []
        for row in _lines(folder / ROWS):
            confirmed = _confirmed(row)
            if confirmed is None:
                continue
            started = row.get("started_at")
            click = clicks.get(started) if isinstance(started, str) else None
            attempts.append(
                Attempt(
                    click.event_id if click is not None else None,
                    str(row.get("nik") or ""),
                    str(row.get("nama_pengguna") or ""),
                    str(row.get("jenis_pengguna") or ""),
                    _moment(started),
                    click.at if click is not None else None,
                    # The report keeps whole seconds. Include that whole second.
                    _moment(row.get("finished_at")) + timedelta(seconds=1),
                    confirmed,
                )
            )
        return attempts


def _confirmed(row: dict[str, Any]) -> bool | None:
    """Whether the attempt was confirmed; `None` for a row that tried no sale.

    A row that does not say clearly what happened could hide an attempt, and a hidden
    attempt would let another one claim its shop row.
    """
    status, label = row.get("status"), row.get("error_label")
    if status == "error":
        if not isinstance(label, str) or not label.strip():
            raise HistoryError("A report row has no error label")
        return False if label == SALE_UNCONFIRMED else None
    if label:
        raise HistoryError("A report row has an error label without an error")
    if status == "completed":
        return True
    if status == _FAILED_PUZZLE or (
        isinstance(status, str) and status.startswith("skipped_")
    ):
        return None
    raise HistoryError("A report row has no known status")


def _shop_mask(number: str) -> str:
    """The shop's mask of a full or report-masked number, or an empty string."""
    hidden = _REPORT_MASK.fullmatch(number)
    if hidden is not None:
        number = f"{hidden[1]}0000{hidden[2]}"
    return masked(number) or ""


def _local_sale(attempt: Attempt, event_id: str) -> LocalSale:
    return LocalSale(
        event_id=event_id,
        mask=_shop_mask(attempt.number),
        name=attempt.name,
        category=attempt.category,
        started=attempt.started,
        pre_click=attempt.pre_click,
        finished=attempt.finished,
        confirmed=attempt.confirmed,
    )
