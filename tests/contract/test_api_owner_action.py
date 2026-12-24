"""The owner confirms an action with a passphrase, over loopback HTTP (parity I2).

No real action exists yet: parity P10 and P11 add them. The two routes here are stand-ins
that use the same parts as those will, and the jobs they queue have no handler. Opt-in like
`test_maintenance_jobs_postgres.py`. The passphrase and every record are synthetic.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from functools import partial
from http.client import HTTPConnection
from time import monotonic
from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID, uuid4

import psycopg2
import psycopg2.errors
import pytest
from fastapi import APIRouter, Depends, Path, Response
from test_api_http import TOKEN, _Server
from test_deduplication_postgres import (
    Fixture,
    database,  # noqa: F401 - pytest fixture
)
from test_maintenance_jobs_postgres import apply, install

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.models import OwnerConfirmationIn, WibDay
from src.api.http.owner_action_routes import (
    OWNER_CHECK,
    ClientLabel,
    Owner,
    confirmation,
)
from src.api.http.recovery_routes import HideRecoveryAccess
from src.api.http.routes import Context, IdempotencyKey
from src.controllers import InvalidInputError, maintenance_jobs, owner_action
from src.controllers.maintenance_jobs import NewJob
from src.controllers.owner_action import Target
from src.database.app_store import maintenance_store
from src.database.app_store.connection import Cursor
from src.database.app_store.maintenance_store import Kind
from src.shared.owner_passphrase import VARIABLE, create

PASSPHRASE = "synthetic owner phrase"
WRONG = "synthetic wrong phrase"
VERIFIER = create(PASSPHRASE)
ENVIRON = {VARIABLE: VERIFIER}
CHALLENGES = "/v1/owner-actions/challenges"
EXPORT = "/v1/operators/operator_01/session-exports"
CAPTURE = "/v1/operators/operator_01/rekap-captures"
DAY = "2026-12-06"
ASK_EXPORT = {"action": "session_export", "operator_id": "operator_01"}
ASK_CAPTURE = {"action": "rekap_capture", "operator_id": "operator_01", "day": DAY}
MINUTES = timedelta(minutes=5)
# psycopg2 ships no type annotations.
DENIED: Any = psycopg2.errors.lookup("42501")  # type: ignore[no-untyped-call]  # psycopg2
RAISED: Any = psycopg2.errors.lookup("P0001")  # type: ignore[no-untyped-call]  # psycopg2

# --- Stand-ins for the routes of P10 and P11 ---------------------------------------------

stand_in = APIRouter(
    prefix="/v1", dependencies=[Depends(require_token)], responses=ERROR_RESPONSES
)
OperatorPath = Annotated[str, Path()]


class CaptureIn(OwnerConfirmationIn):
    day: WibDay = None
    search: str | None = None


def _check(_: Cursor) -> Mapping[str, object]:
    """What the action itself has to look at. These two have nothing."""
    return {}


@stand_in.post("/operators/{operator_id}/session-exports", responses=OWNER_CHECK)
def export(
    operator_id: OperatorPath,
    body: OwnerConfirmationIn,
    context: Context,
    owner: Owner,
    client: ClientLabel,
    key: IdempotencyKey,
    response: Response,
) -> dict[str, str]:
    job, created = owner.submit(
        context,
        Target("session_export", operator_id),
        confirmation(body),
        key=key,
        client=client,
        lifetime=MINUTES,
        check=_check,
    )
    response.status_code = 202 if created else 200
    return {"job_id": str(job.job_id), "status": job.state}


@stand_in.post("/operators/{operator_id}/rekap-captures", responses=OWNER_CHECK)
def capture(
    operator_id: OperatorPath,
    body: CaptureIn,
    context: Context,
    owner: Owner,
    client: ClientLabel,
    key: IdempotencyKey,
    response: Response,
) -> dict[str, str]:
    job, created = owner.submit(
        context,
        Target("rekap_capture", operator_id, body.day),
        confirmation(body),
        key=key,
        client=client,
        lifetime=MINUTES,
        check=_check,
        details={"search": body.search is not None},
    )
    response.status_code = 202 if created else 200
    return {"job_id": str(job.job_id), "status": job.state}


# --- One owner with one API process ------------------------------------------------------


@dataclass(frozen=True)
class Reply:
    status: int
    headers: Mapping[str, str]
    text: str

    def json(self) -> Any:
        return json.loads(self.text)


@dataclass(frozen=True)
class Desk:
    """One API process on the shared test database, and what the owner sends to it."""

    db: Fixture
    port: int

    def post(
        self,
        path: str,
        data: object,
        headers: Mapping[str, str] | None = None,
        *,
        raw: bytes | None = None,
    ) -> Reply:
        """One connection for each request, so any thread may send."""
        sent = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {TOKEN}",
            **(headers or {}),
        }
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=30)) as connection:
            body = json.dumps(data).encode() if raw is None else raw
            connection.request("POST", path, body, sent)
            answer = connection.getresponse()
            shown = {name.lower(): value for name, value in answer.getheaders()}
            return Reply(answer.status, shown, answer.read().decode("utf-8"))

    def ask(self, wanted: Mapping[str, object] = ASK_EXPORT) -> dict[str, Any]:
        response = self.post(CHALLENGES, wanted)
        assert response.status == 201, response.text
        shown: dict[str, Any] = response.json()
        return shown

    def confirm(
        self,
        challenge: Mapping[str, object],
        path: str = EXPORT,
        *,
        key: str = "request-1",
        client: str | None = "gui",
        **changed: Any,
    ) -> Reply:
        body = {
            "challenge_id": challenge["challenge_id"],
            "confirmation_text": challenge["confirmation_text"],
            "owner_passphrase": PASSPHRASE,
            **({"day": DAY} if path == CAPTURE else {}),
            **changed,
        }
        headers = {"Idempotency-Key": key}
        if client is not None:
            headers["X-TaskBot-Client"] = client
        return self.post(path, body, headers)

    def close(
        self,
        challenge: Mapping[str, object],
        key: str = "request-1",
        action: str = "session_export",
    ) -> Reply:
        """Ask what became of a request whose answer was lost."""
        path = f"{CHALLENGES}/{challenge['challenge_id']}/close"
        return self.post(path, {"action": action}, {"Idempotency-Key": key})

    def rows(self, statement: str, *values: object) -> list[Any]:
        with self.db.admin.transaction() as cursor:
            cursor.execute(statement, values)
            return cursor.fetchall()

    def outcomes(self) -> list[str]:
        found = self.rows(
            "SELECT outcome FROM taskbot_app.owner_action_attempt ORDER BY attempt_id"
        )
        return [outcome for (outcome,) in found]

    def jobs(self) -> int:
        found = self.rows("SELECT count(*) FROM taskbot_app.maintenance_job")
        return int(found[0][0])

    def end_jobs(self) -> None:
        with self.db.worker.transaction() as cursor:
            cursor.execute(
                "UPDATE taskbot_app.maintenance_job SET state = 'refused', "
                "result_code = 'example', finished_at = clock_timestamp() "
                "WHERE state = 'queued'"
            )

    def age(self, by: timedelta) -> None:
        """Let time pass for the stored attempts."""
        with self.db.admin.transaction() as cursor:
            cursor.execute(
                "UPDATE taskbot_app.owner_action_attempt "
                "SET attempted_at = attempted_at - %s",
                (by,),
            )

    def fail(self, times: int) -> None:
        for _ in range(times):
            refused = self.confirm(
                self.ask(), key=f"wrong-{uuid4()}", owner_passphrase=WRONG
            )
            assert code(refused) == (403, "wrong_passphrase")


@dataclass
class Building:
    """Starts API processes. Each one has its own memory, all share the database."""

    db: Fixture
    stack: ExitStack[bool | None] = field(default_factory=ExitStack)

    def start(self, environ: Mapping[str, str] = ENVIRON, **options: Any) -> Desk:
        server = _Server(self.db.api, environ=environ, **options)
        server.server.config.app.include_router(stand_in)  # type: ignore[union-attr]  # uvicorn types the app loosely
        self.stack.enter_context(server)
        return Desk(self.db, server.port)


def install_owner_actions(db: Fixture) -> None:
    """Migrations 011 and 012 and their rights, as the owner runs them."""
    install(db)
    apply(db, "012-owner-action.sql")
    with db.api.transaction() as cursor:
        cursor.execute("SELECT current_user")
        (api_role,) = cursor.fetchone()
    with db.admin.transaction() as cursor:
        cursor.execute("SELECT taskbot_app.grant_owner_action_access(%s)", (api_role,))


@pytest.fixture
def building(database: Fixture) -> Iterator[Building]:  # noqa: F811 - fixture
    install_owner_actions(database)
    started = Building(database)
    with started.stack:
        yield started


@pytest.fixture
def desk(building: Building) -> Desk:
    return building.start()


def code(response: Reply) -> tuple[int, str]:
    return response.status, response.json()["error"]["code"]


# --- From the question to the queued job -------------------------------------------------


def test_the_owner_confirms_and_one_job_is_queued(desk: Desk) -> None:
    before = datetime.now(UTC)
    asked = desk.post(CHALLENGES, ASK_CAPTURE)
    assert (asked.status, asked.headers["cache-control"]) == (201, "no-store")
    challenge = asked.json()
    assert challenge.keys() == {"challenge_id", "confirmation_text", "expires_at"}
    assert challenge["confirmation_text"] == "capture operator_01 2026-12-06"
    left = datetime.fromisoformat(challenge["expires_at"]) - before
    assert timedelta(seconds=119) < left < timedelta(seconds=125)
    assert desk.jobs() == 0

    done = desk.confirm(challenge, CAPTURE)

    assert (done.status, done.headers["cache-control"]) == (202, "no-store")
    stored = desk.rows(
        "SELECT job_id::text, kind, operator_id, client_label, confirmation, "
        "windows_account <> '' FROM taskbot_app.maintenance_job"
    )
    assert stored == [
        (
            done.json()["job_id"],
            "rekap_capture",
            "operator_01",
            "gui",
            "owner_passphrase",
            True,
        )
    ]
    audited = desk.rows(
        "SELECT action, operator_id, outcome, client_label, windows_account <> '', "
        "attempted_at > now() - interval '1 minute' FROM taskbot_app.owner_action_attempt"
    )
    assert audited == [("rekap_capture", "operator_01", "accepted", "gui", True, True)]


def test_an_export_has_no_day(desk: Desk) -> None:
    challenge = desk.ask()
    assert challenge["confirmation_text"] == "export operator_01"
    assert desk.confirm(challenge).status == 202


@pytest.mark.parametrize(
    "wanted",
    [
        {**ASK_EXPORT, "day": DAY},
        {**ASK_CAPTURE, "day": None},
        {"action": "rekap_capture", "operator_id": "operator_01"},
    ],
)
def test_only_a_capture_has_a_day(desk: Desk, wanted: Mapping[str, object]) -> None:
    refused = desk.post(CHALLENGES, wanted)
    assert code(refused) == (422, "invalid_day")


def test_an_unknown_operator_gets_no_challenge(desk: Desk) -> None:
    refused = desk.post(CHALLENGES, {**ASK_EXPORT, "operator_id": "operator_09"})
    assert code(refused) == (404, "operator_not_found")
    assert "operator_09" not in refused.text


# --- Every wrong confirmation uses up its challenge --------------------------------------


@pytest.mark.parametrize(
    ("changed", "outcome"),
    [
        ({"owner_passphrase": WRONG}, "wrong_passphrase"),
        ({"owner_passphrase": PASSPHRASE.upper()}, "wrong_passphrase"),
        ({"owner_passphrase": f"{PASSPHRASE} "}, "wrong_passphrase"),
        ({"confirmation_text": "export operator_02"}, "wrong_text"),
        ({"confirmation_text": "Export operator_01"}, "wrong_text"),
        ({"confirmation_text": ""}, "wrong_text"),
    ],
)
def test_a_wrong_confirmation_queues_nothing_and_cannot_be_corrected(
    desk: Desk, changed: Mapping[str, Any], outcome: str
) -> None:
    challenge = desk.ask()
    assert code(desk.confirm(challenge, **changed)) == (403, outcome)
    # The right answer comes too late: one challenge is one try.
    assert code(desk.confirm(challenge, key="request-2")) == (403, "challenge_reused")
    assert desk.jobs() == 0
    assert desk.outcomes() == [outcome, "challenge_reused"]
    assert desk.confirm(desk.ask(), key="request-3").status == 202


def test_an_accepted_challenge_starts_only_one_job(desk: Desk) -> None:
    challenge = desk.ask()
    first = desk.confirm(challenge)
    assert first.status == 202
    desk.end_jobs()
    assert code(desk.confirm(challenge, key="request-2")) == (403, "challenge_reused")
    assert desk.jobs() == 1


def test_a_challenge_lasts_two_minutes(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = monotonic()

    def wait(seconds: float) -> None:
        monkeypatch.setattr(owner_action, "monotonic", lambda: now + seconds)

    wait(0)
    early = desk.ask()
    wait(119.9)
    assert desk.confirm(early).status == 202
    desk.end_jobs()
    late = desk.ask()
    wait(119.9 + 120)
    refused = desk.confirm(late, key="request-2")
    assert code(refused) == (403, "challenge_expired")
    assert desk.outcomes() == ["accepted", "challenge_expired"]


@pytest.mark.parametrize(
    ("wanted", "path", "changed"),
    [
        (ASK_EXPORT, "/v1/operators/operator_02/session-exports", {}),
        (ASK_CAPTURE, CAPTURE, {"day": "2026-12-07"}),
        (ASK_CAPTURE, EXPORT, {}),
        (ASK_EXPORT, CAPTURE, {}),
    ],
)
def test_a_challenge_is_for_one_action_operator_and_day(
    desk: Desk,
    wanted: Mapping[str, object],
    path: str,
    changed: Mapping[str, Any],
) -> None:
    challenge = desk.ask(wanted)
    refused = desk.confirm(challenge, path, **changed)
    assert code(refused) == (403, "challenge_mismatch")
    own = CAPTURE if wanted is ASK_CAPTURE else EXPORT
    assert code(desk.confirm(challenge, own, key="request-2")) == (
        403,
        "challenge_reused",
    )
    assert desk.jobs() == 0


def test_the_job_is_for_what_the_owner_confirmed(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever the action's own check says, and also after midnight."""

    def confused(_: Cursor) -> Mapping[str, object]:
        return {"day": "2026-12-07", "operator_id": "operator_02", "pages": 3}

    class Tomorrow(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Any:
            return datetime.now(tz) + timedelta(days=1)

    monkeypatch.setitem(globals(), "_check", confused)
    challenge = desk.ask(ASK_CAPTURE)
    monkeypatch.setattr(owner_action, "datetime", Tomorrow)
    accepted = desk.confirm(challenge, CAPTURE)
    assert accepted.status == 202, accepted.text
    with desk.db.worker.transaction() as cursor:
        job = maintenance_store.get_job(cursor, UUID(accepted.json()["job_id"]))
    assert job is not None
    assert Target.of(job) == Target("rekap_capture", "operator_01", date(2026, 12, 6))
    assert job.operator_id == "operator_01"
    assert job.request["pages"] == 3
    assert desk.rows(
        "SELECT count(*) FROM taskbot_app.maintenance_job WHERE operator_id <> %s",
        "operator_01",
    ) == [(0,)]


def test_only_a_confirmed_job_has_a_target(desk: Desk) -> None:
    accepted = desk.confirm(desk.ask())
    with desk.db.worker.transaction() as cursor:
        job = maintenance_store.get_job(cursor, UUID(accepted.json()["job_id"]))
    assert job is not None
    assert Target.of(job) == Target("session_export", "operator_01")
    for broken in (
        replace(job, kind="report_sync"),
        replace(job, operator_id=None),
        replace(job, kind="rekap_capture"),
    ):
        with pytest.raises((ValueError, InvalidInputError)):
            Target.of(broken)


def test_a_new_challenge_replaces_the_open_one_of_the_same_action(desk: Desk) -> None:
    first, capture_challenge, second = desk.ask(), desk.ask(ASK_CAPTURE), desk.ask()
    assert code(desk.confirm(first)) == (403, "challenge_unknown")
    assert desk.confirm(second, key="request-2").status == 202
    # The other action kept its own challenge, but only one job may sign in to the shop.
    refused = desk.confirm(capture_challenge, CAPTURE, key="request-3")
    assert code(refused) == (409, "shop_login_busy")
    assert desk.outcomes() == ["challenge_unknown", "accepted"]


def test_an_invented_challenge_is_refused(desk: Desk) -> None:
    challenge = {**desk.ask(), "challenge_id": str(uuid4())}
    assert code(desk.confirm(challenge)) == (403, "challenge_unknown")
    assert desk.jobs() == 0


# --- The lock after wrong passphrases ----------------------------------------------------


def test_five_wrong_passphrases_lock_every_owner_action(desk: Desk) -> None:
    spare = desk.ask(ASK_CAPTURE)
    desk.fail(5)
    for wanted in (ASK_EXPORT, ASK_CAPTURE):
        refused = desk.post(CHALLENGES, wanted)
        assert code(refused) == (429, "owner_actions_locked")
        assert 890 < int(refused.headers["retry-after"]) <= 900
        assert refused.headers["cache-control"] == "no-store"
    # A challenge from before the lock does not help, not even with the right passphrase.
    refused = desk.confirm(spare, CAPTURE)
    assert code(refused) == (429, "owner_actions_locked")
    assert 890 < int(refused.headers["retry-after"]) <= 900
    assert desk.outcomes() == ["wrong_passphrase"] * 5 + ["locked"]
    assert desk.jobs() == 0


def test_the_lock_ends_and_leaves_five_new_tries(desk: Desk) -> None:
    desk.fail(5)
    desk.age(timedelta(minutes=14, seconds=50))
    refused = desk.post(CHALLENGES, ASK_EXPORT)
    assert code(refused) == (429, "owner_actions_locked")
    assert 1 <= int(refused.headers["retry-after"]) <= 10
    desk.age(timedelta(seconds=10))
    desk.fail(4)
    assert desk.confirm(desk.ask()).status == 202
    desk.end_jobs()
    # A right passphrase in between does not give the wrong ones back.
    desk.fail(1)
    assert code(desk.post(CHALLENGES, ASK_EXPORT)) == (429, "owner_actions_locked")


def test_the_lock_lasts_from_the_last_failure_whatever_comes_later(desk: Desk) -> None:
    desk.fail(1)
    desk.age(timedelta(minutes=14))
    spare = desk.ask(ASK_CAPTURE)
    desk.fail(4)
    refused = desk.post(CHALLENGES, ASK_EXPORT)
    assert 890 < int(refused.headers["retry-after"]) <= 900
    desk.age(timedelta(minutes=10))
    assert code(desk.confirm(spare, CAPTURE)) == (429, "owner_actions_locked")
    desk.age(timedelta(minutes=5))
    assert desk.confirm(desk.ask()).status == 202


def test_slow_failures_and_other_refusals_do_not_lock(desk: Desk) -> None:
    desk.fail(1)
    desk.age(timedelta(minutes=15))
    desk.fail(4)
    for _ in range(6):
        challenge = desk.ask()
        assert code(desk.confirm(challenge, confirmation_text="no")) == (
            403,
            "wrong_text",
        )
        assert code(desk.confirm(challenge)) == (403, "challenge_reused")
    assert desk.confirm(desk.ask()).status == 202


def test_the_lock_survives_a_restart_and_open_challenges_do_not(
    building: Building,
) -> None:
    first = building.start()
    old = first.ask()
    first.fail(4)
    old = first.ask()
    second = building.start()
    assert code(second.confirm(old)) == (403, "challenge_unknown")
    second.fail(1)
    third = building.start()
    assert code(third.post(CHALLENGES, ASK_EXPORT)) == (429, "owner_actions_locked")
    third.age(timedelta(minutes=15))
    assert third.confirm(third.ask()).status == 202


# --- Requests at the same time -----------------------------------------------------------


def together(*requests: Callable[[], Reply]) -> list[Reply]:
    gate = threading.Barrier(len(requests), timeout=15)

    def send(request: Callable[[], Reply]) -> Reply:
        gate.wait()
        return request()

    with ThreadPoolExecutor(len(requests)) as pool:
        return list(pool.map(send, requests))


def test_one_challenge_accepts_one_of_many_requests_at_once(desk: Desk) -> None:
    challenge = desk.ask()
    replies = together(
        *(partial(desk.confirm, challenge, key=f"request-{n}") for n in range(6))
    )
    accepted = [reply for reply in replies if reply.status == 202]
    assert len(accepted) == 1
    # The others found the job of the first one, or its used challenge.
    others = {code(reply) for reply in replies if reply.status != 202}
    assert others <= {(409, "shop_login_busy"), (403, "challenge_reused")}
    assert desk.jobs() == 1
    assert desk.outcomes().count("accepted") == 1


def test_a_wrong_and_a_right_answer_at_once_are_one_try(desk: Desk) -> None:
    for turn in range(4):
        challenge = desk.ask()
        wrong, right = together(
            partial(
                desk.confirm,
                challenge,
                key=f"wrong-answer-{turn}",
                owner_passphrase=WRONG,
            ),
            partial(desk.confirm, challenge, key=f"right-answer-{turn}"),
        )
        assert wrong.status in {403, 409}
        assert (right.status == 202) == (code(wrong)[1] != "wrong_passphrase")
        desk.end_jobs()


def test_the_same_request_twice_at_once_makes_one_job(desk: Desk) -> None:
    challenge = desk.ask()
    replies = together(*[partial(desk.confirm, challenge)] * 5)
    assert sorted(reply.status for reply in replies) == [200] * 4 + [202]
    assert len({reply.text for reply in replies}) == 1
    assert desk.outcomes() == ["accepted"]


def test_no_passphrase_is_checked_after_the_fifth_failure(building: Building) -> None:
    """Three API processes, each with its own challenges, send six tries at once."""
    desks = [building.start() for _ in range(3)]
    desks[0].fail(4)
    asked = [
        (each, each.ask(wanted), path)
        for each in desks
        for wanted, path in ((ASK_EXPORT, EXPORT), (ASK_CAPTURE, CAPTURE))
    ]
    replies = together(
        *(
            partial(
                each.confirm,
                challenge,
                path,
                key=f"request-{n}",
                owner_passphrase=WRONG,
            )
            for n, (each, challenge, path) in enumerate(asked)
        )
    )
    assert sorted(code(reply) for reply in replies) == [
        (403, "wrong_passphrase"),
        *[(429, "owner_actions_locked")] * 5,
    ]
    assert desks[0].outcomes() == ["wrong_passphrase"] * 5 + ["locked"] * 5


# --- The same request again --------------------------------------------------------------


def test_a_repeated_request_returns_its_job_and_checks_nothing(desk: Desk) -> None:
    challenge = desk.ask()
    first = desk.confirm(challenge)
    # The answer was lost. The GUI kept no passphrase, so the owner typed it again.
    for again in (
        desk.confirm(challenge),
        desk.confirm(challenge, owner_passphrase=WRONG),
    ):
        assert (again.status, again.text) == (200, first.text)
    assert desk.outcomes() == ["accepted"]
    for changed, path in (
        (desk.ask(), EXPORT),
        (challenge, "/v1/operators/operator_02/session-exports"),
    ):
        refused = desk.confirm(changed, path)
        assert code(refused) == (409, "idempotency_key_reused")
    assert desk.outcomes() == ["accepted"]


def test_the_other_choices_belong_to_the_request(desk: Desk) -> None:
    challenge = desk.ask(ASK_CAPTURE)
    first = desk.confirm(challenge, CAPTURE, search="9999000000000001")
    assert first.status == 202
    again = desk.confirm(challenge, CAPTURE, search="9999000000000001")
    assert (again.status, again.text) == (200, first.text)
    refused = desk.confirm(challenge, CAPTURE)
    assert code(refused) == (409, "idempotency_key_reused")


def test_the_key_works_again_after_a_refused_confirmation(desk: Desk) -> None:
    assert desk.confirm(desk.ask(), owner_passphrase=WRONG).status == 403
    assert desk.confirm(desk.ask()).status == 202


# --- After a lost answer -----------------------------------------------------------------


def test_closing_finds_the_job_of_a_lost_answer(building: Building) -> None:
    desk = building.start()
    challenge = desk.ask()
    accepted = desk.confirm(challenge).json()
    # Also after a restart, and with another key or action there is no such job.
    for each in (desk, building.start()):
        found = each.close(challenge)
        assert (found.status, found.json()) == (200, {"job_id": accepted["job_id"]})
        assert found.headers["cache-control"] == "no-store"
        for other in (
            each.close(challenge, key="request-2"),
            each.close(challenge, action="rekap_capture"),
        ):
            assert (other.status, other.json()) == (200, {"job_id": None})
    assert desk.jobs() == 1
    assert desk.outcomes() == ["accepted"]


def test_after_closing_a_late_request_starts_nothing(desk: Desk) -> None:
    challenge = desk.ask()
    assert desk.close(challenge).json() == {"job_id": None}
    # The first request was only slow. "Nothing was started" must stay true.
    assert code(desk.confirm(challenge)) == (403, "challenge_reused")
    assert desk.close(challenge).json() == {"job_id": None}
    assert desk.jobs() == 0


def test_closing_and_a_slow_request_at_once_agree(desk: Desk) -> None:
    for turn in range(8):
        challenge = desk.ask()
        key = f"request-{turn}"
        sent, closed = together(
            partial(desk.confirm, challenge, key=key),
            partial(desk.close, challenge, key),
        )
        assert closed.status == 200, closed.text
        started = sent.json()["job_id"] if sent.status == 202 else None
        assert closed.json()["job_id"] == started
        desk.end_jobs()


def test_closing_works_when_owner_actions_do_not(desk: Desk) -> None:
    """The lock, or an audit that is gone, must not hide whether something started."""
    challenge = desk.ask()
    accepted = desk.confirm(challenge).json()
    desk.end_jobs()
    desk.fail(5)
    assert desk.close(challenge).json() == {"job_id": accepted["job_id"]}
    with desk.db.admin.transaction() as cursor:
        cursor.execute("ALTER TABLE taskbot_app.owner_action_attempt RENAME TO moved")
    assert desk.close(challenge).json() == {"job_id": accepted["job_id"]}
    # Without the queue nobody can tell, so no answer may claim that nothing started.
    with desk.db.admin.transaction() as cursor:
        cursor.execute("ALTER TABLE taskbot_app.maintenance_job RENAME TO gone")
    for unknown in (desk.close(challenge), desk.confirm(challenge)):
        assert code(unknown) == (503, "maintenance_unavailable")
        assert "started" not in unknown.text


# --- Failures on the way -----------------------------------------------------------------


def test_a_failure_after_the_check_uses_up_the_challenge(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lost(*_: object, **__: object) -> None:
        raise psycopg2.OperationalError("synthetic: the connection was lost")

    challenge = desk.ask()
    with monkeypatch.context() as patch:
        patch.setattr(maintenance_store, "insert_job", lost)
        assert code(desk.confirm(challenge)) == (503, "database_unavailable")
    # The request was rolled back, but not the try: nobody can use the challenge again.
    assert desk.jobs() == 0
    assert desk.outcomes() == ["accepted"]
    assert code(desk.confirm(challenge)) == (403, "challenge_reused")
    assert desk.confirm(desk.ask()).status == 202


@pytest.mark.parametrize("passphrase", [PASSPHRASE, WRONG])
@pytest.mark.parametrize(
    "broken",
    [
        "REVOKE INSERT (outcome) ON taskbot_app.owner_action_attempt FROM {role}",
        "REVOKE EXECUTE ON FUNCTION taskbot_app.purge_owner_action_attempts() FROM {role}",
        "ALTER TABLE taskbot_app.owner_action_attempt RENAME TO moved",
        "ALTER TABLE taskbot_app.owner_action_attempt ADD CHECK (outcome = 'locked')",
    ],
)
def test_a_try_that_cannot_be_stored_says_nothing_about_the_passphrase(
    desk: Desk, broken: str, passphrase: str
) -> None:
    challenge = desk.ask()
    with desk.db.api.transaction() as cursor:
        cursor.execute("SELECT quote_ident(current_user)")
        (role,) = cursor.fetchone()
    with desk.db.admin.transaction() as cursor:
        cursor.execute(broken.format(role=role))
    refused = desk.confirm(challenge, owner_passphrase=passphrase)
    assert code(refused) == (503, "owner_actions_unavailable")
    assert "012" in refused.json()["error"]["message"]
    assert desk.jobs() == 0


def test_a_request_that_cannot_be_done_costs_no_try(desk: Desk) -> None:
    challenge = desk.ask()
    nobody = desk.confirm(challenge, "/v1/operators/operator_09/session-exports")
    assert code(nobody) == (404, "operator_not_found")
    assert desk.outcomes() == []
    assert desk.confirm(challenge).status == 202
    waiting = desk.ask(ASK_CAPTURE)
    busy = desk.confirm(waiting, CAPTURE, key="request-2")
    assert code(busy) == (409, "shop_login_busy")
    assert desk.outcomes() == ["accepted"]
    desk.end_jobs()
    assert desk.confirm(waiting, CAPTURE, key="request-2").status == 202


def test_a_job_past_its_time_does_not_block_the_next_one(desk: Desk) -> None:
    assert desk.confirm(desk.ask()).status == 202
    desk.rows(
        "UPDATE taskbot_app.maintenance_job SET queued_at = now() - interval '2 hours', "
        "expires_at = now() - interval '1 hour' RETURNING 1"
    )
    assert desk.confirm(desk.ask(ASK_CAPTURE), CAPTURE).status == 202
    states = desk.rows("SELECT kind, state FROM taskbot_app.maintenance_job")
    assert sorted(states) == [
        ("rekap_capture", "queued"),
        ("session_export", "expired"),
    ]


def test_a_shop_login_job_needs_the_owner(database: Fixture) -> None:  # noqa: F811
    """No route can queue one past `OwnerActions` by mistake."""
    kinds: tuple[Kind, ...] = ("session_export", "rekap_capture")
    for kind in kinds:
        with pytest.raises(ValueError, match="confirmation"):
            maintenance_jobs.submit(
                database.api,
                kind,
                "request-1",
                {},
                lambda _: NewJob(MINUTES, "operator_01"),
            )


# --- What never leaves the request -------------------------------------------------------

SENTINEL = "sentinel secret phrase"
SENTINEL_VERIFIER = create(SENTINEL)
SALT, HASH = SENTINEL_VERIFIER.split("$")[-2:]


def test_no_secret_reaches_an_answer_the_audit_or_a_log(
    building: Building, caplog: pytest.LogCaptureFixture, capfd: Any
) -> None:
    """Right and wrong answers, a missing table and a lock, logged as `api_server` does."""
    caplog.set_level(logging.DEBUG)
    desk = building.start({VARIABLE: SENTINEL_VERIFIER}, log_level="info")
    access = logging.getLogger("uvicorn.access")
    hide = HideRecoveryAccess()
    access.addFilter(hide)
    building.stack.callback(access.removeFilter, hide)
    typed = "sentinel typed text"
    replies = [
        desk.confirm(desk.ask(), key="request-1", owner_passphrase=SENTINEL),
        desk.confirm(desk.ask(), key="request-1", owner_passphrase=SENTINEL),
    ]
    assert [reply.status for reply in replies] == [202, 409]
    desk.end_jobs()
    challenge = desk.ask()
    replies += [
        desk.confirm(challenge, confirmation_text=typed, owner_passphrase=SENTINEL),
        desk.confirm(challenge, key="request-2", confirmation_text=typed),
        desk.confirm(desk.ask(), key="request-3", owner_passphrase=SENTINEL + "x"),
        desk.confirm(desk.ask(), key="request-4", owner_passphrase=SENTINEL * 47),
        desk.post(f"{EXPORT}?owner_passphrase={quote(SENTINEL)}", {}),
        desk.post("/v1/unknown", {"owner_passphrase": SENTINEL}),
    ]
    for n in range(4):
        challenge = desk.ask()
        replies.append(
            desk.confirm(
                challenge, key=f"wrong-{n}-x", owner_passphrase=f"{SENTINEL}{n}"
            )
        )
    replies.append(desk.post(CHALLENGES, ASK_EXPORT))
    with desk.db.admin.transaction() as cursor:
        cursor.execute("ALTER TABLE taskbot_app.owner_action_attempt RENAME TO moved")
    replies.append(desk.confirm(challenge, key="request-5", owner_passphrase=SENTINEL))
    assert {reply.status for reply in replies} == {202, 403, 404, 409, 422, 429, 503}

    stored = desk.rows(
        "SELECT to_jsonb(m)::text FROM taskbot_app.moved AS m UNION ALL "
        "SELECT to_jsonb(j)::text FROM taskbot_app.maintenance_job AS j"
    )
    assert len(stored) >= 8
    out, err = capfd.readouterr()
    shown = "\n".join(
        [
            *(f"{reply.headers} {reply.text}" for reply in replies),
            *(text for (text,) in stored),
            *(f"{record.getMessage()} {record.__dict__}" for record in caplog.records),
            caplog.text,
            out,
            err,
        ]
    )
    for form in (SENTINEL, quote(SENTINEL), typed, SALT, HASH, TOKEN):
        assert form not in shown
    assert "digest" in shown  # The stored rows are really in the text, and the log is.
    assert "/v1/unknown" in shown
    for spelled in (SENTINEL, f"{SENTINEL}0"):
        for algorithm in ("md5", "sha1", "sha256", "sha512"):
            assert hashlib.new(algorithm, spelled.encode()).hexdigest() not in shown


@pytest.mark.parametrize(
    "changed",
    [
        {"owner_passphrase": None},
        {"owner_passphrase": 990000000123},
        {"owner_passphrase": ["sentinel secret phrase"]},
        {"owner_passphrase": {"sentinel secret phrase": "sentinel secret phrase"}},
        {"owner_passphrase": "sentinel secret phrase" * 47},
        {"confirmation_text": {"sentinel secret phrase": 1}},
        {"confirmation_text": "sentinel secret phrase" * 10},
        {"challenge_id": "sentinel secret phrase"},
        {"sentinel secret phrase": "sentinel secret phrase"},
        {"day": "sentinel secret phrase"},
    ],
)
def test_an_invalid_body_is_not_sent_back(desk: Desk, changed: dict[str, Any]) -> None:
    challenge = desk.ask()
    for path in (EXPORT, CHALLENGES):
        body = {
            "challenge_id": challenge["challenge_id"],
            "confirmation_text": challenge["confirmation_text"],
            "owner_passphrase": PASSPHRASE,
            **changed,
        }
        refused = desk.post(path, body, {"Idempotency-Key": "request-1"})
        assert code(refused) == (422, "invalid_request")
        assert refused.headers["cache-control"] == "no-store"
        for private in ("sentinel", "990000000123", PASSPHRASE):
            assert private not in refused.text
    # Nothing was checked, so the challenge is still good.
    assert desk.outcomes() == []
    assert desk.confirm(challenge).status == 202


@pytest.mark.parametrize(
    "raw",
    [
        b'{"owner_passphrase": "sentinel secret phrase"',
        b"sentinel secret phrase",
        b'"sentinel secret phrase"',
        b'{"owner_passphrase": "sentinel \xff phrase"}',
        b"[" * 100_000,
        b'{"owner_passphrase": "' + b"sentinel" * 200_000 + b'"}',
    ],
    ids=["cut", "words", "string", "bytes", "nested", "huge"],
)
def test_a_body_that_is_no_json_object_is_not_sent_back(desk: Desk, raw: bytes) -> None:
    refused = desk.post(EXPORT, None, {"Idempotency-Key": "request-1"}, raw=raw)
    assert refused.status in {400, 413, 422}, refused.text
    assert refused.headers["cache-control"] == "no-store"
    assert "sentinel" not in refused.text
    assert desk.outcomes() == []


@pytest.mark.parametrize("name", ["owner_passphrase", "confirmation_text"])
def test_text_that_is_no_unicode_is_refused_without_an_error_report(
    desk: Desk, name: str
) -> None:
    refused = desk.confirm(desk.ask(), **{name: "\ud800 sentinel secret phrase"})
    assert refused.status in {403, 422}, refused.text
    assert "sentinel" not in refused.text
    assert desk.jobs() == 0


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("gui", "gui"),
        ("cli", "cli"),
        ("api", "api"),
        (None, "api"),
        ("", "api"),
        ("GUI", "api"),
        ("sentinel; DROP TABLE x", "api"),
        ("g" * 5000, "api"),
    ],
)
def test_the_audit_keeps_only_known_client_names(
    desk: Desk, sent: str | None, stored: str
) -> None:
    assert desk.confirm(desk.ask(), client=sent).status == 202
    found = desk.rows(
        "SELECT a.client_label, j.client_label FROM taskbot_app.owner_action_attempt a, "
        "taskbot_app.maintenance_job j"
    )
    assert found == [(stored, stored)]


def test_the_owner_routes_need_the_token(desk: Desk) -> None:
    for authorization in ("", "Bearer wrong", f"Bearer {PASSPHRASE}"):
        for path in (CHALLENGES, f"{CHALLENGES}/{uuid4()}/close", EXPORT):
            refused = desk.post(path, {}, {"Authorization": authorization})
            assert code(refused) == (401, "unauthorized")
    assert desk.outcomes() == []


# --- Migration 012 -----------------------------------------------------------------------


def _catalog(db: Fixture) -> list[Any]:
    """Every table, column, index, function and grant of the schema."""
    with db.admin.transaction() as cursor:
        cursor.execute(
            """
            SELECT 'relation', c.oid::regclass::text, c.relkind::text, c.relacl::text
            FROM pg_class c WHERE c.relnamespace = 'taskbot_app'::regnamespace
            UNION ALL
            SELECT 'column', a.attrelid::regclass::text, a.attname::text, a.attacl::text
            FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
            WHERE c.relnamespace = 'taskbot_app'::regnamespace AND a.attnum > 0
            UNION ALL
            SELECT 'function', p.oid::regprocedure::text, md5(p.prosrc), p.proacl::text
            FROM pg_proc p WHERE p.pronamespace = 'taskbot_app'::regnamespace
            ORDER BY 1, 2, 3
            """
        )
        return cursor.fetchall()


def test_the_migration_can_be_undone_and_applied_again(
    database: Fixture,  # noqa: F811 - fixture
) -> None:
    install(database)
    before = _catalog(database)
    apply(database, "012-owner-action.sql")
    added = _catalog(database)
    assert {row[1] for row in added} - {row[1] for row in before} >= {
        "taskbot_app.owner_action_attempt",
        "taskbot_app.purge_owner_action_attempts()",
        "taskbot_app.grant_owner_action_access(name)",
    }
    apply(database, "012-owner-action.undo.sql")
    assert _catalog(database) == before
    apply(database, "012-owner-action.sql")
    assert _catalog(database) == added


@pytest.mark.parametrize("missing", ["migration", "grant"])
def test_without_the_migration_or_its_grant_nothing_starts(
    database: Fixture,  # noqa: F811 - fixture
    missing: str,
) -> None:
    install(database)
    if missing == "grant":
        apply(database, "012-owner-action.sql")
    started = Building(database)
    with started.stack:
        refused = started.start().post(CHALLENGES, ASK_EXPORT)
    assert code(refused) == (503, "owner_actions_unavailable")
    assert "012" in refused.json()["error"]["message"]


@pytest.mark.parametrize(
    ("login", "statement"),
    [
        ("api", "UPDATE taskbot_app.owner_action_attempt SET outcome = 'accepted'"),
        ("api", "DELETE FROM taskbot_app.owner_action_attempt"),
        ("api", "TRUNCATE taskbot_app.owner_action_attempt"),
        (
            "api",
            (
                "INSERT INTO taskbot_app.owner_action_attempt (attempted_at, action, "
                "operator_id, outcome, client_label, windows_account) VALUES "
                "('2020-01-01', 'session_export', 'x', 'accepted', 'gui', 'x')"
            ),
        ),
        ("api", "SELECT taskbot_app.grant_owner_action_access(current_user)"),
        ("worker", "SELECT * FROM taskbot_app.owner_action_attempt"),
        ("worker", "SELECT taskbot_app.purge_owner_action_attempts()"),
    ],
)
def test_no_login_can_change_the_audit(desk: Desk, login: str, statement: str) -> None:
    desk.fail(1)
    source: Any = desk.db.api if login == "api" else desk.db.worker
    with (
        pytest.raises(DENIED),
        source.transaction() as cursor,
    ):
        cursor.execute(statement)
    assert desk.outcomes() == ["wrong_passphrase"]


def test_the_grant_refuses_the_owner_of_the_schema(desk: Desk) -> None:
    for role in ("current_user", "NULL"):
        with (
            pytest.raises(RAISED),
            desk.db.admin.transaction() as cursor,
        ):
            cursor.execute(f"SELECT taskbot_app.grant_owner_action_access({role})")


def test_the_audit_forgets_attempts_after_ninety_days(desk: Desk) -> None:
    desk.fail(1)
    desk.age(timedelta(days=1))
    assert desk.confirm(desk.ask(), confirmation_text="no").status == 403
    desk.age(timedelta(days=89, seconds=5))
    desk.fail(1)
    assert desk.outcomes() == ["wrong_text", "wrong_passphrase"]
