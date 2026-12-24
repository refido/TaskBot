"""The configurable waits (#25, DEC-107) in PostgreSQL, over HTTP and in the `.env` import.

Runs only with `TASKBOT_QUOTA_TEST_DB`, like `test_api_app_store_postgres.py`, whose
fixture verifies the server and the database name.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from collections.abc import Iterator
from contextlib import closing
from http.client import HTTPConnection
from typing import Any
from urllib.parse import urlsplit

import psycopg2
import pytest
from psycopg2.errorcodes import (
    CHECK_VIOLATION,
    DUPLICATE_COLUMN,
    NOT_NULL_VIOLATION,
    UNDEFINED_COLUMN,
)
from test_api_app_store_postgres import SCHEMA, _connect, _run_script
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_api_http import TOKEN, _Server

from src.controllers import (
    ConflictError,
    ControllerContext,
    InvalidInputError,
    PreconditionFailedError,
    run_execution,
    settings,
)
from src.controllers.env_import import import_environment
from src.database.app_store.connection import AppDatabase
from src.database.app_store.settings_store import _BASE_FIELDS
from src.shared.settings import AppSettings
from src.shared.wait_times import (
    LOGIN_STOCK,
    PUZZLE_IMAGE,
    SALE_RESULT,
    WAIT_FIELDS,
    WAIT_TIMES,
    WaitTime,
)

WAITS = SCHEMA.with_name("013-wait-times.sql")
WAITS_UNDO = SCHEMA.with_name("013-wait-times.undo.sql")
DEFAULTS = {wait.field: wait.default_seconds for wait in WAIT_TIMES}
SECRET = "synthetic-secret-in-the-wrong-field"
ACCOUNT = {
    "OPERATOR_1_ID": "operator_01",
    "NAME_OPERATORS_1": "First Operator",
    "EMAIL_1": "first.operator@example.com",
    "PIN_1": "123456",
}


def refused_with(code: str) -> pytest.RaisesExc[psycopg2.Error]:
    return pytest.raises(psycopg2.Error, check=lambda error: error.pgcode == code)


def migrate(*scripts: Any) -> None:
    for script in scripts:
        _run_script(os.environ["TASKBOT_QUOTA_TEST_DB"], script)


def waits_in(context: ControllerContext) -> dict[str, object]:
    current = settings.get_settings(context)
    return {field: getattr(current, field) for field in WAIT_FIELDS}


@pytest.fixture
def before(app_context: ControllerContext) -> ControllerContext:  # noqa: F811 - fixture
    """An app database from before migration 013."""
    return app_context


@pytest.fixture
def context(before: ControllerContext) -> ControllerContext:
    migrate(WAITS)
    return before


# --- Migration ----------------------------------------------------------------------------


def test_migration_keeps_every_other_setting_and_can_be_undone(
    before: ControllerContext,
) -> None:
    settings.update_settings(before, {"max_attempts": 4}, expected_version=1)
    old = settings.get_settings(before)
    assert waits_in(before) == dict.fromkeys(WAIT_FIELDS)

    migrate(WAITS)
    assert waits_in(before) == DEFAULTS
    assert settings.get_settings(before).version == old.version == 2
    changed = settings.update_settings(
        before, {SALE_RESULT.field: 17.5}, expected_version=2
    )
    assert (changed.version, changed.wait_sale_result_seconds) == (3, 17.5)

    migrate(WAITS_UNDO)
    undone = settings.get_settings(before)
    assert waits_in(before) == dict.fromkeys(WAIT_FIELDS)
    assert undone.version == 3
    for field in _BASE_FIELDS:
        assert getattr(undone, field) == getattr(old, field)
    assert settings.settings_history(before, limit=1)[0]["changes"] == {
        SALE_RESULT.field: {"old": 10.0, "new": 17.5}
    }

    migrate(WAITS)
    assert waits_in(before) == DEFAULTS


def test_a_second_run_of_a_script_fails_and_changes_nothing(
    context: ControllerContext,
) -> None:
    settings.update_settings(context, {SALE_RESULT.field: 20}, expected_version=1)
    with refused_with(DUPLICATE_COLUMN):
        migrate(WAITS)
    assert waits_in(context) == DEFAULTS | {SALE_RESULT.field: 20.0}
    migrate(WAITS_UNDO)
    with refused_with(UNDEFINED_COLUMN):
        migrate(WAITS_UNDO)
    assert settings.get_settings(context).version == 2


def test_the_statements_of_older_versions_still_work(
    context: ControllerContext,
) -> None:
    """A rollback of the code needs no rollback of the database."""
    with context.transaction() as cursor:
        cursor.execute(
            f"SELECT {', '.join(_BASE_FIELDS)}, version, updated_at "
            "FROM taskbot_app.runtime_setting FOR UPDATE"
        )
        assert len(cursor.fetchall()) == 1
        cursor.execute(
            "UPDATE taskbot_app.runtime_setting SET max_attempts = 5, "
            "version = version + 1, updated_at = now() RETURNING version"
        )
        assert cursor.fetchone() == (2,)
    assert waits_in(context) == DEFAULTS


@pytest.mark.parametrize("wait", WAIT_TIMES, ids=WAIT_FIELDS)
def test_the_database_refuses_what_the_code_refuses(
    context: ControllerContext, wait: WaitTime
) -> None:
    update = f"UPDATE taskbot_app.runtime_setting SET {wait.field} = %s"
    for allowed in (wait.default_seconds, *wait.slow_seconds, wait.maximum_seconds):
        assert wait.problem(allowed) is None
        with context.transaction() as cursor:
            cursor.execute(update, (allowed,))
    for refused in (
        wait.default_seconds - 0.001,
        wait.maximum_seconds + 0.001,
        float("nan"),
        float("inf"),
    ):
        assert wait.problem(refused) is not None
        with (
            refused_with(CHECK_VIOLATION),
            context.transaction() as cursor,
        ):
            cursor.execute(update, (refused,))
    with (
        refused_with(NOT_NULL_VIOLATION),
        context.transaction() as cursor,
    ):
        cursor.execute(update, (None,))
    assert waits_in(context) == DEFAULTS | {wait.field: wait.maximum_seconds}


def test_the_logins_of_004_can_use_the_new_columns(context: ControllerContext) -> None:
    """The API login saves a wait and the writer login, which runs the worker, reads it."""
    name = os.environ["TASKBOT_QUOTA_TEST_DB"]
    migrate(SCHEMA.with_name("004-taskbot-app-grants.sql"))
    api, writer = (
        f"taskbot_test_{kind}_{uuid.uuid4().hex[:12]}" for kind in ("api", "writer")
    )

    def login(role: str) -> ControllerContext:
        def connect() -> Any:
            connection = _connect(name)
            with connection.cursor() as cursor:
                cursor.execute(f"SET ROLE {role}")
            connection.commit()
            return connection

        return ControllerContext(database=AppDatabase(connect))

    with closing(_connect(name)) as admin:
        admin.autocommit = True
        with admin.cursor() as cursor:
            for role in (api, writer):
                cursor.execute(f"CREATE ROLE {role} NOLOGIN")
            try:
                cursor.execute("SELECT taskbot_app.grant_access(%s, %s)", (api, writer))
                settings.update_settings(
                    login(api), {PUZZLE_IMAGE.field: 12}, expected_version=1
                )
                assert waits_in(login(writer)) == DEFAULTS | {PUZZLE_IMAGE.field: 12.0}
            finally:
                for role in (api, writer):
                    cursor.execute(f"DROP OWNED BY {role}")
                    cursor.execute(f"DROP ROLE {role}")


# --- Controller ---------------------------------------------------------------------------


def test_without_the_migration_only_a_change_of_a_wait_is_refused(
    before: ControllerContext,
) -> None:
    with pytest.raises(ConflictError) as refused:
        settings.update_settings(
            before, {"max_attempts": 5, SALE_RESULT.field: 20}, expected_version=1
        )
    assert refused.value.code == "wait_settings_not_installed"
    with pytest.raises(PreconditionFailedError):
        settings.update_settings(before, {SALE_RESULT.field: 20}, expected_version=9)
    unchanged = settings.get_settings(before)
    assert (unchanged.version, unchanged.max_attempts) == (1, 3)
    assert settings.settings_history(before, limit=5) == []
    changed = settings.update_settings(before, {"max_attempts": 5}, expected_version=1)
    assert (changed.version, changed.max_attempts) == (2, 5)


def test_the_controller_itself_never_saves_an_invalid_wait(
    context: ControllerContext,
) -> None:
    with pytest.raises(InvalidInputError) as refused:
        settings.update_settings(
            context, {SALE_RESULT.field: 9, LOGIN_STOCK.field: "7"}, expected_version=1
        )
    assert [(item["field"], item["reason"]) for item in refused.value.items] == [
        (SALE_RESULT.field, "out_of_range"),
        (LOGIN_STOCK.field, "not_a_number"),
    ]
    assert waits_in(context) == DEFAULTS


def test_a_saved_wait_reaches_the_configuration_of_the_next_run(
    context: ControllerContext,
) -> None:
    settings.update_settings(
        context, {SALE_RESULT.field: 17.3, PUZZLE_IMAGE.field: 20}, expected_version=1
    )
    environment = run_execution.run_environment(settings.get_settings(context), [])
    waits = AppSettings.from_env(environment, load_env_file=False).waits
    assert [waits.ms(wait) for wait in WAIT_TIMES] == [3_500, 20_000, 17_300, 5_000]
    assert waits.warnings == ()


# --- `.env` import ------------------------------------------------------------------------


def test_the_import_copies_only_the_waits_in_the_file(
    context: ControllerContext,
) -> None:
    settings.update_settings(context, {PUZZLE_IMAGE.field: 15}, expected_version=1)
    summary = import_environment(
        context,
        ACCOUNT | {SALE_RESULT.variable: "18", LOGIN_STOCK.variable: SECRET},
    )
    assert summary["wait_times"] == {
        "copied": 2,
        "needs_migration_013": False,
        "defaults_used": [{"setting": LOGIN_STOCK.field, "reason": "not_a_number"}],
    }
    assert SECRET not in json.dumps(summary)
    kept = {PUZZLE_IMAGE.field: 15.0, SALE_RESULT.field: 18.0}
    assert waits_in(context) == DEFAULTS | kept
    assert "wait_times" not in import_environment(context, ACCOUNT)
    assert waits_in(context) == DEFAULTS | kept


def test_the_import_still_works_without_the_migration(
    before: ControllerContext,
) -> None:
    summary = import_environment(
        before,
        ACCOUNT | {SALE_RESULT.variable: "18", "MAX_CONCURRENT_ACCOUNTS": "2"},
    )
    assert summary["wait_times"] == {
        "copied": 0,
        "needs_migration_013": True,
        "defaults_used": [],
    }
    assert settings.get_settings(before).max_concurrent_accounts == 2


# --- HTTP ---------------------------------------------------------------------------------


class Api:
    """Plain HTTP, so a test can send a body that no JSON library would write."""

    def __init__(self, origin: str) -> None:
        self.netloc = urlsplit(origin).netloc

    def __call__(
        self,
        method: str = "GET",
        body: object = None,
        *,
        version: int | None = None,
        token: str | None = TOKEN,
        path: str = "/v1/settings",
    ) -> tuple[int, Any, str]:
        text = body if isinstance(body, str) else json.dumps(body)
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        if version is not None:
            headers["If-Match"] = f'"{version}"'
        with closing(HTTPConnection(self.netloc, timeout=15)) as connection:
            connection.request(
                method, path, None if body is None else text.encode(), headers
            )
            reply = connection.getresponse()
            raw = reply.read().decode()
        return reply.status, json.loads(raw), raw


@pytest.fixture
def api(context: ControllerContext) -> Iterator[Api]:
    with _Server(context) as origin:
        yield Api(origin)


def test_the_api_describes_and_saves_the_waits(api: Api) -> None:
    status, current, _ = api()
    assert status == 200 and current["warnings"] == []
    assert {field: current[field] for field in WAIT_FIELDS} == DEFAULTS
    assert current["wait_ranges"] == [
        {
            "field": wait.field,
            "default_seconds": wait.default_seconds,
            "slow_from_seconds": wait.slow_seconds[0],
            "slow_to_seconds": wait.slow_seconds[1],
            "maximum_seconds": wait.maximum_seconds,
        }
        for wait in WAIT_TIMES
    ]
    longest = {wait.field: wait.maximum_seconds for wait in WAIT_TIMES}
    status, saved, _ = api("PATCH", longest, version=1)
    assert status == 200 and saved["version"] == 2 and saved["warnings"] == []
    assert {field: saved[field] for field in WAIT_FIELDS} == longest
    # Fields that were not sent stay as they were, also when another one is replaced.
    status, saved, _ = api("PATCH", {SALE_RESULT.field: 9.99}, version=2)
    assert status == 200 and saved["version"] == 3
    assert {field: saved[field] for field in WAIT_FIELDS} == longest | {
        SALE_RESULT.field: 10.0
    }


@pytest.mark.parametrize(
    ("sent", "reason"),
    [
        ('"20"', "not_a_number"),
        (f'"{SECRET}"', "not_a_number"),
        ("null", "not_a_number"),
        ("true", "not_a_number"),
        ("[20]", "not_a_number"),
        ('{"seconds": 20}', "not_a_number"),
        ("NaN", "not_a_number"),
        ("Infinity", "not_a_number"),
        ("1e999", "not_a_number"),
        ("-20", "out_of_range"),
        ("9.999", "out_of_range"),
        ("30.001", "out_of_range"),
        ("9" * 300, "out_of_range"),
    ],
)
def test_an_invalid_wait_saves_the_default_and_warns(
    api: Api, sent: str, reason: str
) -> None:
    assert api("PATCH", {SALE_RESULT.field: 25}, version=1)[0] == 200
    status, saved, raw = api("PATCH", f'{{"{SALE_RESULT.field}": {sent}}}', version=2)
    assert status == 200, raw
    assert (saved["version"], saved[SALE_RESULT.field]) == (3, 10.0)
    assert saved["warnings"] == [
        {"field": SALE_RESULT.field, "reason": reason, "used_seconds": 10.0}
    ]
    assert SECRET not in raw and SECRET not in api(path="/v1/settings/history")[2]
    # The warning belongs to that answer only.
    assert api()[1]["warnings"] == []


def test_a_mixed_change_saves_the_valid_fields_and_the_default(api: Api) -> None:
    status, saved, _ = api(
        "PATCH",
        {
            "headless": False,
            PUZZLE_IMAGE.field: 12.5,
            SALE_RESULT.field: 31,
            LOGIN_STOCK.field: "15",
        },
        version=1,
    )
    assert status == 200 and saved["version"] == 2 and saved["headless"] is False
    assert {field: saved[field] for field in WAIT_FIELDS} == DEFAULTS | {
        PUZZLE_IMAGE.field: 12.5
    }
    assert [(one["field"], one["reason"]) for one in saved["warnings"]] == [
        (SALE_RESULT.field, "out_of_range"),
        (LOGIN_STOCK.field, "not_a_number"),
    ]
    (change,) = api(path="/v1/settings/history")[1]
    assert set(change["changes"]) == {"headless", PUZZLE_IMAGE.field}


@pytest.mark.parametrize(
    "other",
    [
        {"max_attempts": 0},
        {"url_application": "http://shop.example"},
        {"headless": "yes"},
        {"wait_other_seconds": 5},
    ],
    ids=["range", "address", "type", "unknown"],
)
@pytest.mark.parametrize("wait", [20, "wrong"])
def test_another_bad_field_still_refuses_the_whole_change(
    api: Api, other: dict[str, object], wait: object
) -> None:
    status, error, _ = api("PATCH", other | {SALE_RESULT.field: wait}, version=1)
    assert status == 422 and "warnings" not in error
    current = api()[1]
    assert (current["version"], current[SALE_RESULT.field]) == (1, 10.0)


def test_a_wait_needs_the_token_and_the_current_version(api: Api) -> None:
    body = {SALE_RESULT.field: "wrong"}
    assert api("PATCH", body, version=1, token=None)[0] == 401
    assert api("PATCH", body, version=1, token="wrong-" + "x" * 40)[0] == 401
    assert api("PATCH", body)[0] == 422
    assert api("PATCH", {"headless": False}, version=1)[0] == 200
    status, error, _ = api("PATCH", body, version=1)
    assert status == 412 and error["error"]["code"] == "version_mismatch"
    assert api()[1]["version"] == 2


@pytest.mark.parametrize("other", [22, 99], ids=["valid", "invalid"])
def test_only_one_of_two_changes_at_the_same_time_is_saved(
    api: Api, other: float
) -> None:
    assert api("PATCH", {SALE_RESULT.field: 25}, version=1)[0] == 200
    start = threading.Barrier(2)
    replies: list[tuple[int, Any]] = []

    def save(seconds: float) -> None:
        start.wait(10)
        replies.append(api("PATCH", {SALE_RESULT.field: seconds}, version=2)[:2])

    threads = [threading.Thread(target=save, args=(value,)) for value in (21, other)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    (saved, winner), (refused, error) = sorted(replies, key=lambda reply: reply[0])
    assert (saved, refused) == (200, 412)
    assert "warnings" not in error
    current = api()[1]
    assert current["version"] == winner["version"] == 3
    assert current[SALE_RESULT.field] == winner[SALE_RESULT.field]
    assert current[SALE_RESULT.field] in (21, 10 if other == 99 else other)
    assert bool(winner["warnings"]) == (current[SALE_RESULT.field] == 10)


def test_the_api_works_before_the_migration(before: ControllerContext) -> None:
    with _Server(before) as origin:
        api = Api(origin)
        status, current, _ = api()
        assert status == 200
        assert {field: current[field] for field in WAIT_FIELDS} == dict.fromkeys(
            WAIT_FIELDS
        )
        for sent in (20, SECRET):
            status, error, raw = api(
                "PATCH", {"headless": False, SALE_RESULT.field: sent}, version=1
            )
            assert status == 409, raw
            assert error["error"]["code"] == "wait_settings_not_installed"
            assert "013-wait-times.sql" in raw and SECRET not in raw
        assert api("PATCH", {"headless": False}, version=1)[0] == 200
        # The migration needs no change in the program: the next read has the columns.
        migrate(WAITS)
        assert {field: api()[1][field] for field in WAIT_FIELDS} == DEFAULTS
