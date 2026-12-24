"""The session export over loopback HTTP, with the real logins (parity P10).

Opt-in like `test_api_owner_action.py`, whose owner and API process this uses. No worker
runs here, so nothing signs in anywhere: `test_session_export_worker_postgres.py` has that
part. The passphrase, the account and every record are synthetic.
"""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.client import HTTPConnection
from pathlib import Path
from typing import Any, get_args
from uuid import UUID, uuid4

import pytest
from test_api_http import TOKEN
from test_api_owner_action import (
    ASK_CAPTURE,
    CAPTURE,
    ENVIRON,
    WRONG,
    Building,
    Desk,
    Reply,
    building,  # noqa: F401 - fixture
    code,
)
from test_deduplication_postgres import database  # noqa: F401 - pytest fixture

from src.api.http.models import SessionExportResult
from src.controllers import (
    maintenance_jobs,
    operators,
    session_export_job,
    shop_login_jobs,
)
from src.controllers.session_export_files import COUNTS, FILES, SessionExports
from src.shared.credential_cipher import CredentialCipher, generate_key

ON = {**ENVIRON, session_export_job.SWITCH: "1"}
SECRET = "sentinel-session-secret"
OPERATOR = "operator_01"
ACCOUNT = {"email": "first.operator@example.invalid", "pin": "fixture-pin-1"}


@pytest.fixture
def desk(building: Building) -> Iterator[Desk]:  # noqa: F811 - fixture
    api = replace(building.db.api, cipher=CredentialCipher(generate_key()))
    operators.set_credentials(api, OPERATOR, **ACCOUNT)
    yield building.start(ON)


def request(desk: Desk, method: str, path: str) -> Reply:
    with closing(HTTPConnection("127.0.0.1", desk.port, timeout=30)) as connection:
        connection.request(method, path, headers={"Authorization": f"Bearer {TOKEN}"})
        answer = connection.getresponse()
        shown = {name.lower(): value for name, value in answer.getheaders()}
        return Reply(answer.status, shown, answer.read().decode("utf-8"))


def make(operator_id: str = OPERATOR, age: timedelta = timedelta()) -> Path:
    exports, made = SessionExports.local(), datetime.now(UTC) - age
    with exports.draft(operator_id, made) as draft:
        (draft.folder / "x" / "profile").mkdir(parents=True)
        for name in ("profile/Cookies", *FILES):
            (draft.folder / "x" / name).write_text(SECRET)
        exports.record(operator_id, made, dict.fromkeys(COUNTS, 7))
        draft.publish()
    return draft.folder


def test_the_owner_confirms_an_export_and_one_job_is_queued(desk: Desk) -> None:
    challenge = desk.ask()

    first = desk.confirm(challenge)
    again = desk.confirm(challenge)
    other = desk.confirm({**challenge, "challenge_id": str(uuid4())})

    assert (first.status, first.headers["cache-control"]) == (202, "no-store")
    job = first.json()
    lifetime = datetime.fromisoformat(job["expires_at"]) - datetime.fromisoformat(
        job["queued_at"]
    )
    # The database rounds to a microsecond.
    assert timedelta(minutes=4) < lifetime < timedelta(minutes=5, seconds=1)
    assert {**job, "job_id": "", "queued_at": "", "expires_at": ""} == {
        "job_id": "",
        "operator_id": OPERATOR,
        "state": "queued",
        "result_code": None,
        "export_name": None,
        "queued_at": "",
        "expires_at": "",
        "started_at": None,
        "finished_at": None,
    }
    assert (again.status, again.json()) == (200, job)
    assert code(other) == (409, "idempotency_key_reused")
    assert desk.jobs() == 1
    shown = request(desk, "GET", f"/v1/session-exports/jobs/{job['job_id']}")
    assert (shown.status, shown.json()) == (200, job)
    assert shown.headers["cache-control"] == "no-store"


def test_a_wrong_answer_of_the_owner_starts_nothing(desk: Desk) -> None:
    for _ in range(5):
        refused = desk.confirm(desk.ask(), key=f"try-{uuid4()}", owner_passphrase=WRONG)
        assert code(refused) == (403, "wrong_passphrase")
    locked = desk.post(
        "/v1/operators/operator_01/session-exports",
        {
            "challenge_id": str(uuid4()),
            "confirmation_text": "export operator_01",
            "owner_passphrase": "synthetic owner phrase",
        },
        {"Idempotency-Key": "locked-1"},
    )

    assert code(locked) == (429, "owner_actions_locked")
    assert int(locked.headers["retry-after"]) > 0
    assert desk.jobs() == 0


def test_an_export_is_found_again_after_its_answer_got_lost(desk: Desk) -> None:
    challenge = desk.ask()
    job = desk.confirm(challenge, key="answer-lost").json()

    found = desk.close(challenge, "answer-lost").json()

    assert found == {"job_id": job["job_id"]}
    path = f"/v1/session-exports/jobs/{found['job_id']}"
    assert request(desk, "GET", path).json() == job
    assert desk.jobs() == 1


def test_a_request_that_arrives_after_the_owner_gave_up_starts_nothing(
    desk: Desk,
) -> None:
    challenge = desk.ask()
    assert desk.close(challenge, "too-late").json() == {"job_id": None}

    late = desk.confirm(challenge, key="too-late")

    assert code(late) == (403, "challenge_reused")
    assert desk.jobs() == 0


def inactive(desk: Desk) -> None:
    operators.update_operator(desk.db.api, OPERATOR, active=False)


def without_credentials(desk: Desk) -> None:
    with desk.db.admin.transaction() as cursor:
        cursor.execute("DELETE FROM taskbot_app.operator_credential")


def with_a_run(status: str) -> Callable[[Desk], None]:
    def add(desk: Desk) -> None:
        with desk.db.admin.transaction() as cursor:
            cursor.execute(
                "INSERT INTO taskbot_app.run (run_id, operator_id, source, status, "
                "idempotency_key, request_digest) VALUES (gen_random_uuid(), "
                "'operator_01', 'database_queue', %s, 'another-run', '\\x00')",
                (status,),
            )

    return add


def with_another_login(desk: Desk) -> None:
    assert desk.confirm(desk.ask(ASK_CAPTURE), CAPTURE, key="capture-1").status == 202


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (inactive, "operator_inactive"),
        (without_credentials, "operator_without_credentials"),
        (with_a_run("running"), "operator_busy"),
        (with_another_login, "shop_login_busy"),
    ],
)
def test_an_export_that_cannot_start_costs_the_owner_no_try(
    desk: Desk, change: Callable[[Desk], None], problem: str
) -> None:
    challenge = desk.ask()
    change(desk)
    tried = desk.outcomes()

    refused = desk.confirm(challenge)

    assert code(refused) == (409, problem)
    assert desk.outcomes() == tried
    exports = "SELECT 1 FROM taskbot_app.maintenance_job WHERE kind = 'session_export'"
    assert desk.rows(exports) == []


def test_a_queued_run_waits_for_the_export(desk: Desk) -> None:
    with_a_run("queued")(desk)

    assert desk.confirm(desk.ask()).status == 202


def test_an_operator_is_named_exactly(desk: Desk) -> None:
    """The registry ignores the case, but the folder and the job do not."""
    wanted = {"action": "session_export", "operator_id": "OPERATOR_01"}

    refused = desk.confirm(
        desk.ask(wanted), "/v1/operators/OPERATOR_01/session-exports"
    )

    assert code(refused) == (404, "operator_not_found")
    assert desk.jobs() == 0


def test_the_list_has_names_and_counts_and_never_the_content(desk: Desk) -> None:
    folder = make()
    make("operator_02", timedelta(hours=25))

    shown = request(desk, "GET", "/v1/session-exports")

    assert (shown.status, shown.headers["cache-control"]) == (200, "no-store")
    (export,) = shown.json()["exports"]
    assert export.keys() == {
        "export_name",
        "operator_id",
        "created_at",
        "expires_at",
        "files",
        "counts",
    }
    assert export["export_name"] == f"{OPERATOR}.{folder.name}"
    assert export["files"] == list(FILES)
    assert export["counts"] == dict.fromkeys(COUNTS, 7)
    for private in (SECRET, "Local", "profile", "\\\\", "/x"):
        assert private not in shown.text


def test_the_owner_deletes_an_export_early(desk: Desk) -> None:
    folder, other = make(), make("operator_02")
    path = f"/v1/session-exports/{OPERATOR}.{folder.name}"

    deleted = request(desk, "DELETE", path)

    assert (deleted.status, deleted.text) == (204, "")
    assert not folder.exists() and other.exists()
    assert code(request(desk, "DELETE", path)) == (404, "session_export_not_found")


@pytest.mark.parametrize(
    "name",
    [
        "..",
        "..%2F..",
        "..%5C..",
        "operator_01",
        "operator_01.20261223-214500%2F..",
        "operator_01%5C20261223-214500",
        "operator_01.20261223-214500%00",
        "C:",
        "operator_01.20200101-000000",
    ],
)
def test_no_name_reaches_another_folder(desk: Desk, name: str) -> None:
    folder = make()

    refused = request(desk, "DELETE", f"/v1/session-exports/{name}")

    assert refused.status in {404, 405, 422}
    assert (folder / "export.json").exists()
    assert len(list(folder.rglob("*"))) == len(FILES) + 4


def test_a_file_in_use_and_a_place_of_somebody_else_are_reported_without_a_path(
    desk: Desk,
) -> None:
    folder = make()
    path = f"/v1/session-exports/{OPERATOR}.{folder.name}"
    with (folder / "x" / "storage_state.json").open("rb"):
        in_use = request(desk, "DELETE", path)
    assert code(in_use) == (409, "session_export_in_use")
    assert request(desk, "DELETE", path).status == 204

    root = folder.parent.parent
    root.rename(root.with_name("moved"))
    root.write_text("not a folder")
    for method, where in (("GET", "/v1/session-exports"), ("DELETE", path)):
        unusable = request(desk, method, where)
        assert code(unusable) == (503, "session_exports_unavailable")
        assert root.name not in unusable.text


def test_every_code_of_the_worker_is_in_the_contract() -> None:
    allowed = set(get_args(SessionExportResult.__value__))
    used: set[str] = set(session_export_job._NOTHING_STARTED.values())
    used |= set(session_export_job._FAILURES.values()) | {session_export_job.EXPORTED}
    for module in (session_export_job, shop_login_jobs, maintenance_jobs):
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
    assert len(used) > 12


def test_a_job_of_another_kind_is_not_shown(desk: Desk) -> None:
    with_another_login(desk)
    ((job_id,),) = desk.rows("SELECT job_id::text FROM taskbot_app.maintenance_job")

    for unknown in (job_id, UUID(int=0)):
        shown = request(desk, "GET", f"/v1/session-exports/jobs/{unknown}")
        assert code(shown) == (404, "maintenance_job_not_found")
