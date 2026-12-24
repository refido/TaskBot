"""The Rekap capture in the real worker loop and in its own login process (parity P11).

Built on `test_session_export_worker_postgres.py`, whose desk has a worker with both kinds
of shop login. The supervisor, the queue, the pipe for a searched number, the lease, the
`--login` process, the check for leaks and the files are real. Only the browser is a
stand-in (`fake_rekap_capture`). `tests/integration/test_rekap_capture_job.py` has the real
one. The passphrase, the account and every number are synthetic.
"""

from __future__ import annotations

import _winapi
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, closing, contextmanager
from dataclasses import dataclass, fields, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from fake_rekap_capture import A_NUMBER, LIES, WRONG_COUNTS
from test_api_owner_action import PASSPHRASE
from test_deduplication_postgres import database  # noqa: F401 - pytest fixture
from test_session_export_worker_postgres import (
    CHANGES,
    EMAIL,
    OPERATOR,
    PIN,
    SECRET,
    Stuck,
    exports,
)
from test_session_export_worker_postgres import Desk as ExportDesk
from test_session_export_worker_postgres import (
    desk as export_desk,  # noqa: F401 - pytest fixture
)

import api_worker
from src.controllers import (
    maintenance_jobs,
    rekap_capture_job,
    session_export_job,
    shop_login_jobs,
)
from src.controllers.context import PROJECT_ROOT
from src.controllers.maintenance_jobs import MaintenanceTurn
from src.controllers.owner_action import Confirmation, Target
from src.controllers.rekap_capture_files import CaptureFiles
from src.controllers.rekap_search_channel import (
    SearchChannel,
    SearchChannelError,
    SearchNumbers,
    channel_address,
)
from src.controllers.settings import update_settings
from src.database.app_store import maintenance_store
from src.database.app_store.maintenance_store import Job
from src.database.quota_delivery.quota_journal import QuotaJournal, recovery_directory
from src.database.quota_delivery.recovery_reader import JournalLocation
from src.shared.owner_passphrase import VARIABLE

WIB = timezone(timedelta(hours=7))
NUMBER = "9900000000000001"
SHOP = "https://shop.example.invalid/merchant"
API_ORIGIN = "https://api.shop-api.test"


@dataclass
class Desk(ExportDesk):
    """The owner who asks for a capture. `ExportDesk.ask` still asks for an export."""

    def capture(
        self, key: str = "capture-1", search: str | None = None, days: int = 0
    ) -> UUID:
        day = datetime.now(WIB).date() - timedelta(days=days)
        challenge = self.owner.challenge(
            self.api, Target("rekap_capture", OPERATOR, day)
        )
        job, created = rekap_capture_job.request_capture(
            self.api,
            self.owner,
            OPERATOR,
            day,
            search,
            Confirmation(challenge.challenge_id, challenge.text, PASSPHRASE),
            key=key,
            client="gui",
        )
        assert created
        return job.job_id

    def job(self, job_id: UUID) -> Job:
        kinds = (session_export_job.KIND, rekap_capture_job.KIND)
        return maintenance_jobs.read_job(self.api, job_id, kinds)

    def goes(self, mode: str) -> None:
        self.monkeypatch.setenv("TASKBOT_TEST_CAPTURE", mode)

    @property
    def address(self) -> str:
        assert self.api.recovery_journals is not None
        return channel_address(self.api.recovery_journals)

    @contextmanager
    def working(self) -> Iterator[None]:
        """A worker that runs beside the owner, until the end of the block."""
        worker = threading.Thread(target=api_worker.supervise, args=(self.stop,))
        worker.start()
        try:
            until(lambda: listens(self.address) or not worker.is_alive())
            yield
        finally:
            self.stop.touch()
            worker.join(60)
            self.stop.unlink()

    def end(self, job_id: UUID) -> Job:
        until(lambda: self.job(job_id).finished_at is not None)
        return self.job(job_id)


def until(happened: Callable[[], bool]) -> None:
    deadline = time.monotonic() + 60
    while not happened():
        assert time.monotonic() < deadline
        time.sleep(0.05)


def listens(address: str) -> bool:
    try:
        SearchChannel(address).check()
    except SearchChannelError:
        return False
    return True


def place() -> Path:
    return recovery_directory().parent


def captures() -> list[str]:
    return sorted(path.name for path in (place() / "rekap-capture").glob("*"))


def unfinished() -> list[Path]:
    return [
        path
        for path in (place() / "rekap-capture-jobs").glob("*")
        if path.name != "in-use.lock"
    ]


@pytest.fixture
def desk(export_desk: ExportDesk) -> Desk:  # noqa: F811 - fixture
    found = {item.name: getattr(export_desk, item.name) for item in fields(ExportDesk)}
    desk = Desk(**found)
    config = desk.db.config
    location = JournalLocation(
        recovery_directory(), config.host, config.port, config.name
    )
    desk.api = replace(desk.api, recovery_journals=location)
    (desk.folder / "startup" / "sitecustomize.py").write_text(
        "import fake_session_exporter, fake_rekap_capture\n"
    )
    for name, value in {
        rekap_capture_job.SWITCH: "1",
        "TASKBOT_REKAP_API_ORIGIN": API_ORIGIN,
        "TASKBOT_TEST_CAPTURE": "good",
    }.items():
        desk.monkeypatch.setenv(name, value)
    update_settings(desk.api, {"url_application": SHOP}, expected_version=2)
    return desk


def test_the_owner_gets_one_capture_of_the_confirmed_day_and_nothing_tells_more(
    desk: Desk, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    job_id = desk.capture(days=1)

    desk.supervise(turns=3)

    job = desk.job(job_id)
    assert (job.state, job.result_code) == ("succeeded", "completed")
    assert job.result == {
        "counts": {
            "pages": 2,
            "requests": 0,
            "blocked_non_get": 0,
            "incomplete": 0,
            "stopped_reason": "none",
            "click_failure_detail": None,
            "search_rows": None,
        },
        "leak_hits": {},
    }
    name = rekap_capture_job.job_capture_name(job)
    assert captures() == [name]
    made = place() / "rekap-capture" / str(name)
    assert {path.name for path in made.iterdir()} == {"README.txt", "capture.json"}
    assert json.loads((made / "capture.json").read_text())["stage"] == "complete"
    yesterday = datetime.now(WIB).date() - timedelta(days=1)
    assert desk.logins() == [
        {
            "kind": "capture",
            "operator": OPERATOR,
            "account": [EMAIL, PIN, SHOP],
            "day": yesterday.isoformat(),
            "search": None,
            "public": [],
            "api_host": "api.shop-api.test",
            "headless": True,
            "lease_free": False,
            "temporary": True,
            "environment": [],
        }
    ]
    assert desk.lease_is_free() and unfinished() == []
    assert list((recovery_directory() / "runs").iterdir()) == []
    shown = capfd.readouterr()
    said = desk.stored() + shown.out + shown.err + caplog.text
    said += (made / "capture.json").read_text()
    for private in (SECRET, EMAIL, PIN, SHOP, PASSPHRASE, "rekap-capture"):
        assert private not in said


def test_a_searched_number_goes_from_the_owner_to_the_browser_and_nowhere_else(
    desk: Desk, capfd: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    with desk.working():
        job = desk.end(desk.capture(search=NUMBER))

    assert (job.state, job.result_code) == ("succeeded", "completed")
    assert job.result["counts"]["search_rows"] == 1
    (login,) = desk.logins()
    assert (login["search"], login["public"]) == (NUMBER, [])
    shown = capfd.readouterr()
    assert NUMBER not in desk.stored() + shown.out + shown.err + caplog.text
    assert not [text for text in os.environ.values() if NUMBER in text]
    # The login's line of this test is the only file that has it.
    holding = [
        path
        for path in desk.folder.rglob("*")
        if path.is_file()
        and path.name != "in-use.lock"
        and NUMBER.encode() in path.read_bytes()
    ]
    assert holding == [desk.folder / "logins.txt"]
    assert unfinished() == []


@pytest.mark.parametrize("search", [NUMBER, None])
def test_a_worker_that_starts_again_has_lost_the_number_and_does_not_sign_in(
    desk: Desk, search: str | None
) -> None:
    first = SearchNumbers(rekap_capture_job.LIFETIME)
    with first.receiving(desk.address):
        job_id = desk.capture(search=search)

    desk.supervise(turns=3)

    if search is None:  # Nothing was lost, so this one goes on.
        assert desk.ended(job_id) == ("succeeded", "completed")
        return
    assert desk.ended(job_id) == ("refused", "search_lost")
    assert desk.logins() == [] and captures() == [] and unfinished() == []


# --- What fails ends once, stores nothing and is never repeated --------------------------


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("fail", "capture_failed"),
        ("crash", "capture_failed"),
        ("no browser", "browser_missing"),
    ],
)
def test_a_capture_that_fails_stores_nothing_and_is_not_repeated(
    desk: Desk, capfd: pytest.CaptureFixture[str], mode: str, code: str
) -> None:
    desk.goes(mode)
    job_id = desk.capture()

    desk.supervise(turns=4)
    desk.supervise(turns=2)  # A new worker does not try again either.

    job = desk.job(job_id)
    assert (job.state, job.result_code, job.result) == ("failed", code, {})
    assert len(desk.logins()) == 1
    assert captures() == [] and unfinished() == [] and desk.lease_is_free()
    shown = capfd.readouterr()
    assert SECRET not in desk.stored() + shown.out + shown.err


def test_a_capture_with_customer_data_in_it_is_not_stored_and_only_counted(
    desk: Desk, capfd: pytest.CaptureFixture[str]
) -> None:
    desk.goes("leak")
    job_id = desk.capture()

    desk.supervise()

    job = desk.job(job_id)
    assert (job.state, job.result_code) == ("failed", "leak_refused")
    assert job.result["counts"]["pages"] == 3
    hits = job.result["leak_hits"]
    assert hits["private_values"] == hits["source_dom_text"] == 1
    assert captures() == [] and unfinished() == []
    shown = capfd.readouterr()
    assert SECRET not in desk.stored() + shown.out + shown.err


@pytest.mark.parametrize("mode", [*WRONG_COUNTS, *LIES])
def test_a_result_that_cannot_be_right_is_not_shown_and_its_capture_not_kept(
    desk: Desk, capfd: pytest.CaptureFixture[str], mode: str
) -> None:
    desk.goes(mode)
    job_id = desk.capture()

    desk.supervise(turns=4)

    job = desk.job(job_id)
    assert (job.state, job.result_code, job.result) == ("failed", "capture_failed", {})
    assert len(desk.logins()) == 1
    assert captures() == [] and unfinished() == []
    shown = capfd.readouterr()
    said = desk.stored() + shown.out + shown.err
    assert SECRET not in said and str(A_NUMBER) not in said


def test_a_capture_that_stopped_early_is_stored_and_says_why(desk: Desk) -> None:
    desk.goes("incomplete")
    job_id = desk.capture()

    desk.supervise()

    job = desk.job(job_id)
    assert (job.state, job.result_code) == ("succeeded", "incomplete")
    assert job.result["counts"]["incomplete"] == 1
    assert job.result["counts"]["stopped_reason"] == "selector_not_found"
    assert captures() == [rekap_capture_job.job_capture_name(job)]


def test_a_capture_without_an_end_is_ended_with_its_browser(desk: Desk) -> None:
    desk.goes("hang")
    desk.monkeypatch.setattr(rekap_capture_job, "LONGEST_SECONDS", 8.0)
    job_id = desk.capture()

    desk.supervise()

    assert desk.ended(job_id) == ("failed", "took_too_long")
    assert len(desk.logins()) == 1
    # Windows deletes no open file, so the browser that held one is gone too.
    assert captures() == [] and unfinished() == [] and desk.lease_is_free()


def test_a_browser_that_outlives_its_capture_is_ended_before_the_capture_counts(
    desk: Desk,
) -> None:
    desk.goes("browser stays")
    job_id = desk.capture()

    desk.supervise()

    assert desk.ended(job_id) == ("succeeded", "completed")
    assert unfinished() == []


def test_a_stop_ends_the_capture_and_the_next_worker_does_not_repeat_it(
    desk: Desk,
) -> None:
    desk.goes("hang")
    with desk.working():
        job_id = desk.capture(search=NUMBER)
        until(lambda: len(desk.logins()) == 1)
        started = time.monotonic()
    assert time.monotonic() - started < 30

    assert desk.ended(job_id) == ("interrupted", "worker_stopped")
    assert captures() == [] and unfinished() == [] and desk.lease_is_free()
    desk.goes("good")
    desk.supervise()
    assert desk.ended(job_id) == ("interrupted", "worker_stopped")
    assert len(desk.logins()) == 1


def test_a_killed_worker_takes_its_browser_along_and_the_next_one_cleans_up(
    desk: Desk,
) -> None:
    """The real program from its command line, ended like in the Task Manager."""
    desk.goes("hang")
    worker = subprocess.Popen(
        [
            sys.executable,
            str(PROJECT_ROOT / "api_worker.py"),
            "--stop-file",
            str(desk.stop),
        ],
        cwd=PROJECT_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        until(lambda: listens(desk.address))
        job_id = desk.capture(search=NUMBER)
        until(lambda: len(desk.logins()) == 1)
        assert desk.ended(job_id) == ("running", None)
        assert not desk.lease_is_free() and len(unfinished()) == 1
    finally:
        worker.kill()
        worker.wait(10)

    desk.goes("good")
    desk.supervise()

    assert desk.ended(job_id) == ("interrupted", "interrupted")
    assert len(desk.logins()) == 1
    assert captures() == [] and unfinished() == [] and desk.lease_is_free()


def test_the_lease_stays_taken_until_the_browser_is_really_gone(
    desk: Desk, capfd: pytest.CaptureFixture[str]
) -> None:
    desk.monkeypatch.setattr(shop_login_jobs, "END_SECONDS", 0.2)
    stuck = Stuck()
    logins = shop_login_jobs.ShopLogins(desk.db.worker, desk.db.config, lambda _: stuck)
    numbers = SearchNumbers(rekap_capture_job.LIFETIME)
    turn = MaintenanceTurn(
        desk.db.worker,
        {
            **rekap_capture_job.handlers(desk.db.worker, logins, numbers, enabled=True),
            **session_export_job.handlers(desk.db.worker, logins, enabled=True),
        },
    )
    first = desk.capture()

    assert turn.take()
    assert desk.ended(first) == ("failed", "login_not_ended")
    assert captures() == [] and not desk.lease_is_free()
    assert "did not end" in capfd.readouterr().err

    # An export waits for the browser of a capture too, and the other way round.
    second = desk.ask("export-2")
    assert turn.take()
    assert desk.ended(second) == ("refused", "previous_login_not_ended")

    stuck.left = False
    assert logins.settle()
    assert desk.lease_is_free() and stuck.closed


# --- What the owner confirmed ------------------------------------------------------------


@pytest.mark.parametrize("change", CHANGES)
@pytest.mark.parametrize("when", ["before the worker", "before the login"])
def test_an_operator_or_a_shop_that_changed_is_not_signed_in(
    desk: Desk, change: Callable[[Any], None], when: str
) -> None:
    desk.monkeypatch.setattr(  # `CHANGES` expect one settings change before them.
        "test_session_export_worker_postgres.update_settings",
        lambda api, changes, expected_version: update_settings(
            api, changes, expected_version=expected_version + 1
        ),
    )
    job_id = desk.capture()
    if when == "before the worker":
        change(desk)
    else:
        start = shop_login_jobs.ShopLogins.run

        def run(logins: shop_login_jobs.ShopLogins, *rest: Any) -> int:
            change(desk)
            return start(logins, *rest)

        desk.monkeypatch.setattr(shop_login_jobs.ShopLogins, "run", run)

    desk.supervise()

    assert desk.ended(job_id) == ("refused", "operator_changed")
    assert desk.logins() == [] and captures() == [] and unfinished() == []


@pytest.mark.parametrize(
    "shop",
    [
        "http://shop.example.invalid/merchant",
        "https://user@shop.example.invalid/merchant",
        "https://shop.example.invalid/merchant?next=1",
        "https://shop.example.invalid/merchant#part",
        None,
    ],
)
def test_a_target_that_the_command_line_refuses_is_refused_here_too(
    desk: Desk, shop: str | None
) -> None:
    if shop is None:
        desk.monkeypatch.setenv("TASKBOT_REKAP_API_ORIGIN", "")
    else:
        desk.sql("UPDATE taskbot_app.runtime_setting SET url_application = %s", shop)
    job_id = desk.capture()

    desk.supervise()

    assert desk.ended(job_id) == ("refused", "target_refused")
    assert desk.logins() == [] and captures() == [] and unfinished() == []


def test_a_program_that_uses_the_operator_keeps_the_capture_out(desk: Desk) -> None:
    job_id = desk.capture()

    with closing(QuotaJournal(recovery_directory(), desk.destination(), OPERATOR)):
        desk.supervise()

    assert desk.ended(job_id) == ("refused", "operator_busy")
    assert desk.logins() == []


def test_an_export_and_a_capture_in_one_worker_do_their_own_work(desk: Desk) -> None:
    with desk.working():
        export = desk.end(desk.ask("export-1"))
        capture = desk.end(desk.capture(search=NUMBER))
        again = desk.end(desk.ask("export-2"))

    assert [job.result_code for job in (export, capture, again)] == [
        "exported",
        "completed",
        "exported",
    ]
    first, second, third = desk.logins()
    assert (second["kind"], second["search"]) == ("capture", NUMBER)
    assert "kind" not in first and "kind" not in third
    assert len(captures()) == 1 and len(exports()) == 1


# --- Switches, time and what a crash left ------------------------------------------------


@pytest.mark.parametrize(
    "changed",
    [{rekap_capture_job.SWITCH: "0"}, {rekap_capture_job.SWITCH: ""}, {VARIABLE: ""}],
)
def test_a_worker_with_a_switch_off_captures_nothing_but_still_cleans_up(
    desk: Desk, changed: Mapping[str, str], capfd: pytest.CaptureFixture[str]
) -> None:
    jobs = place() / "rekap-capture-jobs"
    with CaptureFiles.local().draft(UUID(int=7)) as draft:
        (draft.folder / "temporary").mkdir()
        (draft.folder / "temporary" / "cache").write_text(SECRET)
        shutil.copytree(draft.folder, jobs / "copy")
    (jobs / "copy").rename(jobs / str(UUID(int=7)))
    # Another program may use the ID of something as a name too.
    foreign = jobs / str(UUID(int=8))
    foreign.mkdir()
    (foreign / "result.json").write_text("{}")
    job_id = desk.capture()
    for name, value in changed.items():
        desk.monkeypatch.setenv(name, value)
    heard: list[bool] = []
    receiving = SearchNumbers.receiving

    def listening(numbers: SearchNumbers, address: str) -> AbstractContextManager[None]:
        heard.append(True)
        return receiving(numbers, address)

    desk.monkeypatch.setattr(SearchNumbers, "receiving", listening)

    desk.supervise()

    assert desk.ended(job_id) == ("refused", "capability_disabled")
    assert desk.logins() == [] and unfinished() == [foreign]
    assert [path.name for path in foreign.iterdir()] == ["result.json"]
    assert heard == []  # So the API refuses a search instead of losing it.


def test_a_taskbot_folder_that_is_a_link_gets_no_capture(
    desk: Desk, capfd: pytest.CaptureFixture[str]
) -> None:
    at = place()
    at.mkdir(parents=True, exist_ok=True)
    behind = desk.folder / "behind"
    at.rename(behind)
    _winapi.CreateJunction(str(behind), str(at))
    job_id = desk.capture()

    desk.supervise()

    assert desk.ended(job_id) == ("failed", "files_unavailable")
    assert desk.logins() == []
    said = capfd.readouterr().err
    assert "unfinished Rekap captures were not deleted" in said
    assert str(desk.folder) not in said


def test_a_worker_that_starts_too_late_does_not_sign_in(desk: Desk) -> None:
    job_id = desk.capture()
    desk.sql(
        "UPDATE taskbot_app.maintenance_job SET queued_at = now() - interval '6 minutes', "
        "expires_at = now() - interval '1 minute'"
    )

    desk.supervise()

    assert desk.ended(job_id) == ("expired", "expired")
    assert desk.logins() == []


def test_a_capture_that_cannot_be_recorded_is_not_kept(desk: Desk) -> None:
    job_id = desk.capture()
    finish = maintenance_store.finish

    def failing(cursor: Any, job: UUID, state: Any, *rest: Any) -> bool:
        return state != "succeeded" and finish(cursor, job, state, *rest)

    desk.monkeypatch.setattr(maintenance_store, "finish", failing)
    desk.supervise(turns=4)

    assert desk.ended(job_id) == ("failed", "internal_error")
    assert len(desk.logins()) == 1
    assert captures() == [] and unfinished() == []
