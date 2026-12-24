"""Create missing tables and synchronize a run's own report again (parity P6).

The rule behind most cases: a report can bring back what the database lost, and it can never
count a sale twice. When TaskBot cannot tell, the row is held and no quota changes.

The API login asks and the worker login runs, on the verified test cluster. The journal, the
report files and the tables are real; every customer is synthetic.
"""

from __future__ import annotations

import json
import sqlite3
import subprocess
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from uuid import UUID, uuid4

import pytest
from test_deduplication_postgres import (
    Fixture,
    database,  # noqa: F401 - pytest fixture
)
from test_maintenance_jobs_postgres import apply, install

from src.controllers import database_maintenance, maintenance_jobs, operators
from src.controllers.errors import ConflictError, NotFoundError
from src.controllers.maintenance_jobs import MaintenanceTurn
from src.controllers.runs import items_path
from src.database import report_resync
from src.database.app_store.maintenance_store import Job
from src.database.operator_quota_store.operator_store import (
    OperatorDatabaseManager,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import sale_void, settled_journal
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.rekap_settlement_store import (
    STORE_FILE,
    SettlementCommand,
    SettlementStore,
)
from src.shared.rekap_settlement_projection import (
    ARTIFACT,
    SettlementEffect,
    record_effect,
)

REPORT = "20261201_090000_beef"
OP, SECOND = "operator_01", "operator_02"
SALE, LIMIT, SKIP = "completed", "skipped_max_kuota", "skipped_not_registered"
type Row = dict[str, Any]


def number(index: int) -> int:
    return 9999000000000000 + index


def _this_month() -> datetime:
    """A moment some minutes ago, with ten earlier minutes in the same month."""
    while True:
        now = datetime.now().astimezone().replace(microsecond=0)
        earliest = now.replace(day=1, hour=0, minute=11, second=0)
        if now - earliest > timedelta(minutes=3):
            return max(now - timedelta(minutes=40), earliest)
        sleep(20)


@dataclass
class Desk:
    """The owner's side of one installation, and a worker to serve it."""

    db: Fixture
    root: Path
    at: datetime = field(default_factory=_this_month)
    keys: int = 0
    report: str = REPORT

    @property
    def context(self) -> Any:
        return replace(self.db.api, reports_root=self.root)

    def row(self, index: int, status: str = SALE, start: int = 0, **fields: Any) -> Row:
        """One report row: the attempt starts `start` seconds after `at`, and takes 20."""
        begin = self.at + timedelta(seconds=start)
        return {
            "run_id": self.report,
            "operator_id": OP,
            "operator": OP,
            "nik": str(number(index)),
            "nama_pengguna": "Synthetic Customer",
            "jenis_pengguna": "Rumah Tangga",
            "status": status,
            "started_at": begin.isoformat(),
            "finished_at": (begin + timedelta(seconds=20)).isoformat(),
            "error": "",
            "error_label": "",
            "reason": "",
            **fields,
        }

    @property
    def path(self) -> Path:
        return items_path(self.root, self.report, OP)

    def write(self, *rows: Row, tail: str = "") -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(json.dumps(row) + "\n" for row in rows) + tail
        self.path.write_text(text, encoding="utf-8")
        self.summarize()

    def summarize(self, **fields: Any) -> None:
        """The summary that the reporter writes before the first row."""
        summary = {"run_id": self.report, "operator_id": OP, "counts": {}, **fields}
        self.path.with_name("summary.json").write_text(
            json.dumps(summary), encoding="utf-8"
        )

    def run(
        self,
        status: str = "completed",
        *,
        operator: str = OP,
        report: str | None = "",
    ) -> UUID:
        run_id = uuid4()
        self.sql(
            "INSERT INTO taskbot_app.run (run_id, operator_id, source, idempotency_key, "
            "request_digest, status, report_run_id, area) "
            "VALUES (%s, %s, 'database_queue', %s, %s, %s, %s, 'inside')",
            str(run_id),
            operator,
            str(run_id),
            bytes(32),
            status,
            self.report if report == "" else report,
        )
        return run_id

    def ask(self, run_id: UUID, key: str | None = None) -> Job:
        self.keys += 1
        job, _ = database_maintenance.request_sync(
            self.context, run_id, key or f"request-{self.keys}"
        )
        return job

    def work(
        self, times: int = 1, stopping: Callable[[], bool] = lambda: False
    ) -> None:
        handlers = database_maintenance.handlers(
            self.db.worker,
            self.db.config,
            enabled=True,
            reports_root=self.root,
            stopping=stopping,
        )
        turn = MaintenanceTurn(self.db.worker, handlers)
        for _ in range(times):
            turn.take()

    def read(self, job: Job) -> Job:
        return database_maintenance.read_job(self.context, job.job_id)

    def sync(self, *rows: Row) -> Job:
        """Write a report, ask for its run and let the worker serve the request."""
        self.write(*rows)
        job = self.ask(self.run())
        self.work()
        return self.read(job)

    def sql(self, statement: str, *values: object) -> list[Any]:
        with self.db.admin.transaction() as cursor:
            cursor.execute(statement, values)
            return cursor.fetchall() if cursor.description else []  # type: ignore[attr-defined]

    def customer(
        self, index: int, table: str = "OPERATOR_1"
    ) -> tuple[int, int, datetime, datetime | None] | None:
        """(quota, status code, updated, last sale) as the database holds them."""
        found = self.sql(
            'SELECT "KUOTA", "STATUS_CODE", "UPDATED_TIME", "LAST_TRANSACTION_TIME" '
            f'FROM public."{table}" WHERE "NIK" = %s',
            number(index),
        )
        return found[0] if found else None

    def quota(self, index: int, table: str = "OPERATOR_1") -> int | None:
        found = self.customer(index, table)
        return None if found is None else found[0]

    def manager(self) -> OperatorDatabaseManager:
        return OperatorDatabaseManager(
            self.db.config,
            OperatorTargets(
                (
                    OperatorTarget("OPERATOR_1", "Example one", operator_id=OP),
                    OperatorTarget("OPERATOR_2", "Example two", operator_id=SECOND),
                )
            ),
        )

    def deliver(self, row: Row, table: str = "OPERATOR_1", event: str = "") -> str:
        """Store one row the way a run does: a sale has its receipt, a skip has none."""
        event = event or str(uuid4())
        with closing(self.db.worker.connect()) as connection:
            manager = self.manager()
            manager.sync_report_payloads(
                [row],
                source="fixture",
                table_name=table,
                connection=connection,
                delivery_id=event if row["status"] == SALE else None,
            )
        return event

    def void(self, event: str) -> None:
        sale_void.void_sale(
            self.db.worker.connect,
            OperatorTarget("OPERATOR_1", "Example one", operator_id=OP),
            event,
            lambda _plan: True,
        )

    def grant_history(self) -> None:
        """The rights of migration 010, for the writer only."""
        self.sql(
            "SELECT public.taskbot_grant_month_history(%s, %s, %s)",
            *(self.db.config.user,) * 3,
        )

    def archive(self, index: int, before: timedelta = timedelta(0)) -> None:
        """Deduplication removed this customer's row now, or `before` the report."""
        ids = [str(uuid4()) for _ in range(2)]
        self.sql(
            "INSERT INTO taskbot_app.dedupe_plan (plan_id, request_key, request_digest, "
            "rule_version, summary) VALUES (%s, %s, %s, 1, '{}')",
            ids[0],
            ids[0].encode(),
            bytes(32),
        )
        self.sql(
            "INSERT INTO taskbot_app.dedupe_job (job_id, plan_id, request_key, "
            "request_digest) VALUES (%s, %s, %s, %s)",
            ids[1],
            ids[0],
            ids[1].encode(),
            bytes(32),
        )
        moment = self.at - before if before else datetime.now().astimezone()
        self.sql(
            "INSERT INTO taskbot_app.dedupe_archive (job_id, plan_id, source_table, "
            "customer_number, approval, row_data, archived_at) "
            "VALUES (%s, %s, 'OPERATOR_1', %s, '{}', '{}', %s)",
            ids[1],
            ids[0],
            number(index),
            moment,
        )

    def journal(
        self,
        operator: str = OP,
        table: str = "OPERATOR_1",
        *,
        host: str = "",
        allow_deferrals: bool = False,
    ) -> QuotaJournal:
        """The journal of one operator, by default the one that the settings lead to."""
        config = self.db.config
        return QuotaJournal(
            self.db.journal,
            (host or config.host, config.port, config.name, table, operator),
            operator,
            allow_deferrals=allow_deferrals,
        )


@pytest.fixture
def desk(database: Fixture, tmp_path: Path) -> Iterator[Desk]:  # noqa: F811
    install(database)
    one = Desk(database, tmp_path / "reports")
    one.sql(
        "CREATE TABLE IF NOT EXISTS public.taskbot_quota_receipts (event_id uuid PRIMARY "
        "KEY, operator_table text NOT NULL, nik bigint NOT NULL, event_time timestamptz "
        "NOT NULL, status text NOT NULL)"
    )
    one.sql(
        f"ALTER TABLE public.taskbot_quota_receipts OWNER TO {database.config.user}"
    )
    one.sql(f"GRANT CREATE ON SCHEMA public TO {database.config.user}")
    apply(database, "010-customer-month-history.sql")
    one.grant_history()
    one.journal().close()  # The run left an empty journal behind.
    yield one


def counts(**given: int) -> dict[str, int]:
    names = ("rows", "updated", "sales_added", "unchanged", "held")
    return {name: given.get(name, 0) for name in names}


def local(moment: str) -> datetime:
    return datetime.fromisoformat(moment).astimezone().replace(tzinfo=None)


# --- What a synchronization repairs ------------------------------------------------------


def test_lost_rows_come_back_once(desk: Desk) -> None:
    sale, skip = desk.row(1), desk.row(2, LIMIT, 30)
    job = desk.sync(sale, skip)
    assert (job.state, job.result_code) == ("succeeded", "report_synced")
    assert job.result == counts(rows=2, updated=1, sales_added=1)
    sold = local(sale["finished_at"])
    assert desk.customer(1) == (1, 200, sold, sold)
    found = desk.customer(2)
    assert found is not None
    assert (found[0], found[2], found[3]) == (0, local(skip["finished_at"]), None)
    # Another request for the same run is new work with a new key, and changes nothing.
    again = desk.ask(desk.run(), "a-completely-different-key")
    desk.work()
    assert desk.read(again).result == counts(rows=2, unchanged=2)
    assert desk.quota(1) == 1


def test_a_lost_sale_adds_to_the_quota_of_an_older_row(desk: Desk) -> None:
    desk.deliver(desk.row(1, start=-600))
    assert desk.quota(1) == 1
    assert desk.sync(desk.row(1)).result == counts(rows=1, sales_added=1)
    assert desk.quota(1) == 2


def test_a_newer_status_stays(desk: Desk) -> None:
    desk.deliver(desk.row(1, SKIP, 60))
    before = desk.customer(1)
    assert desk.sync(desk.row(1, LIMIT)).result == counts(rows=1, unchanged=1)
    assert desk.customer(1) == before


def test_a_sale_of_an_earlier_month_does_not_use_this_months_quota(desk: Desk) -> None:
    desk.at -= timedelta(days=desk.at.day + 3)
    assert desk.sync(desk.row(1)).result == counts(rows=1, sales_added=1)
    assert desk.quota(1) == 0


# --- What must never count twice ---------------------------------------------------------


def _delivered(desk: Desk, row: Row) -> None:
    desk.deliver(row)


def _voided(desk: Desk, row: Row) -> None:
    desk.void(desk.deliver(row))


def _delivered_and_row_lost(desk: Desk, row: Row) -> None:
    desk.deliver(row)
    desk.sql('DELETE FROM public."OPERATOR_1"')


def _two_receipts(desk: Desk, row: Row) -> None:
    desk.deliver(row)
    desk.sql(
        "INSERT INTO public.taskbot_quota_receipts SELECT gen_random_uuid(), "
        "operator_table, nik, event_time, status FROM public.taskbot_quota_receipts"
    )


def _synced_with_the_cli(desk: Desk, row: Row) -> None:
    desk.write(row)
    summary = desk.manager().sync_report_file(desk.path, table_name="OPERATOR_1")
    assert summary.inserted_or_updated == 1


def _synced_with_the_cli_before_another_sale(desk: Desk, row: Row) -> None:
    _synced_with_the_cli(desk, row)
    desk.deliver(desk.row(1, start=300))


KNOWN: list[Callable[[Desk, Row], None]] = [
    _delivered,
    _voided,
    _delivered_and_row_lost,
    _two_receipts,
    _synced_with_the_cli,
    _synced_with_the_cli_before_another_sale,
]


@pytest.mark.parametrize("before", KNOWN)
def test_a_known_sale_changes_nothing(
    desk: Desk, before: Callable[[Desk, Row], None]
) -> None:
    row = desk.row(1)
    before(desk, row)
    stored = desk.customer(1)
    job = desk.sync(row)
    assert (job.state, job.result) == ("succeeded", counts(rows=1, unchanged=1))
    assert desk.customer(1) == stored


@pytest.mark.parametrize("before", [_delivered, _voided])
def test_what_happens_while_the_request_waits_counts_too(
    desk: Desk, before: Callable[[Desk, Row], None]
) -> None:
    row = desk.row(1)
    desk.write(row)
    job = desk.ask(desk.run())
    before(desk, row)
    stored = desk.customer(1)
    desk.work()
    assert desk.read(job).result == counts(rows=1, unchanged=1)
    assert desk.customer(1) == stored


def _receipt_at(seconds: int, table: str = "OPERATOR_1", status: str = SALE) -> Any:
    def store(desk: Desk) -> None:
        row = desk.row(1)
        moment = datetime.fromisoformat(row["started_at"]) + timedelta(seconds=seconds)
        desk.deliver({**row, "finished_at": moment.isoformat()}, table)
        if status != SALE:
            desk.sql("UPDATE public.taskbot_quota_receipts SET status = %s", status)

    return store


def _same_time_without_a_sale(desk: Desk) -> None:
    desk.deliver({**desk.row(1), "status": SKIP})


def _skipped_during_the_attempt(desk: Desk) -> None:
    desk.deliver(desk.row(1, SKIP, -15))


UNCLEAR: dict[str, Callable[[Desk], None]] = {
    "the owner gave another receipt time": _receipt_at(5),
    "the shop's time is just before the attempt": _receipt_at(-90),
    "a later sale has a receipt": _receipt_at(400),
    "a receipt in the other operator's table is newer": _receipt_at(400, "OPERATOR_2"),
    "the receipt at that time is not a sale": _receipt_at(20, status=SKIP),
    "another outcome has the same time": _same_time_without_a_sale,
    "another outcome came during the attempt": _skipped_during_the_attempt,
}


@pytest.mark.parametrize("case", UNCLEAR)
def test_a_sale_that_may_be_known_is_held(desk: Desk, case: str) -> None:
    UNCLEAR[case](desk)
    stored = [desk.customer(1), desk.customer(1, "OPERATOR_2")]
    job = desk.sync(desk.row(1), desk.row(2, SKIP))
    assert job.result == counts(rows=2, updated=1, held=1)
    assert [desk.customer(1), desk.customer(1, "OPERATOR_2")] == stored


def test_one_sale_written_twice_counts_once(desk: Desk) -> None:
    row = desk.row(1)
    job = desk.sync(row, row, desk.row(1, SKIP, 40), row)
    assert job.result == counts(rows=4, updated=1, sales_added=1, unchanged=2)
    assert desk.quota(1) == 1


def test_a_hand_synced_sale_is_remembered_after_its_row_is_gone(desk: Desk) -> None:
    """Without a receipt only the monthly history (migration 010) still knows it."""
    row = desk.row(1)
    assert desk.sync(row).result == counts(rows=1, sales_added=1)
    assert desk.sql(
        "SELECT customer_number, sale_without_receipt FROM public.taskbot_customer_months"
    ) == [(number(1), True)]
    assert desk.sql("SELECT count(*) FROM public.taskbot_quota_receipts") == [(0,)]
    desk.sql('DELETE FROM public."OPERATOR_1"')
    assert desk.sync(row).result == counts(rows=1, held=1)
    assert desk.customer(1) is None


@pytest.mark.parametrize(
    "lost",
    [
        "REVOKE ALL ON public.taskbot_customer_months FROM {writer}",
        "REVOKE INSERT ON public.taskbot_customer_months FROM {writer}",
        (
            "DROP TABLE public.taskbot_customer_returns, "
            "public.taskbot_customer_months, public.taskbot_month_recording"
        ),
    ],
)
def test_a_sale_the_history_cannot_remember_is_not_stored(
    desk: Desk, lost: str
) -> None:
    desk.sql(lost.format(writer=desk.db.config.user))
    job = desk.sync(desk.row(2, SKIP), desk.row(1))
    assert (job.state, job.result_code) == ("refused", "month_history_unavailable")
    assert [desk.customer(1), desk.customer(2)] == [None, None]


# --- The same report again, much later -----------------------------------------------------


def _two_newer_sales(desk: Desk) -> None:
    """The row keeps two sale times, so the synchronized one is gone from it."""
    for start in (300, 330):
        desk.deliver(desk.row(1, start=start))


def _a_newer_sale_is_voided(desk: Desk) -> None:
    desk.void(desk.deliver(desk.row(1, start=300)))


def _every_newer_sale_is_voided(desk: Desk) -> None:
    events = [desk.deliver(desk.row(1, start=start)) for start in (300, 330)]
    for event in reversed(events):
        desk.void(event)


def _deduplication_removes_the_row(desk: Desk) -> None:
    desk.archive(1)
    desk.sql('DELETE FROM public."OPERATOR_1"')


def _the_archive_is_purged_too(desk: Desk) -> None:
    _deduplication_removes_the_row(desk)
    desk.sql("DELETE FROM taskbot_app.dedupe_archive")


def _a_skip_follows(desk: Desk) -> None:
    desk.deliver(desk.row(1, SKIP, 300))


LATER: list[tuple[Callable[[Desk], None], str]] = [
    (_two_newer_sales, "held"),
    (_a_newer_sale_is_voided, "unchanged"),
    (_every_newer_sale_is_voided, "held"),
    (_deduplication_removes_the_row, "held"),
    (_the_archive_is_purged_too, "held"),
    (_a_skip_follows, "unchanged"),
]


@pytest.mark.parametrize(("later", "outcome"), LATER)
def test_a_synchronized_sale_never_counts_again(
    desk: Desk, later: Callable[[Desk], None], outcome: str
) -> None:
    """It has no receipt, so every other trace of it has to do."""
    row = desk.row(1)
    assert desk.sync(row).result == counts(rows=1, sales_added=1)
    later(desk)
    everything = (
        'SELECT to_jsonb(o)::text FROM public."OPERATOR_1" AS o UNION ALL '
        "SELECT to_jsonb(m)::text FROM public.taskbot_customer_months AS m ORDER BY 1"
    )
    before = desk.sql(everything)
    for _ in range(2):  # Each request has its own key.
        assert desk.sync(row).result == counts(rows=1, **{outcome: 1})
    assert desk.sql(everything) == before


def _synced_by_hand(desk: Desk, *rows: Row) -> None:
    desk.write(*rows)
    desk.manager().sync_report_file(desk.path, table_name="OPERATOR_1")


@pytest.mark.parametrize("first", [Desk.sync, _synced_by_hand])
def test_an_older_status_does_not_open_the_way_for_a_known_sale(
    desk: Desk, first: Callable[[Desk, Row], object]
) -> None:
    """The row and its archive are gone, so only the monthly history knows the sale."""
    sale, older = desk.row(1), desk.row(1, SKIP, -300)
    first(desk, sale)
    _the_archive_is_purged_too(desk)
    assert desk.sync(older).result == counts(rows=1, held=1)
    assert desk.sync(sale).result == counts(rows=1, held=1)
    # The same with both rows in one report, in either order.
    assert desk.sync(older, sale).result == counts(rows=2, held=2)
    assert desk.sync(sale, older).result == counts(rows=2, held=2)
    assert desk.customer(1) is None


@pytest.mark.parametrize("first", [Desk.sync, _synced_by_hand])
def test_a_row_that_came_back_without_its_sale_does_not_hide_it(
    desk: Desk, first: Callable[[Desk, Row], object]
) -> None:
    """Another program made a new row from older data. The sale is not in it."""
    sale = desk.row(1)
    first(desk, sale)
    _the_archive_is_purged_too(desk)
    desk.deliver(desk.row(1, SKIP, -300))
    before = desk.customer(1)
    assert desk.sync(sale).result == counts(rows=1, held=1)
    assert desk.customer(1) == before


def test_a_row_that_came_back_with_a_delivered_sale_does_not_hide_it(
    desk: Desk,
) -> None:
    """That sale has its receipt, so it is not the one that the history remembers."""
    sale = desk.row(1)
    _synced_by_hand(desk, sale)
    _the_archive_is_purged_too(desk)
    desk.deliver(desk.row(1, start=-600))
    assert desk.sync(sale).result == counts(rows=1, held=1)
    assert desk.quota(1) == 1


def test_a_row_that_came_back_with_an_older_months_sale_does_not_hide_it(
    desk: Desk,
) -> None:
    """The history remembers a sale of this month, and the row shows none."""
    sale = desk.row(1)
    _synced_by_hand(desk, sale)
    _the_archive_is_purged_too(desk)
    _synced_by_hand(desk, desk.row(1, start=-40 * 86400))
    before = desk.customer(1)
    assert desk.sync(sale).result == counts(rows=1, held=1)
    assert desk.customer(1) == before


def test_a_report_that_added_a_sale_never_adds_another(desk: Desk) -> None:
    """Also when another sale without a receipt would explain the monthly history."""
    sale, other = desk.row(1), desk.row(1, start=-600)
    assert desk.sync(sale).result == counts(rows=1, sales_added=1)
    _the_archive_is_purged_too(desk)
    _synced_by_hand(desk, other)
    assert desk.sync(sale).result == counts(rows=1, held=1)
    assert desk.quota(1) == 1


def test_the_lost_sales_of_two_reports_both_come_back(desk: Desk) -> None:
    """The first one is remembered without a receipt, and is still in the row."""
    assert desk.sync(desk.row(1, start=-600)).result == counts(rows=1, sales_added=1)
    desk.report = "20261201_100000_cafe"
    assert desk.sync(desk.row(1)).result == counts(rows=1, sales_added=1)
    assert desk.quota(1) == 2


# --- What the other operator's table knows -------------------------------------------------


def _synced_there(desk: Desk, row: Row) -> None:
    desk.write(row)
    desk.manager().sync_report_file(desk.path, table_name="OPERATOR_2")


@pytest.mark.parametrize("comes_back", [False, True])
def test_a_sale_that_only_the_other_tables_history_knows_is_held(
    desk: Desk, comes_back: bool
) -> None:
    """Somebody moved the operator to another table after the sale was stored by hand."""
    sale = desk.row(1)
    _synced_there(desk, sale)
    desk.sql('DELETE FROM public."OPERATOR_2"')
    if comes_back:
        desk.deliver(desk.row(1, SKIP, -300), "OPERATOR_2")
    assert desk.sync(desk.row(1, SKIP, -400), sale).result["sales_added"] == 0
    assert desk.quota(1) in (None, 0)


def test_a_sale_beside_an_older_sale_in_the_other_table_is_new(desk: Desk) -> None:
    _synced_there(desk, desk.row(1, start=-600))
    assert desk.sync(desk.row(1)).result == counts(rows=1, sales_added=1)
    assert (desk.quota(1), desk.quota(1, "OPERATOR_2")) == (1, 1)


def test_a_status_alone_brings_no_customer_into_a_second_table(desk: Desk) -> None:
    """Deduplication may have left the customer with the other operator on purpose."""
    desk.deliver(desk.row(1, SKIP, -600), "OPERATOR_2")
    assert desk.sync(desk.row(1, SKIP)).result == counts(rows=1, held=1)
    assert desk.customer(1) is None


# --- Which table the run used --------------------------------------------------------------


def _delivered_there(desk: Desk) -> None:
    desk.deliver(desk.row(1), "OPERATOR_2")


def _skipped_there(desk: Desk) -> None:
    desk.deliver(desk.row(2, SKIP), "OPERATOR_2")


def _synced_there_by_hand(desk: Desk) -> None:
    desk.write(desk.row(1))
    desk.manager().sync_report_file(desk.path, table_name="OPERATOR_2")


def _delivered_there_and_row_lost(desk: Desk) -> None:
    _delivered_there(desk)
    desk.sql('DELETE FROM public."OPERATOR_2"')


@pytest.mark.parametrize(
    "stored",
    [
        _delivered_there,
        _skipped_there,
        _synced_there_by_hand,
        _delivered_there_and_row_lost,
    ],
)
def test_a_report_that_the_other_table_already_has_is_refused(
    desk: Desk, stored: Callable[[Desk], None]
) -> None:
    """For example because somebody changed the operator's table after the run with SQL."""
    stored(desk)
    before = [desk.customer(index, "OPERATOR_2") for index in (1, 2)]
    job = desk.sync(desk.row(3, SKIP), desk.row(1), desk.row(2, SKIP))
    assert (job.state, job.result_code) == ("refused", "report_in_other_table")
    assert [desk.customer(index) for index in (1, 2, 3)] == [None] * 3
    assert [desk.customer(index, "OPERATOR_2") for index in (1, 2)] == before


def test_the_table_of_an_operator_with_runs_is_fixed(desk: Desk) -> None:
    desk.run()
    with pytest.raises(ConflictError) as refused:
        operators.update_operator(desk.context, OP, legacy_table="OPERATOR_9")
    assert refused.value.code == "legacy_table_locked"


@pytest.mark.parametrize("status", [SALE, SKIP])
def test_a_row_that_deduplication_removed_stays_away(desk: Desk, status: str) -> None:
    desk.archive(1)
    job = desk.sync(desk.row(1, status), desk.row(2, SKIP))
    assert job.result == counts(rows=2, updated=1, held=1)
    assert desk.customer(1) is None


def test_deduplication_does_not_block_a_later_sale(desk: Desk) -> None:
    desk.archive(1, before=timedelta(minutes=5))
    assert desk.sync(desk.row(1)).result == counts(rows=1, sales_added=1)


def test_a_row_that_somebody_deleted_is_not_rebuilt_from_a_skip(desk: Desk) -> None:
    """Its receipts say that it had a sale, so quota 0 would allow one too many."""
    desk.deliver(desk.row(1, start=-300))
    desk.sql('DELETE FROM public."OPERATOR_1"')
    assert desk.sync(desk.row(1, SKIP)).result == counts(rows=1, held=1)
    assert desk.customer(1) is None


# --- Rows that prove nothing -------------------------------------------------------------


@pytest.mark.parametrize(
    "fields",
    [
        {"status": "error", "error_label": "sale_unconfirmed"},
        {"finished_at": "2026-12-01T09:00:00"},
        {"finished_at": "not a time"},
        {"started_at": ""},
        {"started_at": "2999-01-01T00:00:00+07:00"},
        {
            "started_at": "2999-01-01T00:00:00+07:00",
            "finished_at": "2999-01-01T00:00:20+07:00",
        },
        {"nik": "not-a-number"},
        {"nik": "9" * 30},
        {"nik": None},
        {"status": ""},
        {"status": 7},
    ],
)
def test_an_unusable_row_is_held_and_the_rest_is_stored(
    desk: Desk, fields: Row
) -> None:
    job = desk.sync({**desk.row(1), **fields}, desk.row(2, SKIP))
    assert (job.state, job.result) == (
        "succeeded",
        counts(rows=2, updated=1, held=1),
    )
    assert desk.customer(1) is None


def test_a_line_that_a_crash_cut_off_is_held(desk: Desk) -> None:
    desk.write(desk.row(2, SKIP), tail='{"run_id": "2026')
    job = desk.ask(desk.run("needs_review"))
    desk.work()
    assert desk.read(job).result == counts(rows=2, updated=1, held=1)


def _correct(desk: Desk, row: Row, outcome: Any, reason: str) -> None:
    record_effect(
        desk.path.parent,
        SettlementEffect(str(uuid4()), row["started_at"], outcome, reason, "rule/1"),
        row["status"],
        row["error_label"],
    )


def test_a_corrected_report_keeps_its_correction(desk: Desk) -> None:
    audited = desk.row(1)
    unconfirmed: dict[str, Any] = {"status": "error", "error_label": "sale_unconfirmed"}
    sold, not_sold = desk.row(2, **unconfirmed), desk.row(3, **unconfirmed)
    plain = desk.row(4, SKIP)
    for start, row in enumerate((audited, sold, not_sold, plain)):
        begin = desk.at + timedelta(seconds=start)
        row["started_at"] = begin.isoformat()
    desk.write(audited, sold, not_sold, plain)
    _correct(desk, audited, "audit_hold", "receipt_conflict")
    _correct(desk, sold, "sold", "exact_detail_match")
    _correct(desk, not_sold, "not_sold", "no_sale_rule_met")
    _correct(desk, plain, "not_sold", "local_no_sale")
    job = desk.ask(desk.run())
    desk.work()
    # The two decided sales were delivered, or not, by the decision itself.
    assert desk.read(job).result == counts(rows=4, updated=1, unchanged=2, held=1)
    assert [desk.customer(index) for index in (1, 2, 3)] == [None, None, None]


def _drop_corrections(desk: Desk, _row: Row) -> None:
    (desk.path.parent / ARTIFACT).unlink()


def _settle_the_hold(desk: Desk, row: Row) -> None:
    path = desk.path.parent / ARTIFACT
    event = next(iter(json.loads(path.read_text(encoding="utf-8"))["events"]))
    record_effect(
        desk.path.parent,
        SettlementEffect(event, row["started_at"], "sold", "exact_detail_match", "r/1"),
        row["status"],
        row["error_label"],
    )


@pytest.mark.parametrize("change", [_drop_corrections, _settle_the_hold])
def test_a_correction_that_changed_after_the_request_is_refused(
    desk: Desk, change: Callable[[Desk, Row], None]
) -> None:
    row = desk.row(1)
    desk.write(row)
    _correct(desk, row, "audit_hold", "receipt_conflict")
    job = desk.ask(desk.run())
    change(desk, row)
    desk.work()
    ended = desk.read(job)
    assert (ended.state, ended.result_code) == ("refused", "report_changed")
    assert desk.customer(1) is None


def test_a_correction_that_came_after_the_request_is_refused(desk: Desk) -> None:
    row = desk.row(1)
    desk.write(row)
    job = desk.ask(desk.run())
    _correct(desk, row, "audit_hold", "receipt_conflict")
    desk.work()
    assert desk.read(job).result_code == "report_changed"
    assert desk.customer(1) is None


def test_corrections_that_the_summary_still_counts_must_be_there(desk: Desk) -> None:
    row = desk.row(1)
    desk.write(row)
    _correct(desk, row, "audit_hold", "receipt_conflict")
    desk.summarize(rekap_settlement={"revision": 1})
    assert desk.ask(desk.run()).state == "queued"
    desk.work()
    _drop_corrections(desk, row)
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == "report_unreadable"


def _no_summary(desk: Desk) -> None:
    desk.path.with_name("summary.json").unlink()


def _cut_summary(desk: Desk) -> None:
    desk.path.with_name("summary.json").write_text('{"run_id": "2026', "utf-8")


def _huge_summary(desk: Desk) -> None:
    desk.summarize(padding="x" * (8 * 1024 * 1024))


def _summary_of_another_run(desk: Desk) -> None:
    desk.summarize(run_id="20261201_090000_0000")


def _unknown_block(desk: Desk) -> None:
    desk.summarize(rekap_settlement="lost")


def _unknown_revision(desk: Desk) -> None:
    desk.summarize(rekap_settlement={"revision": None})


BROKEN_SUMMARIES = [
    _no_summary,
    _cut_summary,
    _huge_summary,
    _summary_of_another_run,
    _unknown_block,
    _unknown_revision,
]


@pytest.mark.parametrize("damage", BROKEN_SUMMARIES)
def test_without_a_readable_summary_nobody_knows_the_corrections(
    desk: Desk, damage: Callable[[Desk], None]
) -> None:
    """The reporter writes it before the first row, so a report without it is damaged."""
    row = desk.row(1)
    desk.write(row)
    job = desk.ask(desk.run())
    _correct(desk, row, "audit_hold", "receipt_conflict")
    _drop_corrections(desk, row)
    damage(desk)
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == "report_unreadable"
    desk.work()
    ended = desk.read(job)
    assert (ended.state, ended.result_code) == ("refused", "report_unreadable")
    assert desk.customer(1) is None


def _record_contradiction(opened: QuotaJournal, row: Row) -> None:
    """Rekap contradicted this sale. The decision is stored beside the open journal."""
    with closing(opened) as journal:
        store = SettlementStore(journal)
        store.record(
            SettlementCommand(
                event_id=str(uuid4()),
                operator_id=journal.operator_id,
                destination="OPERATOR_1",
                run_id=None,
                item_ref=None,
                local="completed",
                verdict="audit_hold",
                row=1,
                reason="receipt_conflict",
                rule_version="rule/1",
                evidence_time=row["finished_at"],
                shop_time=None,
                effects=("report",),
                item_started_at=row["started_at"],
                customer_number=row["nik"],
            )
        )
        store.close()


def test_a_contradicted_sale_is_held_although_its_report_does_not_say_so(
    desk: Desk,
) -> None:
    """A crash can come between the decision, the correction and the summary. The decision
    beside the quota journal is the first of the three."""
    doubted, plain = desk.row(1), desk.row(2)
    _record_contradiction(desk.journal(allow_deferrals=True), doubted)
    plain["started_at"] = (desk.at + timedelta(seconds=1)).isoformat()
    assert desk.sync(doubted, plain).result == counts(rows=2, sales_added=1, held=1)
    assert desk.customer(1) is None


def test_an_unreadable_correction_file_stops_everything(desk: Desk) -> None:
    desk.write(desk.row(1))
    (desk.path.parent / "rekap-settlement.json").write_text("{", encoding="utf-8")
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == "report_unreadable"


# --- The report itself -------------------------------------------------------------------


@pytest.mark.parametrize("masked_rows", [1, 2])
def test_a_masked_report_is_refused_as_a_whole(desk: Desk, masked_rows: int) -> None:
    rows = [desk.row(1, SKIP), desk.row(2, SKIP)]
    for row in rows[:masked_rows]:
        row["nik"] = f"{row['nik'][:6]}****{row['nik'][-6:]}"
    desk.write(*rows)
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == "report_masked"
    assert "MASK" not in refused.value.message
    assert desk.sql("SELECT count(*) FROM taskbot_app.maintenance_job") == [(0,)]


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"run_id": "20261201_090000_dead"}, "report_mismatch"),
        ({"operator_id": SECOND}, "report_mismatch"),
    ],
)
def test_a_report_of_another_run_is_refused(desk: Desk, fields: Row, code: str) -> None:
    desk.write(desk.row(1), {**desk.row(2), **fields})
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == code


def test_a_report_that_changed_after_the_request_is_refused(desk: Desk) -> None:
    desk.write(desk.row(1))
    job = desk.ask(desk.run())
    desk.write(desk.row(1), desk.row(2))
    desk.work()
    ended = desk.read(job)
    assert (ended.state, ended.result_code) == ("refused", "report_changed")
    assert desk.customer(1) is None
    # The same key still names the old request. A new one reads the new file.
    assert desk.ask(ended.run_id or UUID(int=0), "request-1").job_id == job.job_id


def test_a_report_that_disappeared_is_refused(desk: Desk) -> None:
    desk.write(desk.row(1))
    run_id = desk.run()
    job = desk.ask(run_id)
    desk.path.unlink()
    desk.work()
    assert desk.read(job).result_code == "report_missing"
    with pytest.raises(ConflictError) as refused:
        desk.ask(run_id)
    assert refused.value.code == "report_missing"


def _junction(link: Path, target: Path) -> None:
    subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        check=True,
        stdout=subprocess.DEVNULL,
    )


@pytest.mark.parametrize("level", [0, 1, 2, 4])
@pytest.mark.parametrize("when", ["before", "after"])
def test_a_linked_folder_is_never_followed(
    desk: Desk, tmp_path: Path, level: int, when: str
) -> None:
    """A junction needs no special rights on Windows, so anyone could place one."""
    desk.write(desk.row(1))
    run_id = desk.run()
    job = desk.ask(run_id) if when == "after" else None
    folder = desk.path.parents[level]
    moved = tmp_path / "elsewhere"
    folder.rename(moved)
    _junction(folder, moved)
    assert desk.path.is_file()
    if job is None:
        with pytest.raises(ConflictError) as refused:
            desk.ask(run_id)
        assert refused.value.code == "report_unsafe"
    else:
        desk.work()
        assert desk.read(job).result_code == "report_unsafe"
    assert desk.customer(1) is None
    folder.rmdir()  # Removes the junction only.


@pytest.mark.parametrize("name", ["summary.json", ARTIFACT])
def test_a_link_beside_the_report_is_never_followed(
    desk: Desk, tmp_path: Path, name: str
) -> None:
    desk.write(desk.row(1))
    link = desk.path.with_name(name)
    link.unlink(missing_ok=True)
    (tmp_path / "elsewhere").mkdir()
    _junction(link, tmp_path / "elsewhere")
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == "report_unsafe"
    link.rmdir()  # Removes the junction only.


def test_a_huge_report_is_refused(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(report_resync, "MAX_BYTES", 100)
    desk.write(desk.row(1))
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == "report_too_large"


# --- Who may be busy ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "report", "code"),
    [
        ("queued", None, "run_not_finished"),
        ("running", REPORT, "run_not_finished"),
        ("cancelled", None, "run_has_no_report"),
    ],
)
def test_only_a_finished_run_with_a_report(
    desk: Desk, status: str, report: str | None, code: str
) -> None:
    desk.write(desk.row(1))
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run(status, report=report))
    assert refused.value.code == code


def test_an_unknown_run_is_refused(desk: Desk) -> None:
    with pytest.raises(NotFoundError) as missing:
        desk.ask(uuid4())
    assert missing.value.code == "run_not_found"


@pytest.mark.parametrize("status", ["queued", "running"])
def test_another_run_of_the_operator_comes_first(desk: Desk, status: str) -> None:
    desk.write(desk.row(1))
    run_id = desk.run()
    desk.run(status, operator=SECOND, report=None)
    assert desk.ask(run_id).state == "queued"  # The other operator does not matter.
    desk.run(status, report=None)
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == "operator_busy"


def test_a_run_that_started_after_the_request_stops_it(desk: Desk) -> None:
    desk.write(desk.row(1))
    job = desk.ask(desk.run())
    later = desk.run("running", report=None)
    desk.work()
    assert (desk.read(job).state, desk.customer(1)) == ("queued", None)
    desk.sql(
        "UPDATE taskbot_app.run SET status = 'completed' WHERE run_id = %s", str(later)
    )
    desk.work()
    assert desk.read(job).state == "succeeded"


def test_the_cli_holds_the_journal(desk: Desk) -> None:
    desk.write(desk.row(1))
    job = desk.ask(desk.run())
    with closing(desk.journal()):
        desk.work()
        assert (desk.read(job).state, desk.customer(1)) == ("queued", None)
        desk.work(maintenance_jobs.MAX_WAITS)
    ended = desk.read(job)
    assert (ended.state, ended.result_code) == ("refused", "journal_busy")


def test_an_open_sale_must_be_settled_first(desk: Desk) -> None:
    """Its later delivery would count the sale that the report would add now."""
    row = desk.row(1)
    with closing(desk.journal()) as journal:
        journal.begin(row["nik"], row["started_at"], str(desk.path))
    desk.write(row)
    job = desk.ask(desk.run())
    desk.work(maintenance_jobs.MAX_WAITS)
    ended = desk.read(job)
    assert (ended.state, ended.result_code) == ("refused", "journal_events_outstanding")
    assert desk.customer(1) is None


def test_a_missing_or_strange_journal_stops_the_request(
    desk: Desk, tmp_path: Path
) -> None:
    desk.write(desk.row(1))
    folder = next(path for path in desk.db.journal.iterdir())
    moved = tmp_path / "journal"
    folder.rename(moved)
    job = desk.ask(desk.run())
    desk.work()
    assert desk.read(job).result_code == "journal_unavailable"
    _junction(folder, moved)
    job = desk.ask(desk.run())
    desk.work()
    assert desk.read(job).result_code == "journal_unavailable"
    assert not list(desk.db.journal.glob("*/*-journal"))
    folder.rmdir()


# --- A journal that the settings do not lead to -----------------------------------------


def test_a_sale_that_waits_under_another_host_name_is_held(desk: Desk) -> None:
    """The database host got another name in the settings while the sale was open."""
    waiting, lost, skip = desk.row(1), desk.row(2, start=60), desk.row(3, SKIP, 90)
    with closing(desk.journal(host="other-name")) as journal:
        journal.begin(waiting["nik"], waiting["started_at"], str(desk.path))
    job = desk.sync(waiting, lost, skip)
    assert desk.customer(1) is None
    assert job.state == "succeeded"
    # The other customers of the report do not wait for it.
    assert job.result == counts(rows=3, updated=1, sales_added=1, held=1)
    # Settled with the old settings, it is counted once.
    desk.deliver(waiting)
    again = desk.ask(desk.run())
    desk.work()
    assert desk.read(again).result == counts(rows=3, unchanged=3)
    assert desk.quota(1) == 1


def test_a_contradiction_under_another_host_name_holds_the_sale(desk: Desk) -> None:
    doubted, plain = desk.row(1), desk.row(2, start=60)
    _record_contradiction(
        desk.journal(host="other-name", allow_deferrals=True), doubted
    )
    assert desk.sync(doubted, plain).result == counts(rows=2, sales_added=1, held=1)
    assert desk.customer(1) is None


def test_readable_journals_of_others_hold_nothing(desk: Desk) -> None:
    """Old settings, an operator that is gone, and a run that sells just now."""
    desk.journal("retired", "OPERATOR_7", host="other-name").close()
    started = desk.row(1)["started_at"]
    with (
        closing(desk.journal("gone", "OPERATOR_1")) as old,
        closing(desk.journal(SECOND, "OPERATOR_2")) as running,
    ):
        old.begin(str(number(8)), started, "synthetic")
        running.begin(str(number(9)), started, "synthetic")
        desk.run("running", operator=SECOND, report=None)
        job = desk.sync(desk.row(1), desk.row(2, SKIP), desk.row(9, SKIP))
    assert job.result == counts(rows=3, updated=2, sales_added=1)


def _damaged(folder: Path) -> None:
    folder.joinpath("pending.sqlite3").write_bytes(b"not a database")


def _damaged_decisions(folder: Path) -> None:
    folder.joinpath(STORE_FILE).write_bytes(b"not a database")


def _nameless(folder: Path) -> None:
    with closing(sqlite3.connect(folder / "pending.sqlite3")) as journal, journal:
        journal.execute("UPDATE events SET payload = json_set(payload, '$.nik', '12')")


@pytest.mark.parametrize("damage", [_damaged, _damaged_decisions, _nameless])
def test_a_journal_that_cannot_tell_holds_only_the_sales(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, damage: Callable[[Path], None]
) -> None:
    """It may have the sale of this report, under older settings."""
    monkeypatch.setattr(settled_journal, "READ_SECONDS", 0.2)
    known, lost, skip = desk.row(1), desk.row(2, start=60), desk.row(3, SKIP, 90)
    desk.deliver(known)
    with closing(desk.journal("gone", "OPERATOR_1")) as journal:
        journal.begin(str(number(8)), known["started_at"], "synthetic")
        folder = journal.folder
    damage(folder)
    job = desk.sync(known, lost, skip)
    assert job.state == "succeeded"
    assert job.result == counts(rows=3, updated=1, unchanged=1, held=1)
    assert desk.customer(2) is None


def test_an_unreadable_journal_does_not_replace_the_monthly_history(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without migration 010 the worker stores nothing, whatever else is missing."""
    monkeypatch.setattr(settled_journal, "READ_SECONDS", 0.2)
    desk.sql(
        "DROP TABLE public.taskbot_customer_returns, public.taskbot_customer_months, "
        "public.taskbot_month_recording"
    )
    with closing(desk.journal("gone", "OPERATOR_1")) as journal:
        folder = journal.folder
    _damaged(folder)
    job = desk.sync(desk.row(1), desk.row(2, SKIP))
    assert (job.state, job.result_code) == ("refused", "month_history_unavailable")
    assert [desk.customer(1), desk.customer(2)] == [None, None]


def _around_the_scan(
    monkeypatch: pytest.MonkeyPatch, moment: str, change: Callable[[], object]
) -> None:
    """Another program changes its journal just before or just after the worker looks."""
    real = settled_journal.journal_traces

    def scan(*arguments: Any) -> Any:
        if moment == "before":
            change()
        found = real(*arguments)
        if moment == "after":
            change()
        return found

    monkeypatch.setattr(database_maintenance, "journal_traces", scan)


@pytest.mark.parametrize("moment", ["before", "after"])
def test_a_delivery_beside_the_scan_is_counted_once(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    row = desk.row(1)
    with closing(desk.journal(host="other-name")) as journal:
        journal.begin(row["nik"], row["started_at"], str(desk.path))
        journal.confirm(row["nik"], row["finished_at"], "Synthetic", "Synthetic")

        def write(event: str, _source: str, _payload: object) -> None:
            desk.deliver(row, event=event)

        _around_the_scan(monkeypatch, moment, lambda: journal.drain(write))
        assert desk.sync(row).result == counts(rows=1, unchanged=1)
    assert desk.quota(1) == 1


@pytest.mark.parametrize("moment", ["before", "after"])
def test_a_decision_beside_the_scan_never_adds_the_sale(
    desk: Desk, monkeypatch: pytest.MonkeyPatch, moment: str
) -> None:
    """The report has the decision first, then the sale leaves its journal."""
    row = desk.row(1)
    with closing(desk.journal(host="other-name")) as journal:
        journal.begin(row["nik"], row["started_at"], str(desk.path))

        def decide() -> None:
            _correct(desk, row, "audit_hold", "receipt_conflict")
            journal.finish_without_quota(row["nik"])

        with monkeypatch.context() as patch:
            _around_the_scan(patch, moment, decide)
            job = desk.sync(row)
    assert (job.state, job.result_code) == ("refused", "report_changed")
    assert desk.customer(1) is None
    again = desk.ask(desk.run())
    desk.work()
    assert desk.read(again).result == counts(rows=1, held=1)
    assert desk.customer(1) is None


def test_the_look_into_the_journals_counts_for_the_time_limit(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write that does not end may not keep the worker longer than one job may take."""
    monkeypatch.setattr(database_maintenance, "LONGEST_SECONDS", 0.4)
    journal = desk.journal("gone", "OPERATOR_1")
    path = journal.folder / "pending.sqlite3"
    journal.close()
    desk.write(desk.row(1))
    job = desk.ask(desk.run())
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("BEGIN EXCLUSIVE")
        begun = monotonic()
        desk.work()
        assert monotonic() - begun < 3
    ended = desk.read(job)
    assert (ended.state, ended.result_code) == ("refused", "took_too_long")
    assert desk.customer(1) is None


def test_a_stop_ends_the_look_into_the_journals(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk.write(desk.row(1))
    job = desk.ask(desk.run())
    with monkeypatch.context() as patch:
        patch.setattr(database_maintenance, "_read_report", pytest.fail)
        desk.work(stopping=lambda: True)
    assert (desk.read(job).state, desk.customer(1)) == ("queued", None)
    desk.work()
    assert desk.read(job).result == counts(rows=1, sales_added=1)


def test_a_journal_of_another_computer_is_not_seen(desk: Desk, tmp_path: Path) -> None:
    """A limit that the guide names: only the journals of this Windows account count."""
    row = desk.row(1)
    away = QuotaJournal(tmp_path / "elsewhere", ("host", 1, "db", "t", OP), OP)
    with closing(away) as journal:
        journal.begin(row["nik"], row["started_at"], "synthetic")
        assert desk.sync(row).result == counts(rows=1, sales_added=1)


def test_an_operator_that_moved_to_another_table(desk: Desk) -> None:
    desk.write(desk.row(1))
    job = desk.ask(desk.run())
    desk.sql(
        "UPDATE taskbot_app.operator SET legacy_table = 'OPERATOR_9' "
        "WHERE operator_id = %s",
        OP,
    )
    desk.work()
    assert desk.read(job).result_code == "operator_changed"
    with pytest.raises(ConflictError) as refused:
        desk.ask(desk.run())
    assert refused.value.code == "unsupported_operator_table"


def test_a_crash_in_the_middle_leaves_nothing(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    class PowerCut(BaseException):
        pass

    stored: list[int] = []
    upsert = OperatorDatabaseManager.upsert_report_payload

    def cut(self: Any, *args: Any, **kwargs: Any) -> Any:
        if stored:
            raise PowerCut
        stored.append(1)
        return upsert(self, *args, **kwargs)

    desk.write(desk.row(1), desk.row(2))
    job = desk.ask(desk.run())
    with monkeypatch.context() as patch:
        patch.setattr(OperatorDatabaseManager, "upsert_report_payload", cut)
        with pytest.raises(PowerCut):
            desk.work()
    assert [desk.customer(1), desk.customer(2)] == [None, None]
    desk.work()
    assert desk.read(job).state == "interrupted"
    assert desk.sync(desk.row(1), desk.row(2)).result == counts(rows=2, sales_added=2)


def test_a_worker_that_stops_puts_the_work_back(desk: Desk) -> None:
    desk.write(*(desk.row(index) for index in range(1, 6)))
    job = desk.ask(desk.run())
    asked: list[int] = []

    def stopping() -> bool:
        asked.append(1)
        return len(asked) > 4

    desk.work(stopping=stopping)
    assert len(asked) == 5  # It stops at the next row, not after the report.
    assert desk.read(job).state == "queued"
    assert [desk.customer(index) for index in range(1, 6)] == [None] * 5
    desk.work()
    assert desk.read(job).result == counts(rows=5, sales_added=5)


def test_a_long_job_ends_without_changes(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The limit counts for the whole job, not for each statement."""
    seconds = iter(range(0, 1000, 8))
    monkeypatch.setattr(database_maintenance, "monotonic", lambda: next(seconds))
    job = desk.sync(*(desk.row(index) for index in range(1, 6)))
    assert (job.state, job.result_code) == ("refused", "took_too_long")
    assert [desk.customer(index) for index in range(1, 6)] == [None] * 5


def _contents(desk: Desk) -> dict[str, str]:
    """Every table of the database with a hash of its rows."""
    return {
        name: desk.sql(
            f"SELECT md5(coalesce(string_agg(t::text, '|' ORDER BY t::text), '')) FROM {name} AS t"
        )[0][0]
        for (name,) in desk.sql(
            "SELECT format('%%I.%%I', schemaname, tablename) FROM pg_tables "
            "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1"
        )
    }


def _changed(before: dict[str, str], after: dict[str, str]) -> set[str]:
    return {
        name for name in before | after if before.get(name, "-") != after.get(name, "-")
    }


def test_each_job_changes_only_its_own_tables(desk: Desk) -> None:
    desk.deliver(desk.row(9))
    desk.sql('DROP TABLE public."OPERATOR_2"')
    queue = "taskbot_app.maintenance_job"
    before = _contents(desk)
    assert init(desk).state == "succeeded"
    created = _contents(desk)
    assert _changed(before, created) == {queue, 'public."OPERATOR_2"'}
    desk.write(desk.row(1), desk.row(2, SKIP))
    run_id = desk.run()
    before = _contents(desk)
    job = desk.ask(run_id)
    desk.work()
    assert desk.read(job).result == counts(rows=2, updated=1, sales_added=1)
    history = "public.taskbot_customer_months"
    assert _changed(before, _contents(desk)) == {
        queue,
        history,
        'public."OPERATOR_1"',
    }


def test_nothing_private_is_kept_or_printed(
    desk: Desk, capfd: pytest.CaptureFixture[str]
) -> None:
    job = desk.sync(desk.row(1), desk.row(2, SKIP), {**desk.row(3), "nik": "x"})
    printed = capfd.readouterr()
    kept = json.dumps(
        desk.sql("SELECT to_jsonb(j)::text FROM taskbot_app.maintenance_job AS j")
    )
    for text in (printed.out, printed.err, kept, repr(job)):
        assert str(number(1)) not in text
        assert str(number(2)) not in text
        assert "Synthetic Customer" not in text
        assert str(desk.root) not in text


# --- Create missing tables ---------------------------------------------------------------


def init(desk: Desk, turns: int = 1) -> Job:
    desk.keys += 1
    job, _ = database_maintenance.request_init(desk.context, f"init-{desk.keys}")
    desk.work(turns)
    return desk.read(job)


def tables(desk: Desk) -> list[str]:
    return [
        name
        for (name,) in desk.sql(
            "SELECT tablename FROM pg_tables WHERE tablename LIKE 'OPERATOR%%' ORDER BY 1"
        )
    ]


def test_init_creates_only_the_missing_tables(desk: Desk) -> None:
    desk.deliver(desk.row(1))
    desk.sql(
        'UPDATE public."OPERATOR_1" SET "UPDATED_TIME" = \'2026-01-05\', "KUOTA" = 4'
    )
    desk.sql('DROP TABLE public."OPERATOR_2"')
    before = desk.customer(1)
    job = init(desk)
    assert (job.state, job.result_code) == ("succeeded", "tables_ready")
    assert job.result == {"created": 1, "existing": 1}
    assert tables(desk) == ["OPERATOR_1", "OPERATOR_2"]
    assert init(desk).result == {"created": 0, "existing": 2}
    # Unlike the CLI's init, it does not reset last month's quota.
    assert desk.customer(1) == before
    desk.deliver(desk.row(2), "OPERATOR_2")  # The new table works.
    assert desk.quota(2, "OPERATOR_2") == 1


def test_init_refuses_without_the_right_to_create(desk: Desk) -> None:
    desk.sql('DROP TABLE public."OPERATOR_2"')
    desk.sql(f"REVOKE CREATE ON SCHEMA public FROM {desk.db.config.user}")
    job = init(desk)
    assert (job.state, job.result_code) == ("refused", "writer_permissions")
    assert tables(desk) == ["OPERATOR_1"]


@pytest.mark.parametrize(
    "old",
    [
        'ALTER TABLE public."OPERATOR_1" DROP COLUMN "LAST_TRANSACTION_TIME"',
        'ALTER TABLE public."OPERATOR_1" ALTER COLUMN "NIK" TYPE text',
        'ALTER TABLE public."OPERATOR_1" DROP CONSTRAINT "OPERATOR_1_pkey"',
        (
            'ALTER TABLE public."OPERATOR_1" RENAME TO other; '
            'CREATE VIEW public."OPERATOR_1" AS SELECT * FROM public.other'
        ),
    ],
)
def test_an_old_layout_is_never_changed(desk: Desk, old: str) -> None:
    desk.sql('DROP TABLE public."OPERATOR_2"')
    desk.sql(old)
    job = init(desk)
    assert (job.state, job.result_code) == ("refused", "table_layout_differs")
    assert "OPERATOR_2" not in tables(desk)  # All or nothing.
    job = desk.sync(desk.row(1))
    assert (job.state, job.result_code) == ("refused", "table_layout_differs")


def test_a_sale_is_not_added_when_the_other_table_cannot_be_read(desk: Desk) -> None:
    """The other operator may know the sale, but its table has an old layout."""
    row = desk.row(1)
    desk.sql('ALTER TABLE public."OPERATOR_2" RENAME COLUMN "KUOTA" TO "SISA"')
    job = desk.sync(row)
    assert (job.state, job.result_code) == ("refused", "table_layout_differs")
    assert desk.quota(1) is None


def test_a_synchronization_needs_its_table(desk: Desk) -> None:
    desk.sql('DROP TABLE public."OPERATOR_1"')
    job = desk.sync(desk.row(1))
    assert (job.state, job.result_code) == ("refused", "table_missing")
    init(desk)
    assert desk.sync(desk.row(1)).result == counts(rows=1, sales_added=1)


def test_another_program_creates_the_same_table(desk: Desk) -> None:
    """The CLI creates tables at its start, perhaps at this very moment."""
    desk.sql('DROP TABLE public."OPERATOR_2"')
    with closing(desk.db.worker.connect()) as other, other.cursor() as cursor:
        cursor.execute("SET search_path = public")
        cursor.execute(desk.manager()._create_table_sql("OPERATOR_2"))
        job = init(desk)
        assert job.state == "queued"
        other.commit()
    desk.work()
    ended = desk.read(job)
    assert (ended.state, ended.result) == ("succeeded", {"created": 0, "existing": 2})


def test_the_switch_of_the_worker_is_its_own(desk: Desk) -> None:
    desk.sql('DROP TABLE public."OPERATOR_2"')
    job, _ = database_maintenance.request_init(desk.context, "init-off")
    handlers = database_maintenance.handlers(
        desk.db.worker, desk.db.config, enabled=False, reports_root=desk.root
    )
    assert not MaintenanceTurn(desk.db.worker, handlers).take()
    ended = desk.read(job)
    assert (ended.state, ended.result_code) == ("refused", "capability_disabled")
    assert tables(desk) == ["OPERATOR_1"]
