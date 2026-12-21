"""The release command's output privacy and its error paths, without a database.

`main` runs with its real environment parsing and masking; only the connection is fake.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Self

import psycopg2
import pytest

from src.database.operator_quota_store import nik_parsing_release as release
from src.shared.privacy import set_nik_masking

WELL_FORMED = 3573051412869999
MALFORMED = 357305010190002  # 15 digits
ENVIRON = {
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "55432",
    "DB_NAME": "taskbot_quota_test_unit",
    "DB_USER": "fixture",
    "DB_PASSWORD": "fixture-secret",
}
PLAN = release.ReleasePlan(
    (
        release.HeldCustomer("OPERATOR_1", WELL_FORMED, datetime(2026, 12, 10), None),
        release.HeldCustomer("OPERATOR_2", MALFORMED, None, "format NIK"),
    )
)


class FakeCursor:
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None


class FakeConnection:
    def __init__(self, *, commit_error: bool = False, close_error: bool = False):
        self.commit_error = commit_error
        self.close_error = close_error
        self.calls: list[str] = []

    def cursor(self) -> FakeCursor:
        return FakeCursor()

    def commit(self) -> None:
        self.calls.append("commit")
        if self.commit_error:
            raise psycopg2.OperationalError("server closed the connection")

    def rollback(self) -> None:
        self.calls.append("rollback")

    def close(self) -> None:
        self.calls.append("close")
        if self.close_error:
            raise psycopg2.OperationalError("close failed")


@pytest.fixture
def mapping(tmp_path: Path) -> Path:
    path = tmp_path / "mapping.json"
    path.write_text(
        json.dumps({"provinces": [], "regencies": [], "districts": []}),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def connected(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"connection": FakeConnection(), "read_only": None}

    def connect(_: object, *, read_only: bool) -> FakeConnection:
        state["read_only"] = read_only
        return state["connection"]

    monkeypatch.setattr(release, "_connect", connect)
    monkeypatch.setattr(release, "read_plan", lambda *_, **__: PLAN)
    monkeypatch.setattr(release, "apply_release", lambda *_: PLAN)
    return state


@pytest.mark.parametrize(
    ("value", "masked"),
    [
        (None, True),
        ("", True),
        ("garbage", True),
        ("true", True),
        ("1", True),
        ("false", False),
        (" OFF ", False),
        ("0", False),
        ("no", False),
    ],
)
def test_masking_is_on_unless_mask_is_explicitly_off(value, masked) -> None:
    source = {} if value is None else {"MASK": value}
    assert release.masks_numbers(source) is masked


def test_a_malformed_number_is_never_shown_in_full() -> None:
    assert release.shown_number(WELL_FORMED, mask=True) == "357305****869999"
    assert release.shown_number(MALFORMED, mask=True) == "*" * 13 + "02"
    assert release.shown_number(1234, mask=True) == "****"
    assert release.shown_number(12345, mask=True) == "***45"
    assert release.shown_number(MALFORMED, mask=False) == str(MALFORMED)


@pytest.mark.parametrize("global_masking", [True, False])
def test_show_is_private_by_default_whatever_the_process_setting(
    mapping, connected, capsys, global_masking
) -> None:
    # The standalone command never builds `Config`; the process-wide setting is irrelevant.
    set_nik_masking(global_masking)
    try:
        assert release.main(["--show"], mapping_path=mapping, environ=ENVIRON) == 0
    finally:
        set_nik_masking(True)
    out = capsys.readouterr().out
    assert str(WELL_FORMED) not in out
    assert str(MALFORMED) not in out
    assert "357305****869999" in out
    assert "*" * 13 + "02" in out
    assert connected["read_only"] is True


def test_show_prints_full_numbers_only_when_mask_is_off(
    mapping, connected, capsys
) -> None:
    environ = {**ENVIRON, "MASK": "false"}
    assert release.main(["--show"], mapping_path=mapping, environ=environ) == 0
    out = capsys.readouterr().out
    assert str(WELL_FORMED) in out
    assert str(MALFORMED) in out


def test_without_show_no_number_is_printed(mapping, connected, capsys) -> None:
    environ = {**ENVIRON, "MASK": "false"}
    assert release.main([], mapping_path=mapping, environ=environ) == 0
    out = capsys.readouterr().out
    assert "Held for NIK parsing failed: 2" in out
    assert str(WELL_FORMED) not in out
    assert f"--apply {PLAN.token}" in out


def test_an_unconfirmed_commit_is_reported_as_uncertain(
    mapping, connected, capsys
) -> None:
    connected["connection"] = FakeConnection(commit_error=True)
    code = release.main(["--apply", PLAN.token], mapping_path=mapping, environ=ENVIRON)
    captured = capsys.readouterr()
    assert code == release.EXIT_UNCERTAIN == 4
    assert "may or may not be saved" in captured.err
    assert "Do not run --apply again" in captured.err
    assert "Nothing was released" not in captured.err
    assert "Released" not in captured.out
    assert connected["connection"].calls == ["commit", "close"]


def test_a_failing_close_after_the_commit_still_reports_the_release(
    mapping, connected, capsys
) -> None:
    connected["connection"] = FakeConnection(close_error=True)
    code = release.main(["--apply", PLAN.token], mapping_path=mapping, environ=ENVIRON)
    captured = capsys.readouterr()
    assert code == release.EXIT_OK
    assert "Released: 1." in captured.out
    assert captured.err == ""
    assert connected["read_only"] is False


def test_a_database_error_before_the_commit_releases_nothing(
    mapping, connected, monkeypatch, capsys
) -> None:
    def failing(*_: object) -> None:
        raise psycopg2.OperationalError("connection lost")

    monkeypatch.setattr(release, "apply_release", failing)
    code = release.main(["--apply", PLAN.token], mapping_path=mapping, environ=ENVIRON)
    assert code == release.EXIT_DATABASE
    assert "Nothing was released" in capsys.readouterr().err
    assert connected["connection"].calls == ["rollback", "close"]


def test_a_stale_review_rolls_back(mapping, connected, monkeypatch, capsys) -> None:
    def stale(*_: object) -> None:
        raise release.StaleReview

    monkeypatch.setattr(release, "apply_release", stale)
    code = release.main(["--apply", "0" * 12], mapping_path=mapping, environ=ENVIRON)
    assert code == release.EXIT_REFUSED
    assert "Nothing was released" in capsys.readouterr().err
    assert connected["connection"].calls == ["rollback", "close"]


@pytest.mark.parametrize(
    "environ",
    [
        {key: value for key, value in ENVIRON.items() if key != "DB_PASSWORD"},
        {**ENVIRON, "DB_PORT": "not-a-port-fixture-secret"},
    ],
)
def test_bad_database_settings_print_no_value_and_no_traceback(
    mapping, monkeypatch, capsys, environ
) -> None:
    monkeypatch.setattr(
        release, "_connect", lambda *_, **__: pytest.fail("must not connect")
    )
    assert release.main([], mapping_path=mapping, environ=environ) == 2
    captured = capsys.readouterr()
    assert "database settings are missing or invalid" in captured.err
    assert "fixture-secret" not in captured.err + captured.out
    assert "Traceback" not in captured.err


def test_a_connection_failure_changes_nothing(mapping, monkeypatch, capsys) -> None:
    def refuse(*_: object, **__: object) -> None:
        raise psycopg2.OperationalError("refused")

    monkeypatch.setattr(release, "_connect", refuse)
    assert release.main([], mapping_path=mapping, environ=ENVIRON) == 1
    assert "Nothing was read or changed" in capsys.readouterr().err
