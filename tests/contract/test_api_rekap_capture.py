"""The Rekap capture over loopback HTTP, with the real logins (parity P11).

Opt-in like `test_api_session_export.py`. No worker runs here, so nothing signs in anywhere:
`test_rekap_capture_worker_postgres.py` has that part. The worker's side of the private way
for a searched number is the real one, in this process. The passphrase, the account and
every number are synthetic.
"""

from __future__ import annotations

import ast
import logging
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from test_api_http import TOKEN
from test_api_owner_action import (
    ASK_EXPORT,
    ENVIRON,
    PASSPHRASE,
    WRONG,
    Building,
    Desk,
    Reply,
    building,  # noqa: F401 - fixture
    code,
)
from test_deduplication_postgres import database  # noqa: F401 - pytest fixture

from src.api.http.models import RekapCaptureResult
from src.controllers import (
    maintenance_jobs,
    operators,
    rekap_capture_job,
    session_export_job,
    shop_login_jobs,
)
from src.controllers.rekap_search_channel import SearchNumbers, channel_address
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.shared.credential_cipher import CredentialCipher, generate_key

WIB = timezone(timedelta(hours=7))
ON = {**ENVIRON, rekap_capture_job.SWITCH: "1"}
OPERATOR = "operator_01"
CAPTURE = f"/v1/operators/{OPERATOR}/rekap-captures"
EXPORT = f"/v1/operators/{OPERATOR}/session-exports"
ACCOUNT = {"email": "first.operator@example.invalid", "pin": "fixture-pin-1"}
NUMBER, OTHER_NUMBER = "9900000000000001", "9900000000000002"


@dataclass(frozen=True)
class Shop:
    """The owner at one API process, and the worker's memory for a searched number."""

    desk: Desk
    numbers: SearchNumbers
    today: str

    def ask(
        self, day: str | None = None, operator_id: str = OPERATOR
    ) -> dict[str, Any]:
        return self.desk.ask(
            {
                "action": "rekap_capture",
                "operator_id": operator_id,
                "day": day or self.today,
            }
        )

    def send(self, challenge: dict[str, Any], **changed: Any) -> Reply:
        """The confirmed request. `key` and `path` are not part of the body."""
        key, path = changed.pop("key", "request-1"), changed.pop("path", CAPTURE)
        return self.desk.confirm(
            challenge, path, key=key, **{"day": self.today, **changed}
        )

    def read(self, job_id: str) -> Reply:
        with closing(HTTPConnection("127.0.0.1", self.desk.port, timeout=30)) as sent:
            sent.request(
                "GET",
                f"/v1/rekap-captures/jobs/{job_id}",
                headers={"Authorization": f"Bearer {TOKEN}"},
            )
            answer = sent.getresponse()
            shown = {name.lower(): value for name, value in answer.getheaders()}
            return Reply(answer.status, shown, answer.read().decode("utf-8"))


@pytest.fixture
def shop(building: Building) -> Iterator[Shop]:  # noqa: F811 - fixture
    db = building.db
    location = JournalLocation(
        db.journal, db.config.host, db.config.port, db.config.name
    )
    api = replace(db.api, cipher=CredentialCipher(generate_key()))
    operators.set_credentials(api, OPERATOR, **ACCOUNT)
    building.db = replace(db, api=replace(db.api, recovery_journals=location))
    numbers = SearchNumbers(rekap_capture_job.LIFETIME)
    with numbers.receiving(channel_address(location)):
        yield Shop(building.start(ON), numbers, datetime.now(WIB).date().isoformat())


def test_the_owner_confirms_a_capture_and_one_job_is_queued(shop: Shop) -> None:
    challenge = shop.ask()

    first = shop.send(challenge)
    again = shop.send(challenge)

    assert (first.status, first.headers["cache-control"]) == (202, "no-store")
    job = first.json()
    lifetime = datetime.fromisoformat(job["expires_at"]) - datetime.fromisoformat(
        job["queued_at"]
    )
    assert timedelta(minutes=4) < lifetime < timedelta(minutes=5, seconds=1)
    assert {**job, "job_id": "", "queued_at": "", "expires_at": ""} == {
        "job_id": "",
        "operator_id": OPERATOR,
        "day": shop.today,
        "search": False,
        "state": "queued",
        "result_code": None,
        "counts": None,
        "leak_hits": None,
        "capture_name": None,
        "queued_at": "",
        "expires_at": "",
        "started_at": None,
        "finished_at": None,
    }
    assert (again.status, again.json()) == (200, job)
    assert shop.desk.jobs() == 1
    shown = shop.read(job["job_id"])
    assert (shown.status, shown.json()) == (200, job)
    assert shown.headers["cache-control"] == "no-store"
    assert shop.numbers.take(UUID(job["job_id"])) is None


def test_a_searched_number_is_only_in_the_workers_memory(
    shop: Shop, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    sent = shop.send(shop.ask(), search=NUMBER)

    assert (sent.status, sent.json()["search"]) == (202, True)
    ((stored,),) = shop.desk.rows(
        "SELECT (SELECT string_agg(to_jsonb(j)::text, ' ') "
        "FROM taskbot_app.maintenance_job AS j) || (SELECT string_agg("
        "to_jsonb(a)::text, ' ') FROM taskbot_app.owner_action_attempt AS a)"
    )
    assert '"search": true' in stored
    for text in (sent.text, stored, caplog.text, shop.read(sent.json()["job_id"]).text):
        assert NUMBER not in text and PASSPHRASE not in text
    assert shop.numbers.take(UUID(sent.json()["job_id"])) == NUMBER


def test_a_repeated_request_never_changes_the_search(shop: Shop) -> None:
    """Nothing of the number is stored, so another one cannot be told apart. It is not used."""
    challenge = shop.ask()
    first = shop.send(challenge, search=NUMBER)

    again = shop.send(challenge, search=OTHER_NUMBER)
    without = shop.send(challenge)

    assert (again.status, again.json()) == (200, first.json())
    assert code(without) == (409, "idempotency_key_reused")
    job_id = UUID(first.json()["job_id"])
    assert shop.numbers.take(job_id) == NUMBER
    # And when the worker has already taken it, a repeated request brings none back.
    assert shop.send(challenge, search=OTHER_NUMBER).status == 200
    assert shop.numbers.take(job_id) is None


def test_a_capture_without_a_search_does_not_become_one(shop: Shop) -> None:
    challenge = shop.ask()
    first = shop.send(challenge)

    assert code(shop.send(challenge, search=NUMBER)) == (409, "idempotency_key_reused")
    assert shop.numbers.take(UUID(first.json()["job_id"])) is None


@pytest.mark.parametrize("location", ["no worker", "no place"])
def test_a_search_without_a_worker_is_refused_and_costs_no_try(
    building: Building,  # noqa: F811 - fixture
    shop: Shop,
    location: str,
) -> None:
    db = building.db
    assert db.api.recovery_journals is not None
    other = replace(db.api.recovery_journals, database="nobody")
    building.db = replace(
        db,
        api=replace(
            db.api, recovery_journals=other if location == "no worker" else None
        ),
    )
    alone = replace(shop, desk=building.start(ON))
    challenge = alone.ask()

    refused = alone.send(challenge, search=NUMBER)

    assert code(refused) == (503, "rekap_search_unavailable")
    assert NUMBER not in refused.text
    assert alone.desk.outcomes() == [] and alone.desk.jobs() == 0
    # The same confirmation still starts a capture without a search.
    assert alone.send(challenge, key="without-search").status == 202


def test_a_worker_that_stops_at_the_last_moment_leaves_no_job(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It answers the question, and is gone when the number comes."""
    monkeypatch.setattr(SearchNumbers, "_keep", lambda *_: False)

    refused = shop.send(shop.ask(), search=NUMBER)

    assert code(refused) == (503, "rekap_search_unavailable")
    assert shop.desk.outcomes() == ["accepted"] and shop.desk.jobs() == 0
    monkeypatch.undo()
    assert shop.send(shop.ask(), search=NUMBER, key="request-2").status == 202


def test_the_worker_has_the_number_before_it_can_see_the_job(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []
    keep = SearchNumbers._keep

    def watched(numbers: SearchNumbers, message: bytes) -> bool:
        seen.append(shop.desk.jobs())
        return keep(numbers, message)

    monkeypatch.setattr(SearchNumbers, "_keep", watched)

    assert shop.send(shop.ask(), search=NUMBER).status == 202

    assert seen == [0]


def test_another_api_process_finds_the_job_and_the_worker_keeps_the_number(
    building: Building,  # noqa: F811 - fixture
    shop: Shop,
) -> None:
    """The API restarts after its answer got lost."""
    challenge = shop.ask()
    job = shop.send(challenge, search=NUMBER, key="answer-lost").json()

    after = replace(shop, desk=building.start(ON))
    found = after.desk.close(challenge, "answer-lost", "rekap_capture")

    assert found.json() == {"job_id": job["job_id"]}
    assert after.read(job["job_id"]).json() == job
    assert code(after.send(challenge, search=OTHER_NUMBER, key="request-2")) == (
        409,
        "shop_login_busy",
    )
    assert shop.numbers.take(UUID(job["job_id"])) == NUMBER


def test_a_wrong_answer_of_the_owner_sends_no_number(shop: Shop) -> None:
    refused = shop.send(shop.ask(), search=NUMBER, owner_passphrase=WRONG)

    assert code(refused) == (403, "wrong_passphrase")
    assert NUMBER not in repr(vars(shop.numbers))
    assert shop.desk.jobs() == 0


@pytest.mark.parametrize(
    "search",
    ["", "990000000000001", "99000000000000011", "990000000000000a", " " + NUMBER, 5],
)
def test_an_invalid_number_is_refused_and_not_sent_back(
    shop: Shop, search: object
) -> None:
    refused = shop.send(shop.ask(), search=search)

    assert code(refused) == (422, "invalid_request")
    assert refused.json()["error"]["items"][0]["field"] == "search"
    assert str(search) not in refused.text or search in ("", 5)
    assert shop.desk.outcomes() == []


# --- The day -----------------------------------------------------------------------------


def days(count: int) -> str:
    return (datetime.now(WIB).date() + timedelta(days=count)).isoformat()


@pytest.mark.parametrize("count", [0, -1, -31])
def test_a_day_of_the_last_month_can_be_captured(shop: Shop, count: int) -> None:
    job = shop.send(shop.ask(days(count)), day=days(count))

    assert (job.status, job.json()["day"]) == (202, days(count))


@pytest.mark.parametrize("count", [1, -32])
def test_another_day_is_refused_and_costs_no_try(shop: Shop, count: int) -> None:
    refused = shop.send(shop.ask(days(count)), day=days(count))

    assert code(refused) == (422, "invalid_day")
    assert shop.desk.outcomes() == [] and shop.desk.jobs() == 0


def test_the_day_is_the_one_in_wib_and_stays_the_confirmed_one(
    shop: Shop, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One minute before midnight in Jakarta it is still yesterday in UTC, and today there."""
    late = datetime(2026, 12, 24, 23, 59, tzinfo=WIB)
    moment = [late]
    clock = type(
        "clock", (), {"now": staticmethod(lambda zone: moment[0].astimezone(zone))}
    )
    monkeypatch.setattr(rekap_capture_job, "datetime", clock)
    challenge = shop.ask("2026-12-24")
    moment[0] = datetime(2026, 12, 24, 0, 1, tzinfo=WIB)  # Still December 23 in UTC.
    first = shop.send(challenge, day="2026-12-24")
    assert first.status == 202

    # A month later the day is out of range, but the same request is still the same.
    moment[0] = late + timedelta(days=60)
    again = shop.send(challenge, day="2026-12-24")

    assert (again.status, again.json()) == (200, first.json())
    assert again.json()["day"] == "2026-12-24"


def test_a_capture_needs_its_day_and_exactly_the_confirmed_one(shop: Shop) -> None:
    challenge = shop.ask(days(-1))
    assert code(shop.send(challenge, day=None)) == (422, "invalid_day")
    assert code(shop.send(challenge, day="24-12-2026")) == (422, "invalid_request")

    other = shop.send(challenge, day=days(0))

    assert code(other) == (403, "challenge_mismatch")
    assert shop.desk.jobs() == 0


# --- What cannot start -------------------------------------------------------------------


def inactive(shop: Shop) -> None:
    operators.update_operator(shop.desk.db.api, OPERATOR, active=False)


def without_credentials(shop: Shop) -> None:
    with shop.desk.db.admin.transaction() as cursor:
        cursor.execute("DELETE FROM taskbot_app.operator_credential")


def with_a_run(shop: Shop) -> None:
    with shop.desk.db.admin.transaction() as cursor:
        cursor.execute(
            "INSERT INTO taskbot_app.run (run_id, operator_id, source, status, "
            "idempotency_key, request_digest) VALUES (gen_random_uuid(), "
            "'operator_01', 'database_queue', 'running', 'another-run', '\\x00')"
        )


def with_an_export(shop: Shop) -> None:
    assert (
        shop.desk.confirm(shop.desk.ask(ASK_EXPORT), EXPORT, key="export-1").status
        == 202
    )


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (inactive, "operator_inactive"),
        (without_credentials, "operator_without_credentials"),
        (with_a_run, "operator_busy"),
        (with_an_export, "shop_login_busy"),
    ],
)
def test_a_capture_that_cannot_start_costs_no_try_and_sends_no_number(
    shop: Shop, change: Callable[[Shop], None], problem: str
) -> None:
    challenge = shop.ask()
    change(shop)
    tried = shop.desk.outcomes()

    refused = shop.send(challenge, search=NUMBER)

    assert code(refused) == (409, problem)
    assert shop.desk.outcomes() == tried
    captures = "SELECT 1 FROM taskbot_app.maintenance_job WHERE kind = 'rekap_capture'"
    assert shop.desk.rows(captures) == []
    assert NUMBER not in repr(vars(shop.numbers))


def test_a_confirmation_for_an_export_starts_no_capture_and_the_other_way_round(
    building: Building,  # noqa: F811 - fixture
    shop: Shop,
) -> None:
    both = replace(shop, desk=building.start({**ON, session_export_job.SWITCH: "1"}))

    capture = both.send(both.desk.ask(ASK_EXPORT), search=NUMBER)
    export = both.desk.confirm(both.ask(), EXPORT, key="export-1")

    assert code(capture) == code(export) == (403, "challenge_mismatch")
    assert shop.desk.jobs() == 0


def test_a_job_of_another_kind_is_not_shown(shop: Shop) -> None:
    with_an_export(shop)
    ((job_id,),) = shop.desk.rows(
        "SELECT job_id::text FROM taskbot_app.maintenance_job"
    )

    for unknown in (job_id, str(UUID(int=0))):
        assert code(shop.read(unknown)) == (404, "maintenance_job_not_found")


def test_an_unknown_field_is_named_but_not_its_value(shop: Shop) -> None:
    refused = shop.send(shop.ask(), folder=NUMBER)

    assert code(refused) == (422, "invalid_request")
    assert NUMBER not in refused.text and "folder" not in refused.text


# --- How a job ended ---------------------------------------------------------------------

COUNTS = {
    "pages": 9,
    "requests": 14,
    "blocked_non_get": 2,
    "incomplete": 0,
    "stopped_reason": "none",
    "click_failure_detail": None,
    "search_rows": 1,
}


@pytest.mark.parametrize(
    ("state", "result_code", "leaks"),
    [
        ("succeeded", "completed", {}),
        ("failed", "leak_refused", {"private_values": 2}),
        ("refused", "search_lost", None),
    ],
)
def test_an_ended_job_shows_its_counts_and_its_folder_only_when_there_is_one(
    shop: Shop, state: Any, result_code: str, leaks: dict[str, int] | None
) -> None:
    from src.database.app_store import maintenance_store

    job_id = shop.send(shop.ask(), search=NUMBER).json()["job_id"]
    with shop.desk.db.worker.transaction() as cursor:
        job = maintenance_store.claim(cursor, ["rekap_capture"])
        assert job is not None and job.started_at is not None
        result = {} if leaks is None else {"counts": COUNTS, "leak_hits": leaks}
        maintenance_store.finish(cursor, job.job_id, state, result_code, result)

    shown = shop.read(job_id).json()

    assert (shown["state"], shown["result_code"]) == (state, result_code)
    assert shown["counts"] == (
        None if leaks is None else {**COUNTS, "incomplete": False}
    )
    assert shown["leak_hits"] == (leaks or None)
    name = job.started_at.astimezone(WIB).strftime("%Y%m%d_%H%M%S_%f")
    assert shown["capture_name"] == (name if state == "succeeded" else None)


def test_every_code_of_the_worker_is_in_the_contract() -> None:
    allowed = set(get_args(RekapCaptureResult.__value__))
    used: set[str] = set(rekap_capture_job._NOTHING_STARTED.values())
    used |= set(rekap_capture_job._FAILURES.values())
    used |= {rekap_capture_job.COMPLETED, rekap_capture_job.INCOMPLETE}
    for module in (rekap_capture_job, shop_login_jobs, maintenance_jobs):
        tree = ast.parse(Path(str(module.__file__)).read_text(encoding="utf-8"))
        for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
            name: Any = call.func
            if getattr(name, "id", "") in {"Refused", "Ended"}:
                used |= {
                    str(argument.value)
                    for argument in call.args
                    if isinstance(argument, ast.Constant)
                }
    assert used - {"failed", "interrupted"} <= allowed
    assert len(used) > 14


def test_the_key_works_again_after_a_refused_confirmation(shop: Shop) -> None:
    assert shop.send(shop.ask(), search=NUMBER, owner_passphrase=WRONG).status == 403

    sent = shop.send(shop.ask(), search=OTHER_NUMBER)

    assert sent.status == 202
    assert shop.numbers.take(UUID(sent.json()["job_id"])) == OTHER_NUMBER


def test_an_operator_is_named_exactly(shop: Shop) -> None:
    refused = shop.send(
        shop.ask(operator_id="OPERATOR_01"),
        path="/v1/operators/OPERATOR_01/rekap-captures",
        key=str(uuid4()),
    )

    assert code(refused) == (404, "operator_not_found")
