"""The independent checker must notice each kind of false or missing evidence.

`Recorder` writes the files that `raw_witness.py` keeps, in the shapes of a real run of
`independent_replay.py`: three sales, one refused delivery, a restart and a replay. Each
test falsifies one thing. Faults in the product itself are `independent_mutations.py`.
"""

import ast
import csv
import json
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import pytest

HARNESS = Path(__file__).resolve().parents[1] / "harness"
sys.path.insert(0, str(HARNESS))

import independent_check  # the harness folder is not a package

RECEIPTS = "taskbot_quota_receipts"
RELATIONS = {"OPERATOR_1": 16389, "OPERATOR_2": 16416, RECEIPTS: 11685784}
COLUMNS = {
    "OPERATOR_1": [
        "ctid",
        "NIK",
        "OPERATOR",
        "KUOTA",
        "MAX_KUOTA",
        "CONFLICT",
        "PROBLEM",
        "UPDATED_TIME",
        "CREATED_TIME",
        "NAMA_KONSUMER",
        "STATUS_CODE",
        "STATUS_CODE_DESCRIPTION",
        "LAST_TRANSACTION_TIME",
        "PREVIOUS_TRANSACTION_TIME",
        "JENIS_PENGGUNA",
    ],
    RECEIPTS: ["ctid", "event_id", "operator_table", "nik", "event_time", "status"],
}
COLUMNS["OPERATOR_2"] = COLUMNS["OPERATOR_1"]
MIDDLE, HIGHEST, LOWEST = CUSTOMERS = (
    "3573050101000106",
    "3573050101000107",
    "3573050101000105",
)
OTHER, OLD = "3573050101000112", "1000000001"
Event = tuple[int, str, int, str]


def event(sequence: int, number: str, second: int) -> Event:
    payload = {
        "nik": number,
        "status": "completed",
        "finished_at": f"2026-11-23T12:00:0{second}+07:00",
        "nama_pengguna": "Dummy Shopper",
        "jenis_pengguna": "Fixture",
    }
    key = str(UUID(int=sequence, version=4))
    return sequence, key, 2, json.dumps(payload)


FIRST, SECOND, THIRD = EVENTS = [
    event(place, number, second)
    for place, number, second in zip((1, 2, 3), CUSTOMERS, (1, 2, 0), strict=True)
]


def customer(number: str, quota: int = 2, updated: str = "2026-11-20 12:00:00") -> Any:
    row = dict.fromkeys(COLUMNS["OPERATOR_1"], "")
    row.update(
        NIK=number,
        OPERATOR="operator_01",
        KUOTA=str(quota),
        MAX_KUOTA=str(quota),
        CONFLICT="f",
        UPDATED_TIME=updated,
        CREATED_TIME=updated,
        STATUS_CODE="0",
        LAST_TRANSACTION_TIME=updated,
    )
    return row


def requests(numbers: tuple[str, ...]) -> list[bytes]:
    """The bytes of one connection, cut in the middle of a request as a socket may do."""
    sent = b""
    for number in numbers:
        for method, target, form in (
            ("POST", "/lookup", {"key": number}),
            ("POST", "/submit", {"total": "1"}),
            ("GET", "/merchant/app/sale/struk?transactionId=1", {}),
        ):
            body = urlencode(form).encode()
            head = f"{method} {target} HTTP/1.1\r\nContent-Length: {len(body)}\r\n\r\n"
            sent += head.encode() + body
    return [sent[:70], sent[70:]] if sent else []


class Recorder:
    """A model of the tables and the log that writes what the witness would write."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.steps: list[dict[str, Any]] = []
        self.position, self.transaction = 0x1000, 700
        self.lines: list[str] = []
        self.tables: dict[str, dict[int, dict[str, str]]] = {
            "OPERATOR_1": {
                place: customer(number)
                for place, number in enumerate((*sorted(CUSTOMERS), OTHER), 1)
            },
            "OPERATOR_2": {1: customer(OLD, 7, "2026-10-20 12:00:00")},
        }
        self.used = {"OPERATOR_1": 4, "OPERATOR_2": 1, RECEIPTS: 0}
        folder.mkdir()
        self.write(
            "plan.json",
            {
                "customers": list(CUSTOMERS),
                "sold_in": "shop",
                "table": "OPERATOR_1",
                "operator": "Fixture 1",
            },
        )
        (folder / "start").mkdir()
        self.print_tables("start")

    def write(self, name: str, data: object) -> None:
        (self.folder / name).write_text(json.dumps(data), encoding="utf-8")

    def relations(self) -> dict[str, str]:
        return {name: f"5/{RELATIONS[name]}" for name in self.tables}

    def print_tables(self, folder: str) -> None:
        for name, rows in self.tables.items():
            path = self.folder / folder / f"{name}.csv"
            with path.open("w", encoding="utf-8", newline="") as stream:
                sheet = csv.DictWriter(stream, COLUMNS[name])
                sheet.writeheader()
                for place, row in sorted(rows.items()):
                    sheet.writerow({**row, "ctid": f"(0,{place})"})

    def log(self, kind: str, text: str, table: str | None = None) -> None:
        at = f", blkref #0: rel 1663/5/{RELATIONS[table]} blk 0" if table else ""
        self.lines.append(
            f"rmgr: {kind:11} len (rec/tot):     54/    54, tx: {self.transaction:10}, "
            f"lsn: 25/{self.position:08X}, prev 25/00000000, desc: {text}{at}"
        )
        self.position += 0x40

    def end(self, how: str = "COMMIT") -> None:
        self.log("Transaction", f"{how} 2026-12-25 02:23:12.245027 UTC")
        self.transaction += 1

    def change(self, number: str, table: str = "OPERATOR_1", **columns: str) -> None:
        rows = self.tables[table]
        (old,) = (place for place, row in rows.items() if row["NIK"] == number)
        self.used[table] += 1
        new = self.used[table]
        self.log("Heap", f"LOCK xmax: {self.transaction}, off: {old}", table)
        self.log("Heap", f"HOT_UPDATE old_off: {old}, new_off: {new}", table)
        rows[new] = {**rows.pop(old), **columns}

    def receive(self, event: Event, *, kept: bool = True) -> None:
        self.tables.setdefault(RECEIPTS, {})
        self.used[RECEIPTS] += 1
        place = self.used[RECEIPTS]
        self.log("Heap", f"INSERT off: {place}, flags: 0x04", RECEIPTS)
        self.log("Heap", f"HEAP_CONFIRM off: {place}", RECEIPTS)
        if kept:
            payload = json.loads(event[3])
            self.tables[RECEIPTS][place] = {
                "event_id": event[1],
                "operator_table": "OPERATOR_1",
                "nik": payload["nik"],
                "event_time": payload["finished_at"].replace("T", " "),
                "status": payload["status"],
            }

    def count(self, event: Event, quota: int = 3) -> None:
        payload = json.loads(event[3])
        time = payload["finished_at"][:19].replace("T", " ")
        self.change(
            payload["nik"],
            OPERATOR="Fixture 1",
            KUOTA=str(quota),
            MAX_KUOTA=str(quota),
            NAMA_KONSUMER="Dummy Shopper",
            JENIS_PENGGUNA="Fixture",
            STATUS_CODE="200",
            STATUS_CODE_DESCRIPTION="Transaction successful",
            PREVIOUS_TRANSACTION_TIME="2026-11-20 12:00:00",
            LAST_TRANSACTION_TIME=time,
            UPDATED_TIME=time,
        )

    def deliver(self, *events: Event) -> None:
        for each in events:
            self.receive(each)
            self.count(each)
            self.end()

    def refuse(self, event: Event) -> None:
        """PostgreSQL takes the receipt, refuses the quota and rolls both back."""
        self.receive(event, kept=False)
        self.end("ABORT")

    def new_month(self) -> None:
        self.change(OLD, "OPERATOR_2", KUOTA="0")
        self.end()

    def journal(self, path: Path, events: list[Event] | None) -> None:
        if events is None:
            return
        with closing(sqlite3.connect(path)) as database, database:
            database.execute(
                "CREATE TABLE events (sequence INTEGER PRIMARY KEY, id TEXT, "
                "ready INTEGER, source TEXT, payload TEXT)"
            )
            database.executemany(
                "INSERT INTO events(sequence, id, ready, payload) VALUES (?, ?, ?, ?)",
                events,
            )

    def step(
        self,
        name: str,
        run: Callable[[], object],
        had: list[Event] | None,
        left: list[Event],
        code: int = 0,
        sold: tuple[str, ...] = (),
    ) -> None:
        folder = self.folder / name
        folder.mkdir()
        before, start = self.relations(), f"25/{self.position:08X}"
        self.position += 0x40
        self.lines = []
        run()
        (folder / "wal.txt").write_text("\n".join(self.lines), encoding="utf-8")
        self.print_tables(name)
        self.journal(folder / "journal-before.sqlite3", had)
        self.journal(folder / "journal-after.sqlite3", left)
        (folder / "http.jsonl").write_text(
            "".join(
                json.dumps({"connection": 1, "data": part.decode("latin-1")}) + "\n"
                for part in requests(sold)
            ),
            encoding="utf-8",
        )
        self.steps.append(
            {
                "name": name,
                "exit": code,
                "from": start,
                "to": f"25/{self.position:08X}",
                "relations_before": before,
                "relations_after": self.relations(),
            }
        )
        self.write("steps.json", self.steps)


def nothing() -> None:
    pass


def record(
    folder: Path,
    *,
    sold: tuple[str, ...] = CUSTOMERS,
    written: list[Event] = EVENTS,
    blocked: Callable[[Recorder], object] | None = None,
    blocked_left: list[Event] | None = None,
    blocked_code: int = 1,
    restart: Callable[[Recorder], object] | None = None,
    replayed: Callable[[Recorder], object] | None = None,
    replayed_sold: tuple[str, ...] = (),
) -> Path:
    raw = Recorder(folder)
    left = written[1:] if blocked_left is None else blocked_left

    def refused() -> None:
        raw.new_month()
        raw.deliver(written[0])
        raw.refuse(written[1])

    raw.step("sold", nothing, None, written, sold=sold)
    raw.step(
        "blocked",
        (lambda: blocked(raw)) if blocked else refused,
        written,
        left,
        blocked_code,
    )
    raw.step(
        "restart",
        (lambda: restart(raw)) if restart else lambda: raw.deliver(*written[1:]),
        left,
        [],
    )
    raw.step(
        "replayed",
        (lambda: replayed(raw)) if replayed else nothing,
        written,
        [],
        sold=replayed_sold,
    )
    return folder


def broken(folder: Path) -> list[str]:
    verdict = independent_check.judge(folder)
    names = [claim["claim"] for claim in verdict["claims"] if not claim["holds"]]
    assert verdict["holds"] is (not names)
    return names


def replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_true_evidence_holds_and_tells_what_happened(tmp_path: Path) -> None:
    verdict = independent_check.judge(record(tmp_path / "raw"))

    assert [claim["claim"] for claim in verdict["claims"]] == [
        "evidence_complete",
        *(claim.__name__ for claim in independent_check.CLAIMS),
    ]
    assert verdict["holds"], verdict["claims"]
    assert [
        (step["step"], step["sold"], step["delivered"], step["repeated"], step["left"])
        for step in verdict["story"]
    ] == [
        ("sold", list(CUSTOMERS), [], 0, list(CUSTOMERS)),
        ("blocked", [], [MIDDLE], 0, [HIGHEST, LOWEST]),
        ("restart", [], [HIGHEST, LOWEST], 0, []),
        ("replayed", [], [], 3, []),
    ]


def test_journal_in_another_order_than_the_sales(tmp_path: Path) -> None:
    turned = [event(1, LOWEST, 0), event(2, HIGHEST, 2), event(3, MIDDLE, 1)]
    assert broken(record(tmp_path / "raw", written=turned)) == ["journal_follows_sales"]


def test_two_deliveries_change_places(tmp_path: Path) -> None:
    raw = record(tmp_path / "raw", restart=lambda raw: raw.deliver(THIRD, SECOND))
    assert broken(raw) == ["delivery_follows_journal"]


def test_a_delivery_overtakes_the_refused_one(tmp_path: Path) -> None:
    def overtaken(raw: Recorder) -> None:
        raw.new_month()
        raw.deliver(FIRST)
        raw.refuse(SECOND)
        raw.deliver(THIRD)

    raw = record(
        tmp_path / "raw",
        blocked=overtaken,
        blocked_left=[SECOND],
        restart=lambda raw: raw.deliver(SECOND),
    )
    assert broken(raw) == ["delivery_follows_journal"]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("2026-11-23 12:00:01+07:00", "2026-11-23 12:00:01.000001+07:00"),
        (f"OPERATOR_1,{MIDDLE}", f"OPERATOR_2,{MIDDLE}"),
        ("+07:00,completed", "+07:00,failed"),
    ],
    ids=["time", "table", "status"],
)
def test_a_receipt_differs_from_its_event(tmp_path: Path, old: str, new: str) -> None:
    raw = record(tmp_path / "raw")
    for step in ("blocked", "restart", "replayed"):
        replace(raw / step / f"{RECEIPTS}.csv", old, new)
    assert "receipt_matches_journal" in broken(raw)


def two_transactions(raw: Recorder) -> None:
    raw.receive(SECOND)
    raw.end()
    raw.count(SECOND)
    raw.end()
    raw.deliver(THIRD)


def without_quota(raw: Recorder) -> None:
    raw.receive(SECOND)
    raw.end()
    raw.deliver(THIRD)


def counted_twice(raw: Recorder) -> None:
    raw.receive(SECOND)
    raw.count(SECOND, quota=4)
    raw.end()
    raw.deliver(THIRD)


def also_another_customer(raw: Recorder) -> None:
    raw.receive(SECOND)
    raw.count(SECOND)
    raw.change(OTHER, KUOTA="3")
    raw.end()
    raw.deliver(THIRD)


@pytest.mark.parametrize(
    "delivery", [two_transactions, without_quota, counted_twice, also_another_customer]
)
def test_a_receipt_without_exactly_one_quota_step(
    tmp_path: Path, delivery: Callable[[Recorder], None]
) -> None:
    raw = record(tmp_path / "raw", restart=delivery)
    assert "one_quota_step_per_receipt" in broken(raw)


def test_only_an_older_row_may_be_reset(tmp_path: Path) -> None:
    def reset_a_recent_row(raw: Recorder) -> None:
        raw.new_month()
        raw.change(OTHER, KUOTA="0")
        raw.end()
        raw.deliver(FIRST)

    raw = record(tmp_path / "raw", blocked=reset_a_recent_row)
    assert broken(raw) == ["one_quota_step_per_receipt", "final_state"]


def test_an_event_disappears_without_a_receipt(tmp_path: Path) -> None:
    raw = record(
        tmp_path / "raw",
        blocked_left=[THIRD],
        restart=lambda raw: raw.deliver(THIRD),
    )
    assert "nothing_lost_or_left" in broken(raw)


def test_a_recovery_reports_success_with_events_left(tmp_path: Path) -> None:
    assert broken(record(tmp_path / "raw", blocked_code=0)) == ["nothing_lost_or_left"]


def test_a_replay_writes_the_same_row_again(tmp_path: Path) -> None:
    def rewrite(raw: Recorder) -> None:
        raw.count(FIRST)
        raw.end()

    raw = record(tmp_path / "raw", replayed=rewrite)
    assert "replay_changes_nothing" in broken(raw)


@pytest.mark.parametrize(
    "changes",
    [
        {"sold": (*CUSTOMERS, MIDDLE)},
        {"sold": (MIDDLE, HIGHEST)},
        {"replayed_sold": (MIDDLE,)},
    ],
    ids=["sold again", "sale missing", "sold by a recovery"],
)
def test_the_shop_got_other_sales(tmp_path: Path, changes: dict[str, Any]) -> None:
    assert "no_second_sale" in broken(record(tmp_path / "raw", **changes))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (f"{OTHER},operator_01", f"{OTHER},someone"),
        ("Transaction successful", "Transaction"),
    ],
    ids=["a customer without a sale", "a sold customer"],
)
def test_the_last_tables_hold_something_else(
    tmp_path: Path, old: str, new: str
) -> None:
    raw = record(tmp_path / "raw")
    replace(raw / "replayed" / "OPERATOR_1.csv", old, new)
    assert broken(raw) == ["replay_changes_nothing", "final_state"]


def remove_log(raw: Path) -> None:
    (raw / "restart" / "wal.txt").unlink()


def remove_commit(raw: Path) -> None:
    path = raw / "restart" / "wal.txt"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(lines[:-1]), encoding="utf-8")


def remove_change(raw: Path) -> None:
    path = raw / "restart" / "wal.txt"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text(
        "\n".join(line for line in lines if "HOT_UPDATE" not in line), encoding="utf-8"
    )


def turn_log(raw: Path) -> None:
    path = raw / "restart" / "wal.txt"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join(reversed(lines)), encoding="utf-8")


def unknown_change(raw: Path) -> None:
    replace(raw / "restart" / "wal.txt", "INSERT off", "MULTI_INSERT off")


def unknown_line(raw: Path) -> None:
    replace(raw / "restart" / "wal.txt", "rmgr: Transaction", "pg_waldump: error")


def gap_between_steps(raw: Path) -> None:
    steps = json.loads((raw / "steps.json").read_text(encoding="utf-8"))
    del steps[1]
    (raw / "steps.json").write_text(json.dumps(steps), encoding="utf-8")


def table_replaced(raw: Path) -> None:
    steps = json.loads((raw / "steps.json").read_text(encoding="utf-8"))
    steps[2]["relations_after"]["OPERATOR_1"] = "5/99999"
    (raw / "steps.json").write_text(json.dumps(steps), encoding="utf-8")


def row_from_nowhere(raw: Path) -> None:
    path = raw / "replayed" / "OPERATOR_2.csv"
    with path.open("a", encoding="utf-8") as stream:
        stream.write('"(0,9)",1000000009' + "," * 13 + "\n")


def other_journal(raw: Path) -> None:
    path = raw / "restart" / "journal-before.sqlite3"
    with closing(sqlite3.connect(path)) as database, database:
        database.execute("UPDATE events SET ready=1")


def cut_request(raw: Path) -> None:
    path = raw / "sold" / "http.jsonl"
    path.write_text(path.read_text(encoding="utf-8").splitlines()[0], encoding="utf-8")


@pytest.mark.parametrize(
    "damage",
    [
        remove_log,
        remove_commit,
        remove_change,
        turn_log,
        unknown_change,
        unknown_line,
        gap_between_steps,
        table_replaced,
        row_from_nowhere,
        other_journal,
        cut_request,
    ],
)
def test_incomplete_evidence_is_no_evidence(
    tmp_path: Path, damage: Callable[[Path], None]
) -> None:
    raw = record(tmp_path / "raw")
    damage(raw)
    assert broken(raw) == ["evidence_complete"]


def imports(name: str) -> set[str]:
    tree = ast.parse((HARNESS / name).read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            found.add((node.module or "").split(".")[0])
    return found


@pytest.mark.parametrize("name", ["independent_check.py", "raw_witness.py"])
def test_checker_and_witness_share_no_code_with_what_they_judge(name: str) -> None:
    assert imports(name) <= sys.stdlib_module_names
