"""The Rekap capture with the real capture script and a real browser (parity P11).

The owner's request, the pipe for the searched number, the worker loop, its `--login`
process, the capture of the CLI and Firefox are real. The shop is the loopback merchant of
`test_rekap_capture.py`; only the rule that a shop needs HTTPS makes room for it. The queue
and the logins are tested in `tests/contract/test_rekap_capture_worker_postgres.py`, whose
owner and worker this uses. Opt-in like those tests, and it also needs Playwright's Firefox.
Every number, name and account is synthetic.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

TESTS = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(TESTS / name) for name in ("contract", "harness", "integration", "unit")
]

from test_rekap_capture import (
    COOKIE,
    CUSTOMER_TEST_ID,
    DAY,
    EMAIL,
    MASK,
    NAME,
    NIK,
    PIN,
    SECOND_TEST_ID,
    TOKEN,
    TX,
    merchant,  # noqa: F401 - pytest fixture
)
from test_rekap_capture import OPERATOR as SHOP_NAME
from test_rekap_capture_worker_postgres import (
    OPERATOR,
    Desk,
    captures,
    database,  # noqa: F401 - pytest fixture
    desk,  # noqa: F401 - pytest fixture
    export_desk,  # noqa: F401 - pytest fixture
    listens,
    place,
    unfinished,
    until,
)

from scripts.rekap_capture import capture_operator
from src.controllers import operators, rekap_capture_job
from src.controllers.context import PROJECT_ROOT
from src.controllers.settings import update_settings
from src.shared.config import Config
from src.shared.settings import AccountSettings, AppSettings

type Merchant = tuple[str, list[tuple[str, str]]]
PRIVATE = (
    *(NIK, MASK, NAME, TX, SHOP_NAME, EMAIL, PIN, COOKIE, TOKEN),
    *(CUSTOMER_TEST_ID, SECOND_TEST_ID),
)


@pytest.fixture
def owner(desk: Desk, merchant: Merchant) -> Desk:  # noqa: F811 - fixtures
    """The owner of an operator with an account in the loopback shop."""
    # The calendar of that shop has one day only, whatever today is.
    desk.monkeypatch.setattr(rekap_capture_job, "OLDEST_DAY", timedelta(days=36500))
    operators.set_credentials(desk.api, OPERATOR, email=EMAIL, pin=PIN)
    update_settings(desk.api, {"url_application": merchant[0]}, expected_version=3)
    desk.goes("real browser")
    return desk


def day() -> int:
    """How many days ago the day of the shop is."""
    return (datetime.now(rekap_capture_job.WIB).date() - DAY).days


def posts(merchant: Merchant) -> list[tuple[str, str]]:  # noqa: F811 - no fixture
    return [sent for sent in merchant[1] if not sent[0].endswith("GET")]


def without_times(value: Any) -> Any:
    """A captured part without how long each page took."""
    if isinstance(value, dict):
        kept = {key: part for key, part in value.items() if not key.endswith("_ms")}
        return {key: without_times(part) for key, part in kept.items()}
    if isinstance(value, list):
        return [without_times(part) for part in value]
    return value


def made(name: str) -> dict[str, Any]:
    text = (place() / "rekap-capture" / name / "capture.json").read_text("utf-8")
    captured: dict[str, Any] = json.loads(text)
    return captured


def searched(merchant: Merchant) -> bool:  # noqa: F811 - no fixture
    """Whether the browser has typed the number, and still waits for the shop's page."""
    return ("API GET", f"/api/recap?nik={NIK}") in merchant[1]


def with_the_number(folder: Path) -> list[Path]:
    """The files that hold it as plain text. A packed one would not be found."""
    found = []
    for path in folder.rglob("*"):
        if path.is_file():
            with suppress(OSError):
                content = path.read_bytes()
                if NIK.encode() in content or NIK.encode("utf-16-le") in content:
                    found.append(path)
    return found


# A shop that shows the searched number in the address and the title of its page.
in_the_address = pytest.mark.parametrize("merchant", ["address"], indirect=True)


@in_the_address
def test_the_owner_gets_the_capture_of_the_command_line_and_nothing_private(
    owner: Desk,
    merchant: Merchant,  # noqa: F811 - fixture
    capfd: pytest.CaptureFixture[str],
) -> None:
    reports = set((PROJECT_ROOT / "reports").glob("*"))
    written: list[Path] = []

    def looked_until_the_end(job_id: UUID) -> bool:
        written.extend(with_the_number(owner.folder))
        return owner.job(job_id).finished_at is not None

    with owner.working():
        job_id = owner.capture(search=NIK, days=day())
        until(lambda: looked_until_the_end(job_id))

    job = owner.job(job_id)
    assert (job.state, job.result_code) == ("succeeded", "completed")
    # Not even the browser's own files had it for a moment (test_browser_private_input.py).
    assert written == []
    counts = job.result["counts"]
    assert counts["incomplete"] == 0 and counts["stopped_reason"] == "none"
    assert counts["search_rows"] == 1
    assert counts["requests"] > 0 and counts["blocked_non_get"] > 0
    assert job.result["leak_hits"] == {}
    # The shop's pages tried more POSTs. Only the two of the login left the browser.
    assert sorted(posts(merchant)) == [
        ("API POST", "/api/auth"),
        ("POST", "/api/login"),
    ]
    assert [path for _, path in merchant[1] if NIK in path] == [f"/api/recap?nik={NIK}"]

    # Nothing private is anywhere but in the shop: no file, no row, no output.
    (name,) = captures()
    assert name == rekap_capture_job.job_capture_name(job)
    shown = capfd.readouterr()
    said = owner.stored() + shown.out + shown.err
    found = [
        path.read_bytes().decode("utf-8", errors="replace")
        for path in owner.folder.rglob("*")
        if path.is_file() and path.name != "in-use.lock"
    ]
    assert len(found) > 2
    for private in PRIVATE:
        assert not any(private in text for text in (said, *found)), private
    assert unfinished() == [] and owner.lease_is_free()
    assert set((PROJECT_ROOT / "reports").glob("*")) == reports

    # The same shop, day and search on the command line give the same kind of file.
    owner.monkeypatch.delenv("DEBUG")
    config = Config(
        AppSettings(merchant[0], (AccountSettings(EMAIL, PIN, ()),)),
    )
    with ThreadPoolExecutor(max_workers=1) as alone:
        capture = alone.submit(
            capture_operator,
            config,
            DAY,
            search=lambda: NIK,
            api_host="api.shop-api.test",
        ).result()
    by_hand, ours = json.loads(capture.serialize()[0]), made(name)
    assert set(ours) == set(by_hand)
    # The owner sees there that this shop has the search in its address, not the number.
    assert ours["report_routes"][-1]["query_keys"] == ["mode", "search"]
    for part in ("stage", "stopped_reason", "pages", "report_routes", "other_hosts"):
        assert without_times(ours[part]) == without_times(by_hand[part]), part


@pytest.mark.parametrize("merchant", ["blocked-list"], indirect=True)
def test_a_capture_that_stopped_early_says_where_and_searches_nothing(
    owner: Desk,
    merchant: Merchant,  # noqa: F811 - fixture
) -> None:
    with owner.working():
        job = owner.end(owner.capture(search=NIK, days=day()))

    assert (job.state, job.result_code) == ("succeeded", "incomplete")
    assert job.result["counts"]["stopped_reason"] != "none"
    assert job.result["counts"]["search_rows"] is None
    (name,) = captures()
    assert made(name)["incomplete"] is True
    assert not [path for _, path in merchant[1] if NIK in path]
    assert len(posts(merchant)) == 2


def test_a_missing_browser_says_so_before_any_login(
    owner: Desk,
    merchant: Merchant,  # noqa: F811 - fixture
    tmp_path: Path,
) -> None:
    owner.monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "none"))
    job_id = owner.capture(days=day())

    owner.supervise()

    assert owner.ended(job_id) == ("failed", "browser_missing")
    assert merchant[1] == [] and captures() == [] and unfinished() == []


@in_the_address
def test_a_stop_during_the_search_ends_the_real_browser_and_its_files(
    owner: Desk,
    merchant: Merchant,  # noqa: F811 - fixture
    capfd: pytest.CaptureFixture[str],
) -> None:
    with owner.working():
        job_id = owner.capture(search=NIK, days=day())
        until(lambda: searched(merchant))

    assert owner.ended(job_id) == ("interrupted", "worker_stopped")
    # Windows deletes no open file: the browser had its profile here.
    assert captures() == [] and unfinished() == []
    assert owner.lease_is_free()
    shown = capfd.readouterr()
    assert NIK not in owner.stored() + shown.out + shown.err
    assert with_the_number(owner.folder) == []


@in_the_address
def test_a_killed_worker_takes_the_real_browser_along_and_the_next_one_its_files(
    owner: Desk,
    merchant: Merchant,  # noqa: F811 - fixture
) -> None:
    command = [str(PROJECT_ROOT / "api_worker.py"), "--stop-file", str(owner.stop)]
    worker = subprocess.Popen(
        [sys.executable, *command],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        until(lambda: listens(owner.address))
        job_id = owner.capture(search=NIK, days=day())
        until(lambda: searched(merchant))
    finally:
        worker.kill()
        worker.wait(10)
    asked = len(merchant[1])
    # The browser's files are still there. The number is in none of them.
    assert len(unfinished()) == 1
    assert with_the_number(owner.folder) == []

    owner.supervise()

    assert owner.ended(job_id)[0] == "interrupted"
    assert captures() == [] and unfinished() == []
    assert with_the_number(owner.folder) == []
    assert len(merchant[1]) == asked  # No browser went on, and nothing is repeated.
