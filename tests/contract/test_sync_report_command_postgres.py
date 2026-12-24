"""The owner's `scripts.db_management sync-report` command on PostgreSQL (Database Q29, F826).

The command had its own rule: it compared a sale only with the two sale times on the
customer's row. So it could count a delivered sale again, and bring back a row that
deduplication had removed. It now follows the same evidence as **Re-sync report**.

Every case goes through the command's `main` with its own settings and the writer's login,
on the verified test cluster. Every customer is synthetic.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from threading import Barrier, Event, Timer
from time import monotonic, sleep
from typing import Any, get_args

import psycopg2
import pytest
from test_database_maintenance_postgres import (
    KNOWN,
    LATER,
    LIMIT,
    OP,
    REPORT,
    SECOND,
    SKIP,
    UNCLEAR,
    Desk,
    Row,
    _correct,
    _drop_corrections,
    _junction,
    _record_contradiction,
    counts,
    desk,  # noqa: F401 - pytest fixture
    local,
    number,
)
from test_deduplication_postgres import database  # noqa: F401 - pytest fixture

from scripts import db_management
from src.database import manual_report_sync, report_resync
from src.database.app_store import maintenance_lock
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import settled_journal
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.rekap_settlement_store import (
    STORE_FILE,
)
from src.database.quota_delivery.settled_journal import JournalCode
from src.reporting.transaction_report_coordinator import TransactionReporter
from src.shared.logging_utils import configure_logging, logger
from src.shared.privacy import set_nik_masking


@dataclass(frozen=True)
class Answer:
    code: int
    out: str
    err: str
    logs: str

    def printed(self) -> dict[str, int]:
        """The numbers that the command prints, by name."""
        words = self.out.replace(",", " ").split()
        pairs = (word.split("=", 1) for word in words if "=" in word)
        return {name: int(value) for name, value in pairs if value.isdigit()}

    @property
    def counts(self) -> dict[str, int]:
        """The same numbers as a job of **Re-sync report** has."""
        assert self.code == 0, self.err
        found = self.printed()
        stored, kept = found["inserted_or_updated"], found["skipped"]
        assert found["processed"] == stored + kept
        assert kept == found["unchanged"] + found["held"]
        return counts(
            rows=found["processed"],
            updated=stored - found["sales_added"],
            **{name: found[name] for name in ("sales_added", "unchanged", "held")},
        )


type Command = Callable[..., Answer]


@pytest.fixture
def sync(
    desk: Desk,  # noqa: F811
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> Iterator[Command]:
    """Run the command as the owner does, with settings that reach only the test database."""
    config = desk.db.config
    settings = {
        "PYTHON_DOTENV_DISABLED": "1",
        "DB_HOST": config.host,
        "DB_PORT": str(config.port),
        "DB_NAME": config.name,
        "DB_USER": config.user,
        "DB_PASSWORD": config.password,
        "NAME_OPERATORS_1": "Example one",
        "NAME_OPERATORS_2": "Example two",
    }
    for name, value in settings.items():
        monkeypatch.setenv(name, value)
    folder = tmp_path / "logs"
    monkeypatch.setattr(
        db_management, "configure_logging", partial(configure_logging, str(folder))
    )

    def run(*rows: Row, path: Path | None = None, table: str | None = None) -> Answer:
        if rows:
            desk.write(*rows)
        capsys.readouterr()
        forced = [] if table is None else ["--table", table]
        code = db_management.main(["sync-report", str(path or desk.path), *forced])
        logger.complete()
        shown = capsys.readouterr()
        logs = "".join(
            file.read_text(encoding="utf-8") for file in folder.rglob("*.*l*")
        )
        return Answer(code, shown.out, shown.err, logs)

    yield run
    logger.remove()


# --- F826: a sale that the database already knows ----------------------------------------

EVERYTHING = """
    SELECT to_jsonb(o)::text FROM public."OPERATOR_1" AS o
    UNION ALL SELECT to_jsonb(o)::text FROM public."OPERATOR_2" AS o
    UNION ALL SELECT to_jsonb(m)::text FROM public.taskbot_customer_months AS m ORDER BY 1
"""


@pytest.mark.parametrize("seconds", [-250, -5, -1, 1, 5, 250])
def test_a_sale_whose_receipt_has_another_time_is_not_counted_twice(
    desk: Desk,  # noqa: F811
    sync: Command,
    seconds: int,
) -> None:
    row = desk.row(1)
    moment = datetime.fromisoformat(row["finished_at"]) + timedelta(seconds=seconds)
    desk.deliver({**row, "finished_at": moment.isoformat()})
    before = desk.customer(1)
    answer = sync(row)
    assert desk.customer(1) == before
    assert answer.counts == counts(rows=1, held=1)


@pytest.mark.parametrize("seconds", [-5, 5])
def test_a_receipt_with_another_time_is_enough_without_its_row(
    desk: Desk,  # noqa: F811
    sync: Command,
    seconds: int,
) -> None:
    """The sale is in the other table's receipts, and somebody deleted that row."""
    row = desk.row(1)
    moment = datetime.fromisoformat(row["finished_at"]) + timedelta(seconds=seconds)
    desk.deliver({**row, "finished_at": moment.isoformat()}, "OPERATOR_2")
    desk.sql('DELETE FROM public."OPERATOR_2"')
    answer = sync(row)
    assert desk.customer(1) is None
    assert answer.counts == counts(rows=1, held=1)


@pytest.mark.parametrize("seconds", [-5, 0, 5])
def test_a_voided_sale_stays_voided(
    desk: Desk,  # noqa: F811
    sync: Command,
    seconds: int,
) -> None:
    row = desk.row(1)
    moment = datetime.fromisoformat(row["finished_at"]) + timedelta(seconds=seconds)
    desk.void(desk.deliver({**row, "finished_at": moment.isoformat()}))
    before = desk.sql(EVERYTHING)
    assert desk.quota(1) == 0
    answer = sync(row)
    assert desk.sql(EVERYTHING) == before
    assert answer.counts == counts(rows=1, **{"held" if seconds else "unchanged": 1})


@pytest.mark.parametrize("status", ["completed", SKIP])
def test_a_row_that_deduplication_removed_does_not_come_back(
    desk: Desk,  # noqa: F811
    sync: Command,
    status: str,
) -> None:
    desk.deliver(desk.row(1, status))
    desk.archive(1)
    desk.sql('DELETE FROM public."OPERATOR_1"')
    answer = sync(desk.row(1, status), desk.row(2, SKIP))
    assert desk.customer(1) is None
    assert desk.customer(2) is not None
    assert answer.code == 0


@pytest.mark.parametrize("before", KNOWN)
def test_a_known_sale_changes_nothing(
    desk: Desk,  # noqa: F811
    sync: Command,
    before: Callable[[Desk, Row], None],
) -> None:
    row = desk.row(1)
    before(desk, row)
    stored = desk.sql(EVERYTHING)
    answer = sync(row)
    assert desk.sql(EVERYTHING) == stored
    assert answer.counts == counts(rows=1, unchanged=1)


@pytest.mark.parametrize("case", UNCLEAR)
def test_a_sale_that_may_be_known_is_held(
    desk: Desk,  # noqa: F811
    sync: Command,
    case: str,
) -> None:
    UNCLEAR[case](desk)
    stored = desk.sql(EVERYTHING)
    answer = sync(desk.row(1))
    assert desk.sql(EVERYTHING) == stored
    assert answer.counts == counts(rows=1, held=1)


# --- What the command still repairs --------------------------------------------------------


def test_the_lost_rows_of_a_run_come_back_once(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    sale, skip = desk.row(1), desk.row(2, LIMIT, 30)
    first = sync(sale, skip)
    sold = local(sale["finished_at"])
    assert desk.customer(1) == (1, 200, sold, sold)
    stored = desk.sql(EVERYTHING)
    again = [sync(sale, skip) for _ in range(2)]
    assert desk.sql(EVERYTHING) == stored
    assert first.counts == counts(rows=2, updated=1, sales_added=1)
    assert [answer.counts for answer in again] == [counts(rows=2, unchanged=2)] * 2


def test_a_lost_sale_adds_to_an_older_row(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    desk.deliver(desk.row(1, start=-600))
    answer = sync(desk.row(1))
    assert desk.quota(1) == 2
    assert answer.counts == counts(rows=1, sales_added=1)


def test_a_sale_of_an_earlier_month_does_not_use_this_months_quota(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    desk.at -= timedelta(days=desk.at.day + 3)
    answer = sync(desk.row(1))
    assert desk.quota(1) == 0
    assert answer.counts == counts(rows=1, sales_added=1)


# --- The same report through the command and through Re-sync report ------------------------


@pytest.mark.parametrize(("later", "outcome"), LATER)
def test_a_sale_that_the_command_added_never_counts_again(
    desk: Desk,  # noqa: F811
    sync: Command,
    later: Callable[[Desk], None],
    outcome: str,
) -> None:
    row = desk.row(1)
    first = sync(row)
    assert desk.quota(1) == 1
    later(desk)
    before = desk.sql(EVERYTHING)
    command = sync(row)
    assert desk.sql(EVERYTHING) == before
    job = desk.sync(row)
    assert desk.sql(EVERYTHING) == before
    assert first.counts == counts(rows=1, sales_added=1)
    assert command.counts == job.result == counts(rows=1, **{outcome: 1})


@pytest.mark.parametrize(("later", "outcome"), LATER)
def test_a_sale_that_the_gui_added_is_not_added_by_the_command(
    desk: Desk,  # noqa: F811
    sync: Command,
    later: Callable[[Desk], None],
    outcome: str,
) -> None:
    row = desk.row(1)
    assert desk.sync(row).result == counts(rows=1, sales_added=1)
    later(desk)
    before = desk.sql(EVERYTHING)
    answer = sync(row)
    assert desk.sql(EVERYTHING) == before
    assert answer.counts == counts(rows=1, **{outcome: 1})


# --- A row that was deleted and came back --------------------------------------------------


def _delete_row_and_archive(desk: Desk) -> None:  # noqa: F811
    desk.sql('DELETE FROM public."OPERATOR_1"')
    desk.sql("DELETE FROM taskbot_app.dedupe_archive")


def test_another_sale_of_the_month_does_not_open_the_way_for_a_deleted_one(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """The gap that P6 left open (F826): the older command stored the second sale, and the
    monthly history then seemed explained. Both sales have no receipt."""
    sale, other = desk.row(1), desk.row(1, start=-600)
    assert sync(sale).counts == counts(rows=1, sales_added=1)
    _delete_row_and_archive(desk)
    before = desk.sql(EVERYTHING)
    for row in (other, sale, other):
        answer = sync(row)
        assert desk.sql(EVERYTHING) == before
        assert answer.counts == counts(rows=1, held=1)
        assert desk.sync(row).result == counts(rows=1, held=1)
    # The same with both in one report, in either order.
    for rows in ((other, sale), (sale, other)):
        assert sync(*rows).counts == counts(rows=2, held=2)
    assert desk.sql(EVERYTHING) == before


@pytest.mark.parametrize("again", ["OPERATOR_1", "OPERATOR_2"])
def test_a_later_sale_of_the_month_brings_the_row_back_without_the_first(
    desk: Desk,  # noqa: F811
    sync: Command,
    again: str,
) -> None:
    """A normal run sells to the customer again after somebody deleted the row."""
    sale = desk.row(1)
    assert sync(sale).counts == counts(rows=1, sales_added=1)
    _delete_row_and_archive(desk)
    desk.deliver(desk.row(1, start=900), again)
    before = desk.sql(EVERYTHING)
    assert sync(sale).counts["sales_added"] == 0
    assert sync(sale, table="OPERATOR_2").counts["sales_added"] == 0
    assert desk.sql(EVERYTHING) == before


@pytest.mark.parametrize("status", ["completed", SKIP])
def test_older_data_brings_the_row_back_without_the_sale(
    desk: Desk,  # noqa: F811
    sync: Command,
    status: str,
) -> None:
    """A late delivery or an older status makes a row that does not show the sale."""
    sale = desk.row(1)
    assert sync(sale).counts == counts(rows=1, sales_added=1)
    _delete_row_and_archive(desk)
    desk.deliver(desk.row(1, status, -600))
    before = desk.sql(EVERYTHING)
    answer = sync(sale)
    assert desk.sql(EVERYTHING) == before
    assert answer.counts == counts(rows=1, held=1)


def test_a_deleted_row_is_not_rebuilt_from_a_status(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """A new row would not show the sale any more."""
    assert sync(desk.row(1)).counts == counts(rows=1, sales_added=1)
    _delete_row_and_archive(desk)
    assert sync(desk.row(1, SKIP, 900)).counts == counts(rows=1, held=1)
    assert desk.customer(1) is None
    # A login that cannot see the history cannot know this, so it stores nothing.
    desk.sql(
        f"REVOKE SELECT ON public.taskbot_customer_months FROM {desk.db.config.user}"
    )
    answer = sync(desk.row(1, SKIP, 900))
    assert desk.customer(1) is None
    assert (answer.code, answer.out) == (1, "")
    assert "taskbot_grant_month_history" in answer.err


def test_a_report_whose_sale_the_gui_added_adds_no_other(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """Also when an older version then stored a sale that explains the month."""
    sale = desk.row(1)
    assert desk.sync(sale).result == counts(rows=1, sales_added=1)
    _delete_row_and_archive(desk)
    desk.write(desk.row(1, start=-600))
    desk.manager().sync_report_file(desk.path)
    before = desk.sql(EVERYTHING)
    answer = sync(sale)
    assert desk.sql(EVERYTHING) == before
    assert answer.counts == counts(rows=1, held=1)


def test_two_sales_of_one_month_in_two_reports_are_both_added(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """The first is remembered without a receipt, and is still in the row."""
    first, second = desk.row(1, start=-600), desk.row(1)
    assert sync(first).counts == counts(rows=1, sales_added=1)
    desk.report = "20261201_100000_cafe"
    second["run_id"] = desk.report
    assert sync(second).counts == counts(rows=1, sales_added=1)
    assert desk.quota(1) == 2
    stored = desk.sql(EVERYTHING)
    assert sync(second).counts == counts(rows=1, unchanged=1)
    desk.report = REPORT
    assert sync(first).counts == counts(rows=1, unchanged=1)
    assert desk.sql(EVERYTHING) == stored


@pytest.mark.parametrize("seconds", [-10, 60, 3600])
def test_a_report_with_another_end_time_does_not_count_its_sale_again(
    desk: Desk,  # noqa: F811
    sync: Command,
    seconds: int,
) -> None:
    """Somebody corrected the time in the file after its sale was stored."""
    row = desk.row(1, start=-7200)
    assert sync(row).counts == counts(rows=1, sales_added=1)
    before = desk.sql(EVERYTHING)
    moment = datetime.fromisoformat(row["finished_at"]) + timedelta(seconds=seconds)
    answer = sync({**row, "finished_at": moment.isoformat()})
    assert desk.sql(EVERYTHING) == before
    assert answer.counts == counts(rows=1, held=1)


# --- The other operator's table ------------------------------------------------------------


def test_a_sale_never_counts_in_both_tables(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    row = desk.row(1)
    assert sync(row).counts == counts(rows=1, sales_added=1)
    before = desk.sql(EVERYTHING)
    answer = sync(row, table="OPERATOR_2")
    assert desk.sql(EVERYTHING) == before
    assert answer.code == 1
    assert "Another operator table already has results" in answer.err
    # Also when that row is gone and only its month is remembered.
    desk.sql('DELETE FROM public."OPERATOR_1"')
    assert sync(row, table="OPERATOR_2").counts == counts(rows=1, held=1)
    assert desk.customer(1, "OPERATOR_2") is None


def test_a_shifted_receipt_in_the_other_table_holds_the_sale(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    row = desk.row(1)
    moment = datetime.fromisoformat(row["finished_at"]) - timedelta(seconds=5)
    desk.deliver({**row, "finished_at": moment.isoformat()})
    assert sync(row, table="OPERATOR_2").counts == counts(rows=1, held=1)
    assert desk.customer(1, "OPERATOR_2") is None


def test_the_owner_can_name_the_table(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """For example an old report whose operator has another name now."""
    rows = [
        desk.row(1, operator_id="retired", operator="retired"),
        desk.row(2, SKIP, operator_id="retired", operator="retired"),
    ]
    desk.write(*rows)
    desk.summarize(operator_id="retired")
    refused = sync()
    assert (refused.code, refused.out) == (1, "")
    assert "No configured operator matches the report" in refused.err
    answer = sync(table="OPERATOR_2")
    assert answer.counts == counts(rows=2, updated=1, sales_added=1)
    assert (desk.quota(1), desk.quota(1, "OPERATOR_2")) == (None, 1)
    assert desk.sql('SELECT DISTINCT "OPERATOR" FROM public."OPERATOR_2"') == [
        ("Example two",)
    ]


def test_a_third_operator_table_works_and_is_checked(
    desk: Desk,  # noqa: F811
    sync: Command,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The older command served every configured operator. The GUI serves two tables."""
    monkeypatch.setenv("NAME_OPERATORS_3", "Example three")
    row = desk.row(1, operator_id="operator_03", operator="operator_03")
    desk.write(row)
    desk.summarize(operator_id="operator_03")
    answer = sync()
    assert answer.counts == counts(rows=1, sales_added=1)
    assert desk.quota(1, "OPERATOR_3") == 1
    assert sync().counts == counts(rows=1, unchanged=1)
    assert sync(table="OPERATOR_1").code == 1
    desk.sql('DELETE FROM public."OPERATOR_3"')
    assert sync(table="OPERATOR_1").counts == counts(rows=1, held=1)
    assert [desk.customer(1, f"OPERATOR_{slot}") for slot in (1, 2, 3)] == [None] * 3


# --- Which files the command reads ---------------------------------------------------------


def _as_csv(desk: Desk, *rows: Row) -> Path:  # noqa: F811
    desk.write(*rows)
    path = desk.path.with_name("items.csv")
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _as_snapshot(desk: Desk, *rows: Row) -> Path:  # noqa: F811
    desk.write(*rows)
    path = desk.path.with_name("items_snapshot.json")
    saved = {"run_id": desk.report, "operator_id": OP, "items": rows}
    path.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    return path


def _as_jsonl(desk: Desk, *rows: Row) -> Path:  # noqa: F811
    desk.write(*rows)
    return desk.path


FORMATS = [_as_jsonl, _as_csv, _as_snapshot]


@pytest.mark.parametrize("second", FORMATS)
@pytest.mark.parametrize("first", FORMATS)
def test_each_format_of_a_report_gives_the_same_result(
    desk: Desk,  # noqa: F811
    sync: Command,
    first: Callable[..., Path],
    second: Callable[..., Path],
) -> None:
    rows = (desk.row(1), desk.row(2, LIMIT, 30, reason="Example, with a comma"))
    path = first(desk, *rows)
    assert sync(path=path).counts == counts(rows=2, updated=1, sales_added=1)
    stored = desk.sql(EVERYTHING)
    assert sync(path=second(desk, *rows)).counts == counts(rows=2, unchanged=2)
    assert desk.sql(EVERYTHING) == stored


@pytest.fixture
def mask() -> Iterator[Callable[[bool], None]]:
    yield set_nik_masking
    set_nik_masking(True)


@pytest.mark.parametrize(
    "name", ["items.jsonl", "items.csv", "items_snapshot.json", "masked"]
)
def test_the_files_that_a_run_writes(
    desk: Desk,  # noqa: F811
    sync: Command,
    mask: Callable[[bool], None],
    tmp_path: Path,
    name: str,
) -> None:
    """The report comes from the application's own reporter, with every file it has."""
    mask(name == "masked")
    reporter = TransactionReporter(
        out_dir=str(tmp_path / "run"), run_name=REPORT, operator_id=OP
    )
    sold, skipped = str(number(1)), str(number(2))
    reporter.complete(sold, reporter.start_item(sold), nama_pengguna="Synthetic One")
    reporter.skip(skipped, reporter.start_item(skipped), "not_registered")
    reporter.write_files()
    folder = reporter.jsonl_path.parent
    if name == "masked":
        answer = sync(path=reporter.jsonl_path)
        assert (answer.code, answer.out) == (1, "")
        assert "masked customer numbers" in answer.err
        assert [desk.customer(1), desk.customer(2)] == [None, None]
        return
    answer = sync(path=folder / name)
    assert answer.counts == counts(rows=2, updated=1, sales_added=1)
    assert [desk.quota(1), desk.quota(2)] == [1, 0]
    stored = desk.sql(EVERYTHING)
    for other in ("items.jsonl", "items.csv", "items_snapshot.json"):
        assert sync(path=folder / other).counts == counts(rows=2, unchanged=2)
    assert desk.sql(EVERYTHING) == stored


def test_a_copy_without_its_summary_adds_no_sale(
    desk: Desk,  # noqa: F811
    sync: Command,
    tmp_path: Path,
) -> None:
    """Nobody knows then what was corrected. The statuses and known sales still work."""
    known, lost, skip = desk.row(1), desk.row(2, start=60), desk.row(3, SKIP, 90)
    desk.deliver(known)
    desk.write(known, lost, skip)
    copy = tmp_path / "items.jsonl"
    copy.write_bytes(desk.path.read_bytes())
    answer = sync(path=copy)
    assert answer.counts == counts(rows=3, updated=1, unchanged=1, held=1)
    assert "summary.json" in answer.out
    assert "migration 010" not in answer.out
    assert desk.customer(2) is None
    assert desk.customer(3) is not None


def test_an_old_hand_made_file_still_updates_the_statuses(
    desk: Desk,  # noqa: F811
    sync: Command,
    tmp_path: Path,
) -> None:
    """The older names and time formats, without a run or an attempt."""
    moment = desk.at.strftime("%Y%m%d %H%M%S")
    path = tmp_path / "old.csv"
    path.write_text(
        "operator,NIK,nama,status,UPDATED_TIME\n"
        f"operator_01,{number(1)},Synthetic Name,{SKIP},{moment}\n"
        f"operator_01,{number(2)},Synthetic Name,completed,{moment}\n"
        f"operator_01,{number(3)},Synthetic Name,{SKIP},yesterday\n"
        f"operator_01,{number(4)},Synthetic Name,{SKIP},29990101 000000\n",
        encoding="utf-8",
    )
    answer = sync(path=path)
    assert answer.counts == counts(rows=4, updated=1, held=3)
    assert desk.sql(
        'SELECT "NIK", "NAMA_KONSUMER", "UPDATED_TIME", "PROBLEM" '
        'FROM public."OPERATOR_1"'
    ) == [
        (
            number(1),
            "Synthetic Name",
            desk.at.replace(tzinfo=None),
            SKIP,
        )
    ]


@pytest.mark.parametrize(
    "fields",
    [
        {"started_at": None},
        {"started_at": ""},
        {"finished_at": "2026-12-01T09:00:00"},
        {"started_at": "2026-12-01T09:00:00"},
        {"started_at": "2999-01-01T00:00:00+07:00"},
        {"finished_at": "2999-01-01T00:00:00+07:00"},
        {"nik": "not-a-number"},
        {"nik": "9" * 30},
        {"nik": None},
        {"error_label": "sale_unconfirmed"},
    ],
)
def test_a_sale_without_its_whole_proof_is_held(
    desk: Desk,  # noqa: F811
    sync: Command,
    fields: Row,
) -> None:
    answer = sync({**desk.row(1), **fields}, desk.row(2, SKIP))
    assert answer.counts == counts(rows=2, updated=1, held=1)
    assert desk.customer(1) is None


def test_a_sale_without_a_time_stops_the_report(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    answer = sync(desk.row(2, SKIP), {**desk.row(1), "finished_at": "yesterday"})
    assert (answer.code, answer.out) == (1, "")
    assert "Correct the row's finished_at" in answer.err
    assert [desk.customer(1), desk.customer(2)] == [None, None]


def test_a_line_that_a_crash_cut_off_is_held(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    desk.write(desk.row(1), tail='{"run_id": "2026')
    with desk.path.open("ab") as stream:
        stream.write(b'\n{"nama_pengguna": "\xc3')
    assert sync().counts == counts(rows=3, sales_added=1, held=2)


@pytest.mark.parametrize("tail", ["", "\n\n"])
def test_an_empty_report_changes_nothing(
    desk: Desk,  # noqa: F811
    sync: Command,
    tail: str,
) -> None:
    desk.write(tail=tail)
    assert sync().counts == counts()


def _missing(desk: Desk) -> Path:  # noqa: F811
    desk.path.unlink()
    return desk.path


def _folder(desk: Desk) -> Path:  # noqa: F811
    return desk.path.parent


def _text(desk: Desk) -> Path:  # noqa: F811
    return desk.path.rename(desk.path.with_suffix(".txt"))


def _not_a_list(desk: Desk) -> Path:  # noqa: F811
    path = desk.path.with_name("items_snapshot.json")
    path.write_text('{"items": "none"}', encoding="utf-8")
    return path


def _cut_snapshot(desk: Desk) -> Path:  # noqa: F811
    path = desk.path.with_name("items_snapshot.json")
    path.write_text('{"items": [', encoding="utf-8")
    return path


def _two_runs(desk: Desk) -> Path:  # noqa: F811
    desk.write(desk.row(1), desk.row(2, SKIP, run_id="20261201_090000_dead"))
    return desk.path


def _two_operators(desk: Desk) -> Path:  # noqa: F811
    desk.write(desk.row(1), desk.row(2, SKIP, operator_id=SECOND))
    return desk.path


def _masked(desk: Desk) -> Path:  # noqa: F811
    text = str(number(2))
    desk.write(desk.row(1), desk.row(2, SKIP, nik=f"{text[:6]}****{text[-6:]}"))
    return desk.path


def _summary_of_another_run(desk: Desk) -> Path:  # noqa: F811
    desk.summarize(run_id="20261201_090000_dead")
    return desk.path


def _lost_correction(desk: Desk) -> Path:  # noqa: F811
    _correct(desk, desk.row(1), "audit_hold", "receipt_conflict")
    desk.summarize(rekap_settlement={"revision": 1})
    _drop_corrections(desk, desk.row(1))
    return desk.path


def _linked_summary(desk: Desk) -> Path:  # noqa: F811
    link = desk.path.with_name("summary.json")
    link.unlink()
    _junction(link, desk.path.parents[1])
    return desk.path


@pytest.mark.parametrize(
    ("damage", "words"),
    [
        (_missing, "does not exist"),
        (_folder, "is a folder or a link"),
        (_text, "Name an items.jsonl, items.csv or items_snapshot.json"),
        (_not_a_list, "cannot be read"),
        (_cut_snapshot, "cannot be read"),
        (_two_runs, "several runs or operators"),
        (_two_operators, "several runs or operators"),
        (_masked, "masked customer numbers"),
        (_summary_of_another_run, "cannot be read"),
        (_lost_correction, "cannot be read"),
        (_linked_summary, "is a folder or a link"),
    ],
)
def test_a_file_that_cannot_be_used_stores_nothing(
    desk: Desk,  # noqa: F811
    sync: Command,
    damage: Callable[[Desk], Path],
    words: str,
) -> None:
    desk.write(desk.row(1))
    path = damage(desk)
    answer = sync(path=path)
    assert (answer.code, answer.out) == (1, "")
    assert answer.err.strip().splitlines()[-1].startswith("Nothing was stored. ")
    assert words in answer.err
    assert "Traceback" not in answer.err
    assert [desk.customer(1), desk.customer(2)] == [None, None]


# --- Corrections -----------------------------------------------------------------------------


@pytest.mark.parametrize("shape", FORMATS)
def test_a_corrected_report_keeps_its_corrections(
    desk: Desk,  # noqa: F811
    sync: Command,
    shape: Callable[..., Path],
) -> None:
    unconfirmed: dict[str, Any] = {"status": "error", "error_label": "sale_unconfirmed"}
    audited, plain = desk.row(1), desk.row(4, start=3)
    sold = desk.row(2, start=1, **unconfirmed)
    not_sold = desk.row(3, start=2, **unconfirmed)
    path = shape(desk, audited, sold, not_sold, plain)
    _correct(desk, audited, "audit_hold", "receipt_conflict")
    _correct(desk, sold, "sold", "exact_detail_match")
    _correct(desk, not_sold, "not_sold", "no_sale_rule_met")
    # The two decided sales were delivered, or not, by the decision itself.
    assert sync(path=path).counts == counts(rows=4, sales_added=1, unchanged=2, held=1)
    assert [desk.quota(index) for index in (1, 2, 3, 4)] == [None, None, None, 1]


@pytest.mark.parametrize("table", [None, "OPERATOR_2"])
def test_a_contradicted_sale_is_held_although_its_report_does_not_say_so(
    desk: Desk,  # noqa: F811
    sync: Command,
    table: str | None,
) -> None:
    """The decision beside the journal comes first. A crash can keep it out of the report."""
    doubted, plain = desk.row(1), desk.row(2, start=1)
    _contradict(desk, doubted)
    answer = sync(doubted, plain, table=table)
    assert answer.counts == counts(rows=2, sales_added=1, held=1)
    assert [desk.customer(1), desk.customer(1, "OPERATOR_2")] == [None, None]


def _journal(
    desk: Desk,  # noqa: F811
    operator: str,
    table: str,
    *,
    host: str = "",
) -> QuotaJournal:
    return desk.journal(operator, table, host=host, allow_deferrals=True)


def _contradict(
    desk: Desk,  # noqa: F811
    row: Row,
    operator: str = OP,
    table: str = "OPERATOR_1",
) -> None:
    _record_contradiction(_journal(desk, operator, table), row)


def test_a_contradicted_sale_of_another_operators_report_is_held(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """With `--table` the decision is beside the journal of the report's operator."""
    doubted = desk.row(1, operator_id=SECOND, operator=SECOND)
    plain = desk.row(2, start=1, operator_id=SECOND, operator=SECOND)
    _contradict(desk, doubted, SECOND, "OPERATOR_2")
    desk.write(doubted, plain)
    desk.summarize(operator_id=SECOND)
    assert sync(table="OPERATOR_1").counts == counts(rows=2, sales_added=1, held=1)
    assert [desk.quota(1), desk.quota(2)] == [None, 1]


# --- What an installation may miss ---------------------------------------------------------


def _without_the_history(desk: Desk) -> None:  # noqa: F811
    desk.sql(
        "DROP TABLE public.taskbot_customer_returns, public.taskbot_customer_months, "
        "public.taskbot_month_recording"
    )


def _without_the_app(desk: Desk) -> None:  # noqa: F811
    desk.sql("DROP SCHEMA taskbot_app CASCADE")


def _without_the_queue(desk: Desk) -> None:  # noqa: F811
    """Migration 006 without 011: the writer may not read the archive by itself."""
    desk.sql("DROP FUNCTION taskbot_app.deduplicated_customers(text, bigint[])")
    desk.sql("DROP TABLE taskbot_app.maintenance_job CASCADE")


def test_without_the_monthly_history_no_sale_is_added(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """Migration 010 is the only memory of such a sale, so it could count again later."""
    _without_the_history(desk)
    known = desk.row(1)
    desk.deliver(known)
    answer = sync(known, desk.row(2, start=60), desk.row(3, SKIP, 90))
    assert answer.counts == counts(rows=3, updated=1, unchanged=1, held=1)
    assert "migration 010" in answer.out
    assert "summary.json" not in answer.out
    assert [desk.quota(index) for index in (1, 2, 3)] == [1, None, 0]


@pytest.mark.parametrize("right", ["SELECT", "INSERT"])
def test_a_history_that_this_login_cannot_use_stores_nothing(
    desk: Desk,  # noqa: F811
    sync: Command,
    right: str,
) -> None:
    desk.sql(
        f"REVOKE {right} ON public.taskbot_customer_months FROM {desk.db.config.user}"
    )
    answer = sync(desk.row(2, SKIP), desk.row(1))
    assert (answer.code, answer.out) == (1, "")
    assert "taskbot_grant_month_history" in answer.err
    assert [desk.customer(1), desk.customer(2)] == [None, None]


def test_without_the_api_the_command_works(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    _without_the_app(desk)
    rows = (desk.row(1), desk.row(2, SKIP, 30))
    assert sync(*rows).counts == counts(rows=2, updated=1, sales_added=1)
    assert sync(*rows).counts == counts(rows=2, unchanged=2)


def test_an_archive_that_this_login_cannot_read_stores_nothing(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    _without_the_queue(desk)
    answer = sync(desk.row(1))
    assert answer.code == 1
    assert "which customers deduplication removed" in answer.err
    assert desk.customer(1) is None
    desk.sql(f"GRANT SELECT ON taskbot_app.dedupe_archive TO {desk.db.config.user}")
    desk.archive(1)
    answer = sync(desk.row(1), desk.row(2))
    assert answer.counts == counts(rows=2, sales_added=1, held=1)
    assert desk.customer(1) is None


def test_init_still_creates_the_tables(
    desk: Desk,  # noqa: F811
    sync: Command,  # The settings of the command.
    capsys: pytest.CaptureFixture[str],
) -> None:
    desk.sql('DROP TABLE public."OPERATOR_1", public."OPERATOR_2"')
    assert db_management.main(["init"]) == 0
    assert "tables are ready" in capsys.readouterr().out
    assert [desk.customer(1), desk.customer(1, "OPERATOR_2")] == [None, None]


def test_the_first_report_of_a_new_database(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """The command creates the tables, as before."""
    desk.sql('DROP TABLE public."OPERATOR_1", public."OPERATOR_2"')
    assert sync(desk.row(1)).counts == counts(rows=1, sales_added=1)
    assert desk.quota(1) == 1


# --- Who may work at the same time ---------------------------------------------------------


def test_a_run_without_a_journal_is_no_obstacle(
    desk: Desk,  # noqa: F811
    sync: Command,
    tmp_path: Path,
) -> None:
    """Without database settings a run keeps no journal, and its sales are only here."""
    next(desk.db.journal.iterdir()).rename(tmp_path / "journal")
    assert sync(desk.row(1)).counts == counts(rows=1, sales_added=1)
    assert len(list(desk.db.journal.iterdir())) == 1


@pytest.mark.parametrize("table", [None, "OPERATOR_1", "OPERATOR_2"])
def test_an_open_sale_must_be_settled_first(
    desk: Desk,  # noqa: F811
    sync: Command,
    table: str | None,
) -> None:
    """Its later delivery would count the sale that the report would add now."""
    row = desk.row(1)
    with closing(desk.journal()) as journal:
        journal.begin(row["nik"], row["started_at"], str(desk.path))
    answer = sync(row, table=table)
    assert (answer.code, answer.out) == (1, "")
    assert "sale without a final outcome" in answer.err
    assert [desk.customer(1), desk.customer(1, "OPERATOR_2")] == [None, None]


def test_an_open_sale_of_the_chosen_table_must_be_settled_first(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """Also the other operator may have sold to one of these customers."""
    row = desk.row(1)
    with closing(_journal(desk, SECOND, "OPERATOR_2")) as journal:
        journal.begin(row["nik"], row["started_at"], str(desk.path))
    answer = sync(row, table="OPERATOR_2")
    assert (answer.code, answer.out) == (1, "")
    assert "sale without a final outcome" in answer.err
    assert desk.customer(1, "OPERATOR_2") is None


@pytest.mark.parametrize("table", [None, "OPERATOR_2"])
def test_a_run_of_the_operator_comes_first(
    desk: Desk,  # noqa: F811
    sync: Command,
    table: str | None,
) -> None:
    with closing(desk.journal()):
        answer = sync(desk.row(1), table=table)
    assert answer.code == 1
    assert "uses the operator's quota journal" in answer.err
    run_id = desk.run("running", report=None)
    answer = sync(table=table)
    assert answer.code == 1
    assert "has a running run" in answer.err
    assert [desk.customer(1), desk.customer(1, "OPERATOR_2")] == [None, None]
    desk.sql(
        "UPDATE taskbot_app.run SET status = 'completed' WHERE run_id = %s", str(run_id)
    )
    desk.run("running", operator=SECOND, report=None)
    if table is None:  # The other operator does not matter.
        assert sync().counts == counts(rows=1, sales_added=1)


def test_a_strange_journal_stops_the_command(
    desk: Desk,  # noqa: F811
    sync: Command,
    tmp_path: Path,
) -> None:
    folder = next(desk.db.journal.iterdir())
    moved = tmp_path / "journal"
    folder.rename(moved)
    _junction(folder, moved)
    answer = sync(desk.row(1))
    assert answer.code == 1
    assert "cannot be verified" in answer.err
    assert desk.customer(1) is None
    folder.rmdir()  # Removes the junction only.


def _a_row_comes(desk: Desk) -> None:  # noqa: F811
    desk.write(desk.row(1), desk.row(2))


def _a_correction_comes(desk: Desk) -> None:  # noqa: F811
    _correct(desk, desk.row(1), "audit_hold", "receipt_conflict")


def _the_summary_comes(desk: Desk) -> None:  # noqa: F811
    desk.summarize()


def _the_summary_goes(desk: Desk) -> None:  # noqa: F811
    desk.path.with_name("summary.json").unlink()


@pytest.mark.parametrize("step", ["settled_journal", "journal_traces"])
@pytest.mark.parametrize(
    "change", [_a_row_comes, _a_correction_comes, _the_summary_comes, _the_summary_goes]
)
def test_a_report_that_changes_before_the_last_reading_is_refused(
    desk: Desk,  # noqa: F811
    sync: Command,
    monkeypatch: pytest.MonkeyPatch,
    change: Callable[[Desk], None],
    step: str,
) -> None:
    """Also the summary alone: with or without it the same rows prove something else."""
    desk.write(desk.row(1))
    if change is _the_summary_comes:
        _the_summary_goes(desk)
    real = getattr(manual_report_sync, step)

    def late(*arguments: Any, **named: Any) -> Any:
        change(desk)
        return real(*arguments, **named)

    monkeypatch.setattr(manual_report_sync, step, late)
    answer = sync()
    assert [desk.customer(1), desk.customer(2)] == [None, None]
    assert (answer.code, answer.out) == (1, "")
    assert "changed just now" in answer.err


# --- One report into two tables at the same time -------------------------------------------


class _Paused:
    """A synchronization that has stored its rows and waits before its commit."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.stored, self.release = Event(), Event()
        real = report_resync.store_report

        def store(*arguments: Any, **named: Any) -> dict[str, int]:
            result = real(*arguments, **named)
            if not self.stored.is_set():
                self.stored.set()
                assert self.release.wait(30)
            return result

        monkeypatch.setattr(report_resync, "store_report", store)


def _waits_for_the_other(desk: Desk) -> bool:  # noqa: F811
    return bool(
        desk.sql(
            "SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND NOT granted "
            "AND database = (SELECT oid FROM pg_database WHERE datname = "
            "current_database())"
        )
    )


def _runs_may_write(desk: Desk, table: str) -> None:  # noqa: F811
    """Take the lock of a delivery. It fails when somebody holds the table."""
    desk.sql(
        "SET LOCAL lock_timeout = '2s'; "
        f'LOCK TABLE public."{table}" IN ROW EXCLUSIVE MODE'
    )


def _retired(desk: Desk, *rows: Row) -> None:  # noqa: F811
    """A report of an operator that is not configured any more."""
    named = {"operator_id": "retired", "operator": "retired"}
    desk.write(*({**row, **named} for row in rows))
    desk.summarize(operator_id="retired")


def test_one_report_cannot_enter_two_tables_at_the_same_time(
    desk: Desk,  # noqa: F811
    sync: Command,  # The settings of the command.
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nobody configured the report's operator, so the two commands share no journal."""
    _retired(desk, desk.row(1))
    first = _Paused(monkeypatch)
    prepared = Barrier(2)
    managers = {
        table: OperatorDatabaseManager.from_env(require_operator_targets=True)
        for table in ("OPERATOR_1", "OPERATOR_2")
    }
    real = OperatorDatabaseManager.ensure_database_and_tables

    def prepare(manager: OperatorDatabaseManager) -> None:
        """Both have prepared the tables before either one looks for the sale."""
        real(manager)
        prepared.wait(30)
        if manager is managers["OPERATOR_2"]:
            assert first.stored.wait(30)

    monkeypatch.setattr(OperatorDatabaseManager, "ensure_database_and_tables", prepare)

    def store(table: str) -> int | str:
        try:
            return manual_report_sync.sync_saved_report(
                managers[table], desk.path, table_name=table
            ).sales_added
        except report_resync.ReportRefused as exc:
            return exc.code

    with ThreadPoolExecutor(2) as pool:
        one, two = pool.submit(store, "OPERATOR_1"), pool.submit(store, "OPERATOR_2")
        try:
            assert first.stored.wait(30)
            deadline = monotonic() + 20
            while not two.done() and not _waits_for_the_other(desk):
                assert monotonic() < deadline
                sleep(0.05)
            _runs_may_write(desk, "OPERATOR_2")
        finally:
            first.release.set()
        results = one.result(30), two.result(30)
    assert [desk.quota(1), desk.quota(1, "OPERATOR_2")] == [1, None]
    assert results == (1, "report_in_other_table")


def test_the_command_and_the_worker_cannot_add_one_sale_in_two_tables(
    desk: Desk,  # noqa: F811
    sync: Command,  # The settings of the command.
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The worker knows the operator from the API, the command's settings do not."""
    desk.write(desk.row(1))
    job = desk.ask(desk.run())
    first = _Paused(monkeypatch)
    other = OperatorTarget("OPERATOR_2", "Example two", operator_id=SECOND)
    manager = OperatorDatabaseManager(desk.db.config, OperatorTargets((other,)))
    with ThreadPoolExecutor(1) as pool:
        one = pool.submit(
            manual_report_sync.sync_saved_report,
            manager,
            desk.path,
            table_name="OPERATOR_2",
        )
        assert first.stored.wait(30)
        try:
            desk.work()
            waiting = desk.read(job)
        finally:
            first.release.set()
        assert one.result(30).sales_added == 1
    assert [desk.quota(1), desk.quota(1, "OPERATOR_2")] == [None, 1]
    assert (waiting.state, waiting.waits) == ("queued", 1)
    desk.work()
    ended = desk.read(job)
    assert (ended.state, ended.result_code) == ("refused", "report_in_other_table")


def test_nobody_writes_to_the_workers_table_and_other_runs_go_on(
    desk: Desk,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    desk.write(desk.row(1))
    job = desk.ask(desk.run())
    worker = _Paused(monkeypatch)
    with ThreadPoolExecutor(1) as pool:
        work = pool.submit(desk.work)
        assert worker.stored.wait(30)
        try:
            with pytest.raises(psycopg2.OperationalError, match="lock timeout"):
                _runs_may_write(desk, "OPERATOR_1")
            _runs_may_write(desk, "OPERATOR_2")
        finally:
            worker.release.set()
        work.result(30)
    assert (desk.read(job).state, desk.quota(1)) == ("succeeded", 1)


# --- A journal that the settings do not name -----------------------------------------------


def _moved(desk: Desk) -> tuple[QuotaJournal, str | None]:  # noqa: F811
    """The operator had another table when this run sold."""
    return _journal(desk, OP, "OPERATOR_2"), None


def _retired_here(desk: Desk) -> tuple[QuotaJournal, str | None]:  # noqa: F811
    return _journal(desk, "retired", "OPERATOR_1"), "OPERATOR_1"


def _retired_there(desk: Desk) -> tuple[QuotaJournal, str | None]:  # noqa: F811
    return _journal(desk, "retired", "OPERATOR_1"), "OPERATOR_2"


def _retired_from_a_lost_table(
    desk: Desk,  # noqa: F811
) -> tuple[QuotaJournal, str | None]:
    return _journal(desk, "retired", "OPERATOR_7"), "OPERATOR_1"


def _other_host_name(desk: Desk) -> tuple[QuotaJournal, str | None]:  # noqa: F811
    return _journal(desk, "retired", "OPERATOR_1", host="other-name"), "OPERATOR_1"


SOURCES = [
    _moved,
    _retired_here,
    _retired_there,
    _retired_from_a_lost_table,
    _other_host_name,
]


def _report_of(desk: Desk, source: Any, *rows: Row) -> None:  # noqa: F811
    if source is _moved:
        desk.write(*rows)
    else:
        _retired(desk, *rows)


@pytest.mark.parametrize("source", SOURCES)
def test_an_open_sale_in_the_reports_own_journal_is_found(
    desk: Desk,  # noqa: F811
    sync: Command,
    source: Callable[[Desk], tuple[QuotaJournal, str | None]],
) -> None:
    row = desk.row(1)
    _report_of(desk, source, row, desk.row(2, SKIP))
    opened, table = source(desk)
    with closing(opened) as journal:
        journal.begin(row["nik"], row["started_at"], str(desk.path))
    answer = sync(table=table)
    assert [desk.customer(1), desk.customer(1, "OPERATOR_2")] == [None, None]
    # The other customers of the report do not wait for it.
    assert answer.counts == counts(rows=2, updated=1, held=1)
    assert "without a final outcome in another quota journal" in answer.out


@pytest.mark.parametrize("source", SOURCES)
def test_a_contradiction_in_the_reports_own_journal_is_found(
    desk: Desk,  # noqa: F811
    sync: Command,
    source: Callable[[Desk], tuple[QuotaJournal, str | None]],
) -> None:
    doubted, plain = desk.row(1), desk.row(2, start=1)
    _report_of(desk, source, doubted, plain)
    opened, table = source(desk)
    _record_contradiction(opened, doubted)
    assert sync(table=table).counts == counts(rows=2, sales_added=1, held=1)
    assert [desk.customer(1), desk.customer(1, "OPERATOR_2")] == [None, None]


def test_an_open_sale_to_somebody_else_does_not_matter(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """A run of another operator sells while the command works."""
    other = desk.row(2)
    with closing(_journal(desk, SECOND, "OPERATOR_2")) as journal:
        journal.begin(other["nik"], other["started_at"], "synthetic")
        assert sync(desk.row(1)).counts == counts(rows=1, sales_added=1)
        # A report without a sale of that customer has nothing to prove either.
        assert sync(desk.row(2, SKIP)).counts == counts(rows=1, updated=1)
        # Nor may the command name this customer's sale when it holds another one.
        desk.write(desk.row(3), desk.row(2, SKIP))
        _the_summary_goes(desk)
        answer = sync()
    assert answer.counts == counts(rows=2, unchanged=1, held=1)
    assert "without a final outcome" not in answer.out


def test_an_unfinished_run_of_the_reports_own_operator_comes_first(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """The API knows the operator, the settings of the command do not."""
    desk.sql(
        "INSERT INTO taskbot_app.operator (operator_id, display_name, legacy_table) "
        "VALUES ('retired', 'Example retired', 'OPERATOR_7')"
    )
    desk.run("running", operator="retired", report=None)
    _retired(desk, desk.row(1))
    answer = sync(table="OPERATOR_1")
    assert (answer.code, answer.out) == (1, "")
    assert "has a running run" in answer.err
    assert desk.customer(1) is None


def test_an_open_sale_of_a_customer_that_nobody_can_name_holds_every_sale(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    row = desk.row(1)
    with closing(_journal(desk, "somebody", "OPERATOR_9")) as journal:
        journal.begin("12345", row["started_at"], "synthetic")
    answer = sync(row, desk.row(2, SKIP))
    assert desk.customer(1) is None
    assert answer.counts == counts(rows=2, updated=1, held=1)
    assert "quota journal on this PC cannot be read" in answer.out


def _half_a_journal(folder: Path) -> Callable[[], None]:
    """SQLite makes a companion file first, and removes it when the write is complete."""
    ready, aside = folder / "pending.sqlite3", folder.with_name("aside")
    companion = folder / "pending.sqlite3-journal"
    ready.rename(aside)
    companion.touch()

    def complete() -> None:
        aside.rename(ready)
        companion.unlink()

    return complete


def _half_a_decision_store(folder: Path) -> Callable[[], None]:
    """The file is there before its table."""
    store = folder / STORE_FILE
    store.touch()
    return store.unlink


@pytest.mark.parametrize("half", [_half_a_journal, _half_a_decision_store])
def test_a_file_that_is_just_being_created_is_waited_for(
    desk: Desk,  # noqa: F811
    sync: Command,
    half: Callable[[Path], Callable[[], None]],
) -> None:
    """Another operator's first run starts while the command looks."""
    journal = _journal(desk, SECOND, "OPERATOR_2")
    journal.close()
    ending = Timer(1.0, half(journal.folder))
    ending.start()
    answer = sync(desk.row(1))
    ending.join()
    assert answer.counts == counts(rows=1, sales_added=1)


def test_a_short_write_to_another_journal_is_waited_for(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    """Every run writes to its journal around each sale."""
    journal = _journal(desk, SECOND, "OPERATOR_2")
    path = journal.folder / "pending.sqlite3"
    journal.close()
    with closing(sqlite3.connect(path, check_same_thread=False)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        ending = Timer(1.5, writer.rollback)
        ending.start()
        answer = sync(desk.row(1))
        ending.join()
    assert answer.counts == counts(rows=1, sales_added=1)


@pytest.mark.parametrize(("root", "complete"), [("missing", True), ("a file", False)])
def test_what_the_journals_say_when_there_is_no_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, root: str, complete: bool
) -> None:
    """The lease of the command makes the folder, so only this shows the difference."""
    monkeypatch.setattr(settled_journal, "READ_SECONDS", 0.2)
    path = tmp_path / "quota-recovery"
    if root == "a file":
        path.write_text("synthetic", encoding="utf-8")
    found = settled_journal.journal_traces(path)
    assert (found.waiting, found.contradicted) == (frozenset(), frozenset())
    assert found.complete is complete


def _damaged(folder: Path) -> None:
    folder.joinpath("pending.sqlite3").write_bytes(b"not a database")


def _damaged_decisions(folder: Path) -> None:
    folder.joinpath(STORE_FILE).write_bytes(b"not a database")


def _linked_decisions(folder: Path) -> None:
    _junction(folder / STORE_FILE, folder.parent)


@pytest.mark.parametrize(
    "damage", [_damaged, _damaged_decisions, _linked_decisions, None]
)
def test_a_journal_that_nobody_can_read_holds_the_sales(
    desk: Desk,  # noqa: F811
    sync: Command,
    monkeypatch: pytest.MonkeyPatch,
    damage: Callable[[Path], None] | None,
) -> None:
    """It may be the journal of this very report. The statuses do not need it."""
    monkeypatch.setattr(settled_journal, "READ_SECONDS", 0.2)
    known, lost, skip = desk.row(1), desk.row(2, start=60), desk.row(3, SKIP, 90)
    desk.deliver(known)
    journal = _journal(desk, "somebody", "OPERATOR_9")
    folder = journal.folder
    journal.close()
    with closing(sqlite3.connect(folder / "pending.sqlite3")) as writer:
        if damage is None:
            writer.execute("BEGIN EXCLUSIVE")  # A write that does not end.
        else:
            damage(folder)
        answer = sync(known, lost, skip)
    assert desk.customer(2) is None
    assert answer.counts == counts(rows=3, updated=1, unchanged=1, held=1)
    assert "quota journal on this PC cannot be read" in answer.out
    assert "migration 010" not in answer.out
    if damage is None:
        assert sync(lost).counts == counts(rows=1, sales_added=1)
    if damage is _linked_decisions:
        folder.joinpath(STORE_FILE).rmdir()  # Removes the junction only.


def test_deduplication_and_the_command_never_work_together(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    with desk.db.admin.transaction() as cursor:
        assert maintenance_lock.try_exclusive(cursor)
        answer = sync(desk.row(1))
    assert answer.code == 1
    assert "deduplication is working" in answer.err
    assert desk.customer(1) is None


def test_another_writer_of_the_table_is_not_overtaken(
    desk: Desk,  # noqa: F811
    sync: Command,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A write that is not committed yet may be this very sale."""
    monkeypatch.setattr(manual_report_sync, "LOCK_WAIT", "200ms")
    row = desk.row(1)
    desk.deliver(desk.row(2, SKIP, -60))
    with desk.db.admin.transaction() as cursor:
        cursor.execute(
            'UPDATE public."OPERATOR_1" SET "KUOTA" = 1 WHERE "NIK" = %s', (number(2),)
        )
        answer = sync(row)
    assert answer.code == 1
    assert "holds the operator table" in answer.err
    assert desk.customer(1) is None


def test_a_failure_in_the_middle_stores_nothing(
    desk: Desk,  # noqa: F811
    sync: Command,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    upsert = OperatorDatabaseManager.upsert_report_payload
    done: list[int] = []

    def fail(self: Any, *arguments: Any, **named: Any) -> Any:
        if len(done) == 2:
            raise OSError("synthetic failure")
        done.append(1)
        return upsert(self, *arguments, **named)

    rows = [desk.row(index, start=index) for index in range(1, 5)]
    before = desk.sql(EVERYTHING)
    with monkeypatch.context() as patch:
        patch.setattr(OperatorDatabaseManager, "upsert_report_payload", fail)
        answer = sync(*rows)
    assert (answer.code, answer.out) == (1, "")
    assert "Database management failed" in answer.err
    assert desk.sql(EVERYTHING) == before
    assert sync(*rows).counts == counts(rows=4, sales_added=4)


# --- What nobody may see ---------------------------------------------------------------------


def test_no_customer_reaches_the_screen_or_the_log(
    desk: Desk,  # noqa: F811
    sync: Command,
) -> None:
    held, added, skipped = desk.row(1), desk.row(2, start=60), desk.row(3, SKIP, 90)
    desk.deliver({**held, "finished_at": held["started_at"]})
    answers = [
        sync(held, added, skipped),
        sync(added, {**held, "finished_at": "yesterday"}),
        sync(added, {**held, "nik": f"{number(1)}*"}),
        sync(added, {**held, "nik": f"{number(1)}x"}),
    ]
    assert [answer.code for answer in answers] == [0, 1, 1, 0]
    assert answers[0].counts == counts(rows=3, updated=1, sales_added=1, held=1)
    assert "db_management.finished" in answers[0].logs
    assert "db_management.refused" in answers[1].logs
    seen = "".join(answer.out + answer.err + answer.logs for answer in answers)
    for private in (*map(str, map(number, range(1, 4))), "Synthetic Customer"):
        assert private not in seen


def test_every_refusal_has_its_own_words() -> None:
    """A code without a text would end the command with an error of its own."""
    source = Path(report_resync.__file__).read_text(encoding="utf-8")
    source += Path(manual_report_sync.__file__).read_text(encoding="utf-8")
    raised = set(re.findall(r'ReportRefused\(\s*"(\w+)"', source))
    raised |= set(manual_report_sync._REFUSED.values())
    raised |= set(get_args(JournalCode.__value__))
    assert raised == set(db_management.REFUSALS)
