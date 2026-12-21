"""P2: private receipt recording at sale confirmation (TASKBOT_REKAP_RECEIPT_CAPTURE)."""

from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock
from uuid import uuid4

import pytest

from src.business_workflow.customer_transaction import transaction_processor
from src.business_workflow.customer_transaction.transaction_processor import (
    TransactionProcessor,
    _CustomerRun,
    _SubmittedSale,
)
from src.business_workflow.operator_run import rekap_receipt
from src.business_workflow.operator_run.rekap_receipt import (
    SWITCH,
    ReceiptCapture,
    ReceiptRecorder,
    attach,
    link,
    parse_receipt_url,
)
from src.puzzle_solving.puzzle_solving_service import PuzzleSolveOutcome
from src.shared.transaction_outcome import TransactionOutcome
from src.web_automation.pages.sales_check_page import (
    CONFIRMATION_EVIDENCE,
    CekPenjualan,
)

SHOP = "http://127.0.0.1:8123"
ORIGIN = ("http", "127.0.0.1:8123")
DETAIL = "/merchant/app/transaction-detail"
STARTED = "2026-12-05T10:00:00+07:00"
CONFIRMED = TransactionOutcome("completed", evidence=CONFIRMATION_EVIDENCE)


def receipt_url(transaction_id: str, extra: str = "") -> str:
    return f"{SHOP}{DETAIL}?receipt=true&transactionId={transaction_id}{extra}"


class Page:
    """A sale page whose URL is a plain value, like Playwright's cached ``Page.url``."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.calls: list[str] = []

    def receipt_location(self) -> str:
        self.calls.append("receipt_location")
        return self.url


class Events:
    def __init__(self) -> None:
        self.value: str | None = str(uuid4())

    def __call__(self) -> str | None:
        return self.value


# ---------------------------------------------------------------- parser


def test_parser_accepts_the_current_day_receipt_route() -> None:
    transaction_id = str(uuid4())
    parsed = parse_receipt_url(receipt_url(transaction_id), ORIGIN)
    assert not isinstance(parsed, str)
    assert parsed.transaction_id == transaction_id
    assert parsed.route == "current_day"


def test_parser_accepts_the_sale_receipt_route() -> None:
    # F651: every real sale opened this route with one transactionId key.
    transaction_id = str(uuid4())
    url = f"{SHOP}/merchant/app/sale/struk?transactionId={transaction_id}"
    parsed = parse_receipt_url(url, ORIGIN)
    assert not isinstance(parsed, str)
    assert (parsed.transaction_id, parsed.route) == (transaction_id, "sale")
    assert parse_receipt_url(url + "&other=1", ORIGIN) == "unexpected_key"
    assert parse_receipt_url(url.split("?")[0], ORIGIN) != parsed
    assert parse_receipt_url(url.split("=")[0] + "=bad", ORIGIN) == (
        "invalid_transaction_id"
    )


def test_parser_accepts_the_dated_receipt_route_without_keeping_dates() -> None:
    transaction_id = str(uuid4())
    parsed = parse_receipt_url(
        receipt_url(transaction_id, "&startDate=2026-12-04&endDate=2026-12-04"),
        ORIGIN,
    )
    assert not isinstance(parsed, str)
    assert parsed.route == "dated"
    assert "2026-12-04" not in repr(parsed)


def test_parser_canonicalizes_an_upper_case_uuid() -> None:
    transaction_id = str(uuid4())
    parsed = parse_receipt_url(receipt_url(transaction_id.upper()), ORIGIN)
    assert not isinstance(parsed, str)
    assert parsed.transaction_id == transaction_id


@pytest.mark.parametrize(
    "url,reason",
    [
        # Wrong scheme, host or port: a foreign scope is never the shop's receipt.
        (
            f"https://127.0.0.1:8123{DETAIL}?receipt=true&transactionId=X",
            "foreign_origin",
        ),
        (
            f"http://127.0.0.1:9999{DETAIL}?receipt=true&transactionId=X",
            "foreign_origin",
        ),
        (
            f"http://user@127.0.0.1:8123{DETAIL}?receipt=true&transactionId=X",
            "foreign_origin",
        ),
        # The customer detail and the dashboard are not the receipt.
        (f"{SHOP}{DETAIL}?transactionId=X", "not_receipt_route"),
        (f"{SHOP}{DETAIL}?receipt=false&transactionId=X", "not_receipt_route"),
        (f"{SHOP}{DETAIL}?receipt=TRUE&transactionId=X", "not_receipt_route"),
        (f"{SHOP}{DETAIL}?receipt=true", "not_receipt_route"),
        (f"{SHOP}/merchant/app?receipt=true&transactionId=X", "not_receipt_route"),
        (f"{SHOP}{DETAIL}/?receipt=true&transactionId=X", "not_receipt_route"),
        # Malformed and duplicate query keys fail closed.
        (f"{SHOP}{DETAIL}?receipt=true&&transactionId=X", "malformed_query"),
        (
            f"{SHOP}{DETAIL}?receipt=true&transactionId=X&transactionId=Y",
            "duplicate_key",
        ),
        (f"{SHOP}{DETAIL}?receipt=true&receipt=true&transactionId=X", "duplicate_key"),
        (f"{SHOP}{DETAIL}?receipt=true&transactionId=X&other=1", "unexpected_key"),
        # One date key without the other is an unknown route shape.
        (
            f"{SHOP}{DETAIL}?receipt=true&transactionId=X&startDate=d",
            "incomplete_date_route",
        ),
        (
            f"{SHOP}{DETAIL}?receipt=true&transactionId=X&endDate=d",
            "incomplete_date_route",
        ),
        (
            f"{SHOP}{DETAIL}?receipt=true&transactionId=X&startDate=&endDate=d",
            "incomplete_date_route",
        ),
    ],
)
def test_parser_rejects_unknown_shapes(url: str, reason: str) -> None:
    transaction_id = str(uuid4())
    assert parse_receipt_url(url.replace("=X", "=" + transaction_id), ORIGIN) == reason


@pytest.mark.parametrize(
    "value",
    [
        "",
        "not-a-uuid",
        # The detail receipt number has a different role (F536); never accept it here.
        "LPG000001T1764900000000",
        # Non-canonical UUID spellings are not the observed wire shape.
        "{%s}",
        "urn:uuid:%s",
        "%s-",
    ],
)
def test_parser_rejects_a_transaction_id_that_is_not_a_canonical_uuid(
    value: str,
) -> None:
    if "%s" in value:
        value = value % uuid4()
    assert parse_receipt_url(receipt_url(value), ORIGIN) == "invalid_transaction_id"


def test_parser_rejects_a_hex_uuid_without_hyphens() -> None:
    assert (
        parse_receipt_url(receipt_url(uuid4().hex), ORIGIN) == "invalid_transaction_id"
    )


# -------------------------------------------------------------- recorder


def recorder(events: Events | None = None) -> ReceiptRecorder:
    return ReceiptRecorder(SHOP, events or Events())


def test_recorder_keeps_the_receipt_with_event_and_attempt_time() -> None:
    events = Events()
    record = recorder(events)
    transaction_id = str(uuid4())
    before = datetime.now(rekap_receipt.WIB)
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    assert events.value is not None
    capture = record.capture_for(events.value)
    assert capture is not None
    assert capture.reason == "captured" and capture.captured
    assert capture.transaction_id == transaction_id
    assert capture.event_id == events.value
    assert capture.attempt_started_at == STARTED
    assert capture.observed_at.utcoffset() == timedelta(hours=7)
    assert before <= capture.observed_at <= datetime.now(rekap_receipt.WIB)
    assert capture.route == "current_day"
    assert record.counts() == {"captured": 1}


def test_capture_repr_and_counts_never_show_the_receipt_id() -> None:
    events = Events()
    record = recorder(events)
    transaction_id = str(uuid4())
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    assert events.value is not None
    capture = record.capture_for(events.value)
    assert transaction_id not in repr(capture)
    assert transaction_id not in str(capture)
    assert transaction_id not in repr(record.counts())
    assert transaction_id not in repr(record)


@pytest.mark.parametrize(
    "outcome",
    [
        TransactionOutcome(
            "unknown", "customer_update_result", "Data Pelanggan berhasil"
        ),
        TransactionOutcome("unknown", "confirmation_timeout"),
        TransactionOutcome("completed"),
        TransactionOutcome("blocked", "zero_stock", "Stok Tabung Kosong"),
        TransactionOutcome("completed", evidence="Data Pelanggan berhasil"),
    ],
)
def test_recorder_ignores_every_outcome_except_a_confirmed_sale(
    outcome: TransactionOutcome,
) -> None:
    events = Events()
    record = recorder(events)
    page = Page(receipt_url(str(uuid4())))
    record(STARTED, outcome, page)
    assert events.value is not None
    assert record.capture_for(events.value) is None
    assert record.counts() == {"not_confirmed": 1}
    # The page is not even read: the update flow shares the home button.
    assert page.calls == []


def test_recorder_rejects_a_receipt_seen_by_an_earlier_attempt() -> None:
    events = Events()
    record = recorder(events)
    transaction_id = str(uuid4())
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    first = events.value
    events.value = str(uuid4())
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    assert first is not None and events.value is not None
    assert record.capture_for(first) is not None
    stale = record.capture_for(events.value)
    assert stale is not None
    assert stale.reason == "stale_receipt" and stale.transaction_id is None
    assert record.counts() == {"captured": 1, "stale_receipt": 1}


def test_recorder_rejects_a_stale_receipt_in_another_spelling() -> None:
    events = Events()
    record = recorder(events)
    transaction_id = str(uuid4())
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    events.value = str(uuid4())
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id.upper())))
    assert record.counts() == {"captured": 1, "stale_receipt": 1}


def test_recorder_records_the_rejection_reason_without_an_id() -> None:
    events = Events()
    record = recorder(events)
    record(STARTED, CONFIRMED, Page(f"{SHOP}/merchant/app"))
    assert events.value is not None
    capture = record.capture_for(events.value)
    assert capture is not None
    assert capture.reason == "not_receipt_route"
    assert not capture.captured and capture.transaction_id is None


def test_recorder_keeps_no_id_without_a_current_event() -> None:
    events = Events()
    events.value = None
    record = recorder(events)
    record(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    assert record.counts() == {"event_unavailable": 1}
    assert record.captures == []


@pytest.mark.parametrize("value", ["not-a-uuid", 7, object()])
def test_recorder_ignores_an_event_id_that_is_not_a_uuid(value: object) -> None:
    record = ReceiptRecorder(SHOP, lambda: value)
    record(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    assert record.counts() == {"event_unavailable": 1}
    assert record.captures == []


def test_two_records_for_one_event_are_reported_as_a_duplicate() -> None:
    events = Events()
    record = recorder(events)
    record(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    record(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    assert events.value is not None
    capture = record.capture_for(events.value)
    assert capture is not None
    assert capture.reason == "duplicate_event" and capture.transaction_id is None


def test_recorder_contains_every_failure() -> None:
    class Broken:
        def receipt_location(self) -> str:
            raise RuntimeError("synthetic page failure")

    events = Events()
    record = recorder(events)
    record(STARTED, CONFIRMED, Broken())
    assert events.value is not None
    capture = record.capture_for(events.value)
    assert capture is not None and capture.reason == "capture_failed"

    def broken_event() -> str:
        raise RuntimeError("synthetic journal failure")

    failing = ReceiptRecorder(SHOP, broken_event)
    failing(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    assert failing.counts() == {"capture_failed": 1}


def test_recorder_passes_an_interpreter_stop() -> None:
    class Interrupted:
        def receipt_location(self) -> str:
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        recorder()(STARTED, CONFIRMED, Interrupted())


def test_recorder_caps_its_records(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rekap_receipt, "MAX_CAPTURES", 2)
    events = Events()
    record = recorder(events)
    for _ in range(3):
        events.value = str(uuid4())
        record(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    assert len(record.captures) == 2
    assert record.counts() == {"captured": 2, "capacity_exceeded": 1}
    assert events.value is not None
    assert record.capture_for(events.value) is None


def test_clear_forgets_every_private_value() -> None:
    events = Events()
    record = recorder(events)
    record(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    record.clear()
    assert record.captures == []
    assert events.value is not None and record.capture_for(events.value) is None


def test_clear_forgets_seen_receipts_and_keeps_aggregate_counts() -> None:
    events = Events()
    record = recorder(events)
    transaction_id = str(uuid4())
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    record.clear()
    # After clear() the same UUID is new again: nothing private is remembered.
    events.value = str(uuid4())
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    capture = record.capture_for(events.value)
    assert capture is not None and capture.reason == "captured"
    # Aggregate counts are not private and survive clear().
    assert record.counts() == {"captured": 2}


@pytest.mark.parametrize("earlier", ["event_unavailable", "capacity_exceeded"])
def test_stale_detection_covers_a_receipt_whose_earlier_record_was_not_kept(
    earlier: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    events = Events()
    record = recorder(events)
    transaction_id = str(uuid4())
    if earlier == "event_unavailable":
        events.value = None
    else:
        monkeypatch.setattr(rekap_receipt, "MAX_CAPTURES", 0)
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    assert record.counts() == {earlier: 1} and record.captures == []
    monkeypatch.setattr(rekap_receipt, "MAX_CAPTURES", 512)
    events.value = str(uuid4())
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    capture = record.capture_for(events.value)
    assert capture is not None and capture.reason == "stale_receipt"
    assert capture.transaction_id is None


def test_seen_receipts_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rekap_receipt, "MAX_SEEN_RECEIPTS", 2)
    events = Events()
    events.value = None
    record = recorder(events)
    for _ in range(3):
        record(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    assert len(record._seen) == 2


def test_a_restart_after_capture_leaves_the_receipt_absent() -> None:
    """Crash after capture: memory is lost, so the next process sees ``absent``."""
    events = Events()
    transaction_id = str(uuid4())
    before_crash = recorder(events)
    before_crash(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    assert events.value is not None
    after_restart = recorder(events)  # A new process builds a new recorder.
    capture = after_restart.capture_for(events.value)
    assert capture is None
    assert link(capture, detail(transaction_id)) == "absent"


def test_a_crash_before_capture_leaves_the_receipt_absent() -> None:
    """Crash before capture: the hook never ran, so nothing is recorded."""
    events = Events()
    record = recorder(events)
    assert events.value is not None
    assert record.capture_for(events.value) is None
    assert record.counts() == {}


def test_recorder_refuses_an_unsupported_shop_origin() -> None:
    with pytest.raises(rekap_receipt.RekapError):
        ReceiptRecorder("http://shop.example.invalid", Events())


# ------------------------------------------------------------------ link


def detail(transaction_id: object) -> dict[str, Any]:
    return {
        "transactionId": transaction_id,
        "transactionIdUnique": "LPG000001T1764900000000",
    }


def captured(transaction_id: str) -> ReceiptCapture:
    events = Events()
    record = recorder(events)
    record(STARTED, CONFIRMED, Page(receipt_url(transaction_id)))
    assert events.value is not None
    capture = record.capture_for(events.value)
    assert capture is not None and capture.captured
    return capture


def test_link_joins_the_receipt_to_the_detail_transaction_uuid() -> None:
    transaction_id = str(uuid4())
    assert link(captured(transaction_id), detail(transaction_id)) == "linked"
    assert link(captured(transaction_id), detail(transaction_id.upper())) == "linked"


def test_link_reports_a_different_detail_transaction_as_conflict() -> None:
    assert link(captured(str(uuid4())), detail(str(uuid4()))) == "conflict"


def test_link_never_uses_the_detail_receipt_number() -> None:
    transaction_id = str(uuid4())
    row = {"transactionId": None, "transactionIdUnique": transaction_id}
    assert link(captured(transaction_id), row) == "unlinked"


@pytest.mark.parametrize("row", [None, [], {}, detail(None), detail("bad"), detail(7)])
def test_link_without_a_valid_detail_uuid_is_unlinked(row: object) -> None:
    assert link(captured(str(uuid4())), row) == "unlinked"


def test_link_without_a_capture_is_absent() -> None:
    events = Events()
    record = recorder(events)
    record(STARTED, CONFIRMED, Page(f"{SHOP}/merchant/app"))
    assert events.value is not None
    rejected = record.capture_for(events.value)
    transaction_id = str(uuid4())
    assert link(None, detail(transaction_id)) == "absent"
    assert link(rejected, detail(transaction_id)) == "absent"


# ---------------------------------------------------------------- attach


def test_switch_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SWITCH, raising=False)
    assert SWITCH == "TASKBOT_REKAP_RECEIPT_CAPTURE"
    assert not rekap_receipt.enabled()
    for value in ("", "0", "true", "yes", "2"):
        monkeypatch.setenv(SWITCH, value)
        assert not rekap_receipt.enabled()
    monkeypatch.setenv(SWITCH, " 1 ")
    assert rekap_receipt.enabled()


def test_attach_does_nothing_with_the_switch_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "0")
    processor = SimpleNamespace()
    assert attach(processor, Mock(), SHOP) is None
    assert not hasattr(processor, "rekap_receipt")


def test_attach_installs_a_recorder_bound_to_the_journal_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    event_id = str(uuid4())
    syncer = SimpleNamespace(shadow_active_event_id=lambda: event_id)
    processor = SimpleNamespace()
    recorder_ = attach(processor, syncer, SHOP)
    assert recorder_ is not None and processor.rekap_receipt is recorder_
    recorder_(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    capture = recorder_.capture_for(event_id)
    assert capture is not None and capture.captured


def test_attach_without_a_journal_records_no_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    processor = SimpleNamespace()
    recorder_ = attach(processor, None, SHOP)
    assert recorder_ is not None
    recorder_(STARTED, CONFIRMED, Page(receipt_url(str(uuid4()))))
    assert recorder_.counts() == {"event_unavailable": 1}


def test_attach_failure_leaves_the_processor_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")
    processor = SimpleNamespace()
    assert attach(processor, None, "http://shop.example.invalid") is None
    assert not hasattr(processor, "rekap_receipt")


# ------------------------------------------------------- sale page seam


def test_sale_page_reads_the_location_without_touching_the_browser() -> None:
    page = Mock()
    page.url = receipt_url(str(uuid4()))
    sale_page = CekPenjualan(page)
    page.reset_mock()
    assert sale_page.receipt_location() == page.url
    # Only the cached property: no locator, click, wait, evaluate or request.
    assert page.mock_calls == []


# -------------------------------------------------------- processor hook


class Reporter:
    def __init__(self, page: Page, steps: list[str]) -> None:
        self.page = page
        self.steps = steps
        self.completed: list[dict[str, Any]] = []

    def checkpoint_confirmed_sale(self, *args: object) -> None:
        self.steps.append("checkpoint")

    def complete(self, nik: str, started_at: str, **kwargs: Any) -> None:
        self.steps.append("complete")
        self.completed.append({"nik": nik, "started_at": started_at, **kwargs})


def make_processor(
    url: str, outcome: TransactionOutcome = CONFIRMED
) -> tuple[TransactionProcessor, _CustomerRun, _SubmittedSale, Page, list[str]]:
    page = Page(url)
    steps: list[str] = []
    processor = TransactionProcessor.__new__(TransactionProcessor)
    processor.page = page  # type: ignore[assignment]
    processor.operator_id = "operator_01"
    processor.reporter = Reporter(page, steps)  # type: ignore[assignment]
    processor.limiter = Mock()
    processor._confirmed_success_niks = set()
    processor._unconfirmed_transaction_niks = set()
    processor._log_transaction_outcome = Mock()  # type: ignore[method-assign]
    processor._log_transaction_stage = Mock()  # type: ignore[method-assign]
    processor._record_unconfirmed_transaction = Mock(  # type: ignore[method-assign]
        side_effect=lambda *a, **k: steps.append("unconfirmed")
    )

    def go_home(sale_page: object) -> None:
        steps.append("return_home")
        page.url = f"{SHOP}/merchant/app"

    processor._return_to_dashboard = go_home  # type: ignore[method-assign,assignment]
    sale_page = Mock()
    sale_page.wait_for_transaction_outcome.return_value = outcome
    sale_page.receipt_location.side_effect = lambda: page.url
    run = _CustomerRun(nik="3174000000001473", started_at=STARTED)
    sale = _SubmittedSale(sale_page, PuzzleSolveOutcome(solved=True, attempts=1))
    return processor, run, sale, page, steps


def test_processor_hook_is_off_by_default() -> None:
    assert TransactionProcessor.rekap_receipt is None


def test_processor_records_the_receipt_before_returning_home() -> None:
    transaction_id = str(uuid4())
    processor, run, sale, _, steps = make_processor(receipt_url(transaction_id))
    events = Events()
    record = ReceiptRecorder(SHOP, events)

    def spy(*args: Any) -> None:
        steps.append("receipt")
        record(*args)

    processor.rekap_receipt = spy
    processor._confirm_sale(run, sale)
    assert steps == ["receipt", "checkpoint", "return_home", "complete"]
    assert events.value is not None
    capture = record.capture_for(events.value)
    assert capture is not None and capture.transaction_id == transaction_id
    assert sale.sale_page.mock_calls == [  # type: ignore[attr-defined]
        ("wait_for_transaction_outcome", (), {}),
        ("receipt_location", (), {}),
    ]


def test_processor_does_not_call_the_recorder_for_an_unconfirmed_sale() -> None:
    processor, run, sale, _, steps = make_processor(
        receipt_url(str(uuid4())), TransactionOutcome("unknown", "confirmation_timeout")
    )
    recorder_ = Mock()
    processor.rekap_receipt = recorder_
    processor._confirm_sale(run, sale)
    recorder_.assert_not_called()
    assert steps == ["unconfirmed"]


@pytest.mark.parametrize(
    "error", [RuntimeError("synthetic"), ValueError("synthetic"), GeneratorExit()]
)
def test_processor_completes_the_sale_when_recording_fails(
    error: BaseException,
) -> None:
    processor, run, sale, _, steps = make_processor(receipt_url(str(uuid4())))
    processor.rekap_receipt = Mock(side_effect=error)
    processor._confirm_sale(run, sale)
    assert steps == ["checkpoint", "return_home", "complete"]
    assert processor._confirmed_success_niks == {run.nik}
    reporter = processor.reporter
    assert isinstance(reporter, Reporter)
    assert reporter.completed[0]["url"] == f"{SHOP}/merchant/app"


def test_processor_passes_an_interpreter_stop_from_the_recorder() -> None:
    processor, run, sale, _, _ = make_processor(receipt_url(str(uuid4())))
    processor.rekap_receipt = Mock(side_effect=KeyboardInterrupt)
    with pytest.raises(KeyboardInterrupt):
        processor._confirm_sale(run, sale)


def test_processor_switch_off_path_matches_the_plain_sale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(SWITCH, "1")  # The switch alone attaches nothing.
    transaction_id = str(uuid4())
    processor, run, sale, _, steps = make_processor(receipt_url(transaction_id))
    hook = Mock()
    monkeypatch.setattr(TransactionProcessor, "_record_rekap_receipt", hook)
    processor._confirm_sale(run, sale)
    hook.assert_not_called()
    assert steps == ["checkpoint", "return_home", "complete"]
    assert sale.sale_page.mock_calls == [  # type: ignore[attr-defined]
        ("wait_for_transaction_outcome", (), {})
    ]


def test_processor_module_does_not_import_the_recorder() -> None:
    # The sale path keeps its import graph; only the account wiring attaches it.
    assert not hasattr(transaction_processor, "rekap_receipt")
