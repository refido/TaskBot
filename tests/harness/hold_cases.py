"""Uncertain sales until their end, with the real API, supervisor, worker and browser.

The owner's gate 5 of the Rekap settlement plan asks for a rehearsal of the stop at the
second Unverified sale in a row, of the owner's Stop and of a restart, before the real shop.
Rekap settlement, its in-run check, deferred quota events and the recovery actions are on,
as the owner uses them; manual correction and the no-sale rule are off. The shop's own
ledger says what was really sold. Every value is synthetic.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_OID, uuid5

from api_roles import migrate
from evidence import database_snapshot, dump, read_journal
from hold_shop import CUSTOMERS, FIRST, LABELS, SECOND, Answer, HoldShop
from isolation import connect, database_name

HOLD_CASES = ("hold_limit", "hold_stop")
PLANNED: dict[str, dict[str, Answer]] = {
    "hold_limit": {"late": "late", "absent": "absent"},
    "hold_stop": {"late": "late"},
}
HOLD_SWITCHES = {
    "TASKBOT_REKAP_SHADOW": "1",
    "TASKBOT_QUOTA_DEFERRED_EVENTS": "1",
    "TASKBOT_REKAP_SETTLEMENT": "1",
    "TASKBOT_API_RECOVERY_ACTIONS": "1",
}
STATE = "needs_receipt_check"
SOLD_ONE = ("completed", {"total": 1, "completed": 1})
UNCERTAIN = ["unverified_hold", False]
# A held sale takes the confirmation timeout, and the Rekap check has its own budget.
RUN_SECONDS = 300


def install_holds(cluster: Path, name: str, admin: str, login: str) -> None:
    for file, grant in (
        ("007-rekap-settlement.sql", "grant_rekap_settlement_access"),
        ("008-recovery-actions.sql", "grant_recovery_access"),
    ):
        migrate(cluster, name, admin, login, file, grant)


@dataclass(frozen=True)
class Rehearsal:
    """The owner's side of one case: HTTP, the supervisor, and what is stored."""

    cluster: Path
    scratch: Path
    env: dict[str, str]
    admin: str
    name: str
    shop: HoldShop
    http: Callable[..., Any]
    process: Callable[..., Any]
    wait_for: Callable[..., Any]

    def batch(self, operator: str, *labels: str) -> str:
        created = self.http(
            "POST",
            f"/operators/{operator}/batches",
            status=201,
            body={"customer_numbers": ",".join(CUSTOMERS[x][1] for x in labels)},
            **{"Idempotency-Key": "batch-" + "-".join(labels)},
        )
        return str(created["batch_id"])

    def queue(self, operator: str, batch: str, key: str) -> str:
        queued = self.http(
            "POST",
            f"/operators/{operator}/runs",
            status=202,
            body={"source": "batch", "batch_id": batch},
            **{"Idempotency-Key": key},
        )
        return str(queued["run_id"])

    def run(self, run_id: str) -> dict[str, Any]:
        row: dict[str, Any] = self.http("GET", "/runs/" + run_id)
        return row

    def finished(self, run_id: str) -> dict[str, Any]:
        row: dict[str, Any] = self.wait_for(
            lambda: self.run(run_id),
            lambda row: row["status"] not in {"queued", "running"},
            "terminal run",
            seconds=RUN_SECONDS,
        )
        return row

    def waits_for(self, run_id: str, open_sales: int) -> None:
        """The run did not start, and the owner is told how many sales it waits for."""
        row = self.run(run_id)
        expect(
            "The waiting run",
            (row["status"], row["started_at"], row["counts"]),
            (
                "queued",
                None,
                {"review": review(open_sales, "waiting_for_settlement")},
            ),
        )

    def open_events(self) -> dict[str, str]:
        """The uncertain sales that the owner sees, by customer label."""
        inventory = self.http("GET", "/recovery/events")
        expect("The recovery inventory", inventory["complete"], True)
        endings = {number[-4:]: label for number, label in LABELS.items()}
        return {
            endings[event["last_four_digits"]]: event["event_id"]
            for operator in inventory["operators"]
            for event in operator["events"]
        }

    def decide(
        self, label: str, event: str, *, sold_at: datetime | None, status: int = 202
    ) -> dict[str, Any]:
        """The owner's answer after the look in Rekap Penjualan, always with one key."""
        body = {"operator_id": CUSTOMERS[label][0], "expected_state": STATE}
        if sold_at is None:
            path, body["decision"] = "no-sale", "no_sale"
        else:
            path = "confirmed"
            body["receipt_time"] = sold_at.isoformat(timespec="seconds")
        job: dict[str, Any] = self.http(
            "POST",
            f"/recovery/events/{event}/{path}",
            status=status,
            body=body,
            **{"Idempotency-Key": str(uuid5(NAMESPACE_OID, event))},
        )
        return job

    def applied(self, job: dict[str, Any]) -> None:
        done = self.wait_for(
            lambda: self.http("GET", "/recovery/jobs/" + job["job_id"]),
            lambda row: row["status"] not in {"queued", "running"},
            "the owner's decision",
        )
        expect("The owner's decision", done["status"], "succeeded")

    def sells(self, operator: str, label: str) -> None:
        """One more run sells one customer, so the worker also passed every older run."""
        batch = self.batch(operator, label)
        run = self.finished(self.queue(operator, batch, "sells-" + label))
        expect(f"The run for {label}", (run["status"], run["counts"]), SOLD_ONE)

    @contextmanager
    def supervisor(self, log: str, stop_file: Path | None = None) -> Iterator[Any]:
        """The supervisor; leaving the context ends its whole process tree by force."""
        options = () if stop_file is None else ("--stop-file", stop_file)
        with self.process(
            "entry.py",
            self.scratch,
            {**self.env, **HOLD_SWITCHES, "HARNESS_REAL_CLOCK": "1"},
            self.cluster,
            self.scratch / "reports",
            "supervisor",
            *options,
            log=log,
        ) as child:
            yield child

    def state(self, step: str) -> dict[str, Any]:
        """The shop's ledger beside everything TaskBot stored, by customer label."""
        database = database_snapshot(self.cluster, self.name, self.admin)
        quota: dict[str, Any] = {}
        for table in ("OPERATOR_1", "OPERATOR_2"):
            fields = [column[0] for column in database[table]["columns"]]
            nik, used = fields.index("NIK"), fields.index("KUOTA")
            for row in database[table]["rows"]:
                quota[LABELS[str(row[nik])]] = row[used]
        receipts = database.get("taskbot_quota_receipts", {}).get("rows", [])
        journals = self.scratch.glob("local/TaskBot/quota-recovery/*/pending.sqlite3")
        found: dict[str, Any] = {
            "shop_events": list(self.shop.events),
            "shop_sales": self.shop.sales(),
            "shop_requests": Counter(who for who, _, _ in self.shop.requests),
            "browsers": (self.scratch / "browser-launch.log").read_text().count("\n"),
            "quota": quota,
            "receipts": sorted(LABELS[str(row[2])] for row in receipts),
            "journal": sorted(
                [LABELS[str(json.loads(payload)["nik"])], ready]
                for path in journals
                for _, _, ready, _, payload in read_journal(path)
            ),
            "items": dict(self._rows("customer_number, state", "batch_item")),
            "holds": {
                number: [outcome, acknowledged]
                for number, outcome, acknowledged in self._rows(
                    "customer_number, outcome, acknowledged_at IS NOT NULL",
                    "rekap_hold",
                )
            },
            "decisions": sorted(self._rows("action, status", "recovery_job")),
        }
        for key in ("items", "holds"):
            found[key] = {LABELS[number]: v for number, v in found[key].items()}
        dump(self.scratch / f"{step}.json", found)
        return found

    def _rows(self, columns: str, table: str) -> list[tuple[Any, ...]]:
        with (
            closing(
                connect(self.cluster, database_name(self.name), self.admin)
            ) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(f"SELECT {columns} FROM taskbot_app.{table}")
            return list(cur.fetchall())


def review(count: int, cause: str) -> dict[str, Any]:
    return {"hold_count": count, "stop_cause": cause, "recovery_path": "/v1/recovery"}


def expect_state(what: str, found: dict[str, Any], **expected: object) -> None:
    expect(what, {key: found[key] for key in expected}, expected)


def expect(what: str, actual: object, expected: object) -> None:
    if actual != expected:
        raise AssertionError(f"{what}: expected {expected!r}, found {actual!r}")


def hold_case(case: str, rehearsal: Rehearsal) -> None:
    rehearsal.http(
        "POST",
        "/operators",
        status=201,
        body={
            "operator_id": SECOND,
            "display_name": "Fixture 2",
            "legacy_table": "OPERATOR_2",
            "email": "operator2@example.invalid",
            "pin": "fixture-2",
        },
    )
    {"hold_limit": hold_limit, "hold_stop": hold_stop}[case](rehearsal)


def hold_limit(owner: Rehearsal) -> None:
    """Two uncertain sales in a row stop the run; the owner's answers let it go on once."""
    batch = owner.batch(FIRST, "late", "absent", "third")
    with owner.supervisor("worker.log"):
        stopped = owner.finished(owner.queue(FIRST, batch, "limit-first"))
        dump(owner.scratch / "stopped-run.json", stopped)
        at_limit = owner.state("1-at-limit")
        expect(
            "The run at the limit",
            (stopped["status"], stopped["status_reason"], stopped["counts"]["review"]),
            ("needs_review", "sale_unconfirmed", review(2, "consecutive_holds_limit")),
        )
        # The first hold did not stop the run; the second did, before the third customer.
        attempted = [
            [FIRST, "login", ""],
            [FIRST, "lookup", "late"],
            [FIRST, "submit", "late"],
            [FIRST, "lookup", "absent"],
            [FIRST, "submit", "absent"],
        ]
        expect_state(
            "At the limit",
            at_limit,
            shop_events=attempted,
            shop_sales=["late"],
            browsers=1,
            quota={},
            receipts=[],
            journal=[["absent", 0], ["late", 0]],
            items={"late": "held", "absent": "held", "third": "pending"},
            holds={"late": UNCERTAIN, "absent": UNCERTAIN},
        )
        if not owner.shop.ledger.requests:
            raise AssertionError("The run did not look for the held sales in Rekap")

        # The same operator waits for the owner. Another operator does not.
        waiting = owner.queue(FIRST, batch, "limit-second")
        owner.sells(SECOND, "free")
        owner.waits_for(waiting, 2)

    events = owner.open_events()
    expect("The uncertain sales", sorted(events), ["absent", "late"])
    with owner.supervisor("restarted-worker.log"):
        owner.sells(SECOND, "more")
        owner.waits_for(waiting, 2)
        restarted = owner.state("2-restarted")
        others = {"free": 1, "more": 1}
        untouched = {key: at_limit[key] for key in ("journal", "holds", "decisions")}
        expect_state(
            "After the restart",
            restarted,
            **untouched,
            shop_sales=["late", "free", "more"],
            browsers=3,
            quota=others,
            receipts=["free", "more"],
        )

        # Rekap shows the late sale now, and the owner confirms it with its shop time.
        sold_at = owner.shop.publish("late")
        confirmed = owner.decide("late", events["late"], sold_at=sold_at)
        owner.applied(confirmed)
        one_open = owner.state("3-late-confirmed")
        expect_state(
            "After the first answer",
            one_open,
            # The answer itself opened no browser and sent the shop nothing.
            shop_events=restarted["shop_events"],
            shop_requests=restarted["shop_requests"],
            browsers=3,
            quota={**others, "late": 1},
            receipts=["free", "late", "more"],
            journal=[["absent", 0]],
            items={"late": "done", "absent": "held", "third": "pending"},
            holds={"late": ["sold", True], "absent": UNCERTAIN},
            decisions=[("confirmed", "succeeded")],
        )
        # One open sale is enough to keep the operator waiting.
        owner.sells(SECOND, "last")
        owner.waits_for(waiting, 1)
        expect(
            "The waiting operator's requests",
            owner.state("4-one-open")["shop_requests"][FIRST],
            at_limit["shop_requests"][FIRST],
        )

        # The owner found no sale of the other customer. The waiting run starts by itself.
        no_sale = owner.decide("absent", events["absent"], sold_at=None)
        owner.applied(no_sale)
        resumed = owner.finished(waiting)
        dump(owner.scratch / "resumed-run.json", resumed)
        expect(
            "The run after both answers",
            (resumed["status"], resumed["counts"]),
            ("completed", {"total": 2, "completed": 2}),
        )
        settled = owner.state("5-resumed")
        sales = ["late", "free", "more", "last", "absent", "third"]
        expect_state(
            "After the resumed run",
            settled,
            shop_events=[
                *attempted,
                *(
                    event
                    for label in ("free", "more", "last")
                    for event in one_sale(SECOND, label)
                ),
                *one_sale(FIRST, "absent"),
                [FIRST, "lookup", "third"],
                [FIRST, "submit", "third"],
            ],
            shop_sales=sales,
            browsers=5,
            quota=dict.fromkeys(sales, 1),
            receipts=sorted(sales),
            journal=[],
            items={},
            holds={"late": ["sold", True], "absent": ["not_sold", True]},
            decisions=[("confirmed", "succeeded"), ("no-sale", "succeeded")],
        )
        expect(
            "The batch", owner.http("GET", "/batches/" + batch)["status"], "finished"
        )

    # The same answers and the same customers again, across one more restart.
    with owner.supervisor("last-worker.log"):
        for label, first, when in (
            ("late", confirmed, sold_at),
            ("absent", no_sale, None),
        ):
            again = owner.decide(label, events[label], sold_at=when, status=200)
            expect("A repeated answer", again["job_id"], first["job_id"])
        repeated = owner.http(
            "GET", "/batches/" + owner.batch(FIRST, "third", "absent", "late")
        )
        expect(
            "The same customers again",
            (repeated["status"], repeated["counts"]["skip_reasons"]),
            # The confirmed sale keeps its hold record, which refuses the customer first.
            ("finished", {"rekap_hold": 1, "already_in_database": 2}),
        )
        owner.sells(SECOND, "extra")
        final = owner.state("6-repeated")
    expect_state(
        "After the repeated answers",
        final,
        shop_events=[*settled["shop_events"], *one_sale(SECOND, "extra")],
        shop_sales=[*sales, "extra"],
        quota=dict.fromkeys([*sales, "extra"], 1),
        receipts=sorted([*sales, "extra"]),
        **{key: settled[key] for key in ("journal", "holds", "decisions")},
    )


def hold_stop(owner: Rehearsal) -> None:
    """The owner's own Stop after one uncertain sale, which is not the hold limit."""
    batch = owner.batch(FIRST, "late", "second", "third")
    stop = StopFiles(owner.scratch)

    def stop_during_second(label: str) -> None:
        if label == "second":
            stop.now()

    owner.shop.on_submit = stop_during_second
    with owner.supervisor("worker.log", stop.fresh()) as worker:
        first = owner.queue(FIRST, batch, "stop-first")
        other = owner.queue(SECOND, owner.batch(SECOND, "free"), "stop-other")
        stopped = owner.finished(first)
        stop.ended(worker)
    dump(owner.scratch / "stopped-run.json", stopped)
    at_stop = owner.state("1-stopped")
    expect(
        "The stopped run",
        (stopped["status"], stopped["status_reason"], stopped["counts"]["review"]),
        ("needs_review", "sale_unconfirmed", review(1, "stopped_by_owner")),
    )
    # The sale that was going on is finished and recorded. No customer follows it, the
    # held sale is not looked up in Rekap, and the queued run of the other operator waits.
    expect_state(
        "After the owner's Stop",
        at_stop,
        shop_events=[
            *one_sale(FIRST, "late"),
            [FIRST, "lookup", "second"],
            [FIRST, "submit", "second"],
        ],
        shop_sales=["late", "second"],
        browsers=1,
        quota={"second": 1},
        receipts=["second"],
        journal=[["late", 0]],
        items={
            "late": "held",
            "second": "done",
            "third": "pending",
            "free": "pending",
        },
        holds={"late": UNCERTAIN},
    )
    expect("The Rekap reads", owner.shop.ledger.requests, [])
    row = owner.run(other)
    expect("The other run", (row["status"], row["started_at"]), ("queued", None))

    # After the restart only the operator without an uncertain sale goes on.
    waiting = owner.queue(FIRST, batch, "stop-second")
    with owner.supervisor("restarted-worker.log", stop.fresh()) as worker:
        row = owner.finished(other)
        expect("The other run", (row["status"], row["counts"]), SOLD_ONE)
        owner.sells(SECOND, "more")
        owner.waits_for(waiting, 1)
        stop.now()
        stop.ended(worker)
    idle = owner.state("2-restarted")

    # The owner answers while no worker runs: the answer waits, and nothing changes yet.
    (event,) = owner.open_events().values()
    sold_at = owner.shop.publish("late")
    answer = owner.decide("late", event, sold_at=sold_at)
    owner.waits_for(waiting, 1)
    expect_state(
        "Before the next start",
        owner.state("3-answered"),
        **{**idle, "decisions": [("confirmed", "queued")]},
    )

    with owner.supervisor("last-worker.log", stop.fresh()) as worker:
        owner.applied(answer)
        resumed = owner.finished(waiting)
        dump(owner.scratch / "resumed-run.json", resumed)
        expect("The waiting run", (resumed["status"], resumed["counts"]), SOLD_ONE)
        stop.now()
        stop.ended(worker)
    sales = ["late", "second", "free", "more", "third"]
    expect_state(
        "After the resumed run",
        owner.state("4-resumed"),
        shop_events=[*idle["shop_events"], *one_sale(FIRST, "third")],
        shop_sales=sales,
        browsers=4,
        quota=dict.fromkeys(sales, 1),
        receipts=sorted(sales),
        journal=[],
        items={},
        holds={"late": ["sold", True]},
        decisions=[("confirmed", "succeeded")],
    )
    expect("The batch", owner.http("GET", "/batches/" + batch)["status"], "finished")


class StopFiles:
    """The owner's Stop, as the launcher does it: one new control file for each start."""

    def __init__(self, scratch: Path) -> None:
        self._folder = scratch / "control"
        self._folder.mkdir()
        self._starts = 0

    def fresh(self) -> Path:
        self._starts += 1
        return self._path()

    def now(self) -> None:
        self._path().touch()

    def ended(self, worker: Any) -> None:
        """The supervisor ended by itself, without an error, and left no process."""
        expect("The stopped worker's exit code", worker.wait(60), 0)
        expect("The processes that are left", worker.active_processes(), 0)

    def _path(self) -> Path:
        return self._folder / f"stop-{self._starts}"


def one_sale(operator: str, label: str) -> list[list[str]]:
    """The shop's events of a run that sells one customer."""
    return [
        [operator, "login", ""],
        [operator, "lookup", label],
        [operator, "submit", label],
    ]
