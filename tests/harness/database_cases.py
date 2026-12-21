"""Database queue fixtures and independent preview, shop and receipt checks."""

import sys
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import psycopg2
from api_parity import normalized_database
from evidence import (
    database_snapshot,
    dump,
    journal_snapshot,
    read_json,
    read_lines,
    report_root,
)
from isolation import (
    HOST,
    PG_CONNECT,
    PORT,
    PREVIEW_ROLE,
    child_environment,
    database_name,
    disposable_database,
    run_child,
    verify_role_cluster,
)
from psycopg2.extensions import connection
from recovery_runner import read_ledger
from shop import CUSTOMERS, OPERATOR, DummyShop

if TYPE_CHECKING:
    from src.database.customer_selection_preview import OutsideSales, PreviewRow

INVALID = ("db_missing", "db_writer", "db_writable")
OUTSIDE_CASES = (
    "db_outside_refused",
    "db_outside_cap",
    "db_outside_closed",
    "db_outside_max",
    "db_outside_below",
)
OUTSIDE_CUSTOMERS = {
    "outside_1": "1111110101000001",
    "outside_2": "1111110101000002",
    "outside_3": "1111110101000003",
}
SWITCH_CASES = ("db_switch_inflight", "db_switch_claim")
DATABASE_CASES = (
    "db_inside",
    "db_max",
    "db_empty",
    "db_unresolved",
    *INVALID,
    *OUTSIDE_CASES,
    *SWITCH_CASES,
    "db_run_all",
)


def seed_for(case: str) -> tuple[str, ...]:
    if case in OUTSIDE_CASES:
        numbers = tuple(reversed(OUTSIDE_CUSTOMERS.values()))
        return (
            (*numbers, CUSTOMERS["direct"]) if case == "db_outside_refused" else numbers
        )
    if case in DATABASE_CASES and case != "db_empty":
        return CUSTOMERS["later"], CUSTOMERS["direct"]
    return ()


def preview(
    name: str,
    reader: str,
    password: str,
    *,
    outside: OutsideSales | None = None,
) -> list[PreviewRow]:
    from src.database.customer_selection_preview import capture_preview

    database_name(name)
    if not PREVIEW_ROLE.fullmatch(reader):
        raise RuntimeError("Unexpected preview login")

    def checked_connect(*args: object, **kwargs: Any) -> connection:
        if (
            args
            or (
                kwargs.get("host"),
                kwargs.get("port"),
                kwargs.get("dbname"),
                kwargs.get("user"),
            )
            != (HOST, PORT, name, reader)
            or "password" in kwargs
        ):
            raise RuntimeError("Unexpected DB2 preview destination")
        connection = PG_CONNECT(**kwargs, password=password)
        try:
            verify_role_cluster(connection, name)
        except BaseException:
            connection.close()
            raise
        return connection

    with patch.object(psycopg2, "connect", checked_connect):
        _, offered = capture_preview(
            host=HOST,
            port=PORT,
            database=name,
            user=reader,
            operator=1,
            outside_sales=outside,
        )
    return offered


def outside_preview(
    name: str,
    reader: str,
    password: str,
    case: str,
    scratch: Path,
) -> tuple[dict[str, Any], list[str]]:
    from src.database.customer_selection_preview import OutsideSales

    below = case == "db_outside_below"
    sales = OutsideSales(
        inside=10 if below else 3,
        outside=0 if below else 1,
        closed=case == "db_outside_closed",
    )
    rows = preview(name, reader, password, outside=sales)
    dump(scratch / "preview-rows.json", rows)
    ordered = list(OUTSIDE_CUSTOMERS.values())
    reason = {
        "db_outside_refused": "Eligible Lowokwaru customers remain",
        "db_outside_closed": "Outside selection closed for this month",
    }.get(case)
    expected: list[tuple[int | None, str, str]]
    if below:
        expected = [(i, nik, "Oldest update first") for i, nik in enumerate(ordered, 1)]
    elif reason is None:
        expected = [
            (1, ordered[0], "Oldest update first"),
            (2, ordered[1], "Oldest update first"),
            (None, ordered[2], "Outside sale would exceed 50%"),
        ]
    else:
        expected = [(None, nik, reason) for nik in ordered]
    if [(position, str(nik), why) for position, nik, _, why in rows] != expected:
        raise AssertionError("Outside DB2 cap, order or refusal differs from the seed")
    body: dict[str, Any] = {
        "source": "database_queue",
        "area": "outside",
        "outside_sales": {
            "inside": sales.inside,
            "outside": sales.outside,
            "closed": sales.closed,
        },
    }
    if case in {"db_outside_max", "db_outside_below"}:
        body["max_items"] = 1
    return body, [str(nik) for position, nik, _, _ in rows if position is not None]


def seed_unresolved(scratch: Path, name: str) -> list[list[Any]]:
    from src.database.quota_delivery.quota_journal import QuotaJournal

    root = scratch / "local/TaskBot/quota-recovery"
    with closing(
        QuotaJournal(root, (HOST, PORT, name, "OPERATOR_1", OPERATOR), OPERATOR)
    ) as journal:
        journal.begin(
            CUSTOMERS["direct"],
            "2026-11-23T12:00:00+07:00",
            str(scratch / "synthetic.jsonl"),
        )
    return journal_snapshot(root)


def database_case(
    cluster: Path,
    scratch: Path,
    env: dict[str, str],
    admin: str,
    name: str,
    reader: str,
    reader_password: str,
    case: str,
    shop: DummyShop,
    http: Callable[..., Any],
    process: Callable[..., Any],
    wait_for: Callable[..., Any],
    wait_exit: Callable[..., None],
) -> None:
    order: list[str] = []
    body: dict[str, Any] = {"source": "database_queue"}
    if case in OUTSIDE_CASES:
        body, order = outside_preview(name, reader, reader_password, case, scratch)
    elif case not in INVALID:
        rows = preview(name, reader, reader_password)
        dump(scratch / "preview-rows.json", rows)
        order = [str(nik) for position, nik, _, _ in rows if position is not None]
        dump(scratch / "preview.json", order)
        expected = (
            [] if case == "db_empty" else [CUSTOMERS["later"], CUSTOMERS["direct"]]
        )
        if order != expected:
            raise AssertionError("DB2 preview differs from the seeded queue")
    before = seed_unresolved(scratch, name) if case == "db_unresolved" else []
    dump(scratch / "initial-journal.json", before)
    if case in {"db_max", "db_run_all"}:
        body["max_items"] = 1
    if case == "db_run_all":
        response = http(
            "POST",
            "/runs",
            body={"operator_ids": [OPERATOR], "area": "inside", "max_items": 1},
            status=202,
            **{"Idempotency-Key": "t5-run-all-db"},
        )
        dump(scratch / "run-all.json", response)
        (queued,) = response["runs"]
        if (
            response["mode"] != "database_queue"
            or response["skipped"]
            or (queued["source"], queued["batch_id"], queued["area"])
            != ("database_queue", None, "inside")
        ):
            raise AssertionError("Run-all did not select database mode")
    else:
        queued = http(
            "POST",
            f"/operators/{OPERATOR}/runs",
            body=body,
            status=202,
            **{"Idempotency-Key": "t5-db-case"},
        )
    if queued["status"] != "queued":
        raise AssertionError("Database run was not queued")
    failure = case in INVALID or case == "db_unresolved"
    run_path = "/runs/" + queued["run_id"]
    reports = scratch / "reports"
    with process(
        "entry.py", scratch, env, cluster, reports, "supervisor", log="worker.log"
    ):
        run = wait_for(
            lambda: http("GET", run_path),
            lambda row: row["status"] not in {"queued", "running"},
            "terminal database run",
        )
        dump(scratch / "run.json", run)
        wait_exit(scratch / "worker.log", int(failure))
    if run["status"] != ("failed" if failure else "completed"):
        raise AssertionError("Unexpected database queue status")
    expected = [] if failure else order[: body.get("max_items")]
    check_outcome(cluster, scratch, admin, name, shop, expected, before, case)
    if case in OUTSIDE_CASES:
        log = read_lines(report_root(scratch) / "application.jsonl")
        warnings = [
            line["record"]
            for line in log
            if line["record"]["extra"]["event"]
            == "account.database_customers.outside_target_reached"
        ]
        if [record["level"]["name"] for record in warnings] != (
            ["WARNING"] if case in {"db_outside_cap", "db_outside_max"} else []
        ):
            raise AssertionError(
                "Outside share warning disagrees with the offered queue"
            )
    if case == "db_inside":
        summary = http("GET", run_path + "/summary")
        if (
            summary["running"]
            or summary["status"] != "completed"
            or summary["operator_id"] != OPERATOR
            or summary["progress"].get("completed") != len(order)
        ):
            raise AssertionError("Completed summary disagrees with the seeded queue")
        manual_parity(cluster, scratch, admin, shop, order)


def check_outcome(
    cluster: Path,
    scratch: Path,
    admin: str,
    name: str,
    shop: DummyShop,
    expected: list[str],
    journal: list[list[Any]],
    case: str,
) -> None:
    requests = shop.requests.copy()
    dump(scratch / "shop-requests.json", requests)
    ledger = read_ledger(shop, False)
    db = database_snapshot(cluster, name, admin)
    actual_journal = journal_snapshot(scratch / "local/TaskBot/quota-recovery")
    dump(scratch / "ledger.json", ledger)
    dump(scratch / "final-db.json", db)
    dump(scratch / "journal.json", actual_journal)
    labels = {nik: label for label, nik in shop.customers.items()}
    lookup = [[OPERATOR, "lookup", labels[nik]] for nik in expected]
    receipts = [[OPERATOR, labels[nik]] for nik in expected]
    actual_lookup = [event for event in ledger["events"] if event[1] == "lookup"]
    if (
        actual_lookup != lookup
        or ledger["receipts"] != receipts
        or actual_journal != journal
    ):
        raise AssertionError("Queue selection, receipts or journal differ")
    run = report_root(scratch)
    items = read_lines(run / "operators" / OPERATOR / "items.jsonl")
    if [(str(row["nik"]), row["status"]) for row in items] != [
        (nik, "completed") for nik in expected
    ]:
        raise AssertionError("Database batch report differs from expected order")
    receipt_rows = db.get("taskbot_quota_receipts", {}).get("rows", [])
    if sorted(
        (table, str(nik), status) for _, table, nik, _, status in receipt_rows
    ) != sorted(("OPERATOR_1", nik, "completed") for nik in expected):
        raise AssertionError("Database batch receipt rows mismatch")
    if (initial := scratch / "initial-db.json").is_file():
        seed = read_json(initial)
        before = seed["OPERATOR_1"]
        after = read_json(scratch / "final-db.json")["OPERATOR_1"]
        fields = [column[0] for column in after["columns"]]
        nik, quota = fields.index("NIK"), fields.index("KUOTA")
        old = {str(row[nik]): row for row in before["rows"]}
        new = {str(row[nik]): row for row in after["rows"]}
        for customer in seed_for(case):
            if customer in expected:
                if new[customer][quota] != old[customer][quota] + 1:
                    raise AssertionError(
                        "Selected fixture row did not increment its sale quota"
                    )
            elif new[customer] != old[customer]:
                raise AssertionError("Unselected fixture row changed")
    probe = scratch / "browser-isolation.log"
    if expected:
        if probe.read_text(encoding="utf-8").splitlines() != [
            "Firefox route aborted the non-loopback probe"
        ]:
            raise AssertionError("Expected one isolated database worker browser")
    else:
        check_no_browser(scratch, requests)
    text = (run / "application.log").read_text(encoding="utf-8")
    messages = {
        "db_missing": "Set DB_PREVIEW_USER to a separate SELECT-only PostgreSQL login",
        "db_writer": "Set DB_PREVIEW_USER to a separate SELECT-only PostgreSQL login",
        "db_writable": "Use a dedicated SELECT-only preview role for both operator tables",
        "db_unresolved": "has no recorded outcome",
    }
    if case in messages and messages[case] not in text:
        raise AssertionError("Expected pre-browser diagnostic is missing")


def check_no_browser(scratch: Path, requests: list[tuple[str, str]]) -> None:
    if requests or any(
        (scratch / name).exists()
        for name in ("browser-launch.log", "browser-isolation.log")
    ):
        raise AssertionError("Unexpected browser launch, context or shop request")


def manual_parity(
    cluster: Path, scratch: Path, admin: str, shop: DummyShop, order: list[str]
) -> None:
    manual = scratch / "manual"
    manual.mkdir()
    reports = manual / "reports"
    reports.mkdir()
    shop.events.clear()
    shop.receipts.clear()
    shop.customer = ""
    shop.position = 0
    with disposable_database(
        cluster, admin, "direct", accounts=(seed_for("db_inside"),)
    ) as name:
        env = child_environment(manual, cluster, shop.origin, name, "direct", admin)
        env["NIK_1"] = ",".join(order)
        code = run_child(
            [
                sys.executable,
                "-I",
                "-B",
                "-X",
                "utf8",
                str(Path(__file__).with_name("entry.py")),
                str(cluster),
                str(reports),
            ],
            manual,
            env,
            manual / "process.log",
        )
        dump(manual / "exit.json", code)
        if code != 0:
            raise AssertionError("Manual CLI comparison failed")
        check_outcome(cluster, manual, admin, name, shop, order, [], "manual")
    for file in ("ledger.json", "journal.json"):
        if read_json(manual / file) != read_json(scratch / file):
            raise AssertionError(f"Manual CLI and database queue differ in {file}")
    if normalized_database(read_json(manual / "final-db.json")) != normalized_database(
        read_json(scratch / "final-db.json")
    ):
        raise AssertionError("Manual and database queues wrote different database rows")
    for name in ("items.csv", "items.jsonl"):
        relative = Path("operators") / OPERATOR / name
        if (report_root(manual) / relative).read_bytes() != (
            report_root(scratch) / relative
        ).read_bytes():
            raise AssertionError(
                f"Manual CLI and database queue differ in {name} bytes"
            )
