"""The Rekap shadow hook is off by default and can never change an account run."""

import asyncio
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar, Literal
from unittest.mock import Mock

import pytest

from src.business_workflow.operator_run import rekap_reader, rekap_run
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.business_workflow.operator_run.rekap_matching import RekapError
from src.business_workflow.operator_run.rekap_reader import (
    DETAIL_API,
    REPORT_API,
    SUMMARY_API,
    BrowserReader,
    Budget,
    leave_unconnected,
    read_key,
)
from src.business_workflow.operator_run.rekap_run import ShadowRun
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.shared.transaction_outcome import DASHBOARD_UNUSABLE, STOPPED_BY_OWNER
from src.web_automation.browser_session.playwright_session import PlaywrightSession
from src.web_automation.browser_session.session_state import SessionExpiredError
from src.web_automation.pages.rekap_navigation import DASHBOARD as DASHBOARD_NAV
from src.web_automation.pages.rekap_navigation import REPORT as REPORT_NAV

NUMBER = "3174000000001473"
NAME = "Synthetic Shopper"
ORIGIN = ("http", "127.0.0.1:8123")


class Logger:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.messages: list[str] = []

    def bind(self, **kwargs):
        self.events.append(kwargs)
        return self

    def info(self, message: str, *args, **kwargs) -> None:
        self.messages.append(message)

    warning = exception = info


class Reporter:
    def __init__(self, *, operator: str, run_dir: Path) -> None:
        self.operator = operator
        self.run_dir = str(run_dir)
        self.rows = [
            SimpleNamespace(
                status="completed",
                error_label="",
                nik=NUMBER,
                nama_pengguna=NAME,
                jenis_pengguna="Rumah Tangga",
                started_at="2026-12-05T10:00:00+07:00",
                finished_at="2026-12-05T10:00:09+07:00",
            )
        ]

    def write_files(self) -> None:
        pass

    def print_summary(self) -> None:
        pass


class Session:
    prepared: bool | BaseException = False
    created: ClassVar[list[dict]] = []
    prepare_calls = 0

    def __init__(self, config, **kwargs) -> None:
        self.config = config
        Session.created.append(kwargs)

    def __enter__(self):
        return self

    def __exit__(self, *args) -> Literal[False]:
        return False

    def initialize_session(self) -> None:
        pass

    def require_page(self):
        return "page"

    def prepare_rekap_shadow(self) -> bool:
        Session.prepare_calls += 1
        if isinstance(self.prepared, BaseException):
            raise self.prepared
        return self.prepared


@pytest.fixture(autouse=True)
def fresh_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Session, "created", [])
    monkeypatch.setattr(Session, "prepare_calls", 0)


class Processor:
    reason: str | None = None

    def __init__(self, config, page, reporter, limiter) -> None:
        self.reporter = reporter

    def process_all_niks(self) -> str | None:
        return self.reason


def _run(tmp_path: Path, logger: Logger) -> tuple[object, dict, list[Processor]]:
    processors: list[Processor] = []

    def processor_factory(*args) -> Processor:
        processors.append(Processor(*args))
        return processors[-1]

    outcome: dict = {}
    runner = AccountRunner(
        reporter_factory=lambda *, operator: Reporter(
            operator=operator, run_dir=tmp_path
        ),
        limiter_factory=Mock,
        browser_session_factory=Session,
        transaction_processor_factory=processor_factory,
        logger=logger,
        outcome=outcome,
    )
    result = runner.run(
        SimpleNamespace(
            operator_id="operator_01",
            email_user="operator@example.invalid",
            url_application="http://127.0.0.1:8123",
            nik=[NUMBER],
        )
    )
    return result, outcome, processors


def _base_events(logger: Logger) -> list[str]:
    return [e["event"] for e in logger.events if e["event"] != "account.rekap_shadow"]


@pytest.mark.parametrize("switch", [None, "0", "", "true", "yes"])
def test_switch_off_creates_no_shadow_and_no_callback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, switch: str | None
) -> None:
    if switch is None:
        monkeypatch.delenv("TASKBOT_REKAP_SHADOW", raising=False)
    else:
        monkeypatch.setenv("TASKBOT_REKAP_SHADOW", switch)
    shadow = Mock(side_effect=AssertionError("ShadowRun must not be created"))
    monkeypatch.setattr(rekap_run, "start", shadow)

    logger = Logger()
    result, _outcome, processors = _run(tmp_path, logger)

    assert result == ("operator_01", True)
    assert not hasattr(processors[0], "rekap_pre_click")
    assert not list(tmp_path.rglob("rekap-shadow.json"))
    assert "account.rekap_shadow" not in [e["event"] for e in logger.events]
    shadow.assert_not_called()
    # The session gets no shadow request, so it keeps its normal context.
    assert Session.created == [{}]


@pytest.mark.parametrize(
    "prepared,reason",
    [
        (False, "diagnostics_or_guard_unavailable"),
        (RuntimeError(f"browser closed while searching {NUMBER}"), "shadow_failed"),
        (RekapError("session_lost"), "session_lost"),
    ],
)
def test_shadow_failure_leaves_the_run_outcome_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, prepared, reason: str
) -> None:
    monkeypatch.delenv("TASKBOT_REKAP_SHADOW", raising=False)
    off_logger = Logger()
    off = _run(tmp_path / "off", off_logger)

    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    monkeypatch.setattr(Session, "prepared", prepared)
    on_logger = Logger()
    (tmp_path / "on").mkdir()
    on = _run(tmp_path / "on", on_logger)

    assert on[:2] == off[:2]
    assert _base_events(on_logger) == _base_events(off_logger)
    assert getattr(on[2][0], "rekap_pre_click", None) is not None
    raw = (tmp_path / "on" / "rekap-shadow.json").read_text(encoding="utf-8")
    assert reason in json.loads(raw)["reasons"]
    shadow_logs = [e for e in on_logger.events if e["event"] == "account.rekap_shadow"]
    assert len(shadow_logs) == 1
    assert reason in shadow_logs[0]["reasons"]
    for text in (raw, str(on_logger.events), str(on_logger.messages)):
        assert NUMBER not in text and NAME not in text


def test_shadow_writes_once_and_never_raises(tmp_path: Path) -> None:
    logger = Logger()
    reporter = Reporter(operator="operator_01", run_dir=tmp_path / "missing")
    shadow = ShadowRun(reporter, None, logger)

    shadow.run(object(), "http://127.0.0.1:8123")
    shadow.skip("no_session")

    shadow_logs = [e for e in logger.events if e["event"] == "account.rekap_shadow"]
    assert len(shadow_logs) == 1
    assert "shadow_artifact_write_failed" in shadow_logs[0]["reasons"]
    assert not (tmp_path / "missing").exists()


def test_pre_click_failure_is_recorded_without_raising(tmp_path: Path) -> None:
    def broken_event_id() -> str:
        raise RuntimeError("journal unavailable")

    syncer = SimpleNamespace(shadow_active_event_id=broken_event_id)
    shadow = ShadowRun(Reporter(operator="o", run_dir=tmp_path), syncer, Logger())

    shadow.pre_click(NUMBER, "2026-12-05T10:00:00+07:00", object())  # type: ignore[arg-type]

    assert shadow.evidence_incomplete and not shadow.clicks
    assert rekap_run.event_id_value("not-a-uuid") is None


def _url(path: str, query: str, origin: tuple[str, str] = ORIGIN) -> str:
    return f"{origin[0]}://{origin[1]}{path}?{query}"


DAY = "startDate=2026-12-05&endDate=2026-12-05"
DETAIL_ID = "A" * 88


@pytest.mark.parametrize(
    "url,expected",
    [
        (_url(SUMMARY_API, DAY), (SUMMARY_API, "")),
        (_url(REPORT_API, f"search=&sort=latest&{DAY}"), (REPORT_API, "")),
        (_url(REPORT_API, f"search={NUMBER}&sort=latest&{DAY}"), (REPORT_API, NUMBER)),
        (
            _url(DETAIL_API, f"{DAY}&customerReportId={DETAIL_ID}"),
            (DETAIL_API, DETAIL_ID),
        ),
        (_url(SUMMARY_API, DAY, ("http", "127.0.0.1:9999")), None),
        (_url(SUMMARY_API, DAY, ("https", "127.0.0.1:8123")), None),
        (_url("/general/v1/transactions/cancel", DAY), None),
        (_url(SUMMARY_API, f"{DAY}&page=2"), None),
        (_url(SUMMARY_API, f"{DAY}&startDate=2026-12-04"), None),
        (_url(SUMMARY_API, DAY) + "#x", None),
        (_url(SUMMARY_API, "startDate=2026-12-06&endDate=2026-12-05"), None),
        (_url(SUMMARY_API, "startDate=2026-13-01&endDate=2026-13-01"), None),
        (_url(REPORT_API, f"search=12345&sort=latest&{DAY}"), None),
        (_url(REPORT_API, f"search=&sort=oldest&{DAY}"), None),
        (_url(DETAIL_API, f"{DAY}&customerReportId=short"), None),
        (_url(DETAIL_API, f"{DAY}&customerReportId={DETAIL_ID}&cursor=2"), None),
    ],
)
def test_guard_allows_only_known_read_shapes(url: str, expected) -> None:
    key = read_key(url, ORIGIN)
    if expected is None:
        assert key is None
    else:
        assert key is not None
        assert (key.path, key.selector) == expected
        assert key.start == key.end == date(2026, 12, 5)


def test_budget_caps_requests_and_time(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [100.0]
    monkeypatch.setattr(
        "src.business_workflow.operator_run.rekap_reader.monotonic", lambda: clock[0]
    )
    budget = Budget(Settings(seconds=10, requests=3, interval_ms=500))

    for _ in range(3):
        budget.consume()
    assert budget.next_request == pytest.approx(100.5)
    with pytest.raises(RekapError, match="request_budget_exhausted"):
        budget.consume()

    assert budget.milliseconds() == 8000
    clock[0] = 109.5
    assert budget.milliseconds() == 500
    clock[0] = 110.0
    with pytest.raises(RekapError, match="time_budget_exhausted"):
        budget.milliseconds()


def _shadow_reasons(tmp_path: Path) -> list[str]:
    raw = (tmp_path / "rekap-shadow.json").read_text(encoding="utf-8")
    return json.loads(raw)["reasons"]


def _compare_with_switch_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[tuple, tuple, Logger, Logger]:
    monkeypatch.delenv("TASKBOT_REKAP_SHADOW", raising=False)
    off_logger = Logger()
    (tmp_path / "off").mkdir()
    off = _run(tmp_path / "off", off_logger)
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    on_logger = Logger()
    (tmp_path / "on").mkdir()
    on = _run(tmp_path / "on", on_logger)
    return off, on, off_logger, on_logger


@pytest.mark.parametrize("reason", [DASHBOARD_UNUSABLE, STOPPED_BY_OWNER])
def test_early_stops_skip_the_shadow_without_reading(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reason: str
) -> None:
    monkeypatch.setattr(Processor, "reason", reason)
    monkeypatch.setattr(Session, "prepared", True)
    off, on, off_logger, on_logger = _compare_with_switch_off(monkeypatch, tmp_path)

    assert on[:2] == off[:2]
    assert _base_events(on_logger) == _base_events(off_logger)
    assert Session.prepare_calls == 0
    assert _shadow_reasons(tmp_path / "on") == [reason]
    assert Session.created == [{}, {"rekap_shadow": True}]


class GreenletExitLike(BaseException):
    """Stands in for greenlet.GreenletExit, a BaseException subclass."""


@pytest.mark.parametrize(
    "error", [asyncio.CancelledError(), GreenletExitLike(), GeneratorExit()]
)
def test_base_exceptions_from_the_shadow_never_change_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: BaseException
) -> None:
    monkeypatch.setattr(Session, "prepared", error)
    off, on, off_logger, on_logger = _compare_with_switch_off(monkeypatch, tmp_path)

    assert on[:2] == off[:2] == (("operator_01", True), off[1])
    assert _base_events(on_logger) == _base_events(off_logger)
    assert "shadow_failed" in _shadow_reasons(tmp_path / "on")


@pytest.mark.parametrize("error", [asyncio.CancelledError(), GreenletExitLike()])
def test_base_exception_while_writing_never_escapes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: BaseException
) -> None:
    def explode(self, comparison) -> None:
        raise error

    monkeypatch.setattr(ShadowRun, "_write", explode)
    off, on, off_logger, on_logger = _compare_with_switch_off(monkeypatch, tmp_path)

    assert on[:2] == off[:2]
    assert _base_events(on_logger) == _base_events(off_logger)


@pytest.mark.parametrize("error", [KeyboardInterrupt(), SystemExit(3)])
def test_interpreter_stops_still_reach_the_runner(
    tmp_path: Path, error: BaseException
) -> None:
    session = Session(None)
    session.prepared = error
    shadow = ShadowRun(Reporter(operator="o", run_dir=tmp_path), None, Logger())
    with pytest.raises(type(error)):
        shadow.run(session, "http://127.0.0.1:8123")


def test_base_exception_in_pre_click_is_recorded(tmp_path: Path) -> None:
    def cancelled() -> str:
        raise asyncio.CancelledError

    syncer = SimpleNamespace(shadow_active_event_id=cancelled)
    shadow = ShadowRun(Reporter(operator="o", run_dir=tmp_path), syncer, Logger())
    shadow.pre_click(NUMBER, "2026-12-05T10:00:00+07:00", object())  # type: ignore[arg-type]
    assert shadow.evidence_incomplete


def test_cause_chain_walk_survives_a_cycle() -> None:
    first, second = RuntimeError("a"), RuntimeError("b")
    first.__cause__, second.__cause__ = second, first
    assert rekap_run.session_expired(first) is False
    expired = RuntimeError("c")
    expired.__cause__ = SessionExpiredError("gone")
    assert rekap_run.session_expired(expired) is True


def test_crash_and_review_paths_are_contained(tmp_path: Path) -> None:
    class CauseRaises(RuntimeError):
        @property
        def __cause__(self):
            raise asyncio.CancelledError

    shadow = ShadowRun(Reporter(operator="o", run_dir=tmp_path), None, Logger())
    shadow.after_crash(CauseRaises())
    assert _shadow_reasons(tmp_path) == ["shadow_failed"]


class FakeRequest:
    def __init__(
        self,
        url: str,
        method: str = "GET",
        *,
        navigation: bool = False,
        frame: object = "main",
    ) -> None:
        self.url = url
        self.method = method
        self.headers: dict[str, str] = {}
        self.redirected_from = None
        self.frame = frame
        self._navigation = navigation

    def is_navigation_request(self) -> bool:
        return self._navigation


class FakeRoute:
    def __init__(self, request: FakeRequest) -> None:
        self.request = request
        self.calls: list[str] = []

    def abort(self) -> None:
        self.calls.append("abort")

    def fetch(self, **kwargs):
        self.calls.append("fetch")
        raise AssertionError("a blocked request must never be fetched")

    def fulfill(self, **kwargs) -> None:
        self.calls.append("fulfill")


def _reader(shop_url: str = "http://127.0.0.1:8123") -> BrowserReader:
    page = SimpleNamespace(main_frame="main")
    return BrowserReader(page, shop_url, Settings())  # type: ignore[arg-type]


SHOP = "http://127.0.0.1:8123"
SUMMARY_URL = f"{SHOP}{SUMMARY_API}?{DAY}"
REPORT_URL = f"{SHOP}{REPORT_API}?search=&sort=latest&{DAY}"
RECAP_DOCUMENT = f"{SHOP}{REPORT_NAV}?mode=saleRecap"


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "HEAD"])
@pytest.mark.parametrize(
    "url,navigation",
    [
        (SUMMARY_URL, False),
        (REPORT_URL, False),
        (RECAP_DOCUMENT, True),
        (f"{SHOP}{DASHBOARD_NAV}", True),
    ],
)
def test_non_get_to_allowlisted_paths_is_aborted(
    method: str, url: str, navigation: bool
) -> None:
    reader = _reader()
    # The same request with GET is accepted: queued or sent.
    assert read_key(url, reader.api_origin) is not None or reader.document_allowed(url)
    route = FakeRoute(FakeRequest(url, method, navigation=navigation))
    reader.route(route)  # type: ignore[arg-type]
    assert route.calls == ["abort"]
    assert not reader.pending
    assert reader.failure is None


def test_get_to_allowlisted_data_path_is_queued_not_sent() -> None:
    reader = _reader()
    route = FakeRoute(FakeRequest(SUMMARY_URL))
    reader.route(route)  # type: ignore[arg-type]
    assert route.calls == []
    assert len(reader.pending) == 1


def test_https_shop_reads_data_only_from_the_api_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(rekap_reader.API_ORIGIN_SETTING, "https://api.shop-api.test")
    reader = _reader("https://shop.example.invalid")
    assert reader.api_origin == ("https", "api.shop-api.test")
    api = f"https://api.shop-api.test{SUMMARY_API}?{DAY}"
    for url, queued in (
        (api, True),
        (f"https://shop.example.invalid{SUMMARY_API}?{DAY}", False),
        (f"http://api.shop-api.test{SUMMARY_API}?{DAY}", False),
        (f"https://api.shop-api.test.invalid{SUMMARY_API}?{DAY}", False),
        (f"https://other.shop-api.test{SUMMARY_API}?{DAY}", False),
        (f"https://api.shop-api.test:8443{SUMMARY_API}?{DAY}", False),
    ):
        route = FakeRoute(FakeRequest(url))
        reader.route(route)  # type: ignore[arg-type]
        assert (route.calls == []) is queued, url
    assert len(reader.pending) == 1
    assert reader.document_allowed(f"https://shop.example.invalid{REPORT_NAV}?x=1")
    assert not reader.document_allowed(f"https://api.shop-api.test{REPORT_NAV}")
    assert not reader.document_allowed(f"http://shop.example.invalid{REPORT_NAV}")


def test_websocket_handlers_never_close_or_connect_while_reading() -> None:
    socket = Mock()
    leave_unconnected(socket)
    assert socket.mock_calls == []

    session = PlaywrightSession(SimpleNamespace(headless=True), rekap_shadow=True)  # type: ignore[arg-type]
    session._rekap_read_only = True
    session._route_shop_socket(socket)
    assert socket.mock_calls == []

    session._rekap_read_only = False
    socket.connect_to_server.side_effect = RuntimeError("ws://private")
    session._route_shop_socket(socket)  # must not raise or print
    assert session._shop_sockets == []


def test_session_ignores_the_environment_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "1")
    config = SimpleNamespace(headless=True)
    assert not PlaywrightSession(config)._rekap_shadow_enabled  # type: ignore[arg-type]
    assert PlaywrightSession(config, rekap_shadow=True)._rekap_shadow_enabled  # type: ignore[arg-type]


def test_redirected_request_to_allowlisted_path_is_aborted() -> None:
    reader = _reader()
    request = FakeRequest(SUMMARY_URL)
    request.redirected_from = FakeRequest(f"{SHOP}/elsewhere")  # type: ignore[assignment]
    route = FakeRoute(request)
    reader.route(route)  # type: ignore[arg-type]
    assert route.calls == ["abort"]
    assert not reader.pending
