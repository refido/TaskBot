"""Private receipt recording at sale confirmation (P2, ``TASKBOT_REKAP_RECEIPT_CAPTURE``).

When a sale is confirmed, the shop shows its receipt on the sale receipt route
with only a ``transactionId`` query key (F651). The customer history shows the
same receipt on the transaction-detail route with ``receipt=true`` as well
(F535, F538); both are accepted.
Before the customer loop presses KEMBALI KE HALAMAN UTAMA, the recorder reads
the page's current URL (a cached Playwright property: no request, click or
wait) and keeps the receipt's transaction UUID in memory with the current
quota-journal event and the attempt time. The settlement engine (P1) later
joins it to the Rekap detail transaction with :func:`link`.

The receipt UUID is private. It lives only in :class:`ReceiptRecorder` for the
lifetime of the account run and is never logged, written, returned by an API
or included in a ``repr``. Every other surface sees only the allow-listed
reason codes in :data:`Reason`. The detail receipt number
(``transactionIdUnique``) has a different role and is never accepted as, or
compared with, the receipt UUID.

Recording is passive: any failure is contained and leaves the receipt absent,
which settlement treats as missing corroboration, never as a sale or no sale.
"""

from collections import Counter
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from os import getenv
from typing import Literal, Protocol
from urllib.parse import parse_qsl, urlsplit
from uuid import UUID

from src.business_workflow.operator_run.rekap_matching import WIB, RekapError
from src.business_workflow.operator_run.rekap_reader import shop_origin
from src.shared.transaction_outcome import SALE_RECEIPT_PATH, TransactionOutcome
from src.web_automation.pages.rekap_navigation import DETAIL
from src.web_automation.pages.sales_check_page import CONFIRMATION_EVIDENCE

__all__ = [
    "MAX_CAPTURES",
    "MAX_SEEN_RECEIPTS",
    "SWITCH",
    "WIB",
    "Link",
    "ParsedReceipt",
    "Reason",
    "ReceiptCapture",
    "ReceiptPage",
    "ReceiptRecorder",
    "RekapError",
    "Route",
    "attach",
    "enabled",
    "link",
    "parse_receipt_url",
]

SWITCH = "TASKBOT_REKAP_RECEIPT_CAPTURE"
# One record per confirmed sale; a run's queue is far smaller than this.
MAX_CAPTURES = 512
# Receipt UUIDs remembered for stale detection, kept or not; also bounded.
MAX_SEEN_RECEIPTS = 1024
_DATE_KEYS = frozenset({"startDate", "endDate"})
_KNOWN_KEYS = frozenset({"receipt", "transactionId"}) | _DATE_KEYS

Route = Literal["sale", "current_day", "dated"]
Rejection = Literal[
    "not_confirmed",
    "foreign_origin",
    "not_receipt_route",
    "malformed_query",
    "duplicate_key",
    "unexpected_key",
    "incomplete_date_route",
    "invalid_transaction_id",
    "stale_receipt",
    "duplicate_event",
    "event_unavailable",
    "capture_failed",
    "capacity_exceeded",
]
Reason = Literal["captured"] | Rejection
Link = Literal["linked", "unlinked", "conflict", "absent"]


def enabled() -> bool:
    return getenv(SWITCH, "0").strip() == "1"


@dataclass(frozen=True)
class ParsedReceipt:
    transaction_id: str = field(repr=False)
    route: Route


def _canonical_uuid(value: object) -> str | None:
    """Return the lower-case hyphenated UUID, or ``None`` for any other spelling."""
    if not isinstance(value, str):
        return None
    try:
        canonical = str(UUID(value))
    except ValueError:
        return None
    return canonical if canonical == value.lower() else None


def parse_receipt_url(url: str, origin: tuple[str, str]) -> ParsedReceipt | Rejection:
    """Read the receipt UUID from the confirmation URL, failing closed on any other shape.

    The sale receipt route carries exactly one ``transactionId``. On the detail
    route both observed date shapes are accepted: without date keys (current
    day) and with both ``startDate`` and ``endDate`` (past day, F535). Their
    values are not kept.
    """
    try:
        parts = urlsplit(url)
        netloc_has_user = parts.username is not None or parts.password is not None
    except ValueError:
        return "malformed_query"
    if (parts.scheme, parts.netloc) != origin or netloc_has_user:
        return "foreign_origin"
    if parts.path not in (DETAIL, SALE_RECEIPT_PATH):
        return "not_receipt_route"
    try:
        pairs = parse_qsl(parts.query, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return "malformed_query"
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        return "duplicate_key"
    query = dict(pairs)
    if parts.path == SALE_RECEIPT_PATH:
        if "transactionId" not in query:
            return "not_receipt_route"
        if len(query) != 1:
            return "unexpected_key"
        transaction_id = _canonical_uuid(query["transactionId"])
        if transaction_id is None:
            return "invalid_transaction_id"
        return ParsedReceipt(transaction_id, "sale")
    if query.get("receipt") != "true" or "transactionId" not in query:
        return "not_receipt_route"
    if not query.keys() <= _KNOWN_KEYS:
        return "unexpected_key"
    dates = [query[key] for key in sorted(_DATE_KEYS) if key in query]
    if dates and (len(dates) != len(_DATE_KEYS) or not all(dates)):
        return "incomplete_date_route"
    transaction_id = _canonical_uuid(query["transactionId"])
    if transaction_id is None:
        return "invalid_transaction_id"
    return ParsedReceipt(transaction_id, "dated" if dates else "current_day")


@dataclass(frozen=True)
class ReceiptCapture:
    """One confirmation observed for one journal event.

    ``transaction_id`` is set only when ``reason == "captured"``. It is private:
    keep it out of logs, reports, summaries, API responses and messages.
    """

    event_id: str
    attempt_started_at: str
    observed_at: datetime
    reason: Reason
    route: Route | None = None
    transaction_id: str | None = field(default=None, repr=False)

    @property
    def captured(self) -> bool:
        return self.reason == "captured" and self.transaction_id is not None


class ReceiptPage(Protocol):
    def receipt_location(self) -> str: ...


def _event_id(value: object) -> str | None:
    return _canonical_uuid(value)


class ReceiptRecorder:
    """Keep each confirmed sale's receipt UUID in memory, keyed by journal event."""

    def __init__(self, shop_url: str, event_id: Callable[[], object]) -> None:
        self.origin = shop_origin(shop_url)
        self.event_id = event_id
        self.captures: list[ReceiptCapture] = []
        self._counts: Counter[str] = Counter()
        self._seen: set[str] = set()

    def __repr__(self) -> str:
        return f"ReceiptRecorder(records={len(self.captures)})"

    def __call__(
        self, started_at: str, outcome: TransactionOutcome, sale_page: ReceiptPage
    ) -> None:
        """Record the confirmation receipt shown now; never raises except a stop."""
        try:
            self._record(started_at, outcome, sale_page)
        except KeyboardInterrupt, SystemExit:
            raise
        except BaseException:  # noqa: BLE001 - recording never affects the sale.
            with suppress(Exception):
                self._counts["capture_failed"] += 1

    def _record(
        self, started_at: str, outcome: TransactionOutcome, sale_page: ReceiptPage
    ) -> None:
        observed_at = datetime.now(WIB)
        # The customer-update result shares the home button; only the sale's
        # positive evidence identifies a receipt (``CekPenjualan`` contract).
        if not (
            outcome.status == "completed"
            and outcome.success_confirmed
            and outcome.evidence == CONFIRMATION_EVIDENCE
        ):
            self._counts["not_confirmed"] += 1
            return
        event_id = _event_id(self.event_id())
        try:
            location: str | None = sale_page.receipt_location()
        except KeyboardInterrupt, SystemExit:
            raise
        except BaseException:  # noqa: BLE001 - an unreadable page leaves no receipt.
            location = None
        parsed: ParsedReceipt | Rejection = (
            "capture_failed"
            if location is None
            else parse_receipt_url(location, self.origin)
        )
        stale = False
        if isinstance(parsed, ParsedReceipt):
            # Remember every parsed receipt, kept or not, so that one still on
            # screen is never attributed to the next sale's event.
            stale = parsed.transaction_id in self._seen
            if len(self._seen) < MAX_SEEN_RECEIPTS:
                self._seen.add(parsed.transaction_id)
        if event_id is None:
            self._counts["event_unavailable"] += 1
            return
        if len(self.captures) >= MAX_CAPTURES:
            self._counts["capacity_exceeded"] += 1
            return
        if isinstance(parsed, str):
            self._keep(ReceiptCapture(event_id, started_at, observed_at, parsed))
            return
        if stale:
            # An earlier attempt's receipt still on screen is not this sale's.
            self._keep(
                ReceiptCapture(event_id, started_at, observed_at, "stale_receipt")
            )
            return
        self._keep(
            ReceiptCapture(
                event_id,
                started_at,
                observed_at,
                "captured",
                parsed.route,
                parsed.transaction_id,
            )
        )

    def _keep(self, capture: ReceiptCapture) -> None:
        self.captures.append(capture)
        self._counts[capture.reason] += 1

    def capture_for(self, event_id: str) -> ReceiptCapture | None:
        """Return the one record for ``event_id``; two records are a duplicate."""
        matches = [capture for capture in self.captures if capture.event_id == event_id]
        if not matches:
            return None
        if len(matches) == 1:
            return matches[0]
        first = matches[0]
        return ReceiptCapture(
            event_id, first.attempt_started_at, first.observed_at, "duplicate_event"
        )

    def counts(self) -> dict[str, int]:
        """Aggregate reason counts; safe for logs and summaries."""
        return dict(self._counts)

    def clear(self) -> None:
        """Forget every private value, for the end of the account run."""
        self.captures.clear()
        self._seen.clear()


def link(capture: ReceiptCapture | None, transaction: object) -> Link:
    """Join a capture to one Rekap detail transaction by its ``transactionId`` UUID.

    ``absent``: no usable capture. ``unlinked``: the detail has no valid
    ``transactionId``. ``conflict``: both are valid and differ. The detail's
    ``transactionIdUnique`` receipt number is never compared. Claims across
    events and runs are P1's to enforce.
    """
    if capture is None or not capture.captured:
        return "absent"
    row = transaction if isinstance(transaction, dict) else {}
    detail_id = _canonical_uuid(row.get("transactionId"))
    if detail_id is None:
        return "unlinked"
    return "linked" if detail_id == capture.transaction_id else "conflict"


def attach(processor: object, syncer: object, shop_url: str) -> ReceiptRecorder | None:
    """Install the recorder on a ``TransactionProcessor`` when the switch is on.

    ``syncer`` supplies the current quota-journal event through
    ``shadow_active_event_id`` (W2). Without it no receipt is kept. Any failure
    leaves the processor on the plain sale path.
    """
    if not enabled():
        return None
    try:
        recorder = ReceiptRecorder(
            shop_url, getattr(syncer, "shadow_active_event_id", lambda: None)
        )
        processor.rekap_receipt = recorder  # type: ignore[attr-defined]
    except KeyboardInterrupt, SystemExit:
        raise
    except BaseException:  # noqa: BLE001 - the sale path never depends on recording.
        return None
    return recorder
