"""Contract of `TransactionProcessor.process_single_nik`: every way one customer can end.

Approved in Structure Q35 as the gate for splitting the method into steps (follow-up plan
`docs/plans/2026-11-27-plan-split-process-single-nik.md`, paths 1-15). The tests run the
real method and replace only what lies outside it:

- the page objects, on the module, as the existing contract tests do;
- the reporter and the limiter;
- the helpers that call the services (`_handle_pre_checks`, `_check_transaction_blocker`,
  `_solve_puzzle`, `_probe_session_if_due`, `_handle_session_recovery`) and the screenshot.

Each test records one ordered trace of those calls and the log event names, and asserts it
whole. The customer numbers are synthetic.
"""

from types import SimpleNamespace
from typing import Any, cast

import pytest

from src.business_workflow.customer_transaction import (
    transaction_processor as processor_module,
)
from src.business_workflow.customer_transaction.transaction_processor import (
    OutOfSellableStockError,
    TransactionProcessor,
)
from src.business_workflow.session_recovery.session_recovery import (
    DashboardRecoveryError,
)
from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome
from src.shared.config import Config
from src.shared.customer_workflow import (
    CustomerUpdateFailedError,
    PrecheckAction,
)
from src.shared.logging_utils import logger
from src.shared.transaction_outcome import (
    TransactionOutcome,
    UnconfirmedSaleRequiresReview,
)
from src.web_automation.browser_session.session_state import SessionExpiredError
from src.web_automation.pages.base_page import ClickNotSentError
from src.web_automation.pages.sales_page import CustomerInformation

NIK = "9999000000000001"
NEXT_NIK = "9999000000000002"
URL = "https://shop.test/dashboard"
NAME = "Pelanggan Contoh"
TYPE = "Rumah Tangga"
CUSTOMER = {"nama_pengguna": NAME, "jenis_pengguna": TYPE}
SOLVED = PuzzleSolveOutcome(solved=True, attempts=1)
CONFIRMED = TransactionOutcome("completed", evidence="KEMBALI KE HALAMAN UTAMA")


def described(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


class Harness:
    """Builds one processor and records everything it does, in order."""

    def __init__(self, monkeypatch, request) -> None:
        self.trace: list[tuple[Any, ...]] = []
        self.events: list[str] = []
        self.prechecks: list[PrecheckAction | Exception] = []
        self.blockers: dict[str, list[bool | Exception]] = {}
        self.navigation: list[str | None | Exception] = []
        self.puzzles: list[PuzzleSolveOutcome | Exception] = []
        self.outcomes: list[TransactionOutcome | Exception] = []
        self.recovery_errors: list[Exception] = []
        self.return_error: Exception | None = None
        self.complete_error: Exception | None = None
        self.checkpoint_error: Exception | None = None
        self.submit_error: Exception | None = None
        harness = self

        class Reporter:
            def start_item(self, nik):
                harness.trace.append(("start_item", nik))
                return "started-at"

            def _record(self, name, nik, started_at, kwargs):
                assert started_at == "started-at"
                fields = {
                    key: described(value) if isinstance(value, BaseException) else value
                    for key, value in kwargs.items()
                }
                harness.trace.append((name, nik, fields))

            def complete(self, nik, started_at, **kwargs):
                self._record("complete", nik, started_at, kwargs)
                if harness.complete_error is not None:
                    raise harness.complete_error

            def error(self, nik, started_at, **kwargs):
                self._record("error", nik, started_at, kwargs)

            def failed_puzzle_solve(self, nik, started_at, **kwargs):
                self._record("failed_puzzle_solve", nik, started_at, kwargs)

            def skip_out_of_stock(self, nik, started_at, **kwargs):
                self._record("skip_out_of_stock", nik, started_at, kwargs)

            def skip_max_kuota(self, nik, started_at, **kwargs):
                self._record("skip_max_kuota", nik, started_at, kwargs)

            def skip_needs_update(self, nik, started_at, **kwargs):
                self._record("skip_needs_update", nik, started_at, kwargs)

            def record_retry(self, nik, **kwargs):
                exc = kwargs.pop("exc")
                harness.trace.append(("record_retry", nik, described(exc), kwargs))

            def record_workflow_event(self, nik, *, event, stage, url, reason):
                assert (stage, url) == ("transaction", URL)
                harness.trace.append(("workflow_event", nik, event, reason))

            def checkpoint_confirmed_sale(self, nik, name, customer_type):
                harness.trace.append(("checkpoint", nik, name, customer_type))
                if harness.checkpoint_error is not None:
                    raise harness.checkpoint_error

        class Limiter:
            def wait_if_needed(self, page):
                harness.trace.append(("wait_if_needed",))

            def record_success(self):
                harness.trace.append(("record_success",))

            def record_skip(self):
                harness.trace.append(("record_skip",))

            def wait_before_update_action(self, page, action):
                harness.trace.append(("wait_before_update_action", action))

        class Page:
            url = URL

            def wait_for_load_state(self, state):
                harness.trace.append(("wait_for_load_state", state))

        class Dashboard:
            def __init__(self, page):
                pass

            def catat_penjualan(self, nik):
                harness.trace.append(("catat_penjualan", nik))
                result = harness.navigation.pop(0) if harness.navigation else None
                if isinstance(result, Exception):
                    raise result
                return result

            def get_current_stock(self):
                harness.trace.append(("get_current_stock",))

        class Penjualan:
            def __init__(self, page):
                harness.trace.append(("Penjualan",))

            def read_customer_information(self):
                harness.trace.append(("read_customer_information",))
                return CustomerInformation(**CUSTOMER)

            def cek_pesanan(self):
                harness.trace.append(("cek_pesanan",))

        class CekPenjualan:
            def __init__(self, page):
                harness.trace.append(("CekPenjualan",))

            def proses_penjualan(self):
                harness.trace.append(("proses_penjualan",))
                if harness.submit_error is not None:
                    raise harness.submit_error

            def wait_for_transaction_outcome(self):
                harness.trace.append(("wait_for_transaction_outcome",))
                result = harness.outcomes.pop(0) if harness.outcomes else CONFIRMED
                if isinstance(result, Exception):
                    raise result
                return result

            def kembali_ke_dashboard(self):
                harness.trace.append(("kembali_ke_dashboard",))
                if harness.return_error is not None:
                    raise harness.return_error

        monkeypatch.setattr(processor_module, "Dashboard", Dashboard)
        monkeypatch.setattr(processor_module, "Login", lambda page: object())
        monkeypatch.setattr(processor_module, "Penjualan", Penjualan)
        monkeypatch.setattr(processor_module, "CekPenjualan", CekPenjualan)
        config = SimpleNamespace(operator_id="operator_01", nik=[NIK, NEXT_NIK])
        self.processor = TransactionProcessor(
            cast(Config, config),
            cast(Any, Page()),
            cast(Any, Reporter()),
            cast(Any, Limiter()),
        )
        stub = cast(Any, self.processor)
        stub._probe_session_if_due = self._probe
        stub._handle_pre_checks = self._prechecks
        stub._check_transaction_blocker = self._blocker
        stub._solve_puzzle = self._puzzle
        stub._handle_session_recovery = self._recovery
        stub._capture_failure_artifact = self._screenshot
        sink = logger.add(self._log, level="DEBUG")
        request.addfinalizer(lambda: logger.remove(sink))

    def _log(self, message) -> None:
        event = message.record["extra"].get("event")
        if event:
            self.events.append(event)

    def _probe(self, *, reason, force=False):
        self.trace.append(("probe", reason, force))

    def _prechecks(self, nik, started_at, *, allow_customer_update):
        self.trace.append(("prechecks", allow_customer_update))
        result = self.prechecks.pop(0) if self.prechecks else PrecheckAction.CONTINUE
        if isinstance(result, Exception):
            raise result
        return result

    def _blocker(
        self,
        penjualan,
        nik,
        started_at,
        stage,
        timeout_ms=None,
        customer_information=None,
    ):
        assert customer_information == CustomerInformation(**CUSTOMER)
        self.trace.append(("blocker", stage, timeout_ms))
        queue = self.blockers.get(stage, [])
        result = queue.pop(0) if queue else False
        if isinstance(result, Exception):
            raise result
        return result

    def _puzzle(self, nik):
        self.trace.append(("puzzle", nik))
        result = self.puzzles.pop(0) if self.puzzles else SOLVED
        if isinstance(result, Exception):
            raise result
        return result

    def _recovery(self):
        self.trace.append(("recovery",))
        if self.recovery_errors:
            raise self.recovery_errors.pop(0)

    def _screenshot(self, nik, label):
        self.trace.append(("screenshot", nik, label))

    @property
    def confirmed(self) -> set[str]:
        return self.processor._confirmed_success_niks

    @property
    def unconfirmed(self) -> set[str]:
        return self.processor._unconfirmed_transaction_niks


@pytest.fixture
def harness(monkeypatch, request) -> Harness:
    return Harness(monkeypatch, request)


# Building blocks of the expected traces, in the order the method runs them.


def attempt_start(nik: str = NIK, *, force: bool = False) -> list[tuple[Any, ...]]:
    return [
        ("probe", f"before processing NIK {nik}", force),
        ("wait_if_needed",),
        ("probe", f"after wait before NIK {nik} navigation", False),
        ("catat_penjualan", nik),
    ]


def before_order_check(nik: str = NIK) -> list[tuple[Any, ...]]:
    return [
        ("Penjualan",),
        ("read_customer_information",),
        ("probe", f"before cek pesanan for NIK {nik}", False),
        ("blocker", "before cek pesanan", 300),
    ]


def order_check_and_sale(nik: str = NIK) -> list[tuple[Any, ...]]:
    return [
        ("cek_pesanan",),
        ("probe", f"after cek pesanan for NIK {nik}", False),
        ("blocker", "after cek pesanan", 1500),
        ("CekPenjualan",),
        ("proses_penjualan",),
        ("puzzle", nik),
    ]


def full_attempt(
    nik: str = NIK, *, force: bool = False, allow: bool = True
) -> list[tuple[Any, ...]]:
    return [
        *attempt_start(nik, force=force),
        ("prechecks", allow),
        *before_order_check(nik),
        *order_check_and_sale(nik),
    ]


def puzzle_fields(
    attempts: int = 1, retry_count: int = 0, retry_process: str = ""
) -> dict[str, Any]:
    return {
        "puzzle_attempts": attempts,
        "puzzle_retry_count": retry_count,
        "puzzle_retry_process": retry_process,
    }


def confirmed_sale(nik: str = NIK) -> list[tuple[Any, ...]]:
    return [
        ("wait_for_transaction_outcome",),
        ("checkpoint", nik, NAME, TYPE),
        ("kembali_ke_dashboard",),
        ("wait_for_load_state", "load"),
        ("get_current_stock",),
        (
            "complete",
            nik,
            {"url": URL, "puzzle_solved": True, **puzzle_fields(), **CUSTOMER},
        ),
        ("record_success",),
    ]


def error_fields(
    exc: str, *, puzzle_solved: bool | None = None, customer: bool = True
) -> dict[str, Any]:
    return {
        "exc": exc,
        "url": URL,
        "puzzle_solved": puzzle_solved,
        **puzzle_fields(attempts=0),
        **(CUSTOMER if customer else {"nama_pengguna": "", "jenis_pengguna": ""}),
    }


ATTEMPT_EVENTS = [
    "transaction.stage.attempt_started",
    "transaction.stage.nik_submitted",
    "transaction.stage.customer_prechecks_resolved",
]
SALE_EVENTS = [
    *ATTEMPT_EVENTS,
    "transaction.stage.order_checked",
    "transaction.stage.sale_submitted",
]
CONFIRMED_EVENTS = [
    "transaction.outcome",
    "transaction.stage.puzzle_finished",
    "transaction.stage.completed",
]


# Path 13: the confirmed sale; path 1: the guard against a second submission.


def test_confirmed_sale_completes_once_and_is_never_submitted_again(harness):
    harness.processor.process_single_nik(NIK)
    harness.processor.process_single_nik(NIK)

    assert harness.trace == [("start_item", NIK), *full_attempt(), *confirmed_sale()]
    assert harness.events == [
        "transaction.stage.started",
        *SALE_EVENTS,
        *CONFIRMED_EVENTS,
    ]
    assert (harness.confirmed, harness.unconfirmed) == ({NIK}, set())


def test_unconfirmed_customer_is_not_started_again(harness):
    harness.outcomes = [TransactionOutcome("unknown", "confirmation_timeout")]
    harness.processor.process_single_nik(NIK)
    first = list(harness.trace)

    harness.processor.process_single_nik(NIK)

    assert harness.trace == first
    assert (harness.confirmed, harness.unconfirmed) == (set(), {NIK})


# Path 2: the prechecks skip; path 3: a skip that needs recovery.


def test_precheck_skip_ends_the_customer_without_recovery(harness):
    harness.prechecks = [PrecheckAction.SKIP]

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [("start_item", NIK), *attempt_start(), ("prechecks", True)]
    assert harness.events == ["transaction.stage.started", *ATTEMPT_EVENTS]


def test_registration_limit_during_navigation_is_logged_before_the_prechecks(harness):
    harness.navigation = ["registration_request_limited"]
    harness.prechecks = [PrecheckAction.SKIP]

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [("start_item", NIK), *attempt_start(), ("prechecks", True)]
    assert harness.events == [
        "transaction.stage.started",
        "transaction.stage.attempt_started",
        "transaction.stage.customer_precheck_interrupted_navigation",
        "transaction.stage.customer_prechecks_resolved",
    ]


@pytest.mark.parametrize("recovery_fails", [False, True])
def test_skip_requiring_recovery_recovers_outside_the_retry_loop(
    harness, recovery_fails
):
    harness.prechecks = [PrecheckAction.SKIP_REQUIRES_RECOVERY]
    if recovery_fails:
        harness.recovery_errors = [RuntimeError("navigation failed")]

    harness.processor.process_single_nik(NIK)

    last = (
        (
            "workflow_event",
            NIK,
            "skipped_nik_recovery_failed",
            "Pemulihan sesi setelah skip gagal: navigation failed",
        )
        if recovery_fails
        else ("workflow_event", NIK, "skipped_nik_recovery_succeeded", "")
    )
    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        ("prechecks", True),
        ("workflow_event", NIK, "skipped_nik_recovery_started", ""),
        ("recovery",),
        last,
    ]


# Path 4: a successful customer update restarts the same customer once.


def test_update_restarts_the_same_customer_once_without_using_a_retry(harness):
    harness.prechecks = [PrecheckAction.RESTART_AFTER_UPDATE, PrecheckAction.CONTINUE]

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        ("prechecks", True),
        (
            "workflow_event",
            NIK,
            "same_nik_restart_after_update",
            "Customer update succeeded; restarting the same NIK",
        ),
        ("wait_before_update_action", "restart_same_nik"),
        *full_attempt(allow=False),
        *confirmed_sale(),
    ]
    assert harness.events == [
        "transaction.stage.started",
        *ATTEMPT_EVENTS,
        "customer.update.restart_same_nik",
        *SALE_EVENTS,
        *CONFIRMED_EVENTS,
    ]


def test_second_update_request_is_terminal_not_a_retry(harness):
    harness.prechecks = [
        PrecheckAction.RESTART_AFTER_UPDATE,
        PrecheckAction.RESTART_AFTER_UPDATE,
    ]

    harness.processor.process_single_nik(NIK)

    message = "Customer update requested again after the allowed restart"
    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        ("prechecks", True),
        (
            "workflow_event",
            NIK,
            "same_nik_restart_after_update",
            "Customer update succeeded; restarting the same NIK",
        ),
        ("wait_before_update_action", "restart_same_nik"),
        *attempt_start(),
        ("prechecks", False),
        ("workflow_event", NIK, "customer_update_failed", message),
        (
            "error",
            NIK,
            error_fields(f"CustomerUpdateLoopError: {message}", customer=False),
        ),
        ("screenshot", NIK, "customer_update_failed"),
        ("recovery",),
    ]
    assert harness.events[-1] == "customer.update.failed"


# Path 5: a blocker before or after "Cek Pesanan".


def test_blocker_before_order_check_ends_the_customer(harness):
    harness.blockers = {"before cek pesanan": [True]}

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        ("prechecks", True),
        *before_order_check(),
    ]


def test_blocker_after_order_check_ends_the_customer_before_the_sale(harness):
    harness.blockers = {"after cek pesanan": [True]}

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        ("prechecks", True),
        *before_order_check(),
        *order_check_and_sale()[:3],
    ]


# Path 6: empty stock stops the account.


def test_empty_stock_at_navigation_is_recorded_once_and_stops(harness):
    harness.navigation = ["zero_stock"]

    with pytest.raises(OutOfSellableStockError) as raised:
        harness.processor.process_single_nik(NIK)

    reason = "Stok Tabung Kosong; transaction processing stopped."
    assert str(raised.value) == reason and not raised.value.reported
    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        (
            "skip_out_of_stock",
            NIK,
            {"url": URL, "reason": reason, "nama_pengguna": "", "jenis_pengguna": ""},
        ),
    ]


def test_empty_stock_already_reported_by_a_blocker_is_not_recorded_again(harness):
    harness.blockers = {
        "after cek pesanan": [OutOfSellableStockError("stock empty", reported=True)]
    }

    with pytest.raises(OutOfSellableStockError):
        harness.processor.process_single_nik(NIK)

    assert harness.trace[-1] == ("blocker", "after cek pesanan", 1500)


def test_empty_stock_stops_the_remaining_customers_of_the_account(harness):
    harness.navigation = ["zero_stock"]

    harness.processor.process_all_niks()

    assert [entry for entry in harness.trace if entry[0] == "start_item"] == [
        ("start_item", NIK)
    ]
    assert harness.events[-1] == "transaction.out_of_stock"


# Path 7: the automatic customer update fails.


def test_failed_customer_update_records_an_error_and_recovers(harness):
    harness.prechecks = [CustomerUpdateFailedError("update form rejected")]

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        ("prechecks", True),
        ("workflow_event", NIK, "customer_update_failed", "update form rejected"),
        (
            "error",
            NIK,
            error_fields(
                "CustomerUpdateFailedError: update form rejected", customer=False
            ),
        ),
        ("screenshot", NIK, "customer_update_failed"),
        ("recovery",),
    ]
    assert harness.events == [
        "transaction.stage.started",
        "transaction.stage.attempt_started",
        "transaction.stage.nik_submitted",
        "customer.update.failed",
    ]


# Path 8: the puzzle is not solved.


def test_unsolved_puzzle_records_a_failed_puzzle_and_recovers(harness):
    harness.puzzles = [
        PuzzleSolveOutcome(
            solved=False, attempts=5, retry_count=4, retry_process="proses_penjualan"
        )
    ]

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [
        ("start_item", NIK),
        *full_attempt(),
        (
            "failed_puzzle_solve",
            NIK,
            {
                "exc": "PuzzleSolveFailedError: CAPTCHA solving failed after 5 attempts",
                "url": URL,
                **puzzle_fields(5, 4, "proses_penjualan"),
                **CUSTOMER,
            },
        ),
        ("recovery",),
    ]
    assert harness.events[-2:] == [
        "transaction.stage.puzzle_finished",
        "transaction.puzzle_failed",
    ]


# Path 9: the session expires.


def test_expired_session_is_retried_once_then_recorded_as_an_error(harness):
    harness.prechecks = [
        SessionExpiredError("expired"),
        SessionExpiredError("expired again"),
    ]

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        ("prechecks", True),
        (
            "record_retry",
            NIK,
            "SessionExpiredError: expired",
            {
                "process": "process_single_nik",
                "trigger": "session_expired",
                "attempt_number": 1,
                "retry_number": 1,
                "max_retries": 1,
                "url": URL,
            },
        ),
        ("recovery",),
        *attempt_start(force=True),
        ("prechecks", True),
        (
            "error",
            NIK,
            error_fields("SessionExpiredError: expired again", customer=False),
        ),
        ("recovery",),
    ]
    assert harness.events.count("transaction.session_expired") == 2


def test_expired_session_retry_can_still_complete_the_sale(harness):
    harness.prechecks = [SessionExpiredError("expired")]

    harness.processor.process_single_nik(NIK)

    assert harness.trace[-len(confirmed_sale()) :] == confirmed_sale()
    assert harness.trace[7:9] == [("recovery",), *attempt_start(force=True)[:1]]
    assert harness.confirmed == {NIK}


# Path 10: any other error.


def test_other_errors_are_retried_twice_then_recorded(harness):
    harness.prechecks = [
        RuntimeError("first"),
        RuntimeError("second"),
        RuntimeError("third"),
    ]

    harness.processor.process_single_nik(NIK)

    def retry(number: int, message: str) -> tuple[Any, ...]:
        return (
            "record_retry",
            NIK,
            f"RuntimeError: {message}",
            {
                "process": "process_single_nik",
                "trigger": "general_error",
                "attempt_number": number,
                "retry_number": number,
                "max_retries": 2,
                "url": URL,
            },
        )

    assert harness.trace == [
        ("start_item", NIK),
        *attempt_start(),
        ("prechecks", True),
        retry(1, "first"),
        ("recovery",),
        *attempt_start(force=True),
        ("prechecks", True),
        retry(2, "second"),
        ("recovery",),
        *attempt_start(force=True),
        ("prechecks", True),
        ("error", NIK, error_fields("RuntimeError: third", customer=False)),
        ("recovery",),
    ]
    assert harness.events.count("transaction.retrying_after_general_error") == 2
    assert harness.events[-1] == "transaction.failed"


def test_error_after_the_customer_was_read_keeps_the_customer_fields(harness):
    harness.blockers = {
        "before cek pesanan": [RuntimeError("a"), RuntimeError("b"), RuntimeError("c")]
    }

    harness.processor.process_single_nik(NIK)

    assert harness.trace[-2] == ("error", NIK, error_fields("RuntimeError: c"))


def test_other_error_retry_can_still_complete_the_sale(harness):
    harness.prechecks = [RuntimeError("first"), RuntimeError("second")]

    harness.processor.process_single_nik(NIK)

    assert harness.trace[-len(confirmed_sale()) :] == confirmed_sale()
    assert harness.confirmed == {NIK}
    assert sum(entry[0] == "record_retry" for entry in harness.trace) == 2


def test_error_after_an_unsolved_puzzle_is_an_unconfirmed_sale_not_a_retry(harness):
    # Was `test_puzzle_result_of_an_earlier_attempt_is_not_reported_later`, which
    # retried this attempt. An error after the sale submission is never retried now,
    # so no later attempt can carry the earlier puzzle result; the row keeps this
    # attempt's unsolved puzzle but is filed as an unconfirmed sale, not a failed
    # puzzle.
    harness.puzzles = [PuzzleSolveOutcome(solved=False, attempts=5)]
    log_stage = harness.processor._log_transaction_stage

    def failing_puzzle_log(nik, stage, **fields):
        if stage == "puzzle_finished":
            raise RuntimeError("log sink failed")
        return log_stage(nik, stage, **fields)

    cast(Any, harness.processor)._log_transaction_stage = failing_puzzle_log

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [
        ("start_item", NIK),
        *full_attempt(),
        (
            "error",
            NIK,
            {
                "exc": "TransactionConfirmationError: Transaction outcome unconfirmed: sale_interrupted",
                "puzzle_solved": False,
                "unconfirmed_sale": True,
                **puzzle_fields(attempts=5),
                "url": URL,
                **CUSTOMER,
            },
        ),
        ("screenshot", NIK, "transaction_unconfirmed"),
        ("recovery",),
    ]
    assert not any(entry[0] == "failed_puzzle_solve" for entry in harness.trace)
    assert harness.unconfirmed == {NIK}


# After the sale submission started, any error is a possible sale (Agent C, P1).


@pytest.mark.parametrize(
    ("where", "error"),
    [
        ("submit", RuntimeError("click lost after dispatch")),
        ("puzzle", RuntimeError("puzzle frame detached")),
        ("puzzle", SessionExpiredError("expired during puzzle")),
        ("puzzle", OutOfSellableStockError("stok kosong")),
    ],
    ids=["submit_click", "puzzle_error", "session_expired", "out_of_stock"],
)
def test_error_after_sale_submission_is_never_retried(harness, where, error):
    if where == "submit":
        harness.submit_error = error
    else:
        harness.puzzles = [error]

    with pytest.raises(UnconfirmedSaleRequiresReview):
        harness.processor.process_all_niks()

    sale = full_attempt()
    if where == "submit":
        sale = sale[:-1]
    assert harness.trace == [
        ("start_item", NIK),
        *sale,
        (
            "error",
            NIK,
            {
                "exc": "TransactionConfirmationError: Transaction outcome unconfirmed: sale_interrupted",
                "puzzle_solved": None,
                "unconfirmed_sale": True,
                **puzzle_fields(attempts=0),
                "url": URL,
                **CUSTOMER,
            },
        ),
        ("screenshot", NIK, "transaction_unconfirmed"),
        ("recovery",),
    ]
    assert harness.trace.count(("proses_penjualan",)) == 1
    assert not any(entry[0] == "record_retry" for entry in harness.trace)
    assert not any(entry[0] == "skip_out_of_stock" for entry in harness.trace)
    assert harness.unconfirmed == {NIK}
    assert "transaction.out_of_stock" not in harness.events
    assert "transaction.dashboard_unusable" not in harness.events


@pytest.mark.parametrize(
    ("cause", "trigger", "retries"),
    [
        (AssertionError("button is disabled"), "general_error", 2),
        (SessionExpiredError("expired before the click"), "session_expired", 1),
    ],
    ids=["button_not_ready", "session_expired"],
)
def test_sale_button_that_was_never_clicked_is_not_an_unconfirmed_sale(
    harness, cause, trigger, retries
):
    # N2: no click was sent, so the usual pre-sale retries and error row apply.
    harness.submit_error = ClickNotSentError(cause)

    harness.processor.process_single_nik(NIK)

    assert harness.trace.count(("proses_penjualan",)) == retries + 1
    records = [entry for entry in harness.trace if entry[0] == "record_retry"]
    assert [entry[2] for entry in records] == [described(cause)] * retries
    assert {entry[3]["trigger"] for entry in records} == {trigger}
    errors = [entry for entry in harness.trace if entry[0] == "error"]
    assert len(errors) == 1
    assert errors[0][2]["exc"] == described(cause)
    assert "unconfirmed_sale" not in errors[0][2]
    assert harness.unconfirmed == set()
    assert "transaction.stage.sale_submitted" not in harness.events


def test_sale_completes_after_a_button_that_was_not_ready_once(harness):
    harness.submit_error = ClickNotSentError(AssertionError("button is disabled"))
    recover = harness.processor._handle_session_recovery

    def ready_after_recovery():
        recover()
        harness.submit_error = None

    harness.processor._handle_session_recovery = ready_after_recovery
    harness.processor.process_single_nik(NIK)

    assert harness.trace.count(("proses_penjualan",)) == 2
    assert (harness.confirmed, harness.unconfirmed) == ({NIK}, set())


def test_click_error_after_a_button_that_was_not_ready_is_never_retried(harness):
    harness.submit_error = ClickNotSentError(AssertionError("button is disabled"))
    recover = harness.processor._handle_session_recovery

    def click_lost_after_recovery():
        recover()
        harness.submit_error = RuntimeError("click lost after dispatch")

    harness.processor._handle_session_recovery = click_lost_after_recovery
    harness.processor.process_single_nik(NIK)

    assert harness.trace.count(("proses_penjualan",)) == 2
    assert harness.unconfirmed == {NIK}


def test_error_after_sale_submission_on_a_blocked_dashboard_stops_for_review(harness):
    harness.puzzles = [RuntimeError("puzzle frame detached")]
    failure = DashboardRecoveryError("still unusable")
    harness.recovery_errors = [failure]

    with pytest.raises(UnconfirmedSaleRequiresReview) as raised:
        harness.processor.process_all_niks()

    assert raised.value.__cause__ is failure
    assert harness.trace.count(("proses_penjualan",)) == 1
    assert len([entry for entry in harness.trace if entry[0] == "error"]) == 1
    assert ("start_item", NEXT_NIK) not in harness.trace
    assert "transaction.dashboard_unusable" not in harness.events


def test_recovery_failure_after_sale_submission_is_not_a_pre_sale_failure(harness):
    # C's M14: `_recover_after_customer_error` re-raises the recovery error itself
    # once the submission started, without a pre-sale error row or failure count.
    failure = DashboardRecoveryError("still unusable")
    harness.recovery_errors = [failure]
    run = processor_module._CustomerRun(nik=NIK, started_at="started-at")
    run.sale_submission_started = True

    with pytest.raises(DashboardRecoveryError) as raised:
        harness.processor._recover_after_customer_error(
            run, unreported_error=RuntimeError("unreported")
        )

    assert raised.value is failure
    assert harness.trace == [("recovery",)]


def test_recovery_failure_before_sale_submission_reports_and_counts(harness):
    failure = DashboardRecoveryError("still unusable")
    harness.recovery_errors = [failure]
    run = processor_module._CustomerRun(nik=NIK, started_at="started-at")

    try:
        raise RuntimeError("unreported")
    except RuntimeError as unreported:
        with pytest.raises(processor_module._CustomerDashboardRecoveryFailed) as raised:
            harness.processor._recover_after_customer_error(
                run, unreported_error=unreported
            )

    assert raised.value.__cause__ is failure
    assert [entry[0] for entry in harness.trace] == ["recovery", "error"]


# Paths 11 and 12: the result of a submitted sale is not confirmed.


def test_unreadable_result_is_recorded_as_unconfirmed_and_never_resubmitted(harness):
    harness.outcomes = [RuntimeError("page closed")]

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [
        ("start_item", NIK),
        *full_attempt(),
        ("wait_for_transaction_outcome",),
        (
            "error",
            NIK,
            {
                "exc": "TransactionConfirmationError: Transaction outcome unconfirmed: confirmation_error",
                "puzzle_solved": True,
                "unconfirmed_sale": True,
                **puzzle_fields(),
                "url": URL,
                **CUSTOMER,
            },
        ),
        ("screenshot", NIK, "transaction_unconfirmed"),
        ("recovery",),
    ]
    assert harness.events[-2:] == [
        "transaction.outcome",
        "transaction.confirmation_failed",
    ]
    assert (harness.confirmed, harness.unconfirmed) == (set(), {NIK})


@pytest.mark.parametrize(
    ("outcome", "reason"),
    [
        (TransactionOutcome("completed"), "missing_success_evidence"),
        (TransactionOutcome("completed", evidence="  "), "missing_success_evidence"),
        (TransactionOutcome("unknown", "confirmation_timeout"), "confirmation_timeout"),
    ],
)
def test_unconfirmed_result_is_recorded_as_an_error(harness, outcome, reason):
    harness.outcomes = [outcome]

    harness.processor.process_single_nik(NIK)

    assert harness.trace[-3:] == [
        (
            "error",
            NIK,
            {
                "exc": f"TransactionConfirmationError: Transaction outcome unconfirmed: {reason}",
                "puzzle_solved": True,
                "unconfirmed_sale": True,
                **puzzle_fields(),
                "url": URL,
                **CUSTOMER,
            },
        ),
        ("screenshot", NIK, "transaction_unconfirmed"),
        ("recovery",),
    ]
    assert harness.unconfirmed == {NIK}


def test_blocked_result_is_recorded_as_its_skip(harness):
    harness.outcomes = [TransactionOutcome("blocked", "max_kuota", "batas kuota")]

    harness.processor.process_single_nik(NIK)

    assert harness.trace[-4:] == [
        ("skip_max_kuota", NIK, {"reason": "batas kuota", "url": URL, **CUSTOMER}),
        ("record_skip",),
        ("screenshot", NIK, "transaction_unconfirmed"),
        ("recovery",),
    ]
    assert harness.unconfirmed == set()


def test_known_block_is_not_unconfirmed_when_recording_its_skip_fails(
    harness, monkeypatch
):
    harness.outcomes = [TransactionOutcome("blocked", "max_kuota", "batas kuota")]

    def fail_skip(*args, **kwargs):
        raise OSError("Could not record skip")

    monkeypatch.setattr(harness.processor.reporter, "skip_max_kuota", fail_skip)
    harness.processor.process_all_niks()

    assert harness.unconfirmed == set()
    assert harness.confirmed == {NEXT_NIK}


def test_unconfirmed_sale_stops_even_if_session_recovery_fails(harness):
    harness.outcomes = [TransactionOutcome("unknown", "confirmation_timeout")]
    failure = RuntimeError("Navigation failed during unconfirmed cleanup")
    harness.recovery_errors = [failure]

    with pytest.raises(UnconfirmedSaleRequiresReview) as raised:
        harness.processor.process_all_niks()

    assert raised.value.__cause__ is failure
    assert harness.trace.count(("recovery",)) == 1
    assert ("start_item", NEXT_NIK) not in harness.trace


def test_blocked_by_empty_stock_after_the_sale_stops_the_account(harness):
    harness.outcomes = [TransactionOutcome("blocked", "zero_stock", "stok kosong")]

    with pytest.raises(OutOfSellableStockError) as raised:
        harness.processor.process_single_nik(NIK)

    assert raised.value.reported
    assert harness.trace[-1] == (
        "skip_out_of_stock",
        NIK,
        {"reason": "stok kosong", "url": URL, **CUSTOMER},
    )


# Paths 14 and 15: failures after a confirmed sale never reopen it.


def test_failed_return_to_dashboard_keeps_the_confirmed_sale(harness):
    harness.return_error = RuntimeError("dashboard did not load")

    harness.processor.process_single_nik(NIK)

    reason = "Transaction confirmed; post-processing failed: dashboard did not load"
    assert harness.trace[-6:] == [
        ("kembali_ke_dashboard",),
        ("workflow_event", NIK, "post_processing_failed", reason),
        ("screenshot", NIK, "post_processing_failed"),
        ("recovery",),
        (
            "complete",
            NIK,
            {"url": URL, "puzzle_solved": True, **puzzle_fields(), **CUSTOMER},
        ),
        ("record_success",),
    ]
    assert harness.events[-2:] == [
        "transaction.post_processing_failed",
        "transaction.stage.completed",
    ]
    assert harness.trace.count(("proses_penjualan",)) == 1


def test_failed_completed_row_is_logged_and_never_retried(harness):
    harness.complete_error = RuntimeError("disk full")

    harness.processor.process_single_nik(NIK)

    assert harness.trace[-4:] == [
        (
            "complete",
            NIK,
            {"url": URL, "puzzle_solved": True, **puzzle_fields(), **CUSTOMER},
        ),
        (
            "workflow_event",
            NIK,
            "post_processing_failed",
            "Transaction confirmed; post-processing failed: disk full",
        ),
        ("screenshot", NIK, "post_processing_failed"),
        ("recovery",),
    ]
    assert ("record_success",) not in harness.trace
    assert harness.confirmed == {NIK}


def test_failed_cleanup_after_post_processing_failure_is_logged(harness):
    harness.return_error = RuntimeError("dashboard did not load")
    harness.recovery_errors = [RuntimeError("recovery failed")]

    harness.processor.process_single_nik(NIK)

    assert "transaction.post_processing_cleanup_failed" in harness.events
    assert harness.trace[-1] == ("record_success",)


def test_failed_quota_checkpoint_still_writes_the_completed_row(harness):
    harness.checkpoint_error = RuntimeError("journal locked")

    harness.processor.process_single_nik(NIK)

    assert harness.trace == [("start_item", NIK), *full_attempt(), *confirmed_sale()]
    assert harness.events[-4:] == ["report.quota_checkpoint_failed", *CONFIRMED_EVENTS]


# The account loop: an error that escapes one customer does not stop the next one.


def test_isolated_pre_sale_error_does_not_stop_next_customer(harness):
    # Was `test_isolated_confirmation_timeout_does_not_stop_next_customer`. Since the
    # unconfirmed-sale fix a confirmation timeout stops the operator for review, so
    # an ordinary pre-sale error now carries the same protection: one isolated error
    # that recovers does not stop the account or count as a dashboard failure.
    harness.prechecks = [
        RuntimeError("first"),
        RuntimeError("second"),
        RuntimeError("third"),
    ]

    assert harness.processor.process_all_niks() is None

    assert [entry for entry in harness.trace if entry[0] == "start_item"] == [
        ("start_item", NIK),
        ("start_item", NEXT_NIK),
    ]
    assert len([entry for entry in harness.trace if entry[0] == "error"]) == 1
    assert harness.trace.count(("proses_penjualan",)) == 1
    assert harness.unconfirmed == set()
    assert harness.confirmed == {NEXT_NIK}
    assert "transaction.dashboard_unusable" not in harness.events


def test_confirmation_timeout_then_blocked_dashboard_stops_for_review(harness):
    harness.outcomes = [TransactionOutcome("unknown", "confirmation_timeout")]
    failure = DashboardRecoveryError(
        "Shop dashboard still unusable after hard navigation"
    )
    harness.recovery_errors = [failure]

    with pytest.raises(UnconfirmedSaleRequiresReview) as raised:
        harness.processor.process_all_niks()

    assert raised.value.__cause__ is failure
    (error,) = [entry for entry in harness.trace if entry[0] == "error"]
    assert error[1] == NIK
    assert error[2]["unconfirmed_sale"] is True
    assert harness.trace.count(("recovery",)) == 1
    assert ("start_item", NEXT_NIK) not in harness.trace
    assert harness.unconfirmed == {NIK}
    assert "transaction.dashboard_unusable" not in harness.events
    assert "transaction.unhandled_error" not in harness.events


@pytest.mark.parametrize(
    "stop",
    [
        OutOfSellableStockError("stok kosong", reported=True),
        processor_module._CustomerDashboardRecoveryFailed("dashboard gone"),
        DashboardRecoveryError("dashboard gone"),
        SessionExpiredError("expired"),
        RuntimeError("crash"),
        OSError("report write failed"),
    ],
    ids=[
        "out_of_stock",
        "customer_dashboard_recovery",
        "dashboard_unusable",
        "session_expired",
        "crash",
        "report_write",
    ],
)
def test_possible_sale_outranks_every_other_stop(harness, monkeypatch, stop):
    def unconfirmed_then_stop(nik):
        harness.trace.append(("start_item", nik))
        harness.processor._unconfirmed_transaction_niks.add(str(nik))
        raise stop

    monkeypatch.setattr(harness.processor, "process_single_nik", unconfirmed_then_stop)

    with pytest.raises(UnconfirmedSaleRequiresReview) as raised:
        harness.processor.process_all_niks()

    assert raised.value.__cause__ is stop
    assert harness.trace == [("start_item", NIK)]
    assert "transaction.dashboard_unusable" not in harness.events
    assert "transaction.out_of_stock" not in harness.events
    assert "transaction.unhandled_error" not in harness.events


def test_pre_sale_dashboard_failure_still_stops_cleanly(harness, monkeypatch):
    # Without a possible sale the overlay fix's own stop is unchanged.
    def blocked(nik):
        harness.trace.append(("start_item", nik))
        raise DashboardRecoveryError("dashboard gone")

    monkeypatch.setattr(harness.processor, "process_single_nik", blocked)

    assert harness.processor.process_all_niks() == "dashboard_unusable"
    assert harness.trace == [("start_item", NIK)]
    assert "transaction.dashboard_unusable" in harness.events


def test_error_escaping_a_customer_on_a_blocked_dashboard_stops_cleanly(
    harness, monkeypatch
):
    # C's M11: the outer handler's own recovery fails, so the account stops with the
    # dashboard reason instead of a fatal error, and the next customer is not started.
    def escaping_error(nik):
        harness.trace.append(("start_item", nik))
        raise LookupError("escaped the customer")

    monkeypatch.setattr(harness.processor, "process_single_nik", escaping_error)
    harness.recovery_errors = [DashboardRecoveryError("still unusable")]

    assert harness.processor.process_all_niks() == "dashboard_unusable"

    assert harness.trace == [("start_item", NIK), ("recovery",)]
    assert "transaction.unhandled_error" in harness.events
    assert harness.events[-1] == "transaction.dashboard_unusable"


def test_error_escaping_a_customer_is_logged_and_the_next_customer_runs(harness):
    harness.prechecks = [CustomerUpdateFailedError("rejected")]
    harness.recovery_errors = [RuntimeError("recovery failed")]

    harness.processor.process_all_niks()

    assert [entry for entry in harness.trace if entry[0] == "start_item"] == [
        ("start_item", NIK),
        ("start_item", NEXT_NIK),
    ]
    assert "transaction.unhandled_error" in harness.events
