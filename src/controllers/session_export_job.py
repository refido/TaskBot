"""Export an operator's shop session for the owner (parity P10, DEC-061, DEC-064).

The CLI's own exporter (`export_account_session`) signs in to the shop with a new browser
profile and stores the session's cookies and storage. Here the owner starts it from the API
for one registered operator, after a confirmation with the passphrase (`owner_action`):

- The API checks and queues the request, and lists or deletes the exports. It never opens
  one: an answer has the name, the fixed file names and five counts.
- The worker (`handlers`) keeps every other login of the operator away, starts one process
  for the login and publishes the export only when all of it worked. A failure, a stop or a
  crash deletes what was written. Nothing is ever tried again.
- That process (`execute`) checks once more that the operator, the credentials and the shop
  are the ones that the owner confirmed. It writes no log and no output, because the
  exporter's messages name cookies and addresses. It only answers with an exit code.

The files are private and stay for 24 hours at most (`session_export_files`).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from contextlib import AbstractContextManager, suppress
from datetime import UTC, datetime, timedelta
from functools import partial

from src.controllers import maintenance_jobs, private_files, shop_login_jobs
from src.controllers.context import ControllerContext
from src.controllers.errors import ConflictError, NotFoundError, UnavailableError
from src.controllers.maintenance_jobs import Ended, Finish, Handler, Refused
from src.controllers.owner_action import Confirmation, OwnerActions, Target
from src.controllers.private_files import PrivateFilesError
from src.controllers.session_export_files import (
    ExportFilesError,
    ExportInUseError,
    SessionExport,
    SessionExports,
    export_name,
)
from src.controllers.shop_login_jobs import (
    ShopLogins,
    check_ready,
    read_login,
    require_confirmed,
)
from src.database.app_store.connection import AppDatabase
from src.database.app_store.maintenance_store import Client, Job, Kind
from src.shared.credential_cipher import CredentialCipher

SWITCH = "TASKBOT_API_SESSION_EXPORT"
KIND: Kind = "session_export"
# The owner confirms a login for now. A worker that starts later must not make it.
LIFETIME = timedelta(minutes=5)
LONGEST_SECONDS = 600.0
PURGE_SECONDS = 300.0

# How the login's process says why it did not succeed. It has no other way to say anything.
_NOTHING_STARTED = shop_login_jobs.NOTHING_STARTED
_BROWSER_MISSING, _FAILED, _FILES = 21, 22, 23
_FAILURES = {
    _BROWSER_MISSING: "browser_missing",
    _FAILED: "export_failed",
    _FILES: "files_unavailable",
}
EXPORTED = "exported"


# --- API side ----------------------------------------------------------------------------


def request_export(
    context: ControllerContext,
    owner: OwnerActions,
    operator_id: str,
    confirmation: Confirmation,
    *,
    key: str,
    client: Client,
) -> tuple[Job, bool]:
    return owner.submit(
        context,
        Target("session_export", operator_id),
        confirmation,
        key=key,
        client=client,
        lifetime=LIFETIME,
        check=partial(check_ready, operator_id),
    )


def read_job(context: ControllerContext, job_id: uuid.UUID) -> Job:
    return maintenance_jobs.read_job(context, job_id, (KIND,))


def job_export_name(job: Job) -> str | None:
    """The export that a job made. It may be deleted already."""
    if job.state != "succeeded" or job.started_at is None or job.operator_id is None:
        return None
    return export_name(job.operator_id, job.started_at)


def list_exports() -> list[SessionExport]:
    try:
        return SessionExports.local().listed(datetime.now(UTC))
    except ExportFilesError as exc:
        raise _unavailable(exc) from None


def delete_export(name: str) -> None:
    try:
        deleted = SessionExports.local().delete(name, datetime.now(UTC))
    except ExportInUseError as exc:
        raise ConflictError(
            f"{exc} Close it and try again.", code="session_export_in_use"
        ) from None
    except ExportFilesError as exc:
        raise _unavailable(exc) from None
    if not deleted:
        raise NotFoundError(
            "No session export has this name.", code="session_export_not_found"
        )


def _unavailable(exc: ExportFilesError) -> UnavailableError:
    return UnavailableError(str(exc), code="session_exports_unavailable")


# --- Worker side -------------------------------------------------------------------------


def handlers(
    database: AppDatabase, logins: ShopLogins, *, enabled: bool
) -> Mapping[Kind, Handler | None]:
    """The worker's handler for `MaintenanceTurn`; with the switch off it refuses."""
    return {KIND: partial(_export, database, logins) if enabled else None}


def _export(
    database: AppDatabase, logins: ShopLogins, job: Job, finish: Finish
) -> None:
    operator_id, started_at = Target.of(job).operator_id, _started(job)
    exports = SessionExports.local()
    with logins.operator_alone(job, partial(require_confirmed, job)):
        try:
            exports.purge(datetime.now(UTC))
            with exports.draft(operator_id, started_at) as draft:
                code = logins.run(job, LONGEST_SECONDS)
                if code in _NOTHING_STARTED:
                    raise Refused(_NOTHING_STARTED[code])
                if code != 0:
                    raise Ended("failed", _FAILURES.get(code, "export_failed"))
                with database.transaction() as cursor:
                    finish(cursor, EXPORTED, {})
                    draft.publish()
        except ExportFilesError:
            raise Ended("failed", _FAILURES[_FILES]) from None


def _started(job: Job) -> datetime:
    if job.started_at is None:
        raise ValueError("The job did not start.")
    return job.started_at


def discard(jobs: list[Job]) -> None:
    """Delete what the interrupted jobs of a dead worker left behind."""
    for job in jobs:
        if job.kind == KIND:
            with suppress(ExportFilesError):
                SessionExports.local().discard(
                    Target.of(job).operator_id, _started(job)
                )


def purging() -> AbstractContextManager[None]:
    """Purge now, and again and again beside the runs. The switch does not matter."""
    return private_files.repeating("session-export-purge", purge, PURGE_SECONDS)


def purge(known: str = "") -> str:
    """Delete the exports that may not stay; says once why some are still there."""
    return private_files.purged(
        "session exports",
        lambda: SessionExports.local().purge(datetime.now(UTC)),
        known,
    )


# --- The login's own process -------------------------------------------------------------


def execute(database: AppDatabase, cipher: CredentialCipher, job_id: uuid.UUID) -> int:
    """Make one export in this process, which does nothing else. Returns its exit code."""
    from src.infrastructure.sessions.export_service import export_account_session
    from src.shared.logging_utils import logger

    logger.remove()
    try:
        login = read_login(database, cipher, job_id, KIND)
        operator_id, started_at = login.operator_id, _started(login.job)
        exports = SessionExports.local()
        folder = exports.folder(operator_id, started_at)
        with private_files.temporary_files(folder):
            made = export_account_session(login.config(), folder)
        summary = json.loads((made.artifact_dir / "session_summary.json").read_bytes())
        exports.record(
            operator_id,
            started_at,
            {
                "cookie_count": made.cookie_count,
                "xhr_count": made.xhr_count,
                "local_storage_items": summary["local_storage_item_count"],
                "session_storage_items": summary["session_storage_item_count"],
                "storage_origins": summary["storage_state_origin_count"],
            },
        )
    except Refused as exc:
        return next(code for code, name in _NOTHING_STARTED.items() if name == exc.code)
    except PrivateFilesError:
        return _FILES
    except Exception as exc:  # noqa: BLE001 - the text may name the session.
        missing = "Executable doesn't exist" in str(exc)
        return _BROWSER_MISSING if missing else _FAILED
    return 0
