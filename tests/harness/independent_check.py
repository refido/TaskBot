"""Judge the raw files of `raw_witness.py`: order, receipts, replay, sales and final state.

It replays the evidence with its own small model. The shop's bytes say what was sold and in
which order, the journal file says what had to be delivered, and PostgreSQL's log says what
was committed, when, and in which transaction. The stored tables must then be the result.

Only the standard library is used, never TaskBot or another harness module: a mistake there
must not be repeated here. `raw_witness.judge` runs this file in a process of its own.

    python -I tests/harness/independent_check.py <folder>
"""

import csv
import json
import re
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import cached_property
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

WIB = timezone(timedelta(hours=7))
RECEIPTS = "taskbot_quota_receipts"
OPERATORS = ("OPERATOR_1", "OPERATOR_2")
RECEIPT_PAGE = "/merchant/app/sale/struk"
RECORD = re.compile(
    r"rmgr: (\w+) +len \(rec/tot\): +\d+/ *\d+, tx: +(\d+), "
    r"lsn: ([0-9A-F]+)/([0-9A-F]+), prev \S+, desc: (.*)"
)
BLOCK = re.compile(r"blkref #(\d+): rel \d+/(\d+)/(\d+) blk (\d+)")
SUBTRANSACTIONS = re.compile(r"subxacts: ([\d ]+)")
# Log records of a table that change no row that a reader can see.
HARMLESS = ("LOCK", "HEAP_CONFIRM", "PRUNE", "VISIBLE", "FREEZE")
Place = tuple[int, int]


class Broken(AssertionError):
    """The evidence contradicts the claim that is being checked."""


def need(condition: object, message: str) -> None:
    if not condition:
        raise Broken(message)


@dataclass(frozen=True)
class Event:
    """One row of the journal file."""

    sequence: int
    key: str
    ready: int
    text: str

    @cached_property
    def payload(self) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads(self.text)
        return loaded

    @property
    def customer(self) -> str:
        return str(self.payload["nik"])


@dataclass(frozen=True)
class Table:
    """One table as printed: its rows by place and by key."""

    places: dict[Place, str]
    rows: dict[str, dict[str, str]]


@dataclass
class Commit:
    """The committed row changes of one transaction, in the order of the log."""

    inserted: list[tuple[str, str]] = field(default_factory=list)
    updated: list[tuple[str, str]] = field(default_factory=list)
    other: list[str] = field(default_factory=list)


@dataclass
class Step:
    name: str
    exit: int
    before: dict[str, Table]
    after: dict[str, Table]
    had: list[Event]
    left: list[Event]
    commits: list[Commit]
    submitted: list[str]
    accepted: list[str]
    requests: int

    @property
    def delivered(self) -> list[str]:
        """The keys of the receipts, in the order in which they were committed."""
        return [
            key
            for commit in self.commits
            for table, key in commit.inserted
            if table == RECEIPTS
        ]

    @property
    def events(self) -> list[Event]:
        """What was in the journal before the step or is in it afterwards."""
        known = {event.key for event in self.had}
        return [*self.had, *(event for event in self.left if event.key not in known)]


@dataclass
class Case:
    customers: list[str]
    sold_in: str
    table: str
    operator: str
    steps: list[Step]

    @property
    def events(self) -> list[Event]:
        """Every event that the journal ever held, in its own order."""
        found: dict[str, Event] = {}
        for step in self.steps:
            for event in step.events:
                found[event.key] = event
        return sorted(found.values(), key=lambda event: event.sequence)

    def due(self, row: dict[str, str]) -> bool:
        """TaskBot's start sets the quota of a customer last updated in an earlier month to 0."""
        sold = min(self.events, key=lambda event: event.sequence).payload["finished_at"]
        month = datetime.fromisoformat(sold).astimezone(WIB).replace(tzinfo=None)
        month = month.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        return datetime.fromisoformat(row["UPDATED_TIME"]) < month


# --- Reading the files --------------------------------------------------------------------


def read_journal(path: Path) -> list[Event]:
    if not path.exists():
        return []
    with closing(
        sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    ) as database:
        return [
            Event(*row)
            for row in database.execute(
                "SELECT sequence, id, ready, payload FROM events ORDER BY sequence"
            )
        ]


def read_table(path: Path) -> Table:
    if not path.exists():
        return Table({}, {})
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    key = "event_id" if path.stem == RECEIPTS else "NIK"
    places: dict[Place, str] = {}
    for row in rows:
        block, offset = map(int, row["ctid"].strip("()").split(","))
        places[block, offset] = row[key]
    table = Table(places, {row[key]: row for row in rows})
    need(len(table.rows) == len(rows), f"{path.name} has a key twice")
    return table


def read_requests(path: Path) -> list[tuple[str, str, dict[str, list[str]]]]:
    """Method, target and form of every request, in the order of arrival."""
    connections: dict[int, bytes] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        part = json.loads(line)
        number = part["connection"]
        connections[number] = connections.get(number, b"") + part["data"].encode(
            "latin-1"
        )
    requests = []
    for data in connections.values():
        while data:
            head, separator, data = data.partition(b"\r\n\r\n")
            need(separator, "A request at the shop's socket is cut off")
            first, *lines = head.decode("latin-1").split("\r\n")
            method, target, _ = first.split(" ")
            headers = {
                name.lower(): value.strip()
                for name, _, value in (line.partition(":") for line in lines)
            }
            size = int(headers.get("content-length", "0"))
            need(len(data) >= size, "A request at the shop's socket is cut off")
            body, data = data[:size], data[size:]
            requests.append((method, target, parse_qs(body.decode("latin-1"))))
    return requests


def read_sales(
    requests: list[tuple[str, str, dict[str, list[str]]]],
) -> tuple[list[str], list[str], int]:
    """Submitted and accepted customers, and how often TaskBot asked the shop anything.

    The shop answers an accepted sale with the address of its receipt, so only an accepted
    sale is followed by a request for that page. `GET /ledger` is the harness reading.
    """
    submitted: list[str] = []
    accepted: list[str] = []
    asked, customer = 0, ""
    for method, target, form in requests:
        path = urlsplit(target).path
        if (method, path) == ("GET", "/ledger"):
            continue
        asked += 1
        if (method, path) == ("POST", "/lookup"):
            (customer,) = form["key"]
        elif (method, path) == ("POST", "/submit"):
            submitted.append(customer)
        elif (method, path) == ("GET", RECEIPT_PAGE):
            accepted.append(customer)
    return submitted, accepted, asked


def read_commits(
    path: Path,
    relations: dict[str, str],
    before: dict[str, Table],
    after: dict[str, Table],
) -> list[Commit]:
    """Replay the log over the rows' places, and require the printed tables as the result."""
    names = {relation: table for table, relation in relations.items()}
    changes: dict[int, list[tuple[str, str, Place, Place]]] = {}
    ended: dict[int, bool] = {}
    order: list[int] = []
    last = (0, 0)
    for line in path.read_text(encoding="utf-8").splitlines():
        found = RECORD.fullmatch(line)
        need(found, f"Unknown log line: {line[:120]}")
        assert found is not None
        kind, number, high, low, text = found.groups()
        transaction, position = int(number), (int(high, 16), int(low, 16))
        need(position > last, "The log is not in order")
        last = position
        if kind == "Transaction":
            verb = text.split(" ", 1)[0]
            if verb in ("COMMIT", "ABORT"):
                inner = SUBTRANSACTIONS.search(text)
                for each in (*(inner[1].split() if inner else ()), transaction):
                    ended[int(each)] = verb == "COMMIT"
                    order.append(int(each))
            continue
        blocks = {
            int(index): (names.get(f"{database}/{relation}"), int(block))
            for index, database, relation, block in BLOCK.findall(text)
        }
        table, block = blocks.get(0, (None, 0))
        if table is None:
            continue
        verb = text.split(" ", 1)[0]
        if verb.startswith(HARMLESS):
            continue
        verb = verb.removesuffix("+INIT")
        need(verb in ("INSERT", "UPDATE", "HOT_UPDATE", "DELETE"), f"{table}: {verb}")
        new, old = (
            re.search(rf"\b{name}off: (\d+)", text) for name in ("new_", "old_")
        )
        plain = re.search(r"\boff: (\d+)", text)
        source = blocks.get(1, (table, block))[1]
        changes.setdefault(transaction, []).append(
            (
                verb.removeprefix("HOT_"),
                table,
                (source, int(old[1]))
                if old
                else (block, int(plain[1]) if plain else 0),
                (block, int(new[1])) if new else (block, int(plain[1]) if plain else 0),
            )
        )
    need(changes.keys() <= ended.keys(), "A transaction has no end in the log")

    # Follow each row from place to place. A new row gets its key from its last place.
    where: dict[str, dict[Place, object]] = {
        name: dict(before[name].places) for name in relations
    }
    done: list[tuple[int, str, str, object]] = []
    for transaction in order:
        if not ended[transaction]:
            continue
        for verb, table, old_place, new_place in changes.get(transaction, ()):
            if verb == "INSERT":
                row: object = object()
            else:
                need(old_place in where[table], f"{table}: {verb} of an unknown row")
                row = where[table].pop(old_place)
            if verb != "DELETE":
                where[table][new_place] = row
            done.append((transaction, verb, table, row))
    keys: dict[object, str] = {}
    for table, rows in where.items():
        need(
            rows.keys() == after[table].places.keys(),
            f"{table}: the stored rows are not the result of the log",
        )
        for place, row in rows.items():
            key = after[table].places[place]
            need(
                not isinstance(row, str) or row == key,
                f"{table}: a row changed its key",
            )
            keys[row] = key
    commits: dict[int, Commit] = {}
    for transaction, verb, table, row in done:
        commit = commits.setdefault(transaction, Commit())
        if verb == "INSERT" and row in keys:
            commit.inserted.append((table, keys[row]))
        elif verb == "UPDATE" and row in keys:
            commit.updated.append((table, keys[row]))
        else:
            commit.other.append(f"{table} {verb}")
    return list(commits.values())


def load(folder: Path) -> Case:
    """Read one case and require evidence without a gap from its first to its last step."""
    plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    names = (*OPERATORS, RECEIPTS)

    def tables(part: str) -> dict[str, Table]:
        return {name: read_table(folder / part / f"{name}.csv") for name in names}

    before = tables("start")
    steps: list[Step] = []
    place = ""
    relations: dict[str, str] = {}
    earlier: list[bytes] = [b""]
    for entry in json.loads((folder / "steps.json").read_text(encoding="utf-8")):
        name = entry["name"]
        need(not steps or entry["from"] == place, f"{name}: a gap in the log")
        need(
            not steps or entry["relations_before"] == relations,
            f"{name}: a table was replaced between two steps",
        )
        relations = entry["relations_after"]
        need(
            entry["relations_before"].items() <= relations.items(),
            f"{name}: a table was replaced",
        )
        place = entry["to"]
        journals = [
            path.read_bytes() if path.exists() else b""
            for path in (
                folder / name / "journal-before.sqlite3",
                folder / name / "journal-after.sqlite3",
            )
        ]
        need(journals[0] in earlier, f"{name}: the journal changed between two steps")
        earlier.append(journals[1])
        after = tables(name)
        steps.append(
            Step(
                name,
                entry["exit"],
                before,
                after,
                read_journal(folder / name / "journal-before.sqlite3"),
                read_journal(folder / name / "journal-after.sqlite3"),
                read_commits(folder / name / "wal.txt", relations, before, after),
                *read_sales(read_requests(folder / name / "http.jsonl")),
            )
        )
        before = after
    need(len(steps) >= 2, "Too few steps")
    return Case(
        plan["customers"], plan["sold_in"], plan["table"], plan["operator"], steps
    )


# --- The claims ---------------------------------------------------------------------------


def journal_follows_sales(case: Case) -> None:
    """The journal holds one event for each sale, in the order of the sales."""
    events = case.events
    customers = [event.customer for event in events]
    need(
        customers == case.customers, "The journal's order is not the order of the sales"
    )
    need(
        len({event.sequence for event in events}) == len(events),
        "A sequence is repeated",
    )
    for event in events:
        need(UUID(event.key).version == 4, "An event key is not a random UUID")
        need(event.payload["status"] == "completed", "An event is not a completed sale")
    if case.sold_in == "shop":
        need(case.steps[0].accepted == customers, "The shop accepted other sales")
    if len(customers) > 1:
        need(customers != sorted(customers), "The order could come from the numbers")


def delivery_follows_journal(case: Case) -> None:
    """Receipts are committed in the journal's order, and nothing overtakes a failure."""
    for step in case.steps:
        waiting = [
            event.key
            for event in sorted(step.events, key=lambda event: event.sequence)
            if event.key not in step.before[RECEIPTS].rows
        ]
        delivered = step.delivered
        need(
            delivered == waiting[: len(delivered)],
            f"{step.name}: the commits do not follow the journal",
        )
    need(any(step.delivered for step in case.steps), "Nothing was delivered")


def receipt_matches_journal(case: Case) -> None:
    """Each receipt is the journal's sale: key, customer, time, result and table."""
    events = {event.key: event for event in case.events}
    for step in case.steps:
        for key, row in step.after[RECEIPTS].rows.items():
            need(key in events, f"{step.name}: a receipt without a journal event")
            payload = events[key].payload
            need(
                (row["operator_table"], row["nik"], row["status"])
                == (case.table, str(payload["nik"]), payload["status"]),
                f"{step.name}: a receipt differs from its event",
            )
            need(
                datetime.fromisoformat(row["event_time"])
                == datetime.fromisoformat(payload["finished_at"]),
                f"{step.name}: a receipt has another time than its event",
            )


def one_quota_step_per_receipt(case: Case) -> None:
    """A receipt and exactly one +1 of its own customer are one transaction.

    The only other change that may be committed is the monthly reset of an older row.
    """
    for step in case.steps:
        receipts = step.after[RECEIPTS].rows
        before = {
            (table, number): row
            for table in OPERATORS
            for number, row in step.before[table].rows.items()
        }
        quota = {place: int(row["KUOTA"]) for place, row in before.items()}
        for commit in step.commits:
            need(not commit.other, f"{step.name}: a row was deleted or lost")
            if not commit.inserted:
                for place in commit.updated:
                    need(
                        place in before and case.due(before[place]),
                        f"{step.name}: a commit without a receipt changed a customer",
                    )
                    quota[place] = 0
                continue
            need(
                [table for table, _ in commit.inserted] == [RECEIPTS],
                f"{step.name}: a commit without exactly one receipt added a row",
            )
            receipt = receipts[commit.inserted[0][1]]
            place = (receipt["operator_table"], receipt["nik"])
            need(
                commit.updated == [place],
                f"{step.name}: a receipt without one change of its own customer",
            )
            quota[place] += 1
        need(
            quota
            == {
                (table, number): int(row["KUOTA"])
                for table in OPERATORS
                for number, row in step.after[table].rows.items()
            },
            f"{step.name}: a quota does not follow the receipts",
        )


def nothing_lost_or_left(case: Case) -> None:
    """An event leaves the journal only with a receipt, and a good drain leaves none."""
    for index, step in enumerate(case.steps):
        receipts = step.after[RECEIPTS].rows
        left = {event.key: event for event in step.left}
        for event in step.had:
            need(
                event.key in left or event.key in receipts,
                f"{step.name}: an event left the journal without a receipt",
            )
            need(
                event.key not in left or left[event.key] == event,
                f"{step.name}: a waiting event was changed",
            )
        if index == 0:
            continue
        need(
            not any(key in receipts for key in left),
            f"{step.name}: a delivered event stayed in the journal",
        )
        need(
            bool(left) == (step.exit != 0),
            f"{step.name}: the exit code does not tell whether events are left",
        )


def replay_changes_nothing(case: Case) -> None:
    """Without a new event, a drain leaves every table as it was, to the row's place."""
    quiet = 0
    for step in case.steps:
        if step.submitted or any(
            event.key not in step.before[RECEIPTS].rows for event in step.events
        ):
            continue
        quiet += 1
        need(not step.commits, f"{step.name}: a repeated delivery was committed")
        need(
            step.before == step.after, f"{step.name}: a repeated delivery changed a row"
        )
    need(quiet, "No delivery was repeated")


def no_second_sale(case: Case) -> None:
    """The shop got one submission per customer, and no recovery talked to it."""
    first, *later = case.steps
    wanted = case.customers if case.sold_in == "shop" else []
    need(first.submitted == wanted, "The shop did not get one submission per customer")
    need(first.accepted == wanted, "The shop did not accept one sale per customer")
    need(bool(first.requests) == bool(wanted), "Unexpected requests at the shop")
    for step in later:
        need(not step.requests, f"{step.name}: a recovery talked to the shop")


def final_state(case: Case) -> None:
    """One receipt and +1 per sale, an empty journal, and every other row as at the start."""
    last = case.steps[-1]
    start, end = case.steps[0].before, last.after
    need(not last.left, "The journal is not empty at the end")
    need(
        Counter(row["nik"] for row in end[RECEIPTS].rows.values())
        == Counter(case.customers),
        "The receipts are not one per sale",
    )
    sales = {event.customer: event.payload for event in case.events}
    for name in OPERATORS:
        old_rows, new_rows = start[name].rows, end[name].rows
        need(old_rows.keys() == new_rows.keys(), f"{name} has other customers")
        for number, new in new_rows.items():
            old = old_rows[number]
            if name != case.table or number not in sales:
                if case.due(old):
                    old = {**old, "KUOTA": "0", "ctid": new["ctid"]}
                need(new == old, f"{name}: a customer without a sale changed")
                continue
            sale = sales[number]
            when = datetime.fromisoformat(sale["finished_at"]).astimezone(WIB)
            time = when.replace(tzinfo=None).isoformat(" ")
            quota = int(old["KUOTA"]) + 1
            wanted = {
                **old,
                "ctid": new["ctid"],
                "OPERATOR": case.operator,
                "KUOTA": str(quota),
                "MAX_KUOTA": str(max(quota, int(old["MAX_KUOTA"]))),
                "NAMA_KONSUMER": sale["nama_pengguna"],
                "JENIS_PENGGUNA": sale["jenis_pengguna"],
                "STATUS_CODE": "200",
                "STATUS_CODE_DESCRIPTION": "Transaction successful",
                "PREVIOUS_TRANSACTION_TIME": old["LAST_TRANSACTION_TIME"],
                "LAST_TRANSACTION_TIME": time,
                "UPDATED_TIME": time,
            }
            wrong = [column for column in new if new[column] != wanted.get(column)]
            need(not wrong, f"{name}: a sale left an unexpected {', '.join(wrong)}")


CLAIMS: tuple[Callable[[Case], None], ...] = (
    journal_follows_sales,
    delivery_follows_journal,
    receipt_matches_journal,
    one_quota_step_per_receipt,
    nothing_lost_or_left,
    replay_changes_nothing,
    no_second_sale,
    final_state,
)


def judge(folder: Path) -> dict[str, Any]:
    try:
        case = load(folder)
    except (Broken, OSError, ValueError, KeyError, sqlite3.Error) as error:
        failure = {"claim": "evidence_complete", "holds": False, "why": repr(error)}
        return {"holds": False, "claims": [failure], "story": []}
    claims: list[dict[str, Any]] = [{"claim": "evidence_complete", "holds": True}]
    for claim in CLAIMS:
        result: dict[str, Any] = {"claim": claim.__name__, "holds": True}
        try:
            claim(case)
        except (Broken, KeyError, ValueError) as error:
            result = {"claim": claim.__name__, "holds": False, "why": repr(error)}
        claims.append(result)
    customers = {event.key: event.customer for event in case.events}
    story = [
        {
            "step": step.name,
            "exit": step.exit,
            "sold": step.accepted,
            "delivered": [customers.get(key, "unknown") for key in step.delivered],
            "repeated": sum(
                event.key in step.before[RECEIPTS].rows for event in step.had
            ),
            "left": [event.customer for event in step.left],
        }
        for step in case.steps
    ]
    return {
        "holds": all(claim["holds"] for claim in claims),
        "claims": claims,
        "story": story,
    }


if __name__ == "__main__":
    verdict = judge(Path(sys.argv[1]))
    print(json.dumps(verdict, indent=2))
    for broken in verdict["claims"]:
        if not broken["holds"]:
            print(f"{broken['claim']}: {broken['why']}", file=sys.stderr)
    sys.exit(not verdict["holds"])
