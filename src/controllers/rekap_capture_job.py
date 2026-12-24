"""Start a Rekap capture for the owner (parity P11, DEC-051, DEC-061, DEC-065).

The CLI's own capture (`scripts/rekap_capture.py`) signs in to the shop, reads its report
pages for one day and stores their structure without customer data. Here the owner starts it
from the API for one registered operator, after a confirmation with the passphrase
(`owner_action`). Every guard is the CLI's: after the login only GET requests leave, only
the known pages open, and nothing is stored when the check for leaks finds something.

- The API checks and queues the request. When the owner searches a customer, it gives the
  number to the worker before the job is stored (`rekap_search_channel`), and keeps only
  that there was one.
- The worker (`handlers`) keeps every other login of the operator away, starts one process
  for the login and publishes the capture only when all of it worked. A search whose number
  is lost ends as `search_lost` before any login. Nothing is ever tried again.
- That process (`execute`) checks once more what the owner confirmed. It writes no log and
  no output. It answers with an exit code, and with known words and counts in a file of the
  job's private folder (`rekap_capture_files`).
"""

from __future__ import annotations

import re
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from src.controllers import maintenance_jobs, private_files, shop_login_jobs
from src.controllers.context import ControllerContext
from src.controllers.errors import InvalidInputError, UnavailableError
from src.controllers.maintenance_jobs import Ended, Finish, Handler, Refused
from src.controllers.owner_action import Confirmation, OwnerActions, Target
from src.controllers.private_files import PrivateFilesError
from src.controllers.rekap_capture_files import (
    MOST,
    CaptureFiles,
    CaptureResultError,
)
from src.controllers.rekap_search_channel import (
    SearchChannel,
    SearchChannelError,
    SearchNumbers,
    channel_address,
)
from src.controllers.shop_login_jobs import (
    ShopLogins,
    check_ready,
    read_login,
    require_confirmed,
)
from src.database.app_store.connection import AppDatabase, Cursor
from src.database.app_store.maintenance_store import Client, Job, Kind
from src.shared.credential_cipher import CredentialCipher

SWITCH = "TASKBOT_API_REKAP_CAPTURE"
KIND: Kind = "rekap_capture"
WIB = timezone(timedelta(hours=7))
OLDEST_DAY = timedelta(days=31)
# The owner confirms a login for now. A worker that starts later must not make it.
LIFETIME = timedelta(minutes=5)
LONGEST_SECONDS = 600.0
PURGE_SECONDS = 300.0

# How the login's process says why it did not succeed.
_NOTHING_STARTED = {
    **shop_login_jobs.NOTHING_STARTED,
    14: "target_refused",
    15: "search_lost",
}
_BROWSER_MISSING, _FAILED, _FILES, _LEAKS = 21, 22, 23, 24
_FAILURES = {
    _BROWSER_MISSING: "browser_missing",
    _FAILED: "capture_failed",
    _FILES: "files_unavailable",
    _LEAKS: "leak_refused",
}
COMPLETED, INCOMPLETE = "completed", "incomplete"
# Where Firefox's `SessionWriter` puts the addresses and titles of its open pages first.
_FIREFOX_WRITES = (
    "sessionstore-backups/recovery.jsonlz4.tmp",
    "sessionstore.jsonlz4.tmp",
)


# --- API side ----------------------------------------------------------------------------


def request_capture(
    context: ControllerContext,
    owner: OwnerActions,
    operator_id: str,
    day: date | None,
    search: str | None,
    confirmation: Confirmation,
    *,
    key: str,
    client: Client,
) -> tuple[Job, bool]:
    """Queue a capture. `search` goes to the worker's memory and nowhere else.

    A repeated request returns its job and sends no number, so it cannot change the search.
    """
    target = Target("rekap_capture", operator_id, day)

    def check(cursor: Cursor) -> Mapping[str, object]:
        _require_recent(target)
        seen = check_ready(operator_id, cursor)
        if search is not None:
            _reach_worker(context, SearchChannel.check)
        return {**seen, "search": search is not None}

    def hand_over(job: Job) -> None:
        if search is not None:
            _reach_worker(
                context, partial(SearchChannel.send, job_id=job.job_id, number=search)
            )

    return owner.submit(
        context,
        target,
        confirmation,
        key=key,
        client=client,
        lifetime=LIFETIME,
        check=check,
        details={"search": search is not None},
        before_commit=hand_over,
    )


def _require_recent(target: Target) -> None:
    today = datetime.now(WIB).date()
    if target.day is None or not today - OLDEST_DAY <= target.day <= today:
        raise InvalidInputError(
            "Choose a WIB day from 31 days ago to today.",
            code="invalid_day",
            items=[{"field": "day", "reason": "invalid_day"}],
        )


def _reach_worker(
    context: ControllerContext, ask: Callable[[SearchChannel], None]
) -> None:
    try:
        if context.recovery_journals is None:
            raise SearchChannelError
        ask(SearchChannel(channel_address(context.recovery_journals)))
    except SearchChannelError:
        raise UnavailableError(
            "No worker takes the searched customer number, so nothing was started. Start "
            "the worker with the same switch, or capture without a search.",
            code="rekap_search_unavailable",
        ) from None


def read_job(context: ControllerContext, job_id: uuid.UUID) -> Job:
    return maintenance_jobs.read_job(context, job_id, (KIND,))


def job_capture_name(job: Job) -> str | None:
    """The folder of the capture that a job made. The owner may have deleted it."""
    return _name(job) if job.state == "succeeded" else None


def _name(job: Job) -> str:
    if job.started_at is None:
        raise ValueError("The job did not start.")
    # As the command line names them. The microseconds keep the two apart.
    return job.started_at.astimezone(WIB).strftime("%Y%m%d_%H%M%S_%f")


# --- Worker side -------------------------------------------------------------------------


def handlers(
    database: AppDatabase, logins: ShopLogins, numbers: SearchNumbers, *, enabled: bool
) -> Mapping[Kind, Handler | None]:
    """The worker's handler for `MaintenanceTurn`; with the switch off it refuses."""
    return {KIND: partial(_capture, database, logins, numbers) if enabled else None}


def _capture(
    database: AppDatabase,
    logins: ShopLogins,
    numbers: SearchNumbers,
    job: Job,
    finish: Finish,
) -> None:
    # Taken first, so the number never outlives the only turn of its job.
    number = numbers.take(job.job_id)
    if job.request["search"] and number is None:
        raise Refused("search_lost")
    with logins.operator_alone(job, partial(require_confirmed, job)):
        try:
            with CaptureFiles.local().draft(job.job_id) as draft:
                code = logins.run(job, LONGEST_SECONDS, number)
                if code in _NOTHING_STARTED:
                    raise Refused(_NOTHING_STARTED[code])
                if code not in (0, _LEAKS):
                    raise Ended("failed", _FAILURES.get(code, _FAILURES[_FAILED]))
                result = draft.result(
                    leaked=code == _LEAKS, searched=job.request["search"]
                )
                if code == _LEAKS:
                    raise Ended("failed", _FAILURES[code], result)
                whole = not result["counts"]["incomplete"]
                with database.transaction() as cursor:
                    finish(cursor, COMPLETED if whole else INCOMPLETE, result)
                    draft.publish(_name(job))
        except CaptureResultError:
            raise Ended("failed", _FAILURES[_FAILED]) from None
        except PrivateFilesError:
            raise Ended("failed", _FAILURES[_FILES]) from None


def purging() -> AbstractContextManager[None]:
    """Delete now, and again and again, what a crash left. The switch does not matter."""
    return private_files.repeating("rekap-capture-purge", purge, PURGE_SECONDS)


def purge(known: str = "") -> str:
    return private_files.purged(
        "unfinished Rekap captures", CaptureFiles.local().sweep, known
    )


# --- The login's own process -------------------------------------------------------------


def execute(database: AppDatabase, cipher: CredentialCipher, job_id: uuid.UUID) -> int:
    """Make one capture in this process, which does nothing else. Returns its exit code."""
    from scripts.rekap_capture import capture_operator, shop_target_allowed
    from src.business_workflow.operator_run.rekap_matching import RekapError
    from src.business_workflow.operator_run.rekap_reader import configured_api_origin
    from src.shared.logging_utils import logger

    logger.remove()
    try:
        login = read_login(database, cipher, job_id, KIND)
        number = _given_number(login.job)
        try:
            _, api_netloc = configured_api_origin()
        except RekapError:
            raise Refused("target_refused") from None
        if not shop_target_allowed(login.settings.url_application):
            raise Refused("target_refused")
        files = CaptureFiles.local()
        folder = files.folder(job_id)
        with private_files.temporary_files(folder) as temporary:
            capture = capture_operator(
                login.config(),
                Target.of(login.job).day,
                search=None if number is None else unwritten(number, temporary),
                api_host=urlsplit(f"https://{api_netloc}").hostname,
            )
        hits = capture.publish(folder / "capture")
        searched = capture.measurements.get("search")
        files.record(
            job_id,
            {
                "counts": {
                    "click_failure_detail": None,
                    **capture.summary(),
                    "search_rows": searched["result_rows"]
                    if isinstance(searched, dict)
                    else None,
                },
                # Only that there is one matters, so a huge count is no reason to fail.
                "leak_hits": {
                    name: min(count, MOST) for name, count in hits.items() if count
                },
            },
        )
        return _LEAKS if any(hits.values()) else 0
    except Refused as exc:
        return next(code for code, name in _NOTHING_STARTED.items() if name == exc.code)
    except CaptureResultError:
        return _FAILED
    except PrivateFilesError:
        return _FILES
    except Exception as exc:  # noqa: BLE001 - the text may name a customer.
        missing = "Executable doesn't exist" in str(exc)
        return _BROWSER_MISSING if missing else _FAILED


def _given_number(job: Job) -> str | None:
    """The number that the worker wrote to this process's standard input."""
    if not job.request["search"]:
        return None
    given = sys.stdin.buffer.read(17).decode("ascii", errors="replace")
    if re.fullmatch(r"[0-9]{16}", given) is None:
        raise Refused("search_lost")
    return given


def unwritten(number: str, temporary: Path) -> Callable[[], str]:
    """Give the number to the shop's page once Firefox can no longer write the page down.

    The shop may show the number in the address or the title of its page. Firefox stores
    both, every 15 seconds and when it closes, and has no setting against it. It writes them
    to one of two new files first. A folder with the name of such a file is in its way, so
    nothing is written. Without them the capture ends before the number is typed.
    """

    def search() -> str:
        profiles = list(temporary.glob("playwright_firefox*"))
        if len(profiles) != 1:
            raise ValueError("The capture needs one browser of its own.")
        for name in _FIREFOX_WRITES:
            _put_in_the_way(profiles[0] / name)
        return number

    return search


def _put_in_the_way(path: Path) -> None:
    deadline = time.monotonic() + 5.0
    while True:
        try:
            return path.mkdir(parents=True)
        except OSError:  # Firefox writes this file right now.
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)
