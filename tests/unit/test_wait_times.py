"""The four configurable waits (#25, DEC-107): definitions, checks and where they are used."""

from __future__ import annotations

import inspect
import json
import re
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

import main as taskbot_main
from api_worker import _DATABASE_OWNED
from src.business_workflow.customer_transaction import transaction_processor
from src.controllers.run_execution import run_environment
from src.database.app_store.settings_store import RuntimeSettings
from src.puzzle_solving.puzzle_solving_service import PuzzleService
from src.shared.config import Config
from src.shared.logging_utils import configure_logging, logger
from src.shared.run_context import AccountRunContext
from src.shared.settings import AppSettings
from src.shared.transaction_outcome import TransactionOutcome
from src.shared.wait_times import (
    LOGIN_STOCK,
    PUZZLE_IMAGE,
    PUZZLE_RESULT,
    SALE_RESULT,
    WAIT_FIELDS,
    WAIT_TIMES,
    WaitTime,
    WaitTimes,
    log_wait_warnings,
    waits_of,
)
from src.web_automation.browser_session import playwright_session
from src.web_automation.pages.dashboard_page import Dashboard
from src.web_automation.pages.sales_check_page import CekPenjualan
from src.web_automation.puzzle_capture.puzzle_image_capture import PuzzleImageCapture

ROOT = Path(__file__).resolve().parents[2]
LONGER = {
    "TASKBOT_WAIT_PUZZLE_RESULT_SECONDS": "7.5",
    "TASKBOT_WAIT_PUZZLE_IMAGE_SECONDS": "12",
    "TASKBOT_WAIT_SALE_RESULT_SECONDS": "20",
    "TASKBOT_WAIT_LOGIN_STOCK_SECONDS": "15",
}
LONGER_MS = (7_500, 12_000, 20_000, 15_000)
every_wait = pytest.mark.parametrize("wait", WAIT_TIMES, ids=WAIT_FIELDS)


def chosen(waits: WaitTimes) -> tuple[int | None, ...]:
    return tuple(waits.ms(wait) for wait in WAIT_TIMES)


# --- Definitions --------------------------------------------------------------------------


def test_every_default_is_the_wait_the_page_code_already_had() -> None:
    def default(function: Callable[..., object]) -> int:
        return int(inspect.signature(function).parameters["timeout_ms"].default)

    in_code = {
        PUZZLE_RESULT: transaction_processor.TransactionProcessor._MAX_WAIT_SUCCESS_MS,
        PUZZLE_IMAGE: PuzzleImageCapture._PUZZLE_IMAGE_ATTACH_TIMEOUT_MS,
        SALE_RESULT: default(CekPenjualan.wait_for_transaction_outcome),
        LOGIN_STOCK: default(Dashboard.get_current_stock),
    }
    assert {wait: wait.default_seconds * 1000 for wait in WAIT_TIMES} == in_code


@every_wait
def test_the_suggestion_lies_between_the_default_and_the_maximum(
    wait: WaitTime,
) -> None:
    low, high = wait.slow_seconds
    assert wait.default_seconds < low < high < wait.maximum_seconds
    assert wait.variable == f"TASKBOT_{wait.field.upper()}"


def test_the_longest_waits_stay_below_the_stop_limit() -> None:
    """One customer: five puzzle results, two pictures, one sale result, one stock read."""
    added = [wait.maximum_seconds - wait.default_seconds for wait in WAIT_TIMES]
    result, image, sale, stock = added
    assert 5 * result + 2 * image + sale == 82.5
    assert 5 * result + 2 * image + sale + stock < 170  # DEC-088's stop limit


def test_the_migration_and_the_example_file_have_the_same_numbers() -> None:
    migration = (ROOT / "db_query/migrations/013-wait-times.sql").read_text("utf-8")
    columns = re.findall(
        r"ADD COLUMN (\w+) numeric NOT NULL DEFAULT ([\d.]+)\s+CONSTRAINT \w+\s+"
        r"CHECK \((\w+) BETWEEN ([\d.]+) AND ([\d.]+)\)",
        migration,
    )
    assert [
        (field, float(default), checked, float(low), float(high))
        for field, default, checked, low, high in columns
    ] == [
        (
            wait.field,
            wait.default_seconds,
            wait.field,
            wait.default_seconds,
            wait.maximum_seconds,
        )
        for wait in WAIT_TIMES
    ]
    example = (ROOT / ".env.example").read_text("utf-8")
    for wait in WAIT_TIMES:
        low, high = wait.slow_seconds
        assert (
            f"default {wait.default_seconds:g}, slow connection or shop {low:g} to "
            f"{high:g}, at most {wait.maximum_seconds:g}\n"
            f"# {wait.variable}={wait.default_seconds:g}\n"
        ) in example


# --- Reading `.env` -----------------------------------------------------------------------


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_a_missing_or_empty_line_keeps_the_default_without_a_warning(
    raw: str | None,
) -> None:
    source = {} if raw is None else dict.fromkeys(LONGER, raw)
    assert WaitTimes.from_env(source) == WaitTimes()
    assert chosen(WaitTimes()) == (None,) * 4


@every_wait
def test_both_ends_of_the_range_are_allowed(wait: WaitTime) -> None:
    for seconds in (wait.default_seconds, *wait.slow_seconds, wait.maximum_seconds):
        waits = WaitTimes.from_env({wait.variable: f" {seconds:g} "})
        assert waits.ms(wait) == seconds * 1000
        assert waits.warnings == ()


@every_wait
@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("below", "out_of_range"),
        ("above", "out_of_range"),
        ("0", "out_of_range"),
        ("9" * 400, "not_a_number"),  # `float` makes it infinite.
        ("-7", "not_a_number"),
        ("+7", "not_a_number"),
        ("7,5", "not_a_number"),
        ("1e1", "not_a_number"),
        ("1_0", "not_a_number"),
        ("7.", "not_a_number"),
        ("7 s", "not_a_number"),
        ("nan", "not_a_number"),
        ("inf", "not_a_number"),
        ("TRUE", "not_a_number"),
        ("\u0667", "not_a_number"),  # An Arabic seven, which `float` reads as 7.
    ],
)
def test_an_invalid_line_keeps_the_default_with_a_warning(
    wait: WaitTime, raw: str, reason: str
) -> None:
    text = {
        "below": f"{wait.default_seconds - 0.001:.3f}",
        "above": f"{wait.maximum_seconds + 0.001:.3f}",
    }.get(raw, raw)
    waits = WaitTimes.from_env({wait.variable: text})
    assert chosen(waits) == (None,) * 4
    assert [(one.wait, one.reason) for one in waits.warnings] == [(wait, reason)]


@every_wait
@pytest.mark.parametrize(
    ("value", "reason"),
    [
        (True, "not_a_number"),
        (False, "not_a_number"),
        (None, "not_a_number"),
        ("7.5", "not_a_number"),
        ([7.5], "not_a_number"),
        ({"seconds": 7.5}, "not_a_number"),
        (float("nan"), "not_a_number"),
        (float("inf"), "not_a_number"),
        (float("-inf"), "not_a_number"),
        (-1, "out_of_range"),
        (10**400, "out_of_range"),
    ],
)
def test_a_value_of_another_type_is_not_a_number(
    wait: WaitTime, value: object, reason: str
) -> None:
    assert wait.problem(value) == reason


def test_one_invalid_line_does_not_change_the_other_waits() -> None:
    waits = WaitTimes.from_env(LONGER | {SALE_RESULT.variable: "99"})
    assert chosen(waits) == (7_500, 12_000, None, 15_000)
    assert [warning.wait for warning in waits.warnings] == [SALE_RESULT]


# --- From the settings to a run -----------------------------------------------------------


def test_the_waits_reach_every_kind_of_run_configuration() -> None:
    settings = AppSettings.from_env(
        LONGER
        | {
            "OPERATOR_2_ID": "operator_02",
            "EMAIL_2": "two@example.invalid",
            "PIN_2": "fixture-two",
            "NIK_2": "001",
        },
        load_env_file=False,
    )
    assert chosen(settings.waits) == LONGER_MS
    config = Config(settings=settings)
    (account,) = config.account_configs()
    (context,) = config.account_run_contexts()
    assert isinstance(context, AccountRunContext)
    for holder in (config, account, context, context.to_settings()):
        assert waits_of(holder) == settings.waits


def test_a_configuration_without_waits_keeps_every_default() -> None:
    for config in (None, SimpleNamespace(), SimpleNamespace(waits=None), Mock()):
        assert waits_of(config) == WaitTimes()


def _database_settings(**waits: float) -> RuntimeSettings:
    return RuntimeSettings(
        url_application="http://127.0.0.1:8001",
        headless=True,
        mask_nik=True,
        max_concurrent_accounts=None,
        customer_update_min_interval_seconds=0.0,
        customer_update_jitter_seconds=0.0,
        max_batch_size=100,
        batch_retention_days=30,
        max_attempts=3,
        database_queue_enabled=False,
        version=1,
        updated_at=Mock(),
        **waits,
    )


def test_an_api_run_uses_the_database_waits_and_never_the_dotenv_lines() -> None:
    """The worker first drops the `.env` lines, then adds the database's settings."""
    assert all(_DATABASE_OWNED.search(name) for name in LONGER)
    assert not _DATABASE_OWNED.search("TASKBOT_WAIT_SECONDS")
    assert not _DATABASE_OWNED.search("TASKBOT_API_TOKEN")

    saved = dict(zip(WAIT_FIELDS, (3.5, 12.25, 30.0, 5.0), strict=True))
    environment = run_environment(_database_settings(**saved), [])
    waits = AppSettings.from_env(environment, load_env_file=False).waits
    assert chosen(waits) == (3_500, 12_250, 30_000, 5_000)
    assert waits.warnings == ()


def test_an_api_run_without_migration_013_keeps_every_default() -> None:
    environment = run_environment(_database_settings(), [])
    assert not LONGER.keys() & environment.keys()
    assert AppSettings.from_env(environment, load_env_file=False).waits == WaitTimes()


# --- The warning --------------------------------------------------------------------------


def test_the_warning_names_the_setting_and_never_the_value(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    request.addfinalizer(logger.remove)
    metadata = configure_logging(log_dir=str(tmp_path), run_id="wait-warnings")
    pasted = "synthetic-secret-in-the-wrong-line"
    waits = WaitTimes.from_env(
        {SALE_RESULT.variable: pasted, LOGIN_STOCK.variable: "31415"}
    )
    log_wait_warnings(waits, logger)
    log_wait_warnings(WaitTimes.from_env(LONGER), logger)
    logger.complete()
    text = Path(metadata["json_log_path"]).read_text("utf-8")
    assert pasted not in text and "31415" not in text
    records = [json.loads(line) for line in text.splitlines()]
    warned = [one for one in records if "wait_default_used" in json.dumps(one)]
    assert len(warned) == 2
    first, second = (json.dumps(one) for one in warned)
    assert SALE_RESULT.variable in first and "is not a number such as 7.5" in first
    assert "default of 10 seconds (allowed: 10 to 30)" in first
    assert LOGIN_STOCK.variable in second and "is outside its range" in second


# --- Where a run uses them ----------------------------------------------------------------


class _Picture:
    """A puzzle picture that notes how long the code was ready to wait for it."""

    def __init__(self, waited: list[int]) -> None:
        self.waited = waited

    def wait_for(self, *, state: str, timeout: int) -> None:
        assert state == "attached"
        self.waited.append(timeout)

    def get_attribute(self, _name: str) -> str:
        return f"data:image/png;base64,picture-{len(self.waited)}"


@pytest.mark.parametrize(
    ("first_ms", "expected"),
    [(None, [5_000] * 10), (12_000, [12_000] * 2 + [5_000] * 8)],
)
def test_only_the_first_two_pictures_wait_longer(
    monkeypatch: pytest.MonkeyPatch, first_ms: int | None, expected: list[int]
) -> None:
    """Two retries ask eight more times: for the old pictures, then for the new ones."""
    waited: list[int] = []

    def capture(_page: object) -> PuzzleImageCapture:
        helper = PuzzleImageCapture.__new__(PuzzleImageCapture)
        helper.stamp = "stamp"
        helper.piece_bg = helper.piece_img = _Picture(waited)  # type: ignore[assignment]
        return helper

    monkeypatch.setattr(
        PuzzleImageCapture,
        "_save_data_uri_image_from_src",
        lambda *_args, **_kwargs: (Path("picture.png"), object()),
    )
    service = PuzzleService(
        page=object(),
        dashboard=Mock(),
        operator_email="tester@example.invalid",
        helpers_factory=capture,
        puzzle_solver_factory=lambda **_: SimpleNamespace(discern_xy=Mock()),
        slider_solver=Mock(return_value=False),
        max_attempts=3,
        max_wait_success_ms=3500,
        retry_modal_timeout_ms=0,
        refresh_timeout_ms=5000,
        retry_process="proses_penjualan",
        log_func=lambda *_args, **_kwargs: None,
        first_image_timeout_ms=first_ms,
    )
    assert service.solve("fixture").attempts == 3
    assert waited == expected


def test_a_missing_picture_is_the_same_error_after_a_longer_wait() -> None:
    helper = PuzzleImageCapture.__new__(PuzzleImageCapture)
    helper.piece_bg = Mock()
    helper.piece_bg.wait_for.side_effect = PlaywrightTimeoutError("synthetic")
    with pytest.raises(RuntimeError, match="Puzzle background image not found"):
        helper.get_puzzle_image_sources(12_000)
    helper.piece_bg.wait_for.assert_called_once_with(state="attached", timeout=12_000)


def _processor(source: dict[str, str]) -> Any:
    processor = transaction_processor.TransactionProcessor.__new__(
        transaction_processor.TransactionProcessor
    )
    processor.config = SimpleNamespace(  # type: ignore[assignment]
        email_user="tester@example.invalid", waits=WaitTimes.from_env(source)
    )
    processor.operator_id = "operator_01"
    processor.page = processor.dashboard = processor.reporter = Mock()
    return processor


@pytest.mark.parametrize(
    ("source", "expected"),
    [({}, (3_500, None)), (LONGER, (7_500, 12_000))],
    ids=["default", "longer"],
)
def test_the_puzzle_service_gets_the_waits_of_the_run(
    source: dict[str, str], expected: tuple[int, int | None]
) -> None:
    service = _processor(source)._get_puzzle_service()
    assert (service.max_wait_success_ms, service.first_image_timeout_ms) == expected


@pytest.mark.parametrize(
    ("source", "arguments"),
    [({}, {}), (LONGER, {"timeout_ms": 20_000})],
    ids=["default", "longer"],
)
def test_a_sale_without_evidence_stays_unconfirmed_after_any_wait(
    source: dict[str, str], arguments: dict[str, int]
) -> None:
    """F836: the wait changes when TaskBot gives up, never what a timeout means."""
    processor = _processor(source)
    processor._unconfirmed_transaction_niks = set()
    processor._confirmed_success_niks = set()
    processor._record_unconfirmed_transaction = Mock()
    page = Mock()
    page.wait_for_transaction_outcome.return_value = TransactionOutcome(
        "unknown", "confirmation_timeout"
    )
    run = SimpleNamespace(nik="fixture", started_at="now", customer_information=None)
    processor._confirm_sale(run, SimpleNamespace(sale_page=page, puzzle=None))
    page.wait_for_transaction_outcome.assert_called_once_with(**arguments)
    processor._record_unconfirmed_transaction.assert_called_once()
    assert processor._unconfirmed_transaction_niks == {"fixture"}
    assert processor._confirmed_success_niks == set()


@pytest.mark.parametrize(
    ("source", "arguments"),
    [({}, {}), (LONGER, {"timeout_ms": 15_000})],
    ids=["default", "longer"],
)
def test_the_first_login_waits_for_the_stock(
    monkeypatch: pytest.MonkeyPatch, source: dict[str, str], arguments: dict[str, int]
) -> None:
    dashboard = Mock(spec=Dashboard)
    dashboard.get_profile_name.return_value = "Operator"
    monkeypatch.setattr(playwright_session, "Login", Mock())
    monkeypatch.setattr(playwright_session, "Dashboard", Mock(return_value=dashboard))
    session = playwright_session.PlaywrightSession(
        SimpleNamespace(  # type: ignore[arg-type]
            headless=True,
            url_application="https://app.test",
            email_user="operator@example.invalid",
            pin_user="123456",
            operator_id="operator_01",
            waits=WaitTimes.from_env(source),
        )
    )
    monkeypatch.setattr(session, "require_page", Mock())
    monkeypatch.setattr(session, "_start_interaction_diagnostics", Mock())
    session.initialize_session()
    dashboard.get_current_stock.assert_called_once_with(**arguments)


def test_the_command_line_run_reads_the_waits_and_logs_the_warning(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    request: pytest.FixtureRequest,
) -> None:
    """`main()` from the environment to the account, with only the browser left out."""
    request.addfinalizer(logger.remove)
    source = LONGER | {
        "OPERATOR_1_ID": "operator_01",
        "EMAIL_1": "one@example.invalid",
        "PIN_1": "fixture-one",
        "NIK_1": "9999000000000001",
        "URL_APPLICATION": "http://127.0.0.1:1",
        LOGIN_STOCK.variable: "synthetic-wrong-value",
    }
    for name, value in source.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(tmp_path)
    seen: list[Any] = []

    def process(accounts: list[Any], **_: object) -> list[tuple[str, bool]]:
        seen.extend(accounts)
        raise RuntimeError("Synthetic stop before the browser")

    monkeypatch.setattr(taskbot_main, "load_environment", Mock())
    monkeypatch.setattr(taskbot_main, "_write_run_meta", Mock())
    monkeypatch.setattr(taskbot_main, "process_accounts", process)
    configured: list[dict[str, Any]] = []

    def logging_in_the_scratch_folder(*, run_context: Any) -> dict[str, Any]:
        configured.append(
            configure_logging(log_dir=str(tmp_path), run_id=run_context.run_id)
        )
        return configured[-1]

    monkeypatch.setattr(
        taskbot_main, "configure_logging", logging_in_the_scratch_folder
    )
    with pytest.raises(RuntimeError, match="Synthetic stop"):
        taskbot_main.main()
    (account,) = seen
    assert chosen(waits_of(account)) == (7_500, 12_000, 20_000, None)
    text = Path(configured[0]["json_log_path"]).read_text("utf-8")
    assert text.count("settings.wait_default_used") >= 1
    assert LOGIN_STOCK.variable in text and "synthetic-wrong-value" not in text
