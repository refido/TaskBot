"""Each run shows the Rekap check settings it really used, never the API's own (parity P4)."""

import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, fields
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self
from unittest.mock import Mock

import pytest
from playwright.sync_api import APIResponse, Playwright
from test_api_http import TOKEN, _Server, number
from test_api_run_summary import NOW, REPORT_ID, RUN

from src.api.http.models import RekapLimitsOut
from src.api.run_totals import report_directory
from src.business_workflow.operator_run import rekap_run
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.controllers import ControllerContext
from src.controllers import runs as run_cases
from src.database.app_store.connection import AppDatabase
from src.reporting.transaction_report_coordinator import TransactionReporter
from src.shared.rekap_policy import LIMIT_NAMES, read_run_policy, write_run_policy
from src.shared.transaction_outcome import STOPPED_BY_OWNER
from src.web_automation.browser_session.session_state import SessionExpiredError

LIMITS = {
    "seconds": 90,
    "requests": 25,
    "interval_ms": 750,
    "rereads": 1,
    "reread_seconds": 12,
    "skew": 7,
    "window_seconds": 240,
}
IDENTITY = {"run_id": REPORT_ID, "operator_id": RUN.operator_id}
RECORD = {**IDENTITY, "status": "on", "limits": LIMITS}


def _record(folder: Path, value: object) -> None:
    (folder / "rekap-policy.json").write_text(json.dumps(value), encoding="utf-8")


def _checked(folder: Path, value: object) -> None:
    (folder / "rekap-shadow.json").write_text(json.dumps(value), encoding="utf-8")


@pytest.mark.parametrize(
    ("status", "limits"),
    [("on", LIMITS), ("invalid_limits", None), ("not_started", None), ("off", None)],
)
def test_a_recorded_policy_reads_back_as_written(tmp_path, status, limits):
    write_run_policy(tmp_path, **IDENTITY, status=status, limits=limits)
    assert read_run_policy(tmp_path, **IDENTITY) == {
        "status": status,
        "limits": limits,
        "limits_used": None,
    }
    assert [path.name for path in tmp_path.iterdir()] == ["rekap-policy.json"]


def test_a_failed_write_leaves_no_other_file(tmp_path):
    (tmp_path / "rekap-policy.json").mkdir()
    with pytest.raises(OSError):
        write_run_policy(tmp_path, **IDENTITY, status="on", limits=LIMITS)
    assert [path.name for path in tmp_path.iterdir()] == ["rekap-policy.json"]


def test_a_report_without_a_record_has_no_policy(tmp_path):
    assert read_run_policy(tmp_path, **IDENTITY) is None
    # An older version's check left results but no record of its settings.
    _checked(tmp_path, {"counts": {}, "reasons": []})
    assert read_run_policy(tmp_path, **IDENTITY) is None


@pytest.mark.parametrize("used", [True, False])
def test_the_check_says_whether_it_used_the_limits(tmp_path, used):
    _record(tmp_path, RECORD)
    _checked(tmp_path, {"counts": {}, "limits_used": used})
    policy = read_run_policy(tmp_path, **IDENTITY)
    assert policy is not None
    assert policy["limits_used"] is used


CUSTOMER = number(7)


@pytest.mark.parametrize(
    "record",
    [
        {**RECORD, "run_id": "20261202_110000_beef"},
        {**RECORD, "operator_id": "operator_02"},
        {key: value for key, value in RECORD.items() if key != "run_id"},
        {**RECORD, "status": "enabled"},
        {**RECORD, "status": CUSTOMER},
        {**RECORD, "status": ["on"]},
        {**RECORD, "status": CUSTOMER, "limits": None},
        {**RECORD, "limits": None},
        {**RECORD, "limits": list(LIMITS)},
        {**RECORD, "limits": {}},
        {**RECORD, "limits": {k: v for k, v in LIMITS.items() if k != "skew"}},
        {**RECORD, "limits": {**LIMITS, "customer": 1}},
        {**RECORD, "limits": {**LIMITS, "skew": True}},
        {**RECORD, "limits": {**LIMITS, "skew": -1}},
        {**RECORD, "limits": {**LIMITS, "skew": 5.0}},
        {**RECORD, "limits": {**LIMITS, "skew": "5"}},
        {**RECORD, "limits": {**LIMITS, "skew": int(CUSTOMER)}},
        {**RECORD, "status": "off"},
        {**RECORD, "status": "invalid_limits"},
        {**RECORD, "status": "not_started", "limits": {"skew": 5}},
        [RECORD],
        "on",
        None,
    ],
)
def test_a_record_that_no_run_writes_is_not_trusted(tmp_path, record):
    _record(tmp_path, record)
    _checked(tmp_path, {"counts": {}, "limits_used": True})
    assert read_run_policy(tmp_path, **IDENTITY) is None


@pytest.mark.parametrize(
    "content",
    [b"", b"{", b"\xff\xfe\x00", b"[" * 200_000],
    ids=["empty", "cut-short", "not-text", "too-deep"],
)
def test_a_damaged_record_is_not_trusted(tmp_path, content):
    (tmp_path / "rekap-policy.json").write_bytes(content)
    assert read_run_policy(tmp_path, **IDENTITY) is None


def test_a_record_that_is_not_a_plain_file_is_not_trusted(tmp_path):
    (tmp_path / "rekap-policy.json").mkdir()
    assert read_run_policy(tmp_path, **IDENTITY) is None


def test_an_oversized_record_is_not_read(tmp_path):
    _record(tmp_path, {**RECORD, "padding": "x" * (8 * 1024 * 1024)})
    assert read_run_policy(tmp_path, **IDENTITY) is None


@pytest.mark.parametrize("target", ["rekap-policy.json", "rekap-shadow.json"])
def test_a_file_that_leads_elsewhere_is_not_read(tmp_path, monkeypatch, target):
    """A file link needs a right this account may lack, so only its answer is faked."""
    _record(tmp_path, RECORD)
    _checked(tmp_path, {"counts": {}, "limits_used": True})
    resolve = Path.resolve

    def linked(path: Path, strict: bool = False) -> Path:
        if path.name == target:
            return resolve(tmp_path.parent / "elsewhere" / target, strict)
        return resolve(path, strict)

    monkeypatch.setattr(Path, "resolve", linked)
    policy = read_run_policy(tmp_path, **IDENTITY)
    if target == "rekap-policy.json":
        assert policy is None
    else:
        assert policy == {"status": "on", "limits": LIMITS, "limits_used": None}


@pytest.mark.parametrize("used", [None, 1, "true", CUSTOMER, {"used": True}])
def test_an_unreadable_use_is_unknown_never_unused(tmp_path, used):
    _record(tmp_path, RECORD)
    _checked(tmp_path, {"counts": {}, "limits_used": used})
    policy = read_run_policy(tmp_path, **IDENTITY)
    assert policy == {"status": "on", "limits": LIMITS, "limits_used": None}


def test_extra_keys_never_leave_the_record(tmp_path):
    _record(tmp_path, {**RECORD, "customer_number": CUSTOMER, "url": "https://x.test"})
    _checked(tmp_path, {"limits_used": True, "attempts": [{"masked_number": CUSTOMER}]})
    policy = read_run_policy(tmp_path, **IDENTITY)
    assert policy == {"status": "on", "limits": LIMITS, "limits_used": True}


# --- What a run records -------------------------------------------------------------------

LIMIT_VARIABLES = {
    f"TASKBOT_REKAP_{name.upper()}": str(value) for name, value in LIMITS.items()
}


class Session:
    """A browser session that never opens a browser."""

    def __init__(self, ready: bool) -> None:
        self.ready = ready

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def initialize_session(self) -> None: ...

    def require_page(self) -> Any:
        return Mock()

    def prepare_rekap_shadow(self) -> bool:
        return self.ready


class Reader:
    """The browser reader's place: it keeps the limits it was opened with."""

    opened: list[dict[str, int]]

    def __init__(self, _page: object, _url: str, settings: Any) -> None:
        self.opened.append(asdict(settings))

    def snapshot(self, _day: object) -> list[object]:
        return []

    def __getattr__(self, _name: str) -> Any:
        return Mock()


def clear_rekap_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in [name for name in os.environ if name.startswith("TASKBOT_REKAP_")]:
        monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def clean_switches(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_rekap_variables(monkeypatch)
    monkeypatch.setattr(Reader, "opened", [], raising=False)
    monkeypatch.setattr(rekap_run, "BrowserReader", Reader)


def _account_run(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    environ: dict[str, str],
    *,
    selling: Callable[[], str | None] = lambda: None,
    ready: bool = True,
    settling: bool = False,
    logger: Any = None,
) -> tuple[Path, dict[str, Any]]:
    """Run one account with these variables; return its report folder and outcome."""
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    outcome: dict[str, Any] = {}
    folder = root / "operators" / RUN.operator_id
    context = SimpleNamespace(
        run_id=REPORT_ID, started_at=NOW.isoformat(), run_dir=root
    )
    AccountRunner(
        reporter_factory=lambda *, operator: TransactionReporter(
            operator_id=operator, run_context=context
        ),
        limiter_factory=Mock,
        browser_session_factory=lambda *_, **__: Session(ready),
        transaction_processor_factory=lambda *_: SimpleNamespace(
            process_all_niks=selling, process_single_nik=Mock()
        ),
        logger=logger or Mock(),
        outcome=outcome,
        customer_fence=(lambda _: set()) if settling else None,
    ).run(
        SimpleNamespace(
            operator_id=RUN.operator_id, url_application="http://127.0.0.1:9", nik=[]
        )
    )
    return folder, outcome


def test_a_run_records_the_limits_its_check_really_used(tmp_path, monkeypatch):
    def change_the_environment() -> None:
        for name in LIMIT_VARIABLES:
            monkeypatch.setenv(name, "30")

    folder, _ = _account_run(
        tmp_path,
        monkeypatch,
        {"TASKBOT_REKAP_SHADOW": "1", **LIMIT_VARIABLES},
        selling=change_the_environment,
    )
    assert Reader.opened == [LIMITS]
    assert read_run_policy(folder, **IDENTITY) == {
        "status": "on",
        "limits": LIMITS,
        "limits_used": True,
    }


ON = {"TASKBOT_REKAP_SHADOW": "1"}
DEFAULTS = {
    "seconds": 120,
    "requests": 40,
    "interval_ms": 500,
    "rereads": 2,
    "reread_seconds": 30,
    "skew": 5,
    "window_seconds": 300,
}


def test_a_limit_that_is_not_valid_is_recorded_as_such(tmp_path, monkeypatch):
    folder, outcome = _account_run(
        tmp_path, monkeypatch, {**ON, "TASKBOT_REKAP_REQUESTS": "101"}
    )
    assert read_run_policy(folder, **IDENTITY) == {
        "status": "invalid_limits",
        "limits": None,
        "limits_used": None,
    }
    # The check refuses to read, as before; the sales are not affected.
    check = json.loads((folder / "rekap-shadow.json").read_text(encoding="utf-8"))
    assert Reader.opened == []
    assert (check["reasons"], check["limits_used"]) == (["invalid_settings"], False)
    assert outcome["status"] == "completed"


def test_a_check_that_could_not_start_is_recorded_as_such(tmp_path, monkeypatch):
    monkeypatch.setattr(rekap_run, "ShadowRun", Mock(side_effect=RuntimeError))
    folder, outcome = _account_run(tmp_path, monkeypatch, ON)
    assert read_run_policy(folder, **IDENTITY) == {
        "status": "not_started",
        "limits": None,
        "limits_used": None,
    }
    assert outcome["status"] == "completed"


@pytest.mark.parametrize("value", ["0", "", "true", "yes", "2"])
def test_off_is_recorded_only_beside_rekap_settlement(tmp_path, monkeypatch, value):
    environ = {"TASKBOT_REKAP_SHADOW": value, "TASKBOT_REKAP_REQUESTS": "broken"}
    folder, _ = _account_run(tmp_path / "on", monkeypatch, environ, settling=True)
    assert read_run_policy(folder, **IDENTITY) == {
        "status": "off",
        "limits": None,
        "limits_used": None,
    }
    # With both off the report has the same files as before this record existed.
    folder, _ = _account_run(tmp_path / "off", monkeypatch, environ)
    assert read_run_policy(folder, **IDENTITY) is None
    assert not list(tmp_path.glob("off/**/*rekap*"))


def _session_lost() -> None:
    raise SessionExpiredError("The session is gone")


def _crash() -> None:
    raise RuntimeError("The browser is gone")


@pytest.mark.parametrize(
    ("selling", "ready", "reason"),
    [
        (lambda: STOPPED_BY_OWNER, True, "stopped_by_owner"),
        (_session_lost, True, "session_lost"),
        (_crash, True, "run_crashed"),
        (lambda: None, False, "diagnostics_or_guard_unavailable"),
    ],
    ids=["stopped", "session lost", "crashed", "guard refused"],
)
def test_limits_are_not_called_used_when_the_check_never_read(
    tmp_path, monkeypatch, selling, ready, reason
):
    folder, _ = _account_run(tmp_path, monkeypatch, ON, selling=selling, ready=ready)
    policy = read_run_policy(folder, **IDENTITY)
    check = json.loads((folder / "rekap-shadow.json").read_text(encoding="utf-8"))
    assert Reader.opened == []
    assert reason in check["reasons"]
    assert policy is not None
    assert (policy["status"], policy["limits_used"]) == ("on", False)


def test_the_record_is_there_before_the_first_customer(tmp_path, monkeypatch):
    folder = tmp_path / "operators" / RUN.operator_id
    during: list[object] = []
    _account_run(
        tmp_path,
        monkeypatch,
        ON,
        selling=lambda: during.append(read_run_policy(folder, **IDENTITY)),
    )
    assert during == [{"status": "on", "limits": DEFAULTS, "limits_used": None}]


@pytest.mark.parametrize("selling", [lambda: None, _crash], ids=["sold", "crashed"])
def test_a_record_that_cannot_be_written_changes_nothing_else(
    tmp_path, monkeypatch, selling
):
    def files(folder: Path) -> list[str]:
        return sorted(path.name for path in folder.iterdir())

    kept, normal = _account_run(tmp_path / "kept", monkeypatch, ON, selling=selling)
    logger = Mock()
    monkeypatch.setattr(rekap_run, "write_run_policy", Mock(side_effect=OSError))
    lost, outcome = _account_run(
        tmp_path / "lost", monkeypatch, ON, selling=selling, logger=logger
    )
    assert outcome == normal
    assert read_run_policy(lost, **IDENTITY) is None
    assert files(lost) == [name for name in files(kept) if name != "rekap-policy.json"]
    events = [call.kwargs.get("event") for call in logger.bind.call_args_list]
    assert events.count("account.rekap_policy_unrecorded") == 1


# --- What the API shows -------------------------------------------------------------------


@contextmanager
def _summary(
    root: Path, monkeypatch: pytest.MonkeyPatch, playwright: Playwright, run: Any = RUN
) -> Iterator[Callable[[], APIResponse]]:
    """Ask a real loopback API for the run summary."""
    monkeypatch.setattr(run_cases, "get_run", lambda *_: run)
    context = ControllerContext(database=Mock(spec=AppDatabase), reports_root=root)
    with _Server(context) as origin:
        request = playwright.request.new_context(
            base_url=origin, extra_http_headers={"Authorization": f"Bearer {TOKEN}"}
        )
        try:
            yield lambda: request.get(f"/v1/runs/{run.run_id}/summary")
        finally:
            request.dispose()


@pytest.mark.parametrize(
    ("run_environ", "settling", "api_environ", "expected"),
    [
        (
            {**ON, **LIMIT_VARIABLES},
            False,
            {"TASKBOT_REKAP_SHADOW": "0", "TASKBOT_REKAP_REQUESTS": "broken"},
            {"status": "on", "limits": LIMITS, "limits_used": True},
        ),
        (
            {"TASKBOT_REKAP_SHADOW": "0"},
            True,
            {**ON, **LIMIT_VARIABLES},
            {"status": "off", "limits": None, "limits_used": None},
        ),
        (
            {**ON, "TASKBOT_REKAP_SKEW": "-1"},
            False,
            {**ON, "TASKBOT_REKAP_SKEW": "5"},
            {"status": "invalid_limits", "limits": None, "limits_used": None},
        ),
    ],
    ids=["run on, API off", "run off, API on", "run invalid, API valid"],
)
def test_the_summary_shows_the_runs_policy_whatever_the_api_was_started_with(
    tmp_path,
    monkeypatch,
    playwright: Playwright,
    run_environ,
    settling,
    api_environ,
    expected,
):
    _account_run(
        report_directory(tmp_path, REPORT_ID),
        monkeypatch,
        run_environ,
        settling=settling,
    )
    clear_rekap_variables(monkeypatch)
    for name, value in api_environ.items():
        monkeypatch.setenv(name, value)
    with _summary(tmp_path, monkeypatch, playwright) as summary:
        response = summary()
        assert response.status == 200
        assert response.json()["rekap_policy"] == expected


def test_a_report_without_a_usable_record_keeps_its_exact_summary(
    tmp_path, monkeypatch, playwright: Playwright
):
    # As a run with the check and settlement off leaves it, now and in older versions.
    folder, _ = _account_run(
        report_directory(tmp_path, REPORT_ID), monkeypatch, {"TASKBOT_REKAP_SHADOW": ""}
    )
    with _summary(tmp_path, monkeypatch, playwright) as summary:
        old = summary()
        assert old.status == 200
        assert "rekap_policy" not in old.json()

        private = number(1)
        for unusable in (
            {**RECORD, "run_id": "20261202_110000_beef"},
            {**RECORD, "status": private},
            {**RECORD, "limits": {**LIMITS, "requests": int(private)}},
            {**RECORD, "limits": {**LIMITS, private: 1}},
        ):
            _record(folder, unusable)
            refused = summary()
            assert (refused.status, refused.body()) == (200, old.body())
            assert refused.headers["etag"] == old.headers["etag"]

        _record(folder, {**RECORD, "customer": private})
        shown = summary()
        assert private not in shown.text()
        assert shown.json() == {
            **old.json(),
            "rekap_policy": {"status": "on", "limits": LIMITS, "limits_used": None},
        }
        assert shown.headers["etag"] != old.headers["etag"]


def test_every_limit_of_the_check_is_recorded_and_shown():
    names = [field.name for field in fields(Settings)]
    assert list(LIMIT_NAMES) == names
    assert list(RekapLimitsOut.model_fields) == names
