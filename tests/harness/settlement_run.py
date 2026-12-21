"""A stopped or live run on disk, and the dummy shop's Rekap without a browser.

`LedgerReader` answers the guarded reader's calls from `RekapLedger`, which builds the wire
payloads independently of TaskBot. `write_run` writes the report files a run leaves. Every
customer is synthetic.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from rekap_fixture import (
    CUSTOMER_NAME,
    DETAIL,
    REPORT,
    SUMMARY,
    TYPES,
    WIB,
    RekapLedger,
)

from src.business_workflow.operator_run.rekap_history import log_pre_click
from src.business_workflow.operator_run.rekap_matching import RekapRow, report

OPERATOR = "operator_01"


class LedgerReader:
    """The read surface of `BrowserReader`, without pacing or a budget."""

    def __init__(self, ledger: RekapLedger, operator: str = OPERATOR) -> None:
        self.ledger = ledger
        self.operator = operator

    def _read(self, path: str, day: date, **extra: str) -> object:
        params = {"startDate": [day.isoformat()], "endDate": [day.isoformat()]}
        params.update({key: [value] for key, value in extra.items()})
        return self.ledger.payload(self.operator, path, params)

    def day_payloads(self, day: date) -> tuple[object, object, object]:
        return (
            self._read(SUMMARY, day),
            self._read(REPORT, day, search=""),
            self._read(SUMMARY, day),
        )

    def search(self, day: date, number: str) -> list[RekapRow]:
        return report(self._read(REPORT, day, search=number), day)[1]

    def detail(self, day: date, row: RekapRow) -> object:
        return self._read(DETAIL, day, customerReportId=row.report_id)

    def wait(self, seconds: int) -> None:
        pass


@dataclass
class Sale:
    """One reported attempt. `event_id=None` is a run without the Rekap check."""

    number: str
    started: datetime
    event_id: str | None = None
    confirmed: bool = False
    name: str = CUSTOMER_NAME
    seconds: int = 20

    @property
    def started_at(self) -> str:
        return self.started.isoformat(timespec="seconds")

    @property
    def clicked(self) -> datetime:
        return self.started + timedelta(seconds=5)

    @property
    def sold_at(self) -> datetime:
        return self.started + timedelta(seconds=10)


@dataclass
class Run:
    root: Path
    started: datetime
    sales: list[Sale] = field(default_factory=list)
    suffix: str = "abcd"

    @property
    def run_id(self) -> str:
        return f"{self.started:%Y%m%d_%H%M%S}_{self.suffix}"

    @property
    def folder(self) -> Path:
        day = self.root / f"{self.started:%Y}" / f"{self.started:%m}"
        return day / f"{self.started:%d}" / self.run_id / "operators" / OPERATOR

    @property
    def source(self) -> str:
        return str(self.folder / "items.jsonl")


def write_run(run: Run) -> Run:
    run.folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for sale in run.sales:
        finished = sale.started + timedelta(seconds=sale.seconds)
        rows.append(
            {
                "nik": sale.number,
                "nama_pengguna": sale.name,
                "jenis_pengguna": TYPES[0],
                "status": "completed" if sale.confirmed else "error",
                "error_label": "" if sale.confirmed else "sale_unconfirmed",
                "started_at": sale.started_at,
                "finished_at": finished.isoformat(timespec="seconds"),
            }
        )
        if sale.event_id is not None:
            log_pre_click(run.folder, sale.event_id, sale.started_at, sale.clicked)
    (run.folder / "items.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
    )
    confirmed = sum(sale.confirmed for sale in run.sales)
    counts = {"completed": confirmed, "error": len(run.sales) - confirmed}
    (run.folder / "summary.json").write_text(
        json.dumps(
            {
                "run_id": run.run_id,
                "counts": counts,
                "analytics": {
                    "error_analysis": {
                        "error_labels": {"sale_unconfirmed": counts["error"]}
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    return run


def recent_start() -> datetime:
    """A start a few minutes ago that stays inside one WIB day and month."""
    now = datetime.now(WIB).replace(microsecond=0)
    return now - timedelta(minutes=4)
