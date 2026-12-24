"""The owner's review list over loopback HTTP, with the separate database logins (DEC-097).

Opt in with PILOT_DB_PASSWORD. The writer login records, the preview login reads and the
API login stores the decision, as in the owner's installation. Synthetic rows only.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import psycopg2
import psycopg2.errors
import pytest
from playwright.sync_api import APIRequestContext, Playwright
from psycopg2 import sql
from test_api_http import _client, _Server
from test_customer_anomalies_postgres import CUSTOMER, OTHER, WIB, Shop
from test_deduplication_postgres import (
    MIGRATIONS,
    Fixture,
    database,  # noqa: F401 - pytest fixture
)

from src.database import customer_anomalies, customer_selection_preview

THIRD = 3573050101000003
LIST = "/v1/operators/operator_01/anomalies"


def month(back: int, day: int = 5) -> datetime:
    """A moment in the WIB month `back` months before the current one."""
    today = datetime.now(WIB)
    index = today.year * 12 + today.month - 1 - back
    return datetime(index // 12, index % 12 + 1, day, 10, tzinfo=WIB)


@dataclass(frozen=True)
class Office:
    logins: Fixture
    shop: Shop
    client: APIRequestContext
    roles: dict[str, str]

    def rows(self, path: str = LIST) -> dict[str, dict[str, Any]]:
        response = self.client.get(path)
        assert response.status == 200, response.text()
        return {row["nik"][-4:]: row for row in response.json()["rows"]}

    def give_back(
        self, row: dict[str, Any], *, fingerprint: str | None = None, path: str = LIST
    ) -> Any:
        return self.client.post(
            f"{path}/{row['review_id']}/return",
            headers={"If-Match": f'"{fingerprint or row["fingerprint"]}"'},
            data={"decision": "return_to_queue", "source": "gui"},
        )

    def queue(self) -> dict[str, str]:
        response = self.client.get("/v1/operators/operator_01/queue-preview")
        assert response.status == 200, response.text()
        return {row["nik"][-4:]: row["reason"] for row in response.json()["rows"]}


def role_of(db: Any) -> str:
    with db.transaction() as cursor:
        cursor.execute("SELECT current_user")
        return str(cursor.fetchone()[0])


@pytest.fixture
def office(
    database: Fixture,  # noqa: F811 - pytest fixture
    playwright: Playwright,
) -> Iterator[Office]:
    preview = database.api.preview_database
    assert preview is not None
    roles = {
        "preview": preview.user,
        "api": role_of(database.api.database),
        "writer": database.config.user,
    }
    with (
        closing(database.admin.connect()) as connection,
        connection.cursor() as cursor,
    ):
        connection.autocommit = True
        cursor.execute(
            (MIGRATIONS / "010-customer-month-history.sql").read_text(encoding="utf-8")
        )
        cursor.execute(
            "SELECT public.taskbot_grant_month_history(%s, %s, %s)",
            (roles["preview"], roles["api"], roles["writer"]),
        )
        cursor.execute(
            "UPDATE public.taskbot_month_recording SET started_at = %s", (month(8),)
        )
        # The months are WIB months, whatever time zone a login has.
        for name in ("preview", "api"):
            cursor.execute(f"ALTER ROLE \"{roles[name]}\" SET timezone TO 'UTC'")
    with (
        closing(database.worker.connect()) as writer,
        _Server(database.api) as url,
        _client(playwright, url) as client,
    ):
        shop = Shop(writer, database.config.name)
        yield Office(database, shop, client, roles)


def test_the_owner_reviews_and_returns_one_customer(office: Office) -> None:
    for customer in (CUSTOMER, OTHER):
        for back in (3, 2, 1):
            office.shop.limit(month(back), customer=customer)
    office.shop.limit(month(1), customer=THIRD)

    response = office.client.get(LIST)
    body = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert (body["recording"], body["total"]) == ("active", 2)
    rows = office.rows()
    row = rows["0001"]
    assert (row["first_month"], row["last_month"], row["month_count"]) == (
        month(3, 1).date().isoformat(),
        month(1, 1).date().isoformat(),
        3,
    )
    assert (row["name"], row["status_description"]) == ("Example", "Max kuota reached")
    assert "three months in a row" in office.queue()["0001"]

    returned = office.give_back(row)
    assert returned.status == 200, returned.text()
    assert returned.headers["cache-control"] == "no-store"
    assert returned.json()["review_id"] == row["review_id"]
    assert returned.json()["counts_again_from"] == month(-1, 1).date().isoformat()
    assert office.rows().keys() == {"0002"}
    assert "three months in a row" not in office.queue()["0001"]
    # The same request again answers the same decision.
    assert office.give_back(row).json() == returned.json()
    # Decided on 1 May at 01:00 WIB, which is still April in UTC.
    with office.logins.admin.transaction() as cursor:
        cursor.execute(
            "SELECT review_id::text, source FROM public.taskbot_customer_returns"
        )
        assert cursor.fetchall() == [(row["review_id"], "gui")]
        cursor.execute(
            "UPDATE public.taskbot_customer_returns SET returned_at = '2027-04-30 18:00+00'"
        )
    assert office.give_back(row).json()["counts_again_from"] == "2027-06-01"


def test_a_return_needs_the_review_the_owner_saw(office: Office) -> None:
    for back in (4, 3, 2):
        office.shop.limit(month(back))
        office.shop.limit(month(back), operator="operator_02", customer=OTHER)
    row = office.rows()["0001"]
    url = f"{LIST}/{row['review_id']}/return"
    decision = {"decision": "return_to_queue"}
    fresh = {"If-Match": f'"{row["fingerprint"]}"'}

    def answer(response: Any) -> tuple[int, str]:
        assert str(CUSTOMER) not in response.text()
        return response.status, response.json()["error"]["code"]

    assert answer(office.client.post(url, data=decision)) == (
        428,
        "precondition_required",
    )
    # A bare token without the explicit decision, or with extra data, returns nobody.
    for body in ({}, {"decision": "yes"}, {**decision, str(CUSTOMER): 1}):
        assert answer(office.client.post(url, headers=fresh, data=body)) == (
            422,
            "invalid_request",
        )
    assert answer(office.give_back(row, fingerprint="0" * 64)) == (412, "stale_review")
    stranger = {"Authorization": "Bearer wrong"}
    for refused in (
        office.client.get(LIST, headers=stranger),
        office.client.post(url, headers={**fresh, **stranger}, data=decision),
    ):
        assert answer(refused) == (401, "unauthorized")
    unknown = {**row, "review_id": str(uuid4())}
    assert answer(office.give_back(unknown)) == (404, "review_not_found")
    # The other operator's list does not hold this review, before or after the return.
    other = LIST.replace("01", "02")
    assert answer(office.give_back(row, path=other)) == (404, "review_not_found")

    # The fourth month arrives: the reviewed row is old, whatever part of it changed.
    office.shop.limit(month(1))
    assert answer(office.give_back(row)) == (412, "stale_review")
    grown = office.rows()["0001"]
    assert grown["month_count"] == 4
    assert grown["review_id"] != row["review_id"]
    for mixed in (
        {**grown, "fingerprint": row["fingerprint"]},
        {**row, "fingerprint": grown["fingerprint"]},
    ):
        assert answer(office.give_back(mixed)) == (412, "stale_review")
    # A new outcome in this month changes the row that the owner reviewed.
    office.shop.outcome("skipped_out_of_stock", datetime.now(WIB))
    assert answer(office.give_back(grown)) == (412, "stale_review")
    assert office.rows().keys() == {"0001"}

    # A late sale of the other operator shortens the streak and leaves this row as it was.
    longer = office.rows()["0001"]
    office.shop.sale(month(4, 2), operator="operator_02")
    assert answer(office.give_back(longer)) == (412, "stale_review")
    latest = office.rows()["0001"]
    assert (latest["month_count"], latest["review_id"]) == (3, longer["review_id"])
    assert office.give_back(latest).status == 200
    assert answer(office.give_back(latest, path=other)) == (404, "review_not_found")


def test_the_rights_of_the_migration_let_the_writer_remember_a_hand_synced_sale(
    office: Office,
) -> None:
    for back in (3, 2, 1):
        for customer in (CUSTOMER, OTHER):
            office.shop.limit(month(back), customer=customer)
    # Another outcome of the same moment has a receipt. The sale has none.
    office.shop.outcome("skipped_out_of_stock", month(2, 7), event=str(uuid4()))
    office.shop.outcome("completed", month(2, 7))
    for day in (1, 2):  # Their times replace it on the customer's row.
        office.shop.sale(month(0, day))
    assert office.rows().keys() == {"0002"}


def test_two_requests_at_once_store_the_first_decision(
    office: Office, monkeypatch: pytest.MonkeyPatch
) -> None:
    for back in (3, 2, 1):
        office.shop.limit(month(back))
    row = office.rows()["0001"]
    store = customer_anomalies.add_return

    def second(cursor: Any, **kwargs: Any) -> None:
        with office.logins.admin.transaction() as other:
            store(other, **{**kwargs, "source": "cli"})
        store(cursor, **kwargs)

    monkeypatch.setattr(customer_anomalies, "add_return", second)
    assert office.give_back(row).status == 200
    with office.logins.admin.transaction() as cursor:
        cursor.execute("SELECT source FROM public.taskbot_customer_returns")
        assert cursor.fetchall() == [("cli",)]


@pytest.mark.parametrize("change", ["sale", "limit"])
def test_a_change_during_the_decision_ends_like_one_right_after_it(
    office: Office, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """The list is read before the decision is stored, in another transaction."""

    def arrive(customer: int) -> None:
        if change == "sale":
            office.shop.sale(month(2, 7), customer=customer)
        else:
            office.shop.limit(datetime.now(WIB), customer=customer)

    for customer in (CUSTOMER, OTHER):
        for back in (3, 2, 1):
            office.shop.limit(month(back), customer=customer)
    rows = office.rows()
    store = customer_anomalies.add_return
    with monkeypatch.context() as patched:

        def between(*args: Any, **kwargs: Any) -> None:
            arrive(CUSTOMER)
            store(*args, **kwargs)

        patched.setattr(customer_anomalies, "add_return", between)
        assert office.give_back(rows["0001"]).status == 200
    assert office.give_back(rows["0002"]).status == 200
    arrive(OTHER)
    assert office.rows() == {}
    # The same months follow for both. They are held back again on the same day.
    for ahead in (-1, -2, -3):
        for customer in (CUSTOMER, OTHER):
            office.shop.limit(month(ahead), customer=customer)
    held = []
    for ahead in range(1, 7):
        with office.logins.admin.transaction() as cursor:
            history = customer_anomalies.read_history(
                cursor, operator=1, business_day=month(-ahead, 1).date()
            )
        held.append(sorted(row.customer_number for row in history.customers))
    assert held == [[], [], [], *[[CUSTOMER, OTHER]] * 3]


def test_a_customer_who_moved_is_decided_under_the_new_operator(office: Office) -> None:
    other_list = LIST.replace("operator_01", "operator_02")
    for back in (3, 2, 1):
        office.shop.limit(month(back))
    old = office.rows()["0001"]
    office.shop.execute(
        'INSERT INTO public."OPERATOR_2" SELECT * FROM public."OPERATOR_1"'
    )
    with office.logins.admin.transaction() as cursor:
        cursor.execute('DELETE FROM public."OPERATOR_1"')
    refused = office.give_back(old)
    assert (refused.status, refused.json()["error"]["code"]) == (
        404,
        "review_not_found",
    )
    row = office.rows(other_list)["0001"]
    assert office.give_back(row, path=other_list).status == 200
    assert office.rows() == office.rows(other_list) == {}


def test_an_old_decision_sent_again_does_not_release_a_new_streak(
    office: Office,
) -> None:
    for back in (7, 6, 5):
        office.shop.limit(month(back))
    old = office.rows()["0001"]
    assert office.give_back(old).status == 200
    with office.logins.admin.transaction() as cursor:
        cursor.execute(
            "UPDATE public.taskbot_customer_returns SET returned_at = %s", (month(4),)
        )
    for back in (3, 2, 1):
        office.shop.limit(month(back))
    held = office.rows()["0001"]
    assert held["review_id"] != old["review_id"]
    again = office.give_back(old)
    assert (again.status, again.json()["counts_again_from"]) == (
        200,
        month(3, 1).date().isoformat(),
    )
    assert office.rows()["0001"] == held, "the new streak still waits for the owner"


def test_numbers_are_masked_and_stay_out_of_urls_and_logs(
    office: Office, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    outside, unusual = 1111110101000001, 12345678901234567
    for customer in (CUSTOMER, outside, unusual):
        for back in (3, 2, 1):
            office.shop.limit(month(back), customer=customer)
    changed = office.client.patch(
        "/v1/settings", headers={"If-Match": '"1"'}, data={"mask_nik": True}
    )
    assert changed.status == 200, changed.text()
    capfd.readouterr()  # The delivery above logs through the writer, not the API.
    caplog.set_level(logging.DEBUG)

    body = office.client.get(LIST).json()
    shown = [row["nik"] for row in body["rows"]]
    assert sorted(shown) == ["****", "111111****000001", "357305****000001"]
    for row in body["rows"]:
        assert office.give_back(row).status == 200
    logs = caplog.text + "".join(capfd.readouterr())
    for customer in (CUSTOMER, outside, unusual):
        assert str(customer) not in logs
        assert str(customer) not in str(body)
    assert not re.search(r"\d{16}", logs)


def test_pages_hold_the_oldest_streak_first(office: Office) -> None:
    for customer, backs in (
        (CUSTOMER, (3, 2, 1)),
        (OTHER, (5, 4, 3)),
        (THIRD, (4, 3, 2)),
    ):
        for back in backs:
            office.shop.limit(month(back), customer=customer)
    numbers = []
    for offset in range(4):
        body = office.client.get(f"{LIST}?limit=1&offset={offset}").json()
        assert body["total"] == 3
        numbers += [row["nik"][-1] for row in body["rows"]]
    assert numbers == ["2", "3", "1"]


def test_every_login_has_only_its_own_rights(office: Office) -> None:
    tables = (
        "taskbot_month_recording",
        "taskbot_customer_months",
        "taskbot_customer_returns",
        "taskbot_quota_receipts",
        "taskbot_quota_voids",
    )
    kinds = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE")

    def rights(login: str) -> dict[str, str]:
        with office.logins.admin.transaction() as cursor:
            found = {}
            for table in tables:
                cursor.execute(
                    "SELECT "
                    + ", ".join(
                        # A column grant counts as the right on its table.
                        f"has_any_column_privilege(%(login)s, 'public.{table}', '{kind}')"
                        if kind in {"SELECT", "INSERT", "UPDATE"}
                        else f"has_table_privilege(%(login)s, 'public.{table}', '{kind}')"
                        for kind in kinds
                    ),
                    {"login": login},
                )
                held = zip(kinds, cursor.fetchone(), strict=True)
                found[table] = "".join(kind[0] for kind, has in held if has)
            return found

    assert rights(office.roles["preview"]) == dict.fromkeys(tables, "S")
    # Every login can read when the recording began, which names no customer.
    assert rights(office.roles["api"]) == dict.fromkeys(tables, "") | {
        "taskbot_month_recording": "S",
        "taskbot_customer_returns": "SI",
    }
    writer = rights(office.roles["writer"])
    assert writer["taskbot_customer_months"] == "SIU"
    assert writer["taskbot_month_recording"] == "SI"
    assert writer["taskbot_customer_returns"] == ""
    # What every login may read holds two times and no customer number.
    with office.logins.admin.transaction() as cursor:
        cursor.execute(
            "SELECT relname, privilege_type FROM pg_catalog.pg_class, aclexplode(relacl) "
            "WHERE grantee = 0 AND relname = ANY(%s)",
            (list(tables),),
        )
        assert cursor.fetchall() == [("taskbot_month_recording", "SELECT")]
        cursor.execute(
            "SELECT attrelid::regclass::text FROM pg_catalog.pg_attribute, aclexplode(attacl) "
            "WHERE grantee = 0 AND attrelid = ANY(%s::regclass[])",
            ([f"public.{table}" for table in tables],),
        )
        assert cursor.fetchall() == []
        cursor.execute(
            "SELECT attname FROM pg_catalog.pg_attribute WHERE attnum > 0 "
            "AND attrelid = 'public.taskbot_month_recording'::regclass ORDER BY attnum"
        )
        assert cursor.fetchall() == [("operator_table",), ("started_at",)]
    # A void holds the customer's whole row before and after. The preview cannot see it.
    preview = office.logins.api.preview_database
    assert preview is not None
    for column, readable in (("event_id", True), ("before_row", False), ("nik", False)):
        with office.logins.admin.transaction() as cursor:
            cursor.execute(
                "SELECT has_column_privilege(%s, 'public.taskbot_quota_voids', %s, 'SELECT')",
                (preview.user, column),
            )
            assert cursor.fetchone()[0] is readable, column
    # The API login cannot choose when a decision was made.
    office.shop.limit(month(1))
    with (
        pytest.raises(psycopg2.errors.lookup("42501")),
        office.logins.api.database.transaction() as cursor,
    ):
        cursor.execute(
            "INSERT INTO public.taskbot_customer_returns "
            "(review_id, operator_table, first_month, source, returned_at) "
            "VALUES (%s, 'OPERATOR_1', '2027-01-01', 'api', '2020-01-01')",
            (UUID(int=1),),
        )


def test_a_history_that_cannot_be_read_gives_no_queue_and_the_list_says_why(
    office: Office,
) -> None:
    for back in (3, 2, 1):
        office.shop.limit(month(back))
    row = office.rows()["0001"]
    queue = "/v1/operators/operator_01/queue-preview"

    def change(statement: sql.Composable) -> None:
        with office.logins.admin.transaction() as cursor:
            cursor.execute(statement)

    def assert_refused() -> None:
        refused = office.give_back(row)
        assert refused.status == 503
        assert refused.json()["error"]["code"] == "month_history_unavailable"

    def assert_no_review(state: str) -> None:
        body = office.client.get(LIST).json()
        assert (body["recording"], body["total"], body["rows"]) == (state, 0, [])
        assert_refused()

    # The API login may not store decisions: the customer stays in the list.
    change(
        sql.SQL("REVOKE ALL ON public.taskbot_customer_returns FROM {}").format(
            sql.Identifier(office.roles["api"])
        )
    )
    assert_refused()
    assert office.rows().keys() == {"0001"}

    change(
        sql.SQL(
            "REVOKE SELECT (event_id) ON public.taskbot_quota_voids FROM {}"
        ).format(sql.Identifier(office.roles["preview"]))
    )
    assert_no_review("unreadable")
    # Showing the queue would offer a customer whom only the owner may return.
    response = office.client.get(queue)
    assert response.status == 503
    assert response.json()["error"]["code"] == "preview_unavailable"
    # Without three complete months nobody can wait, so the queue works as before.
    change(sql.SQL("UPDATE public.taskbot_month_recording SET started_at = now()"))
    assert_no_review("unreadable")
    assert "0001" in office.queue()

    change(
        sql.SQL(
            "DROP TABLE public.taskbot_customer_returns, "
            "public.taskbot_customer_months, public.taskbot_month_recording"
        )
    )
    assert_no_review("not_installed")
    assert "three months in a row" not in office.queue()["0001"]


def test_the_terminal_preview_says_whether_the_rule_works(
    office: Office, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for back in (3, 2, 1):
        office.shop.limit(month(back))
    preview = office.logins.api.preview_database
    assert preview is not None
    monkeypatch.setattr("sys.stdout.isatty", lambda: True, raising=False)
    arguments = [
        *("--host", preview.host, "--port", str(preview.port)),
        *("--database", preview.name, "--user", preview.user, "--operator", "1"),
    ]

    def lines() -> list[str]:
        assert customer_selection_preview.main(arguments) == 0
        return capsys.readouterr().out.splitlines()

    shown = lines()
    assert "Three-month rule: 1 customer waits for the owner." in shown
    assert any(
        line.startswith("Review") and "three months in a row" in line for line in shown
    )
    started = month(1, 10)
    with office.logins.admin.transaction() as cursor:
        cursor.execute(
            "UPDATE public.taskbot_month_recording SET started_at = %s", (started,)
        )
    assert (
        f"Three-month rule: recording since {started.date()}, so this operator has three "
        f"complete months on {month(-3, 1).date()} at the earliest. "
        "0 customers wait for the owner." in lines()
    )
    with office.logins.admin.transaction() as cursor:
        cursor.execute(
            "UPDATE public.taskbot_month_recording SET started_at = 'infinity'"
        )
    assert (
        "Three-month rule: recording is stopped for this operator. "
        "0 customers wait for the owner." in lines()
    )
    with office.logins.admin.transaction() as cursor:
        cursor.execute(
            sql.SQL("REVOKE SELECT ON public.taskbot_customer_months FROM {}").format(
                sql.Identifier(preview.user)
            )
        )
    assert (
        "Three-month rule: off. The preview login cannot read the monthly history. "
        "Once three complete months exist, there is no queue without it." in lines()
    )
    with office.logins.admin.transaction() as cursor:
        cursor.execute(
            "UPDATE public.taskbot_month_recording SET started_at = %s", (month(8),)
        )
    assert customer_selection_preview.main(arguments) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "taskbot_grant_month_history" in output.err
