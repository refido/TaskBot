"""Private, per-destination crash journal. Each operator has one active writer.

`DatabaseReportSyncer` in `report_syncer.py` opens it for each account run, and the
quota recovery command reads and resolves its entries.
"""

import hashlib
import json
import os
import sqlite3
import sys
import uuid
from collections.abc import Callable
from collections.abc import Set as AbstractSet
from contextlib import closing
from pathlib import Path
from typing import Any, cast

DeliveryWriter = Callable[[str, str, dict[str, Any]], None]
REVIEW_PAYLOAD_FILTER = (
    "(json_extract(payload, '$.manual_review')=1 AND ready IN (0, 1))"
)


def recovery_directory() -> Path:
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "quota-recovery"
    state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(state) / "taskbot" / "quota-recovery"


def quota_deferrals_enabled() -> bool:
    return os.environ.get("TASKBOT_QUOTA_DEFERRED_EVENTS", "0") == "1"


def review_event_filter(db: sqlite3.Connection) -> str:
    """Identify new mode-1 checkpoints and legacy deferred events."""
    if any(row[1] == "deferred" for row in db.execute("PRAGMA table_info(events)")):
        return f"({REVIEW_PAYLOAD_FILTER} OR deferred=1)"
    return REVIEW_PAYLOAD_FILTER


def review_fence_message(operator: str) -> str:
    return f"Quota journal has no recorded outcome for review. Run `recover_quota {operator} list`."


def _make_private_directory(path: Path) -> None:
    if path.is_dir():
        return
    _make_private_directory(path.parent)
    path.mkdir(mode=0o700, exist_ok=True)
    if sys.platform != "win32" and os.name == "posix":
        # Make the new directory entry durable on first use, before any sale.
        parent_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)


LEASE_FILE = "owner.sqlite3"
JOURNAL_UNAVAILABLE = "Quota journal is locked or unavailable for this operator"


def _journal_folder(directory: Path, destination: tuple[object, ...]) -> Path:
    key = hashlib.sha256(json.dumps(destination).encode()).hexdigest()
    return directory / key


def _event_state(db: sqlite3.Connection, event_id: str) -> int | None:
    row = db.execute("SELECT ready FROM events WHERE id=?", (event_id,)).fetchone()
    return int(row[0]) if row else None


def read_event_state(
    directory: Path, destination: tuple[object, ...], event_id: str
) -> int | None:
    """Inspect committed state without the writer lease or creating a journal."""
    path = _journal_folder(directory, destination) / "pending.sqlite3"
    try:
        path.stat()
    except FileNotFoundError:
        return None
    with closing(
        sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=0)
    ) as db:
        return _event_state(db, event_id)


class QuotaJournal:
    def __init__(
        self,
        directory: Path,
        destination: tuple[object, ...],
        operator_id: str,
        *,
        allow_deferrals: bool = False,
    ) -> None:
        folder = _journal_folder(directory, destination)
        _make_private_directory(folder)
        # Rekap settlement keeps its store beside the journal, under this lease.
        self.folder = folder
        self.operator_id = operator_id
        self.active_id: str | None = None
        self.allow_deferrals = allow_deferrals
        self.recovery_job_id: str | None = None
        self._run_deferrals: set[str] = set()
        # SQLite's OS lock is released even if the owning process is killed.
        self._lease = sqlite3.connect(folder / LEASE_FILE, timeout=0)
        try:
            self._lease.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError as exc:
            self._lease.close()
            raise RuntimeError(JOURNAL_UNAVAILABLE) from exc
        try:
            self._db = sqlite3.connect(folder / "pending.sqlite3")
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA synchronous=EXTRA")
            self._db.execute("PRAGMA secure_delete=ON")
            with self._db:
                self._db.execute("""
                    CREATE TABLE IF NOT EXISTS events (
                        sequence INTEGER PRIMARY KEY, id TEXT NOT NULL UNIQUE,
                        ready INTEGER NOT NULL CHECK (ready IN (0, 1, 2)),
                        source TEXT NOT NULL, payload TEXT NOT NULL
                    )
                """)
                self._has_deferral_column = any(
                    row["name"] == "deferred"
                    for row in self._db.execute("PRAGMA table_info(events)")
                )
                if allow_deferrals:
                    self._migrate_deferrals()
                elif not self._has_deferral_column:
                    self._db.execute(
                        "CREATE UNIQUE INDEX IF NOT EXISTS one_open_item ON events(ready) WHERE ready=0"
                    )
        except BaseException:
            self.close()
            raise

    def _migrate_deferrals(self) -> None:
        # Explicit BEGIN keeps the column and index replacement atomic. The
        # journal already holds the destination's exclusive writer lease.
        self._db.execute("BEGIN")
        if not self._has_deferral_column:
            self._db.execute(
                "ALTER TABLE events ADD COLUMN deferred INTEGER NOT NULL DEFAULT 0 "
                "CHECK (deferred IN (0, 1))"
            )
        self._db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS one_active_checkpoint "
            "ON events(ready) WHERE ready=0 AND deferred=0"
        )
        self._db.execute("DROP INDEX IF EXISTS one_open_item")
        self._has_deferral_column = True

    def close(self) -> None:
        try:
            if db := getattr(self, "_db", None):
                db.close()
        finally:
            self._lease.close()

    def begin(
        self, nik: str, started_at: str, source: str, *, api_run_id: str | None = None
    ) -> None:
        if self.allow_deferrals and self.active_id is not None:
            raise RuntimeError("An active quota checkpoint must be finished first")
        self._require_between_customers()
        if (
            self.allow_deferrals
            and self._db.execute(
                "SELECT 1 FROM events WHERE deferred=1 AND json_extract(payload, '$.nik')=?",
                (nik,),
            ).fetchone()
        ):
            raise RuntimeError("This customer already has a deferred quota event")
        event_id = str(uuid.uuid4())
        payload: dict[str, Any] = {
            "nik": nik,
            "operator_id": self.operator_id,
            "started_at": started_at,
        }
        if self.allow_deferrals:
            payload["manual_review"] = True
            if api_run_id is not None:
                payload["api_run_id"] = api_run_id
        with self._db:
            self._db.execute(
                "INSERT INTO events(id, ready, source, payload) VALUES (?, 0, ?, ?)",
                (event_id, source, json.dumps(payload)),
            )
        self.active_id = event_id

    def unresolved_event_id(self) -> str | None:
        row = self._db.execute(
            "SELECT id FROM events WHERE ready=0 ORDER BY sequence LIMIT 1"
        ).fetchone()
        return str(row["id"]) if row else None

    def unresolved_event_ids(self) -> set[str]:
        return {
            row["id"] for row in self._db.execute("SELECT id FROM events WHERE ready=0")
        }

    def deferred_event_ids(self) -> tuple[str, ...]:
        """List deferred event IDs in journal order, including pending delivery."""
        if not self._has_deferral_column:
            return ()
        return tuple(
            row["id"]
            for row in self._db.execute(
                "SELECT id FROM events WHERE deferred=1 ORDER BY sequence"
            )
        )

    def review_event_ids(self) -> tuple[str, ...]:
        return tuple(
            row["id"]
            for row in self._db.execute(
                f"SELECT id FROM events WHERE {review_event_filter(self._db)} ORDER BY sequence"
            )
        )

    def has_undelivered(self) -> bool:
        """Whether a recorded outcome still waits for its database write."""
        return (
            self._db.execute(
                "SELECT 1 FROM events WHERE ready IN (1, 2) LIMIT 1"
            ).fetchone()
            is not None
        )

    def require_resolved(self) -> None:
        if event_id := self.unresolved_event_id() or next(
            iter(self.deferred_event_ids()), None
        ):
            raise RuntimeError(
                f"Quota event {event_id} has no recorded outcome. "
                "Check the shop receipt and use the quota recovery command."
            )

    def require_exact_holds(
        self, deferred: AbstractSet[str], awaiting: str | None = None
    ) -> None:
        """Fail closed unless the open events are exactly the documented holds.

        `deferred` must still be open and flagged as deferred. `awaiting` is an
        unconfirmed attempt the caller documented but has not deferred yet.
        """
        if not self.allow_deferrals:
            raise RuntimeError("Quota deferral is disabled")
        if pending := self._db.execute(
            "SELECT id FROM events WHERE deferred=1 AND ready<>0 "
            "ORDER BY sequence LIMIT 1"
        ).fetchone():
            raise RuntimeError(
                f"Deferred quota event {pending['id']} has an outcome pending delivery. "
                "Retry its resolution with the same outcome before continuing."
            )
        expected = set(deferred) | ({awaiting} if awaiting is not None else set())
        if self.unresolved_event_ids() == expected and set(
            self.deferred_event_ids()
        ) == set(deferred):
            return
        for row in self._db.execute(
            "SELECT id, deferred FROM events WHERE ready=0 ORDER BY sequence"
        ):
            event_id = row["id"]
            if event_id not in expected or bool(row["deferred"]) != (
                event_id in deferred
            ):
                raise RuntimeError(
                    f"Quota event {event_id} has no recorded outcome. "
                    "Check the shop receipt and use the quota recovery command."
                )
        raise RuntimeError("The journal is missing expected quota holds")

    def _require_between_customers(self) -> None:
        if self.allow_deferrals:
            self.require_exact_holds(self._run_deferrals)
            return
        self.require_resolved()

    def defer(self, event_id: str) -> None:
        """Durably hold the current unresolved checkpoint before releasing it."""
        if not self.allow_deferrals:
            raise RuntimeError("Quota deferral is disabled")
        if event_id != self.active_id:
            raise ValueError("Only the active quota checkpoint can be deferred")
        with self._db:
            changed = self._db.execute(
                "UPDATE events SET deferred=1 WHERE id=? AND ready=0", (event_id,)
            )
            if changed.rowcount != 1:
                raise ValueError("Only an unresolved quota event can be deferred")
        self._run_deferrals.add(event_id)
        self.active_id = None

    def defer_stopped(self, event_id: str) -> None:
        """Hold the open event that a stopped run left undeferred, for its settlement."""
        if not self.allow_deferrals:
            raise RuntimeError("Quota deferral is disabled")
        if self.active_id is not None:
            raise RuntimeError("A running sale defers its own event")
        with self._db:
            changed = self._db.execute(
                "UPDATE events SET deferred=1 WHERE id=? AND ready=0", (event_id,)
            )
            if changed.rowcount != 1:
                raise ValueError("Only an unresolved quota event can be deferred")

    def confirm(
        self, nik: str, finished_at: str, name: str, customer_type: str
    ) -> None:
        with self._db:
            payload = self.open_item(self.active_id)
            if payload["nik"] != nik:
                raise ValueError(
                    "Shop confirmation does not match the open quota event"
                )
            payload.update(
                status="completed",
                finished_at=finished_at,
                nama_pengguna=name,
                jenis_pengguna=customer_type,
            )
            self._db.execute(
                "UPDATE events SET ready=2, payload=? WHERE id=?",
                (json.dumps(payload), self.active_id),
            )

    def stage(self, payload: dict[str, Any], source: str) -> None:
        if payload["operator_id"] != self.operator_id:
            raise ValueError("Terminal row belongs to a different operator")
        with self._db:
            if self.active_id is None:
                self._require_between_customers()
                self._db.execute(
                    "INSERT INTO events(id, ready, source, payload) VALUES (?, 1, ?, ?)",
                    (str(uuid.uuid4()), source, json.dumps(payload)),
                )
            else:
                original = self._db.execute(
                    "SELECT ready, payload FROM events WHERE id=?", (self.active_id,)
                ).fetchone()
                if original is None:
                    raise ValueError("Missing open quota event")
                checkpoint = json.loads(original["payload"])
                if checkpoint["nik"] != payload["nik"]:
                    raise ValueError("Terminal row does not match the open quota event")
                if original["ready"] == 2 and payload["status"] != "completed":
                    raise ValueError("A confirmed quota event must stay completed")
                if "started_at" in checkpoint:
                    payload = {**payload, "started_at": checkpoint["started_at"]}
                # Keep the full terminal row's timestamp identical to the public
                # report. The earlier confirmation covers a crash before this point.
                self._db.execute(
                    "UPDATE events SET ready=1, payload=? WHERE id=?",
                    (json.dumps(payload), self.active_id),
                )
        self.active_id = None

    def open_item(self, event_id: str | None) -> dict[str, Any]:
        row = self._db.execute(
            "SELECT payload FROM events WHERE ready=0 AND id=?", (event_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Unknown or already resolved quota event")
        return cast(dict[str, Any], json.loads(row["payload"]))

    def deferred_item(self, event_id: str) -> tuple[int, dict[str, Any]]:
        """Load one deferral, including a recorded outcome pending delivery."""
        if not self.allow_deferrals:
            raise RuntimeError("Quota deferral is disabled")
        row = self._db.execute(
            "SELECT ready, payload FROM events WHERE deferred=1 AND id=?", (event_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Unknown or already delivered deferred quota event")
        return int(row["ready"]), json.loads(row["payload"])

    def finish_without_quota(self, nik: str) -> None:
        if self.active_id is not None:
            with self._db:
                if self.open_item(self.active_id)["nik"] != nik:
                    raise ValueError("Terminal row does not match the open quota event")
                self._db.execute(
                    "DELETE FROM events WHERE id=? AND ready=0", (self.active_id,)
                )
            self.active_id = None

    def reconcile(self, event_id: str, *, confirmed_at: str | None) -> None:
        with self._db:
            payload = self.open_item(event_id)
            if self.recovery_job_id is not None:
                # Keep the decision after the event disappears, without its customer data.
                self._db.execute(
                    "CREATE TABLE IF NOT EXISTS recovery_audit (job_id TEXT PRIMARY KEY, event_id TEXT UNIQUE, receipt_time TEXT, decided_at TEXT DEFAULT CURRENT_TIMESTAMP)"
                )
                self._db.execute(
                    "INSERT INTO recovery_audit (job_id,event_id,receipt_time) VALUES (?,?,?)",
                    (self.recovery_job_id, event_id, confirmed_at),
                )
            if confirmed_at is None:
                self._db.execute(
                    "DELETE FROM events WHERE id=? AND ready=0", (event_id,)
                )
            else:
                payload.update(finished_at=confirmed_at, status="completed")
                if event_id in self.review_event_ids():
                    payload["manual_confirmation"] = True
                self._db.execute(
                    "UPDATE events SET ready=1, payload=? WHERE id=?",
                    (json.dumps(payload), event_id),
                )
                # A recorded sale stays a hold of this run until it is delivered.
                return
        self._run_deferrals.discard(event_id)

    def entries(self) -> sqlite3.Cursor:
        return self._db.execute(
            "SELECT id, ready, source, payload FROM events ORDER BY sequence"
        )

    def event_state(self, event_id: str) -> int | None:
        return _event_state(self._db, event_id)

    def event_source(self, event_id: str) -> str:
        return str(
            self._db.execute(
                "SELECT source FROM events WHERE id=?", (event_id,)
            ).fetchone()[0]
        )

    def _deliver_row(self, row: sqlite3.Row, deliver: DeliveryWriter) -> None:
        deliver(row["id"], row["source"], json.loads(row["payload"]))
        # deliver returns only after PostgreSQL commits the receipt and quota.
        with self._db:
            self._db.execute("DELETE FROM events WHERE id=?", (row["id"],))
        self._run_deferrals.discard(row["id"])

    def deliver_deferred(self, event_id: str, deliver: DeliveryWriter) -> None:
        if not self.allow_deferrals:
            raise RuntimeError("Quota deferral is disabled")
        row = self._db.execute(
            "SELECT id, source, payload FROM events WHERE id=? AND deferred=1 AND ready=1",
            (event_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Deferred quota event has no outcome to deliver")
        self._deliver_row(row, deliver)

    def deliver_review_confirmation(
        self, event_id: str, deliver: DeliveryWriter
    ) -> None:
        row = self._db.execute(
            "SELECT id, source, payload FROM events WHERE id=? AND ready=1 "
            "AND json_extract(payload, '$.manual_confirmation')=1",
            (event_id,),
        ).fetchone()
        if row is None:
            raise ValueError("The requested review confirmation is unavailable")
        self._deliver_row(row, deliver)

    def drain(self, deliver: DeliveryWriter) -> int:
        delivered = 0
        while row := self._db.execute(
            "SELECT id, source, payload FROM events WHERE ready IN (1, 2) ORDER BY sequence LIMIT 1"
        ).fetchone():
            self._deliver_row(row, deliver)
            delivered += 1
        return delivered
