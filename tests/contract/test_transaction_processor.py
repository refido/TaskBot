import asyncio
import csv
import json
import uuid
from contextlib import closing, nullcontext
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import pytest
from playwright.sync_api import Page

from main import _aggregate_run_status
from src.business_workflow.customer_transaction import transaction_processor
from src.business_workflow.customer_transaction.transaction_prechecks import (
    TransactionPrechecksService,
)
from src.business_workflow.operator_run.account_runner import AccountRunner
from src.business_workflow.pacing.rate_limiter import SkipRateLimiter
from src.business_workflow.session_recovery.session_recovery import (
    DashboardRecoveryError,
    SessionRecoveryService,
)
from src.controllers import run_execution
from src.database.operator_quota_store.operator_store import (
    DatabaseConfig,
    OperatorDatabaseManager,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery import recover_quota, report_syncer
from src.puzzle_solving.puzzle_solving_service import PuzzleService, PuzzleSolveOutcome
from src.reporting.transaction_report_coordinator import TransactionReporter
from src.shared.config import Config
from src.shared.customer_workflow import (
    CustomerState,
    CustomerUpdateLoopError,
    PrecheckAction,
)
from src.shared.logging_utils import configure_logging, logger
from src.shared.privacy import display_nik, set_nik_masking
from src.shared.transaction_outcome import SaleRouteDiagnostics, TransactionOutcome
from src.web_automation.browser_session.session_state import SessionExpiredError
from src.web_automation.pages.dashboard_page import Dashboard
from src.web_automation.pages.login_page import Login


class FakePage:
    def __init__(self, url: str = "https://app.test/dashboard") -> None:
        self.url = url
        self.load_states: list[str] = []
        self.timeouts: list[int] = []
        self.visits: list[str] = []

    def wait_for_load_state(self, state: str) -> None:
        self.load_states.append(state)

    def wait_for_timeout(self, timeout_ms: int) -> None:
        self.timeouts.append(timeout_ms)

    def goto(self, url: str) -> None:
        self.visits.append(url)
        self.url = url


class FakeReporter:
    def __init__(self) -> None:
        self.started: list[str] = []
        self.complete_calls: list[tuple[str, str, dict]] = []
        self.error_calls: list[tuple[str, str, Exception, dict]] = []
        self.failed_puzzle_calls: list[tuple[str, str, Exception, dict]] = []
        self.retry_calls: list[tuple[str, dict]] = []
        self.workflow_calls: list[tuple[str, dict]] = []
        self.out_of_stock_calls: list[tuple[str, str, dict]] = []
        self.skip_calls: list[tuple[str, str, str, dict]] = []

    def start_item(self, nik: str) -> str:
        self.started.append(nik)
        return "started-at"

    def complete(self, nik: str, started_at: str, **kwargs) -> None:
        self.complete_calls.append((nik, started_at, kwargs))

    def error(self, nik: str, started_at: str, exc: Exception, **kwargs) -> None:
        self.error_calls.append((nik, started_at, exc, kwargs))

    def failed_puzzle_solve(
        self, nik: str, started_at: str, exc: Exception, **kwargs
    ) -> None:
        self.failed_puzzle_calls.append((nik, started_at, exc, kwargs))

    def record_retry(self, nik: str, **kwargs) -> None:
        self.retry_calls.append((nik, kwargs))

    def record_workflow_event(self, nik: str, **kwargs) -> None:
        self.workflow_calls.append((nik, kwargs))

    def skip_out_of_stock(self, nik: str, started_at: str, **kwargs) -> None:
        self.out_of_stock_calls.append((nik, started_at, kwargs))

    def skip(self, nik: str, started_at: str, skip_type: str, **kwargs) -> None:
        self.skip_calls.append((nik, started_at, skip_type, kwargs))

    def skip_needs_update(self, nik, started_at, **kwargs):
        self.skip(nik, started_at, "need updated customer data", **kwargs)

    def skip_max_kuota(self, nik, started_at, **kwargs):
        self.skip(nik, started_at, "max_kuota", **kwargs)


class ConfirmedSalePage:
    def wait_for_transaction_outcome(self):
        return TransactionOutcome("completed", evidence="KEMBALI KE HALAMAN UTAMA")


class FakeLimiter:
    def __init__(self) -> None:
        self.wait_calls = 0
        self.success_calls = 0
        self.skip_calls = 0
        self.update_actions: list[str] = []

    def wait_if_needed(self, page) -> None:
        self.wait_calls += 1

    def record_success(self) -> None:
        self.success_calls += 1

    def record_skip(self) -> None:
        self.skip_calls += 1

    def wait_before_update_action(self, page, action: str) -> None:
        self.update_actions.append(action)


class FakeDashboard:
    def __init__(self) -> None:
        self.catat_penjualan_calls: list[str] = []
        self.stock_reads = 0

    def catat_penjualan(self, nik: str) -> str | None:
        self.catat_penjualan_calls.append(nik)
        return None

    def get_current_stock(self) -> str:
        self.stock_reads += 1
        return "12"


class FakeLogin:
    def __init__(self) -> None:
        self.login_calls: list[tuple[str, str]] = []

    def login(self, email_user: str, pin_user: str) -> None:
        self.login_calls.append((email_user, pin_user))


class FakePrecheckService:
    def __init__(self, *, should_skip: bool = False) -> None:
        self.action = PrecheckAction.SKIP if should_skip else PrecheckAction.CONTINUE
        self.precheck_calls: list[tuple[str, str]] = []
        self.blocker_calls: list[str] = []
        self.blocker_timeouts: list[int | None] = []
        self.blocker_customer_information: list[tuple[str, str]] = []

    def handle_pre_checks(
        self, nik: str, started_at: str, *, allow_customer_update: bool = True
    ) -> PrecheckAction:
        self.precheck_calls.append((nik, started_at))
        return self.action

    def check_transaction_blocker(
        self,
        penjualan,
        nik: str,
        started_at: str,
        stage: str,
        *,
        timeout_ms: int | None = None,
        nama_pengguna: str = "",
        jenis_pengguna: str = "",
    ):
        self.blocker_calls.append(stage)
        self.blocker_timeouts.append(timeout_ms)
        self.blocker_customer_information.append((nama_pengguna, jenis_pengguna))
        return SimpleNamespace(should_skip=False, stop_reason=None)


class FakePuzzleService:
    def __init__(self, outcome: PuzzleSolveOutcome) -> None:
        self.outcome = outcome
        self.calls: list[str] = []

    def solve(self, nik: str) -> PuzzleSolveOutcome:
        self.calls.append(nik)
        return self.outcome


class FakeSessionRecoveryService:
    def __init__(self) -> None:
        self.probe_calls: list[tuple[str, bool]] = []
        self.recovery_calls = 0
        self.restore_calls = 0
        self.reset_calls = 0
        self.logged_out_checks = 0

    def probe_if_due(self, *, reason: str, force: bool = False) -> None:
        self.probe_calls.append((reason, force))

    def handle_session_recovery(self) -> None:
        self.recovery_calls += 1

    def recover_dashboard_without_login(self) -> None:
        self.recovery_calls += 1

    def restore_logged_out_session(self) -> None:
        self.restore_calls += 1

    def check_if_logged_out(self) -> bool:
        self.logged_out_checks += 1
        return False

    def reset_probe(self) -> None:
        self.reset_calls += 1


def _build_processor(
    *,
    reporter: FakeReporter | None = None,
    limiter: FakeLimiter | None = None,
    dashboard: FakeDashboard | None = None,
    login: FakeLogin | None = None,
    page: FakePage | None = None,
    precheck_service=None,
    puzzle_service=None,
    session_recovery_service=None,
):
    processor = transaction_processor.TransactionProcessor.__new__(
        transaction_processor.TransactionProcessor
    )
    config = SimpleNamespace(
        operator_id="operator_01",
        email_user="tester@example.com",
        pin_user="123456",
        url_application="https://app.test/",
    )
    processor.config = cast(Config, config)
    processor.operator_id = "operator_01"
    processor.page = cast(Page, page or FakePage())
    processor.reporter = cast(TransactionReporter, reporter or FakeReporter())
    processor.limiter = cast(SkipRateLimiter, limiter or FakeLimiter())
    processor.dashboard = cast(Dashboard, dashboard or FakeDashboard())
    processor.login = cast(Login, login or FakeLogin())
    processor._precheck_service = precheck_service
    processor._puzzle_service = puzzle_service
    processor._confirmed_success_niks = set()
    processor._unconfirmed_transaction_niks = set()
    processor._session_recovery_service = cast(
        SessionRecoveryService, session_recovery_service or FakeSessionRecoveryService()
    )
    return processor


@pytest.mark.parametrize("mask_nik", [True, False])
@pytest.mark.parametrize("cleanup_failure", [None, "dashboard", "cooldown"])
def test_nik_parsing_failure_persists_skip_and_continues_without_retry(
    tmp_path, request, mask_nik, cleanup_failure
):
    set_nik_masking(mask_nik)
    request.addfinalizer(lambda: set_nik_masking(True))
    request.addfinalizer(logger.remove)
    metadata = configure_logging(log_dir=str(tmp_path), run_id="parsing-run")

    class CleanupPage(FakePage):
        def wait_for_timeout(self, timeout_ms: int) -> None:
            if cleanup_failure == "cooldown" and timeout_ms == 250:
                raise RuntimeError("Page closed during skip cooldown")
            super().wait_for_timeout(timeout_ms)

    page = CleanupPage()

    class UpdateDashboard(FakeDashboard):
        def catat_penjualan(self, nik: str) -> None:
            assert page.url == "https://app.test/dashboard"
            super().catat_penjualan(nik)
            page.url = "https://app.test/update-data-customer"

        def ensure_on_dashboard(self) -> None:
            # A real cleanup failure must not prevent the skip being persisted.
            persisted = [
                json.loads(line)
                for line in reporter.jsonl_path.read_text().splitlines()
            ]
            assert len(persisted) == len(self.catat_penjualan_calls)
            assert persisted[-1]["status"] == "skipped_nik_parsing_failed"
            if cleanup_failure == "dashboard":
                raise AssertionError("Locator expected to be visible: Catat Penjualan")
            page.url = "https://app.test/dashboard"

    reporter = TransactionReporter(
        operator_id="operator_01",
        run_context=SimpleNamespace(run_id="parsing-run", run_dir=metadata["run_dir"]),
    )
    limiter = FakeLimiter()
    dashboard = UpdateDashboard()
    puzzle = FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1))

    class SkipRecovery(FakeSessionRecoveryService):
        def handle_session_recovery(self) -> None:
            super().handle_session_recovery()
            page.goto("https://app.test/dashboard")

    recovery = SkipRecovery()
    component = SimpleNamespace(is_visible=lambda: False)
    prechecks = TransactionPrechecksService(
        page=page,
        dashboard=dashboard,
        reporter=reporter,
        limiter=limiter,
        post_skip_cooldown_ms=250,
        max_kuota_timeout_ms=0,
        zero_stock_timeout_ms=0,
        log_func=lambda *_args, **_kwargs: None,
        consent_page=component,
        customer_update_page=component,
        update_required_modal=component,
        update_confirmation_modal=component,
        update_success_modal=component,
    )
    prechecks.resolve_customer_state = lambda **_kwargs: CustomerState.UPDATE_FORM
    processor = _build_processor(
        reporter=reporter,
        limiter=limiter,
        dashboard=dashboard,
        page=page,
        precheck_service=prechecks,
        puzzle_service=puzzle,
        session_recovery_service=recovery,
    )
    processor.config.nik = ["6507231412869999", "9901011412869999"]

    processor.process_all_niks()

    assert dashboard.catat_penjualan_calls == processor.config.nik
    assert len(reporter.rows) == 2
    assert {row.status for row in reporter.rows} == {"skipped_nik_parsing_failed"}
    reasons = [
        "Gagal parsing kabupaten/kota: Unknown NIK region code: 65.07",
        "Gagal parsing provinsi: Unknown NIK region code: 99",
    ]
    assert [row.reason for row in reporter.rows] == reasons
    assert all(not row.error and not row.error_label for row in reporter.rows)
    assert reporter.retry_events == []
    assert reporter.get_failed_niks() == []
    assert len(reporter.get_skipped_niks_by_type()["nik_parsing_failed"]) == 2
    assert puzzle.calls == []
    assert recovery.recovery_calls == (2 if cleanup_failure else 0)
    assert limiter.skip_calls == 2
    assert limiter.update_actions == []

    items = [json.loads(line) for line in reporter.jsonl_path.read_text().splitlines()]
    with reporter.csv_path.open(encoding="utf-8", newline="") as handle:
        csv_items = list(csv.DictReader(handle))
    events = [
        json.loads(line)
        for line in reporter.workflow_events_path.read_text().splitlines()
    ]
    if cleanup_failure:
        assert [event["event"] for event in events].count(
            "nik_parsing_skip_cleanup_failed"
        ) == 2
        assert [event["event"] for event in events].count(
            "skipped_nik_recovery_succeeded"
        ) == 2
    events = [event for event in events if event["event"] == "nik_parsing_failed"]
    for rows in (items, csv_items, events):
        assert [row["reason"] for row in rows] == reasons
        assert {row["url"] for row in rows} == {"https://app.test/update-data-customer"}
    assert {event["event"] for event in events} == {"nik_parsing_failed"}

    expected_report = {
        "total": 2,
        "by_reason": {
            reason: [display_nik(nik)]
            for reason, nik in zip(reasons, processor.config.nik, strict=True)
        },
    }
    # The operator summary is available immediately, before final snapshots.
    summary = json.loads(reporter.meta_path.read_text(encoding="utf-8"))
    assert summary["nik_parsing_failures"] == expected_report
    assert summary["skipped"] == 2
    assert summary["failed"] == 0
    reporter.write_files()
    reporter.print_summary()
    snapshot = json.loads(reporter.final_json_path.read_text(encoding="utf-8"))
    assert snapshot["nik_parsing_failures"] == expected_report

    logger.complete()
    log_text = Path(metadata["application_log_path"]).read_text(encoding="utf-8")
    failure_lines = [
        line for line in log_text.splitlines() if "| nik.parsing.failed |" in line
    ]
    assert len(failure_lines) == 2
    for line, nik, reason in zip(
        failure_lines, processor.config.nik, reasons, strict=True
    ):
        assert "WARNING" in line
        assert "run_id=parsing-run | operator_id=operator_01" in line
        assert f'nik="{display_nik(nik)}"' in line
        assert f'reason="{reason}"' in line
        assert 'status="skipped_nik_parsing_failed"' in line
    assert 'parsing_field="kabupaten/kota"' in failure_lines[0]
    assert "Gagal parsing NIK (dilewati): 2" in log_text
    records = [
        json.loads(line)["record"]
        for line in Path(metadata["json_log_path"])
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    parsing_records = [
        r["extra"] for r in records if r["extra"]["event"] == "nik.parsing.failed"
    ]
    assert [r["reason"] for r in parsing_records] == reasons
    assert [r["parsing_field"] for r in parsing_records] == [
        "kabupaten/kota",
        "provinsi",
    ]
    if mask_nik:
        for nik in processor.config.nik:
            assert nik not in log_text
            assert nik not in reporter.meta_path.read_text(encoding="utf-8")


def test_failed_recovery_does_not_retry_or_replace_a_recorded_parsing_skip():
    reporter = FakeReporter()
    reason = "Gagal parsing kabupaten/kota: Unknown NIK region code: 65.07"

    class RecordedSkipPrechecks(FakePrecheckService):
        def handle_pre_checks(self, nik, started_at, **kwargs):
            self.precheck_calls.append((nik, started_at))
            reporter.skip(nik, started_at, "nik_parsing_failed", reason=reason)
            return PrecheckAction.SKIP_REQUIRES_RECOVERY

    class FailedRecovery(FakeSessionRecoveryService):
        def handle_session_recovery(self):
            super().handle_session_recovery()
            raise RuntimeError("Hard navigation failed after skip")

    prechecks = RecordedSkipPrechecks()
    recovery = FailedRecovery()
    processor = _build_processor(
        reporter=reporter,
        precheck_service=prechecks,
        session_recovery_service=recovery,
    )

    processor.process_single_nik("6507231412869999")

    assert len(prechecks.precheck_calls) == 1
    assert len(reporter.skip_calls) == 1
    assert reporter.skip_calls[0][3]["reason"] == reason
    assert reporter.error_calls == []
    assert reporter.retry_calls == []
    assert recovery.recovery_calls == 1
    assert reporter.workflow_calls[-1][1]["event"] == "skipped_nik_recovery_failed"
    assert "Hard navigation failed" in reporter.workflow_calls[-1][1]["reason"]


def test_dashboard_zero_stock_records_one_terminal_row_before_stopping():
    class ZeroStockDashboard(FakeDashboard):
        def catat_penjualan(self, nik: str) -> str:
            self.catat_penjualan_calls.append(nik)
            return "zero_stock"

    reporter = FakeReporter()
    processor = _build_processor(
        reporter=reporter,
        dashboard=ZeroStockDashboard(),
    )

    with pytest.raises(transaction_processor.OutOfSellableStockError):
        processor.process_single_nik("3573051412869999")

    assert len(reporter.out_of_stock_calls) == 1
    nik, started_at, payload = reporter.out_of_stock_calls[0]
    assert nik == "3573051412869999"
    assert started_at == "started-at"
    assert "Stok Tabung Kosong" in payload["reason"]


def test_registration_limit_immediately_after_nik_submission_closes_and_skips_once():
    class RegistrationLimitedDashboard(FakeDashboard):
        def __init__(self) -> None:
            super().__init__()
            self.modal_open = False
            self.dismiss_calls = 0
            self.reset_calls = 0

        def catat_penjualan(self, nik: str) -> str:
            self.catat_penjualan_calls.append(nik)
            self.modal_open = True
            return "ready"

        def get_visible_customer_entry(self) -> str:
            return "precheck_modal" if self.modal_open else "unknown"

        def get_visible_precheck_modal(self):
            return "registration_request_limited" if self.modal_open else None

        def read_registration_request_limited_reason_if_present(
            self, detect_timeout=6000
        ):
            if not self.modal_open:
                return None
            return (
                "Terlalu banyak melakukan permintaan pendaftaran untuk NIK "
                "pelanggan ini. Silakan coba lagi di hari berikutnya."
            )

        def dismiss_registration_request_limited_modal(self) -> None:
            self.dismiss_calls += 1
            self.modal_open = False

        def reset_nik_input_or_return_to_dashboard(self, **_kwargs) -> None:
            self.reset_calls += 1

    class HiddenComponent:
        def is_visible(self) -> bool:
            return False

    reporter = FakeReporter()
    limiter = FakeLimiter()
    puzzle = FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1))
    recovery = FakeSessionRecoveryService()
    dashboard = RegistrationLimitedDashboard()
    page = FakePage()
    components = [HiddenComponent() for _ in range(5)]
    prechecks = TransactionPrechecksService(
        page=page,
        dashboard=dashboard,
        reporter=reporter,
        limiter=limiter,
        post_skip_cooldown_ms=0,
        max_kuota_timeout_ms=0,
        zero_stock_timeout_ms=0,
        log_func=lambda *_args, **_kwargs: None,
        consent_page=components[0],
        customer_update_page=components[1],
        update_required_modal=components[2],
        update_confirmation_modal=components[3],
        update_success_modal=components[4],
        login_page_detector=lambda *_args, **_kwargs: False,
    )
    processor = _build_processor(
        reporter=reporter,
        limiter=limiter,
        dashboard=dashboard,
        page=page,
        precheck_service=prechecks,
        puzzle_service=puzzle,
        session_recovery_service=recovery,
    )

    processor.process_single_nik("3573051412869999")

    assert dashboard.catat_penjualan_calls == ["3573051412869999"]
    assert dashboard.dismiss_calls == 1
    assert dashboard.reset_calls == 1
    assert len(reporter.skip_calls) == 1
    assert reporter.skip_calls[0][2] == "registration_request_limited"
    assert reporter.complete_calls == []
    assert reporter.error_calls == []
    assert reporter.retry_calls == []
    assert puzzle.calls == []
    assert recovery.recovery_calls == 0
    assert limiter.update_actions == []
    assert limiter.wait_calls == 1
    assert limiter.skip_calls == 1


def test_solve_puzzle_stops_after_five_attempts(monkeypatch):
    class DashboardWithPuzzleModal:
        def __init__(self) -> None:
            self.modal_checks = 0

        def detect_failed_puzzle_modal_if_needed(self, detect_timeout: int) -> str:
            self.modal_checks += 1
            return "Cocokan Gambar untuk Proses Keamanan Penjualan"

    class FakeHelpers:
        refresh_calls = 0
        source_index = 0

        def __init__(self, page) -> None:
            self.page = page

        def get_puzzle_image_sources(self) -> tuple[str, str]:
            FakeHelpers.source_index += 1
            current = FakeHelpers.source_index
            return f"bg-{current}", f"piece-{current}"

        def save_puzzle_piece(self, nik: str) -> str:
            return f"data_puzzle/{nik}_piece.png"

        def save_puzzle_bg(self, nik: str) -> str:
            return f"data_puzzle/{nik}_bg.png"

        def build_puzzle_output_name(self, nik: str, image_type: str) -> str:
            return f"{nik}_{image_type}.png"

        def wait_for_puzzle_refresh(
            self,
            *,
            previous_bg_src: str,
            previous_piece_src: str,
            timeout_ms: int,
        ) -> bool:
            FakeHelpers.refresh_calls += 1
            return True

    class FakePuzzleSolver:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs

        def discern_xy(self) -> tuple[int, int]:
            return (12, 34)

    solve_calls = {"count": 0}

    def fake_solve_slider_with_puzzle(
        page, imgs, max_wait_success_ms: int, **kwargs
    ) -> bool:
        solve_calls["count"] += 1
        assert "puzzle_result" in kwargs
        return False

    monkeypatch.setattr(transaction_processor, "PuzzleImageCapture", FakeHelpers)
    monkeypatch.setattr(transaction_processor, "PuzzleSolver", FakePuzzleSolver)
    monkeypatch.setattr(
        transaction_processor,
        "solve_slider_with_puzzle",
        fake_solve_slider_with_puzzle,
    )
    monkeypatch.setattr(
        transaction_processor, "log_print", lambda *args, **kwargs: None
    )

    processor = _build_processor(
        dashboard=DashboardWithPuzzleModal(),
        page=object(),
    )

    outcome = processor._solve_puzzle("3174")

    assert outcome.solved is False
    assert outcome.attempts == 5
    assert outcome.retry_count == 4
    assert (
        outcome.retry_process
        == transaction_processor.TransactionProcessor._PUZZLE_RETRY_PROCESS
    )
    assert solve_calls["count"] == 5
    assert processor.dashboard.modal_checks == 4
    assert FakeHelpers.refresh_calls == 4


def test_puzzle_service_reuses_single_solver_result_with_in_memory_images():
    piece_img = object()
    bg_img = object()
    puzzle_result = (12, 34, 0.91, 1.0, (42, 33))

    class FakeHelpers:
        def __init__(self, page) -> None:
            self.page = page

        def capture_puzzle_images(self, nik: str):
            return SimpleNamespace(
                background_src=f"bg-{nik}",
                piece_src=f"piece-{nik}",
                background_path=Path("data_puzzle/bg.png"),
                piece_path=Path("data_puzzle/piece.png"),
                arrays={"background": bg_img, "piece": piece_img},
            )

        def build_puzzle_output_name(self, nik: str, image_type: str) -> str:
            return f"{nik}_{image_type}.png"

    solver_instances = []

    class FakePuzzleSolver:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            self.timing_metrics = {"total": 12.5}
            solver_instances.append(self)

        def discern_xy(self):
            return puzzle_result

    slider_calls = []

    def fake_slider(page, imgs, max_wait_success_ms: int, **kwargs) -> bool:
        slider_calls.append((page, imgs, max_wait_success_ms, kwargs))
        return True

    service = PuzzleService(
        page=object(),
        dashboard=object(),
        operator_email="tester@example.com",
        helpers_factory=FakeHelpers,
        puzzle_solver_factory=FakePuzzleSolver,
        slider_solver=fake_slider,
        max_attempts=5,
        max_wait_success_ms=3500,
        retry_modal_timeout_ms=2500,
        refresh_timeout_ms=5000,
        retry_process="proses_penjualan",
        log_func=lambda *args, **kwargs: None,
    )

    outcome = service.solve("3174")

    assert outcome == PuzzleSolveOutcome(solved=True, attempts=1)
    assert len(solver_instances) == 1
    assert solver_instances[0].kwargs["gap_image"] is piece_img
    assert solver_instances[0].kwargs["bg_image"] is bg_img
    assert solver_instances[0].kwargs["output_image_path"] == str(
        Path("data_puzzle/3174_result.png")
    )
    assert len(slider_calls) == 1
    _page, imgs, max_wait_success_ms, kwargs = slider_calls[0]
    assert imgs == {
        "background": Path("data_puzzle/bg.png"),
        "piece": Path("data_puzzle/piece.png"),
    }
    assert max_wait_success_ms == 3500
    assert kwargs["image_arrays"] == {"background": bg_img, "piece": piece_img}
    assert kwargs["puzzle_result"] == puzzle_result
    assert kwargs["puzzle_result_path"] == Path("data_puzzle/3174_result.png")
    assert kwargs["solver_timing_ms"] == {"total": 12.5}
    assert kwargs["write_debug_artifacts"] is False


def test_confirmed_sale_dashboard_failure_does_not_repeat_submission(monkeypatch):
    events = []

    class FakePenjualan:
        def __init__(self, page):
            pass

        def cek_pesanan(self):
            pass

    class FakeCekPenjualan(ConfirmedSalePage):
        def __init__(self, page):
            pass

        def proses_penjualan(self):
            events.append("sale_submitted")

        def kembali_ke_dashboard(self):
            events.append("return_to_dashboard")
            if events.count("return_to_dashboard") == 1:
                raise RuntimeError("dashboard navigation failed after success")

    class SuccessfulPuzzle(FakePuzzleService):
        def solve(self, nik):
            events.append("puzzle_succeeded")
            return super().solve(nik)

    monkeypatch.setattr(transaction_processor, "Penjualan", FakePenjualan)
    monkeypatch.setattr(transaction_processor, "CekPenjualan", FakeCekPenjualan)
    processor = _build_processor(
        precheck_service=FakePrecheckService(),
        puzzle_service=SuccessfulPuzzle(PuzzleSolveOutcome(solved=True, attempts=1)),
    )

    processor.process_single_nik("3174")

    # The original implementation repeated all three events via general retry.
    assert events == [
        "sale_submitted",
        "puzzle_succeeded",
        "return_to_dashboard",
    ]
    assert processor.dashboard.catat_penjualan_calls == ["3174"]
    assert processor.reporter.retry_calls == []
    assert processor._session_recovery_service.recovery_calls == 1
    assert len(processor.reporter.complete_calls) == 1
    assert processor.reporter.error_calls == []
    assert processor.reporter.workflow_calls[0][1]["event"] == "post_processing_failed"


@pytest.fixture
def confirmed_sale_processor(monkeypatch):
    sale_page = SimpleNamespace(
        proses_penjualan=Mock(),
        kembali_ke_dashboard=Mock(),
        wait_for_transaction_outcome=Mock(
            return_value=TransactionOutcome(
                "completed", evidence="KEMBALI KE HALAMAN UTAMA"
            )
        ),
    )
    monkeypatch.setattr(
        transaction_processor,
        "Penjualan",
        lambda page: SimpleNamespace(cek_pesanan=Mock()),
    )
    monkeypatch.setattr(transaction_processor, "CekPenjualan", lambda page: sale_page)
    processor = _build_processor(
        precheck_service=FakePrecheckService(),
        puzzle_service=FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1)),
    )
    return processor, sale_page


def test_executor_finishes_open_sale_before_honoring_stop(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    processor, sale_page = confirmed_sale_processor
    customer, later = "0000000000001473", "0000000000002002"
    processor.config.nik = [customer, later]
    stop = tmp_path / "stop"
    sale_page.proses_penjualan.side_effect = stop.touch
    monkeypatch.setattr(
        report_syncer, "recovery_directory", lambda: tmp_path / "journal"
    )
    manager = OperatorDatabaseManager(
        DatabaseConfig("127.0.0.1", 55432, "taskbot_quota_test_1473cafe", "test", ""),
        OperatorTargets(
            (OperatorTarget("OPERATOR_1", "Fixture", operator_id="operator_01"),)
        ),
    )
    reporter = TransactionReporter(
        out_dir=str(tmp_path / "outcome"), operator="operator_01"
    )
    processor.reporter = reporter
    syncer = report_syncer.DatabaseReportSyncer()
    syncer._manager = manager
    delivered = Mock()
    monkeypatch.setattr(syncer, "_sync", delivered)
    runner = AccountRunner(
        reporter_factory=Mock(return_value=reporter),
        limiter_factory=Mock(),
        browser_session_factory=Mock(
            return_value=nullcontext(
                SimpleNamespace(initialize_session=Mock(), require_page=Mock())
            )
        ),
        transaction_processor_factory=Mock(return_value=processor),
        logger=Mock(),
        report_syncer=syncer,
        should_stop=stop.exists,
    )
    result = runner.run(processor.config)
    assert processor.dashboard.catat_penjualan_calls == [customer]
    sale_page.wait_for_transaction_outcome.assert_called_once()
    assert [(row.nik, row.status) for row in reporter.rows] == [(customer, "completed")]
    assert len(reporter.jsonl_path.read_text(encoding="utf-8").splitlines()) == 1
    delivered.assert_called_once()
    assert runner.outcome["status_reason"] == "stopped_by_owner"
    assert runner.outcome["remaining_nik_count"] == 1
    assert (
        _aggregate_run_status(
            [processor.config], [result], {"operator_01": runner.outcome}
        )
        == "completed_with_errors"
    )
    cursor = Mock()
    cursor.fetchall.side_effect = [
        [(1, customer, 0), (2, later, 0)],
        [("done", None, "completed", 1), ("pending", None, None, 1)],
    ]
    database = SimpleNamespace(transaction=lambda: nullcontext(cursor))
    run_id, batch_id = uuid.uuid4(), uuid.uuid4()
    prepared = SimpleNamespace(
        run=SimpleNamespace(run_id=run_id, batch_id=batch_id, source="batch"),
        customer_numbers=(customer, later),
    )
    monkeypatch.setattr(
        run_execution.settings_store,
        "read_settings",
        Mock(return_value=SimpleNamespace(max_attempts=3)),
    )
    monkeypatch.setattr(run_execution.batch_store, "finish_if_done", Mock())
    assert (
        run_execution.finish_run(
            database,
            prepared,
            outcome=runner.outcome,
            customer_outcomes={customer: "completed"},
            report_run_id=None,
        )
        == "completed_with_errors"
    )
    assert cursor.execute.call_args_list[2].args[1] == (
        "pending",
        0,
        None,
        str(batch_id),
        2,
    )
    assert cursor.execute.call_args.args[1][:2] == (
        "completed_with_errors",
        "stopped_by_owner",
    )


def test_unconfirmed_sale_stays_open_and_stops_the_operator(
    confirmed_sale_processor, tmp_path, monkeypatch, capsys
):
    _check_unconfirmed_sale(
        confirmed_sale_processor, tmp_path, monkeypatch, capsys, snapshot_fails=False
    )


def test_unconfirmed_sale_preserves_actual_snapshot_failure(
    confirmed_sale_processor, tmp_path, monkeypatch, capsys
):
    _check_unconfirmed_sale(
        confirmed_sale_processor, tmp_path, monkeypatch, capsys, snapshot_fails=True
    )


def test_unconfirmed_sale_on_a_blocked_dashboard_still_needs_review(
    confirmed_sale_processor, tmp_path, monkeypatch, capsys
):
    """A possible sale outranks the dashboard stop (overlay fix + unconfirmed fix).

    A confirmation timeout on a broken page is exactly when hard navigation fails.
    The run must still end as `needs_review` with the open event kept, never as
    `dashboard_unusable`.
    """
    _check_unconfirmed_sale(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        capsys,
        snapshot_fails=False,
        dashboard_blocked=True,
    )


def test_error_after_sale_submission_stays_open_and_stops_the_operator(
    confirmed_sale_processor, tmp_path, monkeypatch, capsys
):
    """An error inside the puzzle after the submission is a possible sale (C's P1).

    Before the fix it went to the general retry and, with a failed recovery, left the
    customer without a row and with no open event.
    """
    _check_unconfirmed_sale(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        capsys,
        snapshot_fails=False,
        puzzle_error=RuntimeError("Synthetic puzzle frame detached"),
    )


def _check_unconfirmed_sale(
    confirmed_sale_processor,
    tmp_path,
    monkeypatch,
    capsys,
    *,
    snapshot_fails,
    dashboard_blocked=False,
    puzzle_error=None,
):
    processor, sale_page = confirmed_sale_processor
    if puzzle_error is not None:
        processor._puzzle_service.solve = Mock(side_effect=puzzle_error)
    recovery_failure = DashboardRecoveryError(
        "Shop dashboard still unusable after hard navigation"
    )
    if dashboard_blocked:
        processor._session_recovery_service.handle_session_recovery = Mock(
            side_effect=recovery_failure
        )
    customer, later_customer = "0000000000001473", "0000000000002002"
    processor.config.nik = [customer, later_customer]
    sale_page.wait_for_transaction_outcome.side_effect = [
        TransactionOutcome("unknown", "confirmation_timeout"),
        TransactionOutcome("blocked", "max_kuota", "Max kuota reached"),
    ]
    monkeypatch.setattr(processor, "_capture_failure_artifact", Mock())
    monkeypatch.setattr(
        report_syncer, "recovery_directory", lambda: tmp_path / "journal"
    )
    manager = OperatorDatabaseManager(
        DatabaseConfig("127.0.0.1", 55432, "taskbot_quota_test_1473cafe", "test", ""),
        OperatorTargets(
            (OperatorTarget("OPERATOR_1", "Fixture", operator_id="operator_01"),)
        ),
    )
    reporter = TransactionReporter(
        out_dir=str(tmp_path / "synthetic-output"), operator="operator_01"
    )
    if snapshot_fails:
        write_json = reporter.file_writer.write_json

        def fail_snapshot(path, payload):
            if path == reporter.final_json_path:
                raise OSError("Synthetic snapshot write failed")
            return write_json(path, payload)

        monkeypatch.setattr(reporter.file_writer, "write_json", fail_snapshot)
    processor.reporter = reporter
    syncer = report_syncer.DatabaseReportSyncer()
    syncer._manager = manager
    # Keep the real staging, batch dispatch and startup checks. Replace the
    # PostgreSQL write boundary so the test needs no database service.
    database_writes = Mock()
    monkeypatch.setattr(syncer, "_sync", database_writes)
    browser = Mock(
        return_value=nullcontext(
            SimpleNamespace(initialize_session=Mock(), require_page=Mock())
        )
    )
    account_log = Mock()
    runner = AccountRunner(
        reporter_factory=Mock(return_value=reporter),
        limiter_factory=Mock(),
        browser_session_factory=browser,
        transaction_processor_factory=Mock(return_value=processor),
        logger=account_log,
        report_syncer=syncer,
    )
    result = runner.run(processor.config)
    with closing(report_syncer.DatabaseReportSyncer()) as readback:
        journal = readback.open_journal("operator_01", manager)
        entries = list(journal.entries())
        assert len(entries) == 1, "Confirmation timeout erased the open event"
        (event,) = entries
        assert event["ready"] == 0
        assert journal.open_item(event["id"])["nik"] == customer
    sale_page.proses_penjualan.assert_called_once()
    assert processor.dashboard.catat_penjualan_calls == [customer]
    (row,) = [
        json.loads(line)
        for line in reporter.jsonl_path.read_text(encoding="utf-8").splitlines()
    ]
    assert row["status"] == "error"
    assert row["error_label"] == "sale_unconfirmed"
    assert (
        "sale_interrupted" if puzzle_error is not None else "confirmation_timeout"
    ) in row["reason"]
    database_writes.assert_not_called()
    assert runner.outcome["status"] == "needs_review"
    assert runner.outcome.get("status_reason") != "dashboard_unusable"
    assert runner.outcome["persistence_status"] == (
        "failed" if snapshot_fails else "successful"
    )
    if dashboard_blocked:
        recovery = processor._session_recovery_service.handle_session_recovery
        recovery.assert_called_once_with()
    account_log.bind.assert_any_call(
        event="account.run.sale_unconfirmed", operator_id="operator_01"
    )
    assert (
        "Final report file writing failed"
        in [
            call.args[0]
            for call in account_log.bind.return_value.exception.call_args_list
        ]
    ) == snapshot_fails
    assert (
        _aggregate_run_status(
            [processor.config], [result], {"operator_01": runner.outcome}
        )
        == "failed"
    )
    cursor = Mock()
    with pytest.raises(ValueError, match="requires receipt review"):
        manager.upsert_report_payload(row | {"nik": customer}, cursor=cursor)
    cursor.execute.assert_not_called()

    cursor = Mock()
    database = SimpleNamespace(transaction=lambda: nullcontext(cursor))
    run_id = uuid.uuid4()
    prepared = SimpleNamespace(
        run=SimpleNamespace(run_id=run_id, batch_id=None, source="input"),
        customer_numbers=(customer, later_customer),
    )
    monkeypatch.setattr(run_execution.settings_store, "read_settings", Mock())
    assert (
        run_execution.finish_run(
            database,
            prepared,
            outcome=runner.outcome,
            customer_outcomes={customer: "error"},
            report_run_id=None,
        )
        == "needs_review"
    )
    sql, args = cursor.execute.call_args.args
    assert "UPDATE taskbot_app.run" in sql
    assert args[:4] == (
        "needs_review",
        "sale_unconfirmed",
        "failed",
        runner.outcome["persistence_status"],
    )
    assert args[-1] == str(run_id)

    startup_syncer = report_syncer.DatabaseReportSyncer()
    startup_syncer._manager = manager
    runner.report_syncer = startup_syncer
    runner.reporter_factory = Mock(
        return_value=TransactionReporter(
            out_dir=str(tmp_path / "synthetic-next"), operator="operator_01"
        )
    )
    browser.reset_mock()
    assert runner.run(processor.config) == ("operator_01", False)
    browser.assert_not_called()
    assert runner.outcome["persistence_status"] == "failed"

    def unavailable_connection(**kwargs):
        raise OSError("synthetic lookup unavailable")

    monkeypatch.setattr(OperatorDatabaseManager, "from_env", lambda: manager)
    monkeypatch.setattr(recover_quota.psycopg2, "connect", unavailable_connection)
    recover_quota.main(["operator_01", "list"])
    assert (
        f"{event['id']} needs receipt check | Customer number: {customer}"
        in capsys.readouterr().out
    )


@pytest.mark.parametrize("blocked_count", [2, 4])
def test_customer_data_blockers_are_retained_but_not_counted_as_completed(
    confirmed_sale_processor, tmp_path, monkeypatch, blocked_count, request
):
    from src.database.operator_quota_store.operator_store import (
        OperatorDbRecord,
        OperatorTarget,
    )

    processor, sale_page = confirmed_sale_processor
    set_nik_masking(False)
    request.addfinalizer(lambda: set_nik_masking(True))
    processor.reporter = TransactionReporter(out_dir=str(tmp_path), run_name="outcomes")
    reason = (
        "Terlalu banyak permintaan. Terdapat beberapa data yang belum lengkap. "
        "Lengkapi data dahulu untuk melanjutkan transaksi."
    )
    sale_page.wait_for_transaction_outcome.side_effect = [
        TransactionOutcome("completed", evidence="KEMBALI KE HALAMAN UTAMA")
    ] * 100 + [
        TransactionOutcome("blocked", "customer_data_required", reason)
    ] * blocked_count
    processor.config.nik = [f"{i:016d}" for i in range(100 + blocked_count)]
    monkeypatch.setattr(processor, "_capture_failure_artifact", Mock())

    processor.process_all_niks()
    processor.reporter.write_files()

    assert processor.reporter.summary() == {
        "completed": 100,
        "skipped_need updated customer data": blocked_count,
        "total": 100 + blocked_count,
    }
    assert len(processor.reporter.rows) == 100 + blocked_count
    assert sale_page.kembali_ke_dashboard.call_count == 100
    assert processor.limiter.success_calls == 100
    assert processor.limiter.skip_calls == blocked_count
    assert processor._session_recovery_service.recovery_calls == blocked_count
    assert processor.reporter.retry_events == []
    blocked = processor.reporter.rows[-1]
    assert blocked.reason == reason
    target = OperatorTarget("OPERATOR_1", "Test", operator_id="operator_01")
    record = OperatorDbRecord.from_report_payload(asdict(blocked), target)
    assert record.status_code == 422


@pytest.mark.parametrize(
    "outcome",
    [
        TransactionOutcome("unknown", "confirmation_timeout"),
        TransactionOutcome("completed"),
        TransactionOutcome("completed", evidence="  "),
        TransactionOutcome(
            "unknown", "customer_update_result", "Data Pelanggan berhasil"
        ),
    ],
)
def test_unconfirmed_sale_never_completes_or_retries(confirmed_sale_processor, outcome):
    processor, sale_page = confirmed_sale_processor
    sale_page.wait_for_transaction_outcome.return_value = outcome

    processor.process_single_nik("3174")
    processor.process_single_nik("3174")

    sale_page.proses_penjualan.assert_called_once()
    sale_page.kembali_ke_dashboard.assert_not_called()
    assert processor.reporter.complete_calls == []
    assert len(processor.reporter.error_calls) == 1
    assert processor.reporter.retry_calls == []
    assert processor.limiter.success_calls == 0
    assert processor._confirmed_success_niks == set()
    assert processor._session_recovery_service.recovery_calls == 1


@pytest.mark.parametrize(
    "error", [RuntimeError("observation failed"), SessionExpiredError("expired")]
)
def test_confirmation_error_is_recorded_without_resubmission(
    confirmed_sale_processor, error
):
    processor, sale_page = confirmed_sale_processor
    sale_page.wait_for_transaction_outcome.side_effect = error
    processor.process_single_nik("3174")
    assert processor.reporter.complete_calls == []
    assert len(processor.reporter.error_calls) == 1
    assert processor.reporter.error_calls[0][2].__cause__ is error
    assert processor.reporter.retry_calls == []
    sale_page.proses_penjualan.assert_called_once()


def test_blocked_row_survives_recovery_failure(confirmed_sale_processor):
    processor, sale_page = confirmed_sale_processor
    sale_page.wait_for_transaction_outcome.return_value = TransactionOutcome(
        "blocked", "customer_data_required", "Terlalu banyak permintaan"
    )
    processor._session_recovery_service.handle_session_recovery = Mock(
        side_effect=RuntimeError("recovery failed")
    )
    with pytest.raises(RuntimeError, match="recovery failed"):
        processor.process_single_nik("3174")
    assert len(processor.reporter.skip_calls) == 1
    assert processor.reporter.complete_calls == processor.reporter.error_calls == []
    assert processor.reporter.retry_calls == []
    sale_page.proses_penjualan.assert_called_once()


def test_stock_empty_after_captcha_still_stops_remaining_accounts_niks(
    confirmed_sale_processor,
):
    processor, sale_page = confirmed_sale_processor
    processor.config.nik = ["3174", "3275"]
    sale_page.wait_for_transaction_outcome.return_value = TransactionOutcome(
        "blocked", "zero_stock", "Stok Tabung Kosong"
    )
    processor.process_all_niks()
    assert len(processor.reporter.out_of_stock_calls) == 1
    assert processor.reporter.complete_calls == processor.reporter.error_calls == []
    sale_page.proses_penjualan.assert_called_once()


def test_confirmed_sale_is_logged_with_positive_evidence(
    confirmed_sale_processor, request
):
    processor, sale_page = confirmed_sale_processor
    records = []
    sink = logger.add(lambda message: records.append(message.record))
    request.addfinalizer(lambda: logger.remove(sink))
    processor.process_single_nik("3174")
    sale_page.wait_for_transaction_outcome.assert_called_once()
    assert len(processor.reporter.complete_calls) == 1
    event = next(
        r["extra"] for r in records if r["extra"].get("event") == "transaction.outcome"
    )
    assert event["transaction_outcome"] == "completed"
    assert event["transaction_confirmed"] is True
    assert event["evidence"] == "KEMBALI KE HALAMAN UTAMA"


@pytest.mark.parametrize("error_type", [RuntimeError, SessionExpiredError])
@pytest.mark.parametrize(
    "failure_stage",
    [
        "puzzle_finished",
        "dashboard",
        "load_state",
        "stock_read",
        "report_before_write",
        "report_after_write",
        "limiter",
        "completed",
    ],
)
def test_post_success_failures_never_retry_transaction(
    monkeypatch, request, confirmed_sale_processor, failure_stage, error_type
):
    processor, sale_page = confirmed_sale_processor
    failure = error_type(f"{failure_stage} failed after confirmed success")
    failing_action = Mock(side_effect=failure)
    log_records = []
    sink_id = logger.add(lambda message: log_records.append(message.record))
    request.addfinalizer(lambda: logger.remove(sink_id))

    if failure_stage in ("puzzle_finished", "completed"):
        original_log_stage = processor._log_transaction_stage

        def log_stage(nik, stage, **kwargs):
            if stage == failure_stage:
                failing_action()
            original_log_stage(nik, stage, **kwargs)

        monkeypatch.setattr(processor, "_log_transaction_stage", log_stage)
    elif failure_stage == "report_after_write":
        original_complete = processor.reporter.complete

        def complete(*args, **kwargs):
            original_complete(*args, **kwargs)
            failing_action()

        monkeypatch.setattr(processor.reporter, "complete", complete)
    else:
        target, attribute = {
            "dashboard": (sale_page, "kembali_ke_dashboard"),
            "load_state": (processor.page, "wait_for_load_state"),
            "stock_read": (processor.dashboard, "get_current_stock"),
            "report_before_write": (processor.reporter, "complete"),
            "limiter": (processor.limiter, "record_success"),
        }[failure_stage]
        monkeypatch.setattr(target, attribute, failing_action)

    processor.process_single_nik("3174")
    # A caller repeating the same NIK in this execution cannot reopen the sale.
    processor.process_single_nik("3174")

    failing_action.assert_called_once()
    sale_page.proses_penjualan.assert_called_once()
    assert processor.dashboard.catat_penjualan_calls == ["3174"]
    assert processor._puzzle_service.calls == ["3174"]
    assert processor.reporter.started == ["3174"]
    assert processor.reporter.retry_calls == []
    assert processor.reporter.error_calls == []
    assert processor.reporter.failed_puzzle_calls == []
    assert processor.reporter.out_of_stock_calls == []
    assert processor.reporter.workflow_calls[0][1]["event"] == "post_processing_failed"
    assert processor._session_recovery_service.recovery_calls == 1
    assert any(
        record["extra"].get("event") == "transaction.post_processing_failed"
        and record["extra"].get("transaction_confirmed") is True
        for record in log_records
    )
    if failure_stage in (
        "dashboard",
        "load_state",
        "stock_read",
        "report_after_write",
        "limiter",
        "completed",
    ):
        assert len(processor.reporter.complete_calls) == 1
        assert processor.reporter.complete_calls[0][2]["puzzle_solved"] is True


@pytest.mark.parametrize(
    "cleanup_failure", ["workflow", "screenshot", "recovery", "all"]
)
def test_post_success_cleanup_failures_preserve_invariant_and_continue_next_nik(
    monkeypatch, tmp_path, confirmed_sale_processor, cleanup_failure
):
    processor, sale_page = confirmed_sale_processor
    processor.config.nik = ["3174", "3174", "3275"]
    processor.config.run_context = SimpleNamespace(run_dir=tmp_path)
    sale_page.kembali_ke_dashboard.side_effect = RuntimeError("dashboard unavailable")
    screenshot = Mock(side_effect=RuntimeError("screenshot unavailable"))
    monkeypatch.setattr(processor.page, "screenshot", screenshot, raising=False)
    if cleanup_failure not in ("screenshot", "all"):
        screenshot.side_effect = None
    for stage, target, attribute in (
        ("workflow", processor.reporter, "record_workflow_event"),
        ("recovery", processor._session_recovery_service, "handle_session_recovery"),
    ):
        if cleanup_failure in (stage, "all"):
            monkeypatch.setattr(
                target,
                attribute,
                Mock(side_effect=RuntimeError(f"{stage} unavailable")),
            )

    processor.process_all_niks()

    assert sale_page.proses_penjualan.call_count == 2
    assert processor.dashboard.catat_penjualan_calls == ["3174", "3275"]
    assert processor._puzzle_service.calls == ["3174", "3275"]
    assert processor.reporter.retry_calls == []
    assert processor.reporter.error_calls == []
    assert [call[0] for call in processor.reporter.complete_calls] == ["3174", "3275"]
    assert screenshot.call_count == 2


def test_confirmed_nik_guard_is_scoped_to_processor_execution(
    monkeypatch, confirmed_sale_processor
):
    processor, sale_page = confirmed_sale_processor
    processor.config.nik = ["3174", "3174", "3275"]

    processor.process_all_niks()

    assert sale_page.proses_penjualan.call_count == 2
    assert processor.dashboard.catat_penjualan_calls == ["3174", "3275"]
    assert processor.reporter.started == ["3174", "3275"]
    assert [call[0] for call in processor.reporter.complete_calls] == ["3174", "3275"]

    monkeypatch.setattr(
        transaction_processor, "Dashboard", lambda page: FakeDashboard()
    )
    monkeypatch.setattr(transaction_processor, "Login", lambda page: FakeLogin())
    next_execution = transaction_processor.TransactionProcessor(
        processor.config, processor.page, FakeReporter(), FakeLimiter()
    )
    next_execution.dashboard = FakeDashboard()
    next_execution._precheck_service = FakePrecheckService()
    next_execution._puzzle_service = processor._puzzle_service
    next_execution._session_recovery_service = FakeSessionRecoveryService()
    next_execution.process_single_nik("3174")

    assert sale_page.proses_penjualan.call_count == 3
    assert next_execution.dashboard.catat_penjualan_calls == ["3174"]


def test_process_single_nik_completes_and_records_success(monkeypatch):
    class FakePenjualan:
        instances = 0
        cek_pesanan_calls = 0

        def __init__(self, page) -> None:
            FakePenjualan.instances += 1

        def read_customer_information(self):
            return SimpleNamespace(
                nama_pengguna="JOHN DOE",
                jenis_pengguna="RUMAH TANGGA",
            )

        def cek_pesanan(self) -> None:
            FakePenjualan.cek_pesanan_calls += 1

    class FakeCekPenjualan(ConfirmedSalePage):
        proses_penjualan_calls = 0
        kembali_calls = 0

        def __init__(self, page) -> None:
            self.page = page

        def proses_penjualan(self) -> None:
            FakeCekPenjualan.proses_penjualan_calls += 1

        def kembali_ke_dashboard(self) -> None:
            FakeCekPenjualan.kembali_calls += 1

    monkeypatch.setattr(transaction_processor, "Penjualan", FakePenjualan)
    monkeypatch.setattr(transaction_processor, "CekPenjualan", FakeCekPenjualan)

    reporter = FakeReporter()
    limiter = FakeLimiter()
    precheck_service = FakePrecheckService()
    puzzle_service = FakePuzzleService(
        PuzzleSolveOutcome(
            solved=True,
            attempts=2,
            retry_count=1,
            retry_process="proses_penjualan",
        )
    )
    session_recovery_service = FakeSessionRecoveryService()
    processor = _build_processor(
        reporter=reporter,
        limiter=limiter,
        precheck_service=precheck_service,
        puzzle_service=puzzle_service,
        session_recovery_service=session_recovery_service,
    )

    processor.process_single_nik("3174")

    assert reporter.complete_calls == [
        (
            "3174",
            "started-at",
            {
                "url": "https://app.test/dashboard",
                "puzzle_solved": True,
                "puzzle_attempts": 2,
                "puzzle_retry_count": 1,
                "puzzle_retry_process": "proses_penjualan",
                "nama_pengguna": "JOHN DOE",
                "jenis_pengguna": "RUMAH TANGGA",
            },
        )
    ]
    assert limiter.wait_calls == 1
    assert limiter.success_calls == 1
    assert precheck_service.precheck_calls == [("3174", "started-at")]
    assert precheck_service.blocker_calls == [
        "before cek pesanan",
        "after cek pesanan",
    ]
    assert precheck_service.blocker_timeouts == [300, 1500]
    assert precheck_service.blocker_customer_information == [
        ("JOHN DOE", "RUMAH TANGGA"),
        ("JOHN DOE", "RUMAH TANGGA"),
    ]
    assert puzzle_service.calls == ["3174"]
    assert FakePenjualan.instances == 1
    assert FakePenjualan.cek_pesanan_calls == 1
    assert FakeCekPenjualan.proses_penjualan_calls == 1
    assert FakeCekPenjualan.kembali_calls == 1
    assert session_recovery_service.recovery_calls == 0


def test_process_single_nik_stops_when_prechecks_skip(monkeypatch):
    class FailIfConstructedPenjualan:
        def __init__(self, page) -> None:
            raise AssertionError(
                "penjualan should not be constructed when prechecks skip"
            )

    monkeypatch.setattr(transaction_processor, "Penjualan", FailIfConstructedPenjualan)

    reporter = FakeReporter()
    limiter = FakeLimiter()
    precheck_service = FakePrecheckService(should_skip=True)
    session_recovery_service = FakeSessionRecoveryService()
    processor = _build_processor(
        reporter=reporter,
        limiter=limiter,
        precheck_service=precheck_service,
        puzzle_service=FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1)),
        session_recovery_service=session_recovery_service,
    )

    processor.process_single_nik("3174")

    assert reporter.started == ["3174"]
    assert reporter.complete_calls == []
    assert reporter.error_calls == []
    assert reporter.failed_puzzle_calls == []
    assert limiter.success_calls == 0
    assert session_recovery_service.recovery_calls == 0


@pytest.mark.parametrize(
    "modal_name,proceed,puzzle_solved,close_failed,recovery_failed",
    [
        ("nik_mismatch", True, True, False, False),
        ("nik_mismatch", True, False, False, False),
        ("nik_mismatch", False, True, False, False),
        ("nik_mismatch", False, True, True, False),
        ("nik_mismatch", False, True, False, True),
        ("cannot_transact", False, True, False, False),
        ("cannot_transact", False, True, True, False),
        ("cannot_transact", False, True, False, True),
        ("fraud", False, True, False, False),
        ("fraud", False, True, True, False),
        ("fraud", False, True, False, True),
    ],
    ids=[
        "proceed",
        "puzzle-failure",
        "skip",
        "close-failure",
        "recovery-failure",
        "cannot-transact",
        "cannot-transact-close-failure",
        "cannot-transact-recovery-failure",
        "fraud",
        "fraud-close-failure",
        "fraud-recovery-failure",
    ],
)
def test_nik_warning_integrates_with_transactions_puzzle_and_reports(
    monkeypatch,
    tmp_path,
    request,
    modal_name,
    proceed,
    puzzle_solved,
    close_failed,
    recovery_failed,
):
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

    import main as taskbot_main
    from src.database.operator_quota_store.operator_store import (
        OperatorDbRecord,
        OperatorTargets,
    )

    request.addfinalizer(logger.remove)
    metadata = configure_logging(log_dir=str(tmp_path), run_id="mismatch-run")
    niks = ["3573051412869999", "3573050101000002"]
    transaction_calls = []
    event_prefix = "mismatch" if modal_name == "nik_mismatch" else modal_name
    skip_reason = {
        "nik_mismatch": "NIK mismatch - unable to proceed with sale",
        "cannot_transact": "NIK teridentifikasi dengan status MENINGGAL sesuai Data Kependudukan.",
        "fraud": "NIK pelanggan diblokir karena pelanggan terindikasi fraud",
    }[modal_name]

    class WarningDashboard(FakeDashboard):
        modal = None
        close_calls = 0

        def catat_penjualan(self, nik):
            super().catat_penjualan(nik)
            self.modal = modal_name if nik == niks[0] else None

        def get_visible_customer_entry(self):
            return "transaction_ready"

        def get_visible_precheck_modal(self):
            return self.modal

        def attempt_continue_nik_mismatch(self):
            assert modal_name == "nik_mismatch"
            if proceed:
                self.modal = None
            return proceed

        def dismiss_nik_mismatch_modal(self):
            self.close_calls += 1
            if close_failed:
                raise PlaywrightTimeoutError("Tutup not actionable")
            self.modal = None

        def read_cannot_transact_reason_if_present(self, detect_timeout=6000):
            assert modal_name == "cannot_transact"
            return skip_reason

        def dismiss_cannot_transact_modal(self):
            self.dismiss_nik_mismatch_modal()

        def read_fraud_reason_if_present(self, detect_timeout=6000):
            assert modal_name == "fraud"
            return skip_reason

        def dismiss_fraud_modal(self):
            self.dismiss_nik_mismatch_modal()

    class Penjualan:
        def __init__(self, page):
            pass

        def cek_pesanan(self):
            transaction_calls.append("order_checked")

        def read_transaction_blocker_alert(self, **kwargs):
            return None

    class SalePage(ConfirmedSalePage):
        def __init__(self, page):
            pass

        def proses_penjualan(self):
            transaction_calls.append("sale_submitted")

        def kembali_ke_dashboard(self):
            pass

    class Recovery(FakeSessionRecoveryService):
        def handle_session_recovery(self):
            super().handle_session_recovery()
            if recovery_failed:
                raise RuntimeError("Dashboard recovery failed")

    monkeypatch.setattr(transaction_processor, "Penjualan", Penjualan)
    monkeypatch.setattr(transaction_processor, "CekPenjualan", SalePage)
    reporter = TransactionReporter(out_dir=str(tmp_path), operator_id="operator_01")
    batches = []
    reporter.configure_batch_sync(batches.append, batch_size=10)
    page = FakePage()
    dashboard = WarningDashboard()
    limiter = FakeLimiter()
    component = SimpleNamespace(is_visible=lambda: False)
    prechecks = TransactionPrechecksService(
        page=page,
        dashboard=dashboard,
        reporter=reporter,
        limiter=limiter,
        post_skip_cooldown_ms=0,
        max_kuota_timeout_ms=0,
        zero_stock_timeout_ms=0,
        consent_page=component,
        customer_update_page=component,
        update_required_modal=component,
        update_confirmation_modal=component,
        update_success_modal=component,
        login_page_detector=lambda *a, **kw: False,
    )
    puzzle = FakePuzzleService(PuzzleSolveOutcome(solved=puzzle_solved, attempts=1))
    recovery = Recovery()
    processor = _build_processor(
        reporter=reporter,
        limiter=limiter,
        dashboard=dashboard,
        page=page,
        precheck_service=prechecks,
        puzzle_service=puzzle,
        session_recovery_service=recovery,
    )
    processor.config.nik = niks
    processor.process_all_niks()

    downstream_status = "completed" if puzzle_solved else "failed_puzzle_solve"
    statuses = [
        downstream_status if proceed else f"skipped_{modal_name}",
        downstream_status,
    ]
    assert [row.status for row in reporter.rows] == statuses
    assert puzzle.calls == (niks if proceed else niks[1:])
    assert transaction_calls == ["order_checked", "sale_submitted"] * (
        2 if proceed else 1
    )
    assert dashboard.catat_penjualan_calls == niks
    assert dashboard.close_calls == (0 if proceed else 1)
    assert limiter.skip_calls == (0 if proceed else 1)
    assert limiter.success_calls == statuses.count("completed")
    assert reporter.retry_events == []

    items = [json.loads(line) for line in reporter.jsonl_path.read_text().splitlines()]
    with reporter.csv_path.open(encoding="utf-8", newline="") as stream:
        csv_items = list(csv.DictReader(stream))
    assert [item["status"] for item in items] == statuses
    assert [item["status"] for item in csv_items] == statuses
    events = [
        json.loads(line)
        for line in reporter.workflow_events_path.read_text().splitlines()
    ]
    warning_events = [
        event["event"]
        for event in events
        if event["event"]
        in {
            f"{event_prefix}_detected",
            f"{event_prefix}_proceeded",
            f"{event_prefix}_skipped",
        }
    ]
    assert warning_events == [
        f"{event_prefix}_detected",
        f"{event_prefix}_proceeded" if proceed else f"{event_prefix}_skipped",
    ]
    assert (
        f"{event_prefix}_skip_cleanup_failed" in [event["event"] for event in events]
    ) == close_failed
    if not proceed:
        assert reporter.rows[0].reason == skip_reason
        assert reporter.rows[0].puzzle_solved is None
        expected_recovery = (
            "skipped_nik_recovery_failed"
            if recovery_failed
            else "skipped_nik_recovery_succeeded"
        )
        assert expected_recovery in [event["event"] for event in events]
        assert reporter.get_failed_niks() == []

    reporter.write_files()
    summary = json.loads(reporter.meta_path.read_text(encoding="utf-8"))
    snapshot = json.loads(reporter.final_json_path.read_text(encoding="utf-8"))
    for report in (summary, snapshot):
        assert {
            key: int(value) for key, value in report["counts"].items()
        } == reporter.summary()
    analytics = reporter.get_analytics()["summary"]
    assert analytics["total_transactions"] == 2
    assert analytics["completed"] == statuses.count("completed")
    assert analytics["skipped"] == (0 if proceed else 1)
    assert analytics["failed"] == 0
    assert analytics["failed_puzzle_solve"] == statuses.count("failed_puzzle_solve")

    summary_logs = []
    monkeypatch.setattr(
        taskbot_main,
        "log_print",
        lambda *args, **kw: summary_logs.append(" ".join(args)),
    )
    taskbot_main._print_run_summary(
        SimpleNamespace(run_dir=reporter.run_dir),
        [processor.config],
        outcomes={"operator_01": {"counts": reporter.summary()}},
    )
    assert (
        f"completed={statuses.count('completed')} skipped={0 if proceed else 1}"
        in summary_logs[-1]
    )
    reporter.flush_pending_batches()
    reporter.flush_pending_batches()
    assert batches == [tuple(reporter.rows)]
    target = OperatorTargets.from_env(
        {
            "EMAIL_1": "tester@example.com",
            "PIN_1": "123456",
            "NAME_OPERATORS_1": "Test Operator",
        },
        load_env_file=False,
    ).resolve("operator_01")
    db_record = OperatorDbRecord.from_report_payload(asdict(reporter.rows[0]), target)
    assert db_record.kuota_delta == (1 if statuses[0] == "completed" else 0)
    assert db_record.status_code != 200 or statuses[0] == "completed"
    if modal_name == "cannot_transact":
        assert db_record.status_code == 409
        assert db_record.status_code_description == "Unable to perform transaction"
    if modal_name == "fraud":
        assert db_record.status_code == 409
        assert db_record.status_code_description == "NIK blocked due to suspected fraud"
    if not proceed:
        assert reporter.rows[0].reason in db_record.problem

    logger.complete()
    application_log = Path(metadata["application_log_path"]).read_text(encoding="utf-8")
    assert f"customer.workflow.{event_prefix}_detected" in application_log
    assert (
        f"customer.workflow.{event_prefix}_{'proceeded' if proceed else 'skipped'}"
        in application_log
    )
    if modal_name in {"cannot_transact", "fraud"}:
        assert skip_reason in application_log


def test_inline_transaction_blocker_stops_before_cek_pesanan_and_puzzle(monkeypatch):
    class FailIfCheckedPenjualan:
        def __init__(self, page) -> None:
            self.page = page

        def cek_pesanan(self) -> None:
            raise AssertionError("CEK PESANAN must not run after a transaction blocker")

    class BlockingPrechecks(FakePrecheckService):
        def check_transaction_blocker(
            self,
            penjualan,
            nik: str,
            started_at: str,
            stage: str,
            **_kwargs,
        ):
            self.blocker_calls.append(stage)
            return SimpleNamespace(should_skip=True, stop_reason=None)

    monkeypatch.setattr(transaction_processor, "Penjualan", FailIfCheckedPenjualan)
    reporter = FakeReporter()
    prechecks = BlockingPrechecks()
    puzzle_service = FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1))
    processor = _build_processor(
        reporter=reporter,
        precheck_service=prechecks,
        puzzle_service=puzzle_service,
    )

    processor.process_single_nik("3573051412869999")

    assert prechecks.blocker_calls == ["before cek pesanan"]
    assert puzzle_service.calls == []
    assert reporter.complete_calls == []
    assert reporter.error_calls == []
    assert reporter.retry_calls == []


def test_successful_update_restarts_same_nik_without_consuming_retry_budgets(
    monkeypatch,
):
    class RestartingPrechecks(FakePrecheckService):
        def __init__(self) -> None:
            super().__init__()
            self.actions = iter(
                [PrecheckAction.RESTART_AFTER_UPDATE, PrecheckAction.CONTINUE]
            )
            self.allow_flags: list[bool] = []

        def handle_pre_checks(
            self, nik: str, started_at: str, *, allow_customer_update: bool = True
        ) -> PrecheckAction:
            self.precheck_calls.append((nik, started_at))
            self.allow_flags.append(allow_customer_update)
            return next(self.actions)

    class FakePenjualan:
        def __init__(self, page) -> None:
            self.page = page

        def cek_pesanan(self) -> None:
            return None

    class FakeCekPenjualan(ConfirmedSalePage):
        def __init__(self, page) -> None:
            self.page = page

        def proses_penjualan(self) -> None:
            return None

        def kembali_ke_dashboard(self) -> None:
            return None

    monkeypatch.setattr(transaction_processor, "Penjualan", FakePenjualan)
    monkeypatch.setattr(transaction_processor, "CekPenjualan", FakeCekPenjualan)
    reporter = FakeReporter()
    limiter = FakeLimiter()
    prechecks = RestartingPrechecks()
    recovery = FakeSessionRecoveryService()
    processor = _build_processor(
        reporter=reporter,
        limiter=limiter,
        precheck_service=prechecks,
        puzzle_service=FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1)),
        session_recovery_service=recovery,
    )

    processor.process_single_nik("3573051412869999")

    assert processor.dashboard.catat_penjualan_calls == [
        "3573051412869999",
        "3573051412869999",
    ]
    assert reporter.started == ["3573051412869999"]
    assert prechecks.allow_flags == [True, False]
    assert len(reporter.complete_calls) == 1
    assert reporter.retry_calls == []
    assert recovery.recovery_calls == 0
    assert limiter.wait_calls == 2
    assert limiter.update_actions == ["restart_same_nik"]
    assert limiter.skip_calls == 0
    assert [event[1]["event"] for event in reporter.workflow_calls] == [
        "same_nik_restart_after_update"
    ]


def test_nik_navigation_does_not_wait_for_document_load_state():
    page = FakePage()
    processor = _build_processor(page=page)

    processor._navigate_to_transaction("3573051412869999")

    assert processor.dashboard.catat_penjualan_calls == ["3573051412869999"]
    assert page.load_states == []


def test_repeated_update_after_same_nik_restart_is_terminal_without_retry():
    class RepeatingUpdatePrechecks(FakePrecheckService):
        def __init__(self) -> None:
            super().__init__()
            self.allow_flags: list[bool] = []

        def handle_pre_checks(
            self, nik: str, started_at: str, *, allow_customer_update: bool = True
        ) -> PrecheckAction:
            self.precheck_calls.append((nik, started_at))
            self.allow_flags.append(allow_customer_update)
            if len(self.precheck_calls) == 1:
                return PrecheckAction.RESTART_AFTER_UPDATE
            raise CustomerUpdateLoopError("same NIK still requires customer update")

    reporter = FakeReporter()
    recovery = FakeSessionRecoveryService()
    prechecks = RepeatingUpdatePrechecks()
    processor = _build_processor(
        reporter=reporter,
        precheck_service=prechecks,
        puzzle_service=FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1)),
        session_recovery_service=recovery,
    )

    processor.process_single_nik("3573051412869999")

    assert processor.dashboard.catat_penjualan_calls == [
        "3573051412869999",
        "3573051412869999",
    ]
    assert prechecks.allow_flags == [True, False]
    assert len(reporter.error_calls) == 1
    assert reporter.complete_calls == []
    assert reporter.retry_calls == []
    assert recovery.recovery_calls == 1
    assert [event[1]["event"] for event in reporter.workflow_calls] == [
        "same_nik_restart_after_update",
        "customer_update_failed",
    ]


def test_process_single_nik_reports_failed_puzzle_and_recovers(monkeypatch):
    class FakePenjualan:
        def __init__(self, page) -> None:
            self.page = page

        def cek_pesanan(self) -> None:
            return None

    class FakeCekPenjualan(ConfirmedSalePage):
        def __init__(self, page) -> None:
            self.page = page

        def proses_penjualan(self) -> None:
            return None

        def kembali_ke_dashboard(self) -> None:
            return None

    monkeypatch.setattr(transaction_processor, "Penjualan", FakePenjualan)
    monkeypatch.setattr(transaction_processor, "CekPenjualan", FakeCekPenjualan)

    reporter = FakeReporter()
    puzzle_service = FakePuzzleService(
        PuzzleSolveOutcome(
            solved=False,
            attempts=5,
            retry_count=4,
            retry_process="proses_penjualan",
        )
    )
    session_recovery_service = FakeSessionRecoveryService()
    processor = _build_processor(
        reporter=reporter,
        precheck_service=FakePrecheckService(),
        puzzle_service=puzzle_service,
        session_recovery_service=session_recovery_service,
    )

    processor.process_single_nik("3174")

    assert len(reporter.failed_puzzle_calls) == 1
    nik, started_at, exc, payload = reporter.failed_puzzle_calls[0]
    assert (nik, started_at) == ("3174", "started-at")
    assert "after 5 attempts" in str(exc)
    assert payload["puzzle_attempts"] == 5
    assert payload["puzzle_retry_count"] == 4
    assert payload["puzzle_retry_process"] == "proses_penjualan"
    assert session_recovery_service.recovery_calls == 1


def test_process_single_nik_retries_once_after_session_expired_then_errors():
    class ExpiringPrecheckService(FakePrecheckService):
        def __init__(self) -> None:
            super().__init__()
            self.attempts = 0

        def handle_pre_checks(
            self, nik: str, started_at: str, *, allow_customer_update: bool = True
        ) -> PrecheckAction:
            self.attempts += 1
            raise SessionExpiredError(f"expired attempt {self.attempts}")

    reporter = FakeReporter()
    session_recovery_service = FakeSessionRecoveryService()
    processor = _build_processor(
        reporter=reporter,
        precheck_service=ExpiringPrecheckService(),
        puzzle_service=FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1)),
        session_recovery_service=session_recovery_service,
    )

    processor.process_single_nik("3174")

    assert len(reporter.error_calls) == 1
    nik, started_at, exc, payload = reporter.error_calls[0]
    assert (nik, started_at) == ("3174", "started-at")
    assert isinstance(exc, SessionExpiredError)
    assert payload["puzzle_solved"] is None
    assert payload["puzzle_attempts"] == 0
    assert session_recovery_service.recovery_calls == 2


def test_process_single_nik_retries_general_errors_twice_then_completes(monkeypatch):
    class FlakyPenjualan:
        cek_pesanan_calls = 0

        def __init__(self, page) -> None:
            self.page = page

        def cek_pesanan(self) -> None:
            FlakyPenjualan.cek_pesanan_calls += 1
            if FlakyPenjualan.cek_pesanan_calls <= 2:
                raise RuntimeError(
                    f"transient attempt {FlakyPenjualan.cek_pesanan_calls}"
                )

    class FakeCekPenjualan(ConfirmedSalePage):
        def __init__(self, page) -> None:
            self.page = page

        def proses_penjualan(self) -> None:
            return None

        def kembali_ke_dashboard(self) -> None:
            return None

    monkeypatch.setattr(transaction_processor, "Penjualan", FlakyPenjualan)
    monkeypatch.setattr(transaction_processor, "CekPenjualan", FakeCekPenjualan)

    reporter = FakeReporter()
    limiter = FakeLimiter()
    puzzle_service = FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1))
    session_recovery_service = FakeSessionRecoveryService()
    processor = _build_processor(
        reporter=reporter,
        limiter=limiter,
        precheck_service=FakePrecheckService(),
        puzzle_service=puzzle_service,
        session_recovery_service=session_recovery_service,
    )

    processor.process_single_nik("3174")

    assert len(reporter.retry_calls) == 2
    assert [call[0] for call in reporter.retry_calls] == ["3174", "3174"]
    first_retry = reporter.retry_calls[0][1]
    second_retry = reporter.retry_calls[1][1]
    assert first_retry["trigger"] == "general_error"
    assert first_retry["process"] == "process_single_nik"
    assert first_retry["attempt_number"] == 1
    assert first_retry["retry_number"] == 1
    assert first_retry["max_retries"] == 2
    assert second_retry["attempt_number"] == 2
    assert second_retry["retry_number"] == 2
    assert reporter.error_calls == []
    assert len(reporter.complete_calls) == 1
    assert limiter.wait_calls == 3
    assert puzzle_service.calls == ["3174"]
    assert session_recovery_service.recovery_calls == 2


def test_process_single_nik_errors_after_general_retry_limit(monkeypatch):
    class FailingPenjualan:
        cek_pesanan_calls = 0

        def __init__(self, page) -> None:
            self.page = page

        def cek_pesanan(self) -> None:
            FailingPenjualan.cek_pesanan_calls += 1
            raise RuntimeError(f"still failing {FailingPenjualan.cek_pesanan_calls}")

    monkeypatch.setattr(transaction_processor, "Penjualan", FailingPenjualan)

    reporter = FakeReporter()
    limiter = FakeLimiter()
    session_recovery_service = FakeSessionRecoveryService()
    processor = _build_processor(
        reporter=reporter,
        limiter=limiter,
        precheck_service=FakePrecheckService(),
        puzzle_service=FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1)),
        session_recovery_service=session_recovery_service,
    )

    processor.process_single_nik("3174")

    assert FailingPenjualan.cek_pesanan_calls == 3
    assert len(reporter.retry_calls) == 2
    assert [call[1]["retry_number"] for call in reporter.retry_calls] == [1, 2]
    assert len(reporter.error_calls) == 1
    nik, started_at, exc, payload = reporter.error_calls[0]
    assert (nik, started_at) == ("3174", "started-at")
    assert isinstance(exc, RuntimeError)
    assert payload["puzzle_solved"] is None
    assert limiter.wait_calls == 3
    assert session_recovery_service.recovery_calls == 3


def _sale_effects(processor, sale_page) -> dict[str, object]:
    return {
        "submits": sale_page.proses_penjualan.call_count,
        "completed": len(processor.reporter.complete_calls),
        "errors": processor.reporter.error_calls,
        "retries": processor.reporter.retry_calls,
        "limiter": processor.limiter.success_calls,
        "confirmed": set(processor._confirmed_success_niks),
        "unconfirmed": set(processor._unconfirmed_transaction_niks),
        "recoveries": processor._session_recovery_service.recovery_calls,
    }


def test_rekap_pre_click_is_off_by_default(confirmed_sale_processor):
    processor, sale_page = confirmed_sale_processor
    assert processor.rekap_pre_click is None

    processor.process_single_nik("3174")

    sale_page.proses_penjualan.assert_called_once()
    assert len(processor.reporter.complete_calls) == 1


@pytest.mark.parametrize(
    "error_type", [RuntimeError, SessionExpiredError, KeyError, asyncio.CancelledError]
)
def test_failing_rekap_pre_click_never_changes_the_sale(
    confirmed_sale_processor, error_type
):
    processor, sale_page = confirmed_sale_processor
    processor.process_single_nik("3174")
    baseline = _sale_effects(processor, sale_page)

    sale_page.proses_penjualan.reset_mock()
    order: list[str] = []
    shadowed = _build_processor(
        precheck_service=FakePrecheckService(),
        puzzle_service=FakePuzzleService(PuzzleSolveOutcome(solved=True, attempts=1)),
    )

    def failing(number, started_at, customer):
        order.append("pre_click")
        raise error_type("shadow evidence failed")

    sale_page.proses_penjualan.side_effect = lambda: order.append("submit")
    shadowed.rekap_pre_click = failing
    shadowed.process_single_nik("3174")

    assert order == ["pre_click", "submit"]
    assert _sale_effects(shadowed, sale_page) == baseline


# DEC-073: a completion off the receipt route on the first puzzle attempt is held
# for review. Mode 1 (TASKBOT_QUOTA_DEFERRED_EVENTS=1) defers the hold and keeps
# the operator running; mode 0 stops the operator like an unconfirmed sale.

OFF_RECEIPT = TransactionOutcome(
    "completed",
    evidence="KEMBALI KE HALAMAN UTAMA",
    diagnostics=SaleRouteDiagnostics("sale_page", "sale_page", "dialog", "timeout"),
)
ON_RECEIPT = TransactionOutcome(
    "completed",
    evidence="KEMBALI KE HALAMAN UTAMA",
    diagnostics=SaleRouteDiagnostics("receipt", "receipt", "page", "none"),
)
# The receipt route came during the bounded wait: a plain sale (review RD73).
SLOW_RECEIPT = TransactionOutcome(
    "completed",
    evidence="KEMBALI KE HALAMAN UTAMA",
    diagnostics=SaleRouteDiagnostics("sale_page", "receipt", "page", "le_500ms"),
)
REVIEW_CUSTOMERS = (
    "0000000000001473",
    "0000000000002002",
    "0000000000003003",
    "0000000000004004",
)


def _run_review_flag_account(
    confirmed_sale_processor,
    tmp_path,
    monkeypatch,
    outcomes,
    *,
    deferrals,
    customers=None,
    should_stop=None,
):
    processor, sale_page = confirmed_sale_processor
    processor.config.nik = list(
        REVIEW_CUSTOMERS[: len(outcomes)] if customers is None else customers
    )
    sale_page.wait_for_transaction_outcome.side_effect = outcomes
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "1" if deferrals else "0")
    monkeypatch.setattr(processor, "_capture_failure_artifact", Mock())
    monkeypatch.setattr(
        report_syncer, "recovery_directory", lambda: tmp_path / "journal"
    )
    manager = OperatorDatabaseManager(
        DatabaseConfig("127.0.0.1", 55432, "taskbot_quota_test_dec073", "test", ""),
        OperatorTargets(
            (OperatorTarget("OPERATOR_1", "Fixture", operator_id="operator_01"),)
        ),
    )
    reporter = TransactionReporter(
        out_dir=str(tmp_path / "synthetic-output"), operator="operator_01"
    )
    processor.reporter = reporter
    syncer = report_syncer.DatabaseReportSyncer()
    syncer._manager = manager
    database_writes = Mock()
    monkeypatch.setattr(syncer, "_sync", database_writes)
    browser = Mock(
        return_value=nullcontext(
            SimpleNamespace(initialize_session=Mock(), require_page=Mock())
        )
    )
    runner = AccountRunner(
        reporter_factory=Mock(return_value=reporter),
        limiter_factory=Mock(),
        browser_session_factory=browser,
        transaction_processor_factory=Mock(return_value=processor),
        logger=Mock(),
        report_syncer=syncer,
        should_stop=should_stop,
    )
    runner.run(processor.config)
    rows = [
        json.loads(line)
        for line in reporter.jsonl_path.read_text(encoding="utf-8").splitlines()
    ]
    with closing(report_syncer.DatabaseReportSyncer()) as readback:
        journal = readback.open_journal(
            "operator_01", manager, allow_deferrals=deferrals
        )
        events = [
            (journal.open_item(row["id"])["nik"], row["ready"])
            for row in journal.entries()
        ]
        deferred = journal.deferred_event_ids()
    return SimpleNamespace(
        processor=processor,
        sale_page=sale_page,
        runner=runner,
        rows=rows,
        events=events,
        deferred=deferred,
        database_writes=database_writes,
        manager=manager,
        browser=browser,
    )


def _held(row) -> bool:
    return (
        row["status"] == "error"
        and row["error_label"] == "sale_unconfirmed"
        and "completed_off_receipt_route" in row["reason"]
    )


@pytest.mark.parametrize("mode", [False, True])
def test_healthy_confirmation_timeout_is_held_only_in_mode_1(
    confirmed_sale_processor, tmp_path, monkeypatch, mode
):
    health = Mock(return_value=True)
    monkeypatch.setattr(
        confirmed_sale_processor[0],
        "_recover_timeout_on_same_session",
        health,
        raising=False,
    )
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TransactionOutcome("unknown", "confirmation_timeout"), ON_RECEIPT],
        deferrals=mode,
    )
    assert bool(run.deferred) is mode
    assert [row["status"] for row in run.rows] == (
        ["error", "completed"] if mode else ["error"]
    )
    assert health.call_count == int(mode)


def test_three_total_holds_stop_even_after_definitive_sales(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    customers = (
        *REVIEW_CUSTOMERS,
        *(str(int(REVIEW_CUSTOMERS[-1]) + n).zfill(16) for n in (1, 2)),
    )
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, ON_RECEIPT, OFF_RECEIPT, ON_RECEIPT, OFF_RECEIPT, ON_RECEIPT],
        customers=customers,
        deferrals=True,
    )
    assert len(run.deferred) == 3
    assert run.sale_page.proses_penjualan.call_count == 5


def test_duplicate_customer_preserves_hold_streak(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    first, second, third, _ = REVIEW_CUSTOMERS
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, OFF_RECEIPT, ON_RECEIPT],
        customers=[first, first, second, third],
        deferrals=True,
    )
    assert len(run.deferred) == 2
    assert run.sale_page.proses_penjualan.call_count == 2


@pytest.mark.parametrize(
    "reason",
    [
        "confirmation_error",
        "sale_interrupted",
        "missing_success_evidence",
        "customer_update_result",
        "",
        "synthetic_unknown",
        "confirmation_timeout",
    ],
)
def test_mode_1_denied_sale_results_remain_open_and_stop(
    confirmed_sale_processor, tmp_path, monkeypatch, reason
):
    recovery = Mock(return_value=False)
    monkeypatch.setattr(
        confirmed_sale_processor[0], "_recover_timeout_on_same_session", recovery
    )
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TransactionOutcome("unknown", reason), ON_RECEIPT],
        deferrals=True,
    )
    assert not run.deferred
    assert len(run.events) == 1
    assert run.sale_page.proses_penjualan.call_count == 1
    assert recovery.call_count == int(reason == "confirmation_timeout")


def test_reported_timeout_remains_active_when_deferral_cannot_complete(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    processor, _ = confirmed_sale_processor
    monkeypatch.setattr(
        processor, "_recover_timeout_on_same_session", Mock(return_value=True)
    )
    monkeypatch.setattr(TransactionReporter, "defer_review_hold", lambda _: False)
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TransactionOutcome("unknown", "confirmation_timeout"), ON_RECEIPT],
        deferrals=True,
    )
    assert run.rows[0]["error_label"] == "sale_unconfirmed"
    assert len(run.events) == 1 and not run.deferred
    assert not run.processor.review_holds
    assert run.sale_page.proses_penjualan.call_count == 1


@pytest.mark.parametrize(
    ("signal", "recovery_error", "cause"),
    [
        ("shop_error_page", None, "shop_error_page"),
        (None, DashboardRecoveryError, "dashboard_unusable"),
        ("unavailable", None, "shop_health_unavailable"),
    ],
)
def test_actual_timeout_health_veto_stops_and_counts_the_stopping_event(
    confirmed_sale_processor, tmp_path, monkeypatch, signal, recovery_error, cause
):
    processor, _ = confirmed_sale_processor
    monkeypatch.setattr(
        processor.config, "url_application", "http://127.0.0.1:9", raising=False
    )
    health = Mock()
    health.inspect.return_value = signal
    observer = Mock(return_value=health)
    if signal == "unavailable":
        observer.side_effect = ValueError("synthetic observation failure")
    monkeypatch.setattr(transaction_processor, "SaleSessionHealth", observer)
    recovery = Mock()
    if recovery_error is not None:
        recovery.recover_dashboard_without_login.side_effect = recovery_error(
            "synthetic"
        )
    monkeypatch.setattr(processor, "_get_session_recovery_service", lambda: recovery)
    log = Mock()
    monkeypatch.setattr(transaction_processor, "logger", log)
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TransactionOutcome("unknown", "confirmation_timeout"), ON_RECEIPT],
        deferrals=True,
    )
    stops = [
        call.kwargs
        for call in log.bind.call_args_list
        if call.kwargs.get("event") == "transaction.review_stop"
    ]
    assert [stop["stop_cause"] for stop in stops] == [cause]
    assert set(stops[0]) == {"event", "operator_id", "stop_cause"}
    assert run.sale_page.proses_penjualan.call_count == 1
    assert not run.deferred
    assert run.runner.outcome["status"] == "needs_review"
    assert run.runner.outcome["review"]["stop_cause"] == cause
    assert run.runner.outcome["review"]["hold_count"] == 1
    assert len(run.events) == 1
    assert recovery.recover_dashboard_without_login.call_count == int(
        recovery_error is not None
    )
    recovery.handle_session_recovery.assert_not_called()
    recovery.restore_logged_out_session.assert_not_called()


# DEC-094: after a stored hold whose shop session is gone, one login per run.

TIMEOUT = TransactionOutcome("unknown", "confirmation_timeout")
SIGNED_OUT = SessionExpiredError("synthetic sign-out")
SHOP_ACCOUNT = "Synthetic Shop"


def _sign_out_run(
    confirmed_sale_processor,
    tmp_path,
    monkeypatch,
    outcomes,
    *,
    signed_out=(1,),
    interrupted=(),
    problem=None,
    login=True,
    names=(SHOP_ACCOUNT,),
    first_name: str | None = SHOP_ACCOUNT,
    after_login=None,
    customers=None,
    should_stop=None,
    deferrals=True,
):
    """Run the account; the sales in `signed_out` (from 1) lose the shop session.

    A sale in `interrupted` loses it at the click, before any result can be read.
    `login` is the result of the login after a hold: True, False (stopped) or an error.
    """
    processor, sale_page = confirmed_sale_processor
    monkeypatch.setattr(
        processor.config, "url_application", "http://127.0.0.1:9", raising=False
    )
    order: list[str] = []
    gone: list[bool] = []
    syncers: list[report_syncer.DatabaseReportSyncer] = []
    signed_in: list[bool] = []
    prepare = report_syncer.DatabaseReportSyncer.prepare_delivery

    def prepared(syncer, reporter):
        syncers.append(syncer)
        return prepare(syncer, reporter)

    monkeypatch.setattr(
        report_syncer.DatabaseReportSyncer, "prepare_delivery", prepared
    )

    def click() -> None:
        order.append("sale")
        number = order.count("sale")
        if number in signed_out:
            gone.append(True)
        if number in interrupted:
            raise SIGNED_OUT

    sale_page.proses_penjualan.side_effect = click

    def recover_without_login() -> None:
        order.append("recover")
        if gone:
            raise SIGNED_OUT

    def log_in(stop) -> bool:
        journal = syncers[-1]._require_journal()
        order.append(f"login held={len(journal.deferred_event_ids())}")
        assert processor.reporter.rows[-1].error_label == "sale_unconfirmed"
        if isinstance(login, Exception):
            raise login
        if login:
            gone.clear()
            signed_in.append(True)
        return login

    recovery = Mock()
    recovery.recover_dashboard_without_login.side_effect = recover_without_login
    recovery.login_after_hold.side_effect = log_in
    monkeypatch.setattr(processor, "_get_session_recovery_service", lambda: recovery)
    sale_health = Mock()
    sale_health.inspect.return_value = None
    sale_health.problem_besides_sign_out.return_value = problem

    def health(*_):
        # After a login the processor reads the page once with a fresh observer.
        if signed_in:
            signed_in.clear()
            return Mock(inspect=Mock(return_value=after_login))
        return sale_health

    monkeypatch.setattr(transaction_processor, "SaleSessionHealth", health)
    monkeypatch.setattr(
        processor.dashboard,
        "get_profile_name",
        Mock(side_effect=list(names)),
        raising=False,
    )
    log = Mock()
    monkeypatch.setattr(transaction_processor, "logger", log)
    raised: list[BaseException] = []
    process = processor.process_all_niks

    def observed(**kwargs):
        processor.shop_profile_name = first_name
        try:
            return process(**kwargs)
        except BaseException as exc:
            raised.append(exc)
            raise

    monkeypatch.setattr(processor, "process_all_niks", observed)
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        outcomes,
        deferrals=deferrals,
        customers=customers,
        should_stop=should_stop,
    )
    run.order = order
    run.logins = recovery.login_after_hold.call_count
    run.recovery = recovery
    run.session_lost = bool(raised) and isinstance(
        raised[0].__cause__, SessionExpiredError
    )
    run.results = [
        call.kwargs["result"]
        for call in log.bind.call_args_list
        if call.kwargs.get("event") == "transaction.hold_login"
    ]
    run.stops = [
        call.kwargs["stop_cause"]
        for call in log.bind.call_args_list
        if call.kwargs.get("event") == "transaction.review_stop"
    ]
    return run


@pytest.mark.parametrize(
    ("outcome", "interrupted"),
    [(TIMEOUT, ()), (OFF_RECEIPT, ()), (None, (1,))],
    ids=["timeout", "off_receipt", "interrupted"],
)
def test_a_signed_out_hold_is_stored_then_one_login_serves_the_next_customer(
    confirmed_sale_processor, tmp_path, monkeypatch, outcome, interrupted
):
    first, second, third, _ = REVIEW_CUSTOMERS
    outcomes = [item for item in (outcome, ON_RECEIPT, ON_RECEIPT) if item]
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        outcomes,
        interrupted=interrupted,
        customers=[first, second, third],
    )
    assert [step for step in run.order if step != "recover"] == [
        "sale",
        "login held=1",
        "sale",
        "sale",
    ]
    # The held customer is looked up and sold once, never again.
    assert run.processor.dashboard.catat_penjualan_calls == [first, second, third]
    assert [row["status"] for row in run.rows] == ["error", "completed", "completed"]
    assert run.events == [(first, 0)] and len(run.deferred) == 1
    assert run.results == ["started", "succeeded"] and run.stops == []
    assert run.runner.outcome["status"] == "needs_review"
    assert run.runner.outcome["review"]["stop_cause"] == "queue_completed"
    run.recovery.handle_session_recovery.assert_not_called()


@pytest.mark.parametrize(
    ("changes", "result", "cause"),
    [
        ({"login": RuntimeError("synthetic")}, "failed", "shop_signed_out"),
        ({"names": ("Other Shop",)}, "account_unverified", "shop_health_unavailable"),
        ({"names": (None,)}, "account_unverified", "shop_health_unavailable"),
        ({"first_name": None}, "account_unverified", "shop_health_unavailable"),
        ({"after_login": "shop_throttled"}, "shop_unfit", "shop_throttled"),
        ({"after_login": "out_of_stock"}, "shop_unfit", "out_of_stock"),
    ],
)
def test_a_login_that_proves_too_little_stops_before_the_next_customer(
    confirmed_sale_processor, tmp_path, monkeypatch, changes, result, cause
):
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TIMEOUT, ON_RECEIPT],
        **changes,
    )
    assert run.logins == 1 and run.order.count("sale") == 1
    assert run.results == ["started", result] and run.stops == [cause]
    assert run.session_lost
    assert len(run.deferred) == 1
    assert run.runner.outcome["status"] == "needs_review"
    assert run.runner.outcome["review"] == {
        "hold_count": 1,
        "stop_cause": cause,
        "recovery_path": "/v1/recovery",
    }


def test_a_second_sign_out_in_the_run_never_logs_in_again(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TIMEOUT, ON_RECEIPT, OFF_RECEIPT, ON_RECEIPT],
        signed_out=(1, 3),
    )
    assert run.logins == 1 and run.order.count("sale") == 3
    assert len(run.deferred) == 2 and run.session_lost
    assert run.stops == ["shop_signed_out"]
    assert run.runner.outcome["review"]["stop_cause"] == "shop_signed_out"


def test_another_unconfirmed_result_after_the_login_never_logs_in_again(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TIMEOUT, TransactionOutcome("unknown", "synthetic_unknown"), ON_RECEIPT],
        signed_out=(1, 2),
    )
    assert run.logins == 1 and run.order.count("sale") == 2
    run.recovery.handle_session_recovery.assert_not_called()
    assert len(run.deferred) == 1 and len(run.events) == 2 and run.session_lost


@pytest.mark.parametrize("problem", ["shop_throttled", "shop_error_page"])
@pytest.mark.parametrize("interrupted", [(), (1,)])
def test_a_problem_besides_the_sign_out_stops_without_a_login(
    confirmed_sale_processor, tmp_path, monkeypatch, problem, interrupted
):
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TIMEOUT, ON_RECEIPT],
        interrupted=interrupted,
        problem=problem,
    )
    assert run.logins == 0 and run.order.count("sale") == 1
    assert run.stops == [problem] and run.session_lost and not run.deferred
    assert run.runner.outcome["review"]["stop_cause"] == problem


def test_a_hold_that_cannot_be_stored_never_logs_in(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    monkeypatch.setattr(
        TransactionReporter,
        "defer_review_hold",
        Mock(side_effect=RuntimeError("synthetic journal failure")),
    )
    run = _sign_out_run(
        confirmed_sale_processor, tmp_path, monkeypatch, [TIMEOUT, ON_RECEIPT]
    )
    assert run.logins == 0 and run.order.count("sale") == 1
    assert not run.deferred and len(run.events) == 1
    assert run.runner.outcome["review"]["stop_cause"] == "hold_persistence_failed"


@pytest.mark.parametrize(
    ("outcome", "interrupted", "logins"),
    [(TIMEOUT, (), 0), (OFF_RECEIPT, (), 1), (None, (1,), 1)],
    ids=["timeout", "off_receipt", "interrupted"],
)
def test_without_a_next_customer_only_the_earlier_logins_remain(
    confirmed_sale_processor, tmp_path, monkeypatch, outcome, interrupted, logins
):
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [outcome] if outcome else [],
        interrupted=interrupted,
        customers=[REVIEW_CUSTOMERS[0]] * 2,
    )
    assert run.logins == logins and run.order.count("sale") == 1
    assert run.session_lost is (logins == 0) and len(run.deferred) == 1
    assert run.runner.outcome["review"]["stop_cause"] == (
        "queue_completed" if logins else "shop_signed_out"
    )


def test_two_holds_in_a_row_still_stop_after_a_login(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TIMEOUT, TIMEOUT, ON_RECEIPT],
        signed_out=(1, 2),
    )
    assert run.logins == 1 and run.order.count("sale") == 2
    assert len(run.deferred) == 2 and run.session_lost
    assert run.runner.outcome["review"]["stop_cause"] == "consecutive_holds_limit"


def test_three_holds_in_total_still_stop_after_a_login(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    customers = [str(int(REVIEW_CUSTOMERS[0]) + n).zfill(16) for n in range(6)]
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TIMEOUT, ON_RECEIPT, TIMEOUT, ON_RECEIPT, TIMEOUT, ON_RECEIPT],
        customers=customers,
    )
    assert run.logins == 1 and run.order.count("sale") == 5
    assert len(run.deferred) == 3
    assert run.runner.outcome["review"]["stop_cause"] == "total_holds_limit"


@pytest.mark.parametrize("moment", ["before_login", "during_login", "after_login"])
def test_an_owner_stop_wins_over_the_login(
    confirmed_sale_processor, tmp_path, monkeypatch, moment
):
    processor, _ = confirmed_sale_processor
    asked: list[int] = []

    def should_stop() -> bool:
        if not processor.review_holds:
            return False
        asked.append(1)
        return moment == "before_login" or (moment == "after_login" and len(asked) > 1)

    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [TIMEOUT, ON_RECEIPT],
        login=moment != "during_login",
        should_stop=should_stop,
    )
    assert run.logins == int(moment != "before_login")
    assert run.order.count("sale") == 1 and len(run.deferred) == 1
    assert run.runner.outcome["status"] == "needs_review"
    assert run.runner.outcome["review"]["stop_cause"] == "stopped_by_owner"


def test_mode_0_still_stops_at_a_sign_out_without_this_login(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    run = _sign_out_run(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [ON_RECEIPT],
        interrupted=(1,),
        deferrals=False,
        customers=REVIEW_CUSTOMERS[:2],
    )
    assert run.logins == 0 and run.order == ["sale"]
    # The recovery that this path always had is unchanged.
    run.recovery.handle_session_recovery.assert_called_once()
    assert not run.deferred and len(run.events) == 1


def test_technical_failure_preserves_hold_streak(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    processor, _ = confirmed_sale_processor
    original = processor._run_attempt
    first, technical, second, unreached = REVIEW_CUSTOMERS

    def attempt(run):
        if run.nik == technical:
            raise RuntimeError("synthetic pre-submit failure")
        return original(run)

    monkeypatch.setattr(processor, "_run_attempt", attempt)
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, OFF_RECEIPT, ON_RECEIPT],
        deferrals=True,
        customers=[first, technical, second, unreached],
    )
    assert run.sale_page.proses_penjualan.call_count == 2
    assert len(run.deferred) == 2
    assert run.runner.outcome["review"]["stop_cause"] == "consecutive_holds_limit"


def test_definitive_failed_puzzle_breaks_hold_streak(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    processor, _ = confirmed_sale_processor
    solved = PuzzleSolveOutcome(solved=True, attempts=1)
    failed = PuzzleSolveOutcome(solved=False, attempts=1)
    monkeypatch.setattr(
        processor, "_solve_puzzle", Mock(side_effect=[solved, failed, solved, solved])
    )
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, OFF_RECEIPT, ON_RECEIPT],
        deferrals=True,
        customers=REVIEW_CUSTOMERS,
    )
    assert run.sale_page.proses_penjualan.call_count == 4
    assert run.runner.outcome["review"]["stop_cause"] == "queue_completed"


@pytest.mark.parametrize("action", ["confirmed", "no-sale"])
def test_mode_1_cli_reports_the_completed_action_when_another_hold_remains(
    confirmed_sale_processor, tmp_path, monkeypatch, capsys, action
):
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, OFF_RECEIPT],
        deferrals=True,
    )
    monkeypatch.setenv("TASKBOT_QUOTA_DEFERRED_EVENTS", "0")
    monkeypatch.setattr(OperatorDatabaseManager, "from_env", lambda: run.manager)
    monkeypatch.setattr(report_syncer.DatabaseReportSyncer, "_sync", Mock())
    monkeypatch.setattr(recover_quota, "_prompt_confirmation", lambda _: True)
    first, remaining = run.deferred
    args = ["operator_01", action, first]
    if action == "confirmed":
        with closing(report_syncer.DatabaseReportSyncer()) as syncer:
            journal = syncer.open_journal("operator_01", run.manager)
            args.append(journal.open_item(first)["started_at"])
    capsys.readouterr()
    with pytest.raises(SystemExit) as stopped:
        recover_quota.main(args)
    assert stopped.value.code == 3
    output = capsys.readouterr()
    expected = (
        "confirmed and delivered" if action == "confirmed" else "cleared as no sale"
    )
    assert expected in output.out
    assert remaining in output.err


def test_confirmed_cli_distinguishes_receipt_delivery_from_pending_batch(
    confirmed_sale_processor, tmp_path, monkeypatch, capsys
):
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT],
        deferrals=True,
    )
    monkeypatch.setattr(OperatorDatabaseManager, "from_env", lambda: run.manager)
    delivered = Mock()
    monkeypatch.setattr(report_syncer.DatabaseReportSyncer, "_sync", delivered)
    monkeypatch.setattr(
        report_syncer.DatabaseReportSyncer,
        "settle_review_batch",
        Mock(side_effect=RuntimeError("synthetic batch settlement failure")),
    )
    monkeypatch.setattr(recover_quota, "_prompt_confirmation", lambda _: True)
    (event_id,) = run.deferred
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        journal = syncer.open_journal("operator_01", run.manager)
        started_at = journal.open_item(event_id)["started_at"]
    capsys.readouterr()
    with pytest.raises(SystemExit) as stopped:
        recover_quota.main(["operator_01", "confirmed", event_id, started_at])
    delivered.assert_called_once()
    assert stopped.value.code == 9
    output = capsys.readouterr().err
    assert "Receipt delivered. Batch settlement pending." in output
    assert "Delivery pending" not in output
    with closing(report_syncer.DatabaseReportSyncer()) as syncer:
        journal = syncer.open_journal("operator_01", run.manager)
        assert journal.review_event_ids() == (event_id,)


def test_review_flag_mode_1_flag_sale_flag_keeps_the_operator_running(
    confirmed_sale_processor, tmp_path, monkeypatch, capsys
):
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, ON_RECEIPT, OFF_RECEIPT, ON_RECEIPT],
        deferrals=True,
    )
    first, _, third, _ = REVIEW_CUSTOMERS
    assert run.processor.dashboard.catat_penjualan_calls == list(REVIEW_CUSTOMERS)
    assert [_held(row) for row in run.rows] == [True, False, True, False]
    assert [row["status"] for row in run.rows] == [
        "error",
        "completed",
        "error",
        "completed",
    ]
    # Both holds stay open and deferred; both normal sales were delivered.
    assert run.events == [(first, 0), (third, 0)]
    assert len(run.deferred) == 2
    assert run.database_writes.call_count == 2
    assert run.sale_page.kembali_ke_dashboard.call_count == 2
    assert run.processor.limiter.success_calls == 2
    assert run.runner.outcome["status"] == "needs_review"

    # The deferred holds fence the operator's next run until settled.
    run.runner.report_syncer = report_syncer.DatabaseReportSyncer()
    run.runner.report_syncer._manager = run.manager
    run.runner.reporter_factory = Mock(
        return_value=TransactionReporter(
            out_dir=str(tmp_path / "synthetic-next"), operator="operator_01"
        )
    )
    run.browser.reset_mock()
    assert run.runner.run(run.processor.config) == ("operator_01", False)
    run.browser.assert_not_called()

    def unavailable_connection(**kwargs):
        raise OSError("synthetic lookup unavailable")

    monkeypatch.setattr(OperatorDatabaseManager, "from_env", lambda: run.manager)
    monkeypatch.setattr(recover_quota.psycopg2, "connect", unavailable_connection)
    recover_quota.main(["operator_01", "list"])
    listed = capsys.readouterr().out
    for event_id in run.deferred:
        assert f"{event_id} needs receipt check" in listed
    *earlier, last = run.deferred
    for event_id in earlier:
        # The command clears this hold, then points at the next open one.
        with pytest.raises(SystemExit) as stopped:
            recover_quota.main(["operator_01", "no-sale", event_id])
        assert stopped.value.code == 3
    recover_quota.main(["operator_01", "no-sale", last])
    with closing(report_syncer.DatabaseReportSyncer()) as readback:
        journal = readback.open_journal("operator_01", run.manager)
        assert list(journal.entries()) == []


def test_review_flag_mode_1_two_flags_in_a_row_stop_the_operator(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, OFF_RECEIPT, ON_RECEIPT],
        deferrals=True,
    )
    first, second, _ = REVIEW_CUSTOMERS[:3]
    assert run.processor.dashboard.catat_penjualan_calls == [first, second]
    assert [_held(row) for row in run.rows] == [True, True]
    assert run.events == [(first, 0), (second, 0)]
    run.database_writes.assert_not_called()
    assert run.runner.outcome["status"] == "needs_review"


def test_review_flag_mode_0_stops_the_operator_like_an_unconfirmed_sale(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, ON_RECEIPT],
        deferrals=False,
    )
    first = REVIEW_CUSTOMERS[0]
    assert run.processor.dashboard.catat_penjualan_calls == [first]
    assert [_held(row) for row in run.rows] == [True]
    assert run.events == [(first, 0)]
    assert run.deferred == ()
    run.database_writes.assert_not_called()
    run.sale_page.kembali_ke_dashboard.assert_not_called()
    assert run.runner.outcome["status"] == "needs_review"


@pytest.mark.parametrize("deferrals", [False, True])
def test_review_flag_leaves_a_retry_sale_off_the_receipt_route_confirmed(
    confirmed_sale_processor, tmp_path, monkeypatch, deferrals
):
    processor, _ = confirmed_sale_processor
    processor._puzzle_service = FakePuzzleService(
        PuzzleSolveOutcome(solved=True, attempts=2, retry_count=1)
    )
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, OFF_RECEIPT],
        deferrals=deferrals,
    )
    assert [row["status"] for row in run.rows] == ["completed", "completed"]
    assert run.events == []
    assert run.database_writes.call_count == 2
    assert run.runner.outcome["status"] == "completed"


@pytest.mark.parametrize("deferrals", [False, True])
def test_review_flag_leaves_a_receipt_reached_during_the_wait_confirmed(
    confirmed_sale_processor, tmp_path, monkeypatch, deferrals
):
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [SLOW_RECEIPT, ON_RECEIPT],
        deferrals=deferrals,
    )
    assert [row["status"] for row in run.rows] == ["completed", "completed"]
    assert run.events == []
    assert run.database_writes.call_count == 2
    assert run.runner.outcome["status"] == "completed"


def test_review_flag_mode_1_crash_after_a_hold_still_needs_review(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    processor, _sale_page = confirmed_sale_processor

    def should_stop() -> bool:
        # The second customer boundary fails outside the customer handlers. The
        # runner also checks before login (F745), so wait for the first hold.
        if processor.review_holds:
            raise RuntimeError("synthetic stop check failure")
        return False

    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, ON_RECEIPT],
        deferrals=True,
        should_stop=should_stop,
    )
    first = REVIEW_CUSTOMERS[0]
    assert run.processor.review_holds == (first,)
    assert [_held(row) for row in run.rows] == [True]
    assert run.events == [(first, 0)]
    assert len(run.deferred) == 1
    assert run.runner.outcome["execution_status"] == "failed"
    assert run.runner.outcome["status"] == "needs_review"


def test_review_flag_mode_1_does_not_process_a_held_customer_again(
    confirmed_sale_processor, tmp_path, monkeypatch
):
    first, second = REVIEW_CUSTOMERS[:2]
    run = _run_review_flag_account(
        confirmed_sale_processor,
        tmp_path,
        monkeypatch,
        [OFF_RECEIPT, ON_RECEIPT],
        deferrals=True,
        customers=[first, first, second],
    )
    assert run.processor.dashboard.catat_penjualan_calls == [first, second]
    assert run.sale_page.wait_for_transaction_outcome.call_count == 2
    assert [_held(row) for row in run.rows] == [True, False]
    assert run.events == [(first, 0)]
    assert run.runner.outcome["status"] == "needs_review"


def test_review_flag_outcome_log_carries_allow_listed_diagnostics(
    confirmed_sale_processor, request
):
    processor, sale_page = confirmed_sale_processor
    records = []
    sink = logger.add(lambda message: records.append(message.record))
    request.addfinalizer(lambda: logger.remove(sink))
    sale_page.wait_for_transaction_outcome.side_effect = [ON_RECEIPT, OFF_RECEIPT]
    processor.process_single_nik("3174")
    processor.process_single_nik("3275")
    events = [
        r["extra"] for r in records if r["extra"].get("event") == "transaction.outcome"
    ]
    assert [
        (
            e["transaction_outcome"],
            e["reason"],
            e["outcome_route"],
            e["outcome_route_settled"],
            e["return_home_container"],
            e["receipt_wait"],
            e["review_flag"],
        )
        for e in events
    ] == [
        ("completed", "", "receipt", "receipt", "page", "none", "none"),
        (
            "unknown",
            "completed_off_receipt_route",
            "sale_page",
            "sale_page",
            "dialog",
            "timeout",
            "off_receipt_first_attempt",
        ),
    ]
    assert len(processor.reporter.complete_calls) == 1
    ((nik, _, exc, kwargs),) = processor.reporter.error_calls
    assert nik == "3275"
    assert kwargs["unconfirmed_sale"] is True
    assert "completed_off_receipt_route" in str(exc)
