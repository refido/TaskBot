import pytest
from playwright.sync_api import Page

from src.puzzle_solving.slider_movement.success import SuccessDetector
from src.puzzle_solving.slider_movement.types import SliderConfig


@pytest.mark.parametrize("signal", ["selector", "text", "root_hidden", "detached"])
def test_browser_success_detector_observes_captcha_stage_only(
    synthetic_page: Page, monkeypatch: pytest.MonkeyPatch, signal: str
) -> None:
    page = synthetic_page
    page.set_content(
        """
        <div id="captcha">Solve puzzle</div>
        <div id="passed" hidden>Stage marker</div>
        <p id="text" hidden>Puzzle accepted</p>
        """
    )
    page.evaluate(
        """signal => {
            setTimeout(() => {
                if (signal === 'selector') document.querySelector('#passed').hidden = false;
                if (signal === 'text') document.querySelector('#text').hidden = false;
                if (signal === 'root_hidden') document.querySelector('#captcha').hidden = true;
                if (signal === 'detached') document.querySelector('#captcha').remove();
            }, 225);
        }""",
        signal,
    )
    records: list[dict[str, object]] = []

    def record(_message: str, **fields: object) -> None:
        records.append(fields)

    monkeypatch.setattr("src.puzzle_solving.slider_movement.success.log_print", record)
    detector = SuccessDetector(
        SliderConfig(
            max_wait_success_ms=2000,
            success_poll_interval_ms=50,
            success_selector="#passed",
            success_text="Puzzle accepted",
        )
    )
    assert detector.check_success(page, page.locator("#captcha")) is True
    assert page.locator("#captcha").is_visible() == (signal in {"selector", "text"})
    assert records == [
        {
            "event": "captcha.stage.finished",
            "evidence": "root_hidden" if signal == "detached" else signal,
            "transaction_confirmed": False,
        }
    ]


class FakeResult:
    def __init__(self, value):
        self.value = value

    def json_value(self):
        return self.value


class FakePage:
    def __init__(self, signal="root_hidden"):
        self.signal = signal
        self.wait_calls = []

    def wait_for_function(self, expression, *, arg, timeout, polling):
        self.wait_calls.append(
            {
                "arg": arg,
                "timeout": timeout,
                "polling": polling,
            }
        )
        return FakeResult(self.signal)


class FakeRoot:
    def __init__(self, handle="root-handle", hidden_fallback=False):
        self.handle = handle
        self.hidden_fallback = hidden_fallback
        self.hidden_waits = 0

    def element_handle(self, *, timeout):
        if isinstance(self.handle, Exception):
            raise self.handle
        return self.handle

    def wait_for(self, *, state, timeout):
        self.hidden_waits += 1
        if not self.hidden_fallback:
            raise TimeoutError("root still visible")


def test_success_detector_waits_once_for_competing_success_signals():
    detector = SuccessDetector(
        SliderConfig(max_wait_success_ms=3500, success_poll_interval_ms=100)
    )
    page = FakePage(signal="selector")
    root = FakeRoot()

    assert detector.check_success(page, root) is True
    assert len(page.wait_calls) == 1
    assert page.wait_calls[0]["timeout"] == 3500
    assert page.wait_calls[0]["polling"] == 100


def test_success_detector_does_not_treat_root_lookup_error_as_success():
    detector = SuccessDetector(SliderConfig())
    page = FakePage(signal="selector")
    root = FakeRoot(handle=RuntimeError("page closed"), hidden_fallback=False)

    assert detector.check_success(page, root) is False
    assert page.wait_calls == []
    assert root.hidden_waits == 1


def test_root_disappearance_only_reports_captcha_stage_completion(monkeypatch):
    records = []
    monkeypatch.setattr(
        "src.puzzle_solving.slider_movement.success.log_print",
        lambda message, **fields: records.append(fields),
    )
    assert SuccessDetector(SliderConfig()).check_success(FakePage(), FakeRoot()) is True
    assert records == [
        {
            "event": "captcha.stage.finished",
            "evidence": "root_hidden",
            "transaction_confirmed": False,
        }
    ]
