"""The Rekap pilot observer records shop evidence without touching the sale path."""

import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import pytest
from playwright.sync_api import Error

from src.business_workflow.operator_run import rekap_run
from src.business_workflow.operator_run.rekap_run import ShadowRun
from src.shared.transaction_outcome import SALE_UNCONFIRMED

SHOP = "http://127.0.0.1:12345"
PRODUCTS = f"{SHOP}/general/products/v1/products/user"
RECEIPT = (
    f"{SHOP}/merchant/app/transaction-detail?receipt=true&transactionId=synthetic-1"
)
CUSTOMER = SimpleNamespace(nama_pengguna="Synthetic", jenis_pengguna="Rumah Tangga")


class Harness:
    def __init__(self) -> None:
        self.page = Mock()
        self.rows: list[SimpleNamespace] = []
        self.shadow = ShadowRun(
            SimpleNamespace(rows=self.rows, run_dir="."), SimpleNamespace(), Mock()
        )
        self.shadow.observe_session(
            SimpleNamespace(require_page=lambda: self.page), SHOP
        )
        self.processor = SimpleNamespace(process_single_nik=self._process)
        self.shadow.observe_attempts(self.processor)
        self.step: Callable[[], object] = lambda: None

    @property
    def callbacks(self) -> dict[str, Any]:
        return dict(call.args for call in self.page.on.call_args_list)

    def _process(self, _nik: str) -> None:
        self.step()

    def products(self, body: object) -> Mock:
        response = Mock(ok=True, url=PRODUCTS, request=Mock(method="GET"))
        if isinstance(body, BaseException):
            response.json.side_effect = body
        else:
            response.json.return_value = body
        self.callbacks["response"](response)
        self.callbacks["requestfinished"](response.request)
        return response

    def receipt(self) -> None:
        self.page.main_frame.url = RECEIPT
        self.callbacks["framenavigated"](self.page.main_frame)

    def attempt(
        self,
        step: Callable[[], object] = lambda: None,
        *,
        status: str | None = "completed",
        label: str = "",
        submitted: bool = True,
    ) -> None:
        def run() -> None:
            if submitted:
                self.shadow.pre_click("synthetic", "", CUSTOMER)  # type: ignore[arg-type]
            step()
            if status is not None:
                self.rows.append(SimpleNamespace(status=status, error_label=label))

        self.step = run
        self.processor.process_single_nik("synthetic")

    def evidence(self) -> dict[str, Any]:
        self.shadow._finish_pilot()
        assert self.shadow.pilot_evidence is not None
        return self.shadow.pilot_evidence


@pytest.fixture(autouse=True)
def no_debug(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DEBUG", "PWDEBUG", "TASKBOT_INTERACTION_DEBUG"):
        monkeypatch.delenv(name, raising=False)


def stock(value: int, **extra: object) -> dict[str, object]:
    return {"data": {"syntheticStock": value, **extra}}


def test_boundary_decode_keeps_first_snapshot_when_body_is_evicted_later() -> None:
    run = Harness()
    evicted = False

    def first_body() -> dict[str, object]:
        if evicted:
            raise Error("Response body is unavailable: evicted")
        return stock(20)

    first = run.products({})
    first.json.side_effect = first_body

    def sale() -> None:
        nonlocal evicted
        evicted = True  # Later shop traffic evicts the earlier body.
        run.products(Error("Response body is unavailable: evicted"))
        run.products(stock(19))

    run.attempt(sale)
    evidence = run.evidence()
    field = evidence["stock"]["fields"]["syntheticStock"]
    assert (field["first"], field["last"], field["delta"]) == (20, 19, -1)
    assert field["matches_confirmed"] is True
    assert evidence["stock"]["undecodable_snapshots"] == 1
    assert evidence["observation_complete"] is True


def test_run_wide_comparison_needs_a_snapshot_before_the_first_attempt() -> None:
    run = Harness()
    run.attempt(lambda: run.products(stock(20)))
    run.attempt(lambda: run.products(stock(19)))
    field = run.evidence()["stock"]["fields"]["syntheticStock"]
    assert field["delta"] == -1
    assert field["matches_confirmed"] is None
    assert field["matches_confirmed_and_unconfirmed"] is None


def test_attempt_without_a_terminal_row_is_unclassified() -> None:
    run = Harness()
    run.products(stock(20))
    run.attempt(lambda: run.products(stock(19)))
    run.attempt(lambda: run.products(stock(19)), status=None, submitted=False)
    evidence = run.evidence()
    assert evidence["attempt_counts"]["confirmed"] == 1
    assert evidence["unclassified_attempts"] == 1
    assert evidence["observation_complete"] is False
    assert evidence["stock"]["fields"]["syntheticStock"]["matches_confirmed"] is None


def test_finish_removes_every_listener_it_installed() -> None:
    run = Harness()
    run.evidence()
    installed = {call.args for call in run.page.on.call_args_list}
    removed = {call.args for call in run.page.remove_listener.call_args_list}
    assert len(installed) == 5
    assert removed == installed


@pytest.mark.parametrize("review", [False, True])
def test_transaction_evidence_keeps_same_cutoff_on_both_exits(
    tmp_path,
    review: bool,
) -> None:
    run = Harness()
    run.shadow.reporter.run_dir = str(tmp_path)
    run.products(stock(20))
    request = Mock(method="GET", url=RECEIPT, frame=run.page.main_frame)
    request.is_navigation_request.return_value = True

    def start_receipt() -> None:
        run.products(stock(19))
        run.callbacks["request"](request)

    run.attempt(start_receipt, status="error", label=SALE_UNCONFIRMED)
    vars(run.rows[0]).update(
        nik="synthetic",
        started_at="",
        finished_at="",
        **vars(CUSTOMER),
    )
    prepare = Mock(return_value=False)
    session = SimpleNamespace(prepare_rekap_shadow=prepare)
    if review:
        run.shadow.after_review(RuntimeError(), session, SHOP)
        prepare.assert_not_called()
    else:
        run.shadow.after_return(None, session, SHOP)
        prepare.assert_called_once_with()

    run.receipt()  # A receipt event dispatched after cutoff cannot enter the evidence.
    payload = json.loads((tmp_path / "rekap-shadow.json").read_text(encoding="utf-8"))
    if review:
        assert payload["comparison_status"] == "unavailable"
        assert "review_outcome_in_flight" in payload["reasons"]
    else:
        assert "review_outcome_in_flight" not in payload["reasons"]
    evidence = payload["pilot_evidence"]
    assert evidence["attempt_counts"]["unconfirmed"] == 1
    assert evidence["receipts"]["by_attempt"] == {"1": 0}
    assert len(evidence["stock"]["snapshots"]) == 2


@pytest.mark.parametrize("method", ["POST", "GET"])
def test_review_settle_dispatches_queued_outcome_before_cutoff(tmp_path, method):
    run = Harness()
    run.shadow.reporter.run_dir = str(tmp_path)
    request = Mock(method=method, url=RECEIPT, frame=run.page.main_frame)
    request.is_navigation_request.return_value = method == "GET"
    # The browser started the request just before review. The sync dispatcher
    # does not deliver it until Python makes another Playwright call.
    run.page.wait_for_timeout.side_effect = lambda _: run.callbacks["request"](request)
    prepare = Mock(return_value=False)

    run.shadow.after_review(
        RuntimeError(), SimpleNamespace(prepare_rekap_shadow=prepare), SHOP
    )

    run.page.wait_for_timeout.assert_called_once_with(100)
    prepare.assert_not_called()
    payload = json.loads((tmp_path / "rekap-shadow.json").read_text(encoding="utf-8"))
    assert payload["comparison_status"] == "unavailable"
    assert "review_outcome_in_flight" in payload["reasons"]


@pytest.mark.parametrize("terminal", ["requestfinished", "requestfailed"])
def test_finished_outcome_traffic_does_not_skip_review(tmp_path, terminal: str) -> None:
    run = Harness()
    run.shadow.reporter.run_dir = str(tmp_path)
    request = Mock(method="POST", url=SHOP + "/submit")
    run.callbacks["request"](request)
    run.callbacks[terminal](request)
    prepare = Mock(return_value=False)
    run.shadow.after_review(
        RuntimeError(), SimpleNamespace(prepare_rekap_shadow=prepare), SHOP
    )
    prepare.assert_called_once_with()


def test_debug_switch_is_recorded_instead_of_observing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PWDEBUG", "1")
    run = Harness()
    run.page.on.assert_not_called()
    evidence = run.evidence()
    assert evidence["observer"] == "disabled_debug"
    assert evidence["observation_complete"] is False


def test_observer_state_is_active_when_installed() -> None:
    assert Harness().evidence()["observer"] == "active"


def test_post_submit_outcome_that_is_not_unconfirmed_has_its_own_counter() -> None:
    run = Harness()
    run.attempt(status="failed", label="puzzle_failed")
    run.attempt(status="failed", label=SALE_UNCONFIRMED)
    run.attempt(status="failed", label="quota_reached", submitted=False)
    evidence = run.evidence()
    assert evidence["attempt_counts"] == {
        "confirmed": 0,
        "unconfirmed": 1,
        "pre_submit_failures": 1,
    }
    assert evidence["post_submit_other"] == 1
    assert evidence["attempts_observed"] == 3


def test_repeated_receipt_navigation_counts_one_attempt() -> None:
    run = Harness()

    def sale() -> None:
        run.receipt()
        run.receipt()  # A router replace on the same receipt page.

    run.attempt(sale)
    evidence = run.evidence()
    assert evidence["receipts"]["by_attempt"] == {"1": 2}
    assert evidence["receipt_attempts"] == 1
    assert evidence["receipts"]["matches_confirmed"] is True


def test_finish_decodes_a_bounded_number_of_bodies() -> None:
    run = Harness()
    responses = [run.products(stock(100 - index)) for index in range(40)]
    evidence = run.evidence()
    decoded = sum(response.json.call_count for response in responses)
    assert decoded == rekap_run.MAX_FINISH_DECODES
    values = [
        item["values"]["syntheticStock"] for item in evidence["stock"]["snapshots"]
    ]
    assert values[0] == 100 and values[-1] == 61
    assert evidence["stock"]["dropped_snapshots"] == 40 - rekap_run.MAX_FINISH_DECODES


def test_large_integers_are_left_out_by_name() -> None:
    run = Harness()
    run.products(stock(4321, merchantReference=123456789012))
    run.attempt(lambda: run.products(stock(4320, merchantReference=123456789012)))
    evidence = run.evidence()
    assert set(evidence["stock"]["fields"]) == {"syntheticStock"}
    assert evidence["stock"]["omitted_large_fields"] == ["merchantReference"]
    assert "123456789012" not in json.dumps(evidence)
