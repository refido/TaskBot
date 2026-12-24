"""Per-run Rekap evidence kept separate from sales and report persistence."""

import json
from bisect import insort
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from os import getenv
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING, Any, Literal, get_args
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from playwright.sync_api import Frame, Page, Request, Response

from src.business_workflow.operator_run.rekap_history import log_pre_click
from src.business_workflow.operator_run.rekap_in_run import (
    RunSettlement,
    SettlementResult,
)
from src.business_workflow.operator_run.rekap_matching import WIB, Attempt, RekapError
from src.business_workflow.operator_run.rekap_reader import (
    ABORT_BRANCHES,
    DOCUMENT_KINDS,
    FAILED_STEPS,
    FAILURE_CLASS_NAMES,
    FAILURE_CLASSES,
    GOTO_ERRORS,
    GUARD_REQUEST_NAMES,
    GUARD_REQUESTS,
    NAVIGATION_CLASSES,
    NAVIGATION_PHASES,
    NAVIGATION_STOPS,
    READER_FAILURES,
    REFUSED_NAVIGATION_SOURCES,
    REQUEST_SOURCES,
    STATUS_CLASSES,
    AbortBranch,
    BrowserReader,
    DocumentKind,
    FailureClass,
    GotoError,
    GuardRequest,
    NavigationStop,
    RequestSource,
    StatusClass,
    failure_class,
    shop_origins,
)
from src.business_workflow.operator_run.rekap_receipt import ReceiptRecorder
from src.business_workflow.operator_run.rekap_shadow import Comparison, Settings
from src.shared.rekap_policy import PolicyStatus, write_run_policy
from src.shared.rekap_shadow_summary import REASON_CODES
from src.shared.transaction_outcome import (
    DASHBOARD_UNUSABLE,
    SALE_UNCONFIRMED,
    STOPPED_BY_OWNER,
)
from src.web_automation.browser_session.session_state import SessionExpiredError
from src.web_automation.page_observation.interaction_diagnostics import (
    interaction_debug_enabled,
)
from src.web_automation.pages.rekap_navigation import DETAIL

if TYPE_CHECKING:
    from src.web_automation.pages.sales_page import CustomerInformation

REVIEW_SETTLE_MS = 100


def _refused_navigation_facts(
    category: object, source: object, phase: object, allowed_sources: frozenset[str]
) -> tuple[str | None, str | None, str | None]:
    if (
        isinstance(category, str)
        and category in NAVIGATION_CLASSES
        and isinstance(source, str)
        and source in allowed_sources
        and isinstance(phase, str)
        and phase in NAVIGATION_PHASES
    ):
        return category, source, phase
    return None, None, None


@dataclass(frozen=True)
class PreClick:
    event_id: str | None
    started_at: str
    timestamp: datetime
    name: str
    category: str


def event_id_value(value: object) -> str | None:
    if isinstance(value, str):
        with suppress(ValueError):
            return str(UUID(value))
    return None


def boundary(value: str) -> datetime:
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        raise RekapError("attempt_boundary_unavailable") from None
    if stamp.utcoffset() is None:
        raise RekapError("attempt_boundary_unavailable")
    return stamp


def session_expired(error: BaseException) -> bool:
    cause: BaseException | None = error
    seen: set[int] = set()
    while cause is not None and id(cause) not in seen:
        if isinstance(cause, SessionExpiredError):
            return True
        seen.add(id(cause))
        cause = cause.__cause__
    return False


@contextmanager
def contained(on_failure: Callable[[], None] = lambda: None) -> Iterator[None]:
    """Keep every shadow failure out of the account run, except an interpreter stop.

    Sync Playwright runs on greenlets and an asyncio loop, so ``GreenletExit`` or
    ``asyncio.CancelledError`` can surface here. Only ``KeyboardInterrupt`` and
    ``SystemExit`` belong to the run; everything else is shadow evidence.
    """
    try:
        yield
    except KeyboardInterrupt, SystemExit:
        raise
    except BaseException:  # noqa: BLE001 - see the docstring.
        try:
            on_failure()
        except KeyboardInterrupt, SystemExit:
            raise
        except BaseException:  # noqa: BLE001, S110 - recording the failure failed too.
            pass


def start(reporter: Any, syncer: Any, logger: Any) -> ShadowRun | None:
    """Create the per-run shadow, or ``None`` if even that fails."""
    with contained():
        return ShadowRun(reporter, syncer, logger)
    return None


def record_policy(
    reporter: Any, shadow: ShadowRun | None, logger: Any, *, switched_on: bool
) -> None:
    """Leave what this run's check has in its report folder, for display (P4).

    Never raises: a run sells the same without the record, and a reader then says that
    the policy is not recorded.
    """
    run_id = getattr(reporter, "run_id", None)
    if not isinstance(run_id, str):
        return
    status: PolicyStatus = "off"
    limits: dict[str, int] | None = None
    if switched_on:
        if shadow is None:
            status = "not_started"
        elif shadow.settings is None:
            status = "invalid_limits"
        else:
            status, limits = "on", asdict(shadow.settings)

    def failed() -> None:
        logger.bind(
            event="account.rekap_policy_unrecorded", operator_id=reporter.operator_id
        ).warning("The Rekap check settings of this run could not be recorded")

    with contained(failed):
        write_run_policy(
            Path(reporter.run_dir),
            run_id=run_id,
            operator_id=reporter.operator_id,
            status=status,
            limits=limits,
        )


PRODUCTS_PATH = "/general/products/v1/products/user"
MAX_STOCK_SNAPSHOTS = 256
MAX_PENDING_STOCK = 32
# A Stop or a crash ends the run; decode at most this many bodies there.
MAX_FINISH_DECODES = 16
# Stock counts have 3 to 5 digits. Larger integers may be identifiers.
MAX_STOCK_VALUE = 10**7
MAX_STOCK_FIELDS = 32
# The page a sale opens, with a single `transactionId` query key (F651).
SALE_RECEIPT = "/merchant/app/sale/struk"
ReceiptKind = Literal["sale_struk", "detail_receipt"]
RECEIPT_KINDS: tuple[ReceiptKind, ...] = get_args(ReceiptKind)
# Puzzle attempts of a confirmed sale whose position saw no receipt route
# (F671). "unknown" holds a row whose attempt count is not a positive integer.
PuzzleBucket = Literal["1", "2", "3+", "unknown"]
PUZZLE_BUCKETS: tuple[PuzzleBucket, ...] = get_args(PuzzleBucket)


def puzzle_bucket(attempts: object) -> PuzzleBucket:
    if type(attempts) is not int or attempts < 1:
        return "unknown"
    return "3+" if attempts >= 3 else "2" if attempts == 2 else "1"


def receipt_kind(url: str, origin: tuple[str, str]) -> ReceiptKind | None:
    """Classify a main-frame document on the shop origin as a receipt.

    A sale opens ``/merchant/app/sale/struk`` with a ``transactionId`` key
    (F651). The customer history opens the detail route with ``receipt=true``
    and a ``transactionId`` (F535). Only the kind is returned, never the ID.
    """
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc) != origin:
        return None
    query = parse_qs(parsed.query, keep_blank_values=True)
    if "transactionId" not in query:
        return None
    if parsed.path == SALE_RECEIPT:
        return "sale_struk"
    if parsed.path == DETAIL and query.get("receipt") == ["true"]:
        return "detail_receipt"
    return None


@dataclass(frozen=True)
class StockResponse:
    sequence: int
    after_attempt: int
    observed_at: datetime
    response: Response


@dataclass(frozen=True)
class StockSnapshot:
    sequence: int
    after_attempt: int
    observed_at: datetime
    values: dict[str, int]


def trim[T: (StockResponse, StockSnapshot)](items: list[T], cap: int) -> int:
    """Drop items beyond ``cap`` and return how many were dropped.

    Preserve the first and newest item, then favor the newest item at each
    attempt position over extra items from that position.
    """
    dropped = 0
    while len(items) > max(cap, 2):
        seen = {items[-1].after_attempt}
        discard = 1
        for index in range(len(items) - 2, 0, -1):
            position = items[index].after_attempt
            if position in seen:
                discard = index
                break
            seen.add(position)
        items.pop(discard)
        dropped += 1
    return dropped


class PilotObserver:
    def __init__(self, page: Page, shop_url: str) -> None:
        self.page = page
        self.origin, self.api_origin = shop_origins(shop_url)
        self.position = 0
        self.active = True
        self.incomplete = False
        self.receipts: dict[int, int] = {}
        self.receipt_kinds: dict[ReceiptKind, dict[int, int]] = {
            kind: {} for kind in RECEIPT_KINDS
        }
        self.pending: dict[Request, StockResponse] = {}
        self.outcome_requests: set[Request] = set()
        self.responses: list[StockResponse] = []
        self.snapshots: list[StockSnapshot] = []
        self.dropped = 0
        self.undecodable = 0
        self.without_integers = 0
        self.large_fields: set[str] = set()
        self.sequence = 0

    def install(self) -> None:
        self.page.on("request", self._request)
        self.page.on("response", self._response)
        self.page.on("requestfinished", self._finished)
        self.page.on("requestfailed", self._request_failed)
        self.page.on("framenavigated", self._navigation)

    # These callbacks run inside Playwright's event dispatch. They read only
    # local properties and never call back into the browser (F529, DEC-057).
    def _request(self, request: Request) -> None:
        with contained(self._mark_incomplete):
            if not self.active:
                return
            parsed = urlsplit(request.url)
            if (parsed.scheme, parsed.netloc) not in {self.origin, self.api_origin}:
                return
            # Preserve an outstanding submit or receipt navigation on the review
            # path. GET stock and peripheral requests retain their own cutoff.
            if request.method not in {"GET", "HEAD", "OPTIONS"} or (
                request.is_navigation_request()
                and request.frame == self.page.main_frame
            ):
                self.outcome_requests.add(request)

    def _request_failed(self, request: Request) -> None:
        self.outcome_requests.discard(request)

    def _response(self, response: Response) -> None:
        with contained(self._mark_incomplete):
            if not self.active or not response.ok:
                return
            url = urlsplit(response.url)
            if (url.scheme, url.netloc, url.path) != (
                *self.api_origin,
                PRODUCTS_PATH,
            ) or response.request.method != "GET":
                return
            if len(self.pending) == MAX_PENDING_STOCK:
                self.pending.pop(next(iter(self.pending)))
                self.dropped += 1
            self.sequence += 1
            self.pending[response.request] = StockResponse(
                self.sequence, self.position, datetime.now(WIB), response
            )

    def _finished(self, request: Request) -> None:
        with contained(self._mark_incomplete):
            self.outcome_requests.discard(request)
            if not self.active or (sample := self.pending.pop(request, None)) is None:
                return
            insort(self.responses, sample, key=lambda response: response.sequence)
            self.dropped += trim(self.responses, MAX_STOCK_SNAPSHOTS)

    def _navigation(self, frame: Frame) -> None:
        with contained(self._mark_incomplete):
            if not self.active or frame != self.page.main_frame:
                return
            kind = receipt_kind(frame.url, self.origin)
            if kind is not None:
                self.receipts[self.position] = self.receipts.get(self.position, 0) + 1
                counts = self.receipt_kinds[kind]
                counts[self.position] = counts.get(self.position, 0) + 1

    def _mark_incomplete(self) -> None:
        self.incomplete = True

    def decode(self, limit: int | None = None) -> None:
        """Read finished bodies on the main flow, between customers.

        Firefox evicts older bodies as traffic grows, so each body is read at
        the next attempt boundary. Only the integer fields are kept.
        """
        samples, self.responses = self.responses, []
        if limit is not None:
            self.dropped += trim(samples, limit)
        for sample in samples:
            values = None
            try:
                payload = sample.response.json()
            except KeyboardInterrupt, SystemExit:
                raise
            except BaseException:  # noqa: BLE001 - an evicted or invalid body.
                self.undecodable += 1
                continue
            with contained(self._mark_incomplete):
                values = self._integers(payload)
            if not values:
                self.without_integers += 1
                continue
            insort(
                self.snapshots,
                StockSnapshot(
                    sample.sequence, sample.after_attempt, sample.observed_at, values
                ),
                key=lambda snapshot: snapshot.sequence,
            )
            self.dropped += trim(self.snapshots, MAX_STOCK_SNAPSHOTS)

    def _integers(self, payload: object) -> dict[str, int]:
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return {}
        values: dict[str, int] = {}
        for key, value in data.items():
            if type(value) is not int or not isinstance(key, str):
                continue
            if abs(value) >= MAX_STOCK_VALUE:
                if len(self.large_fields) < MAX_STOCK_FIELDS:
                    self.large_fields.add(key)
            elif len(values) < MAX_STOCK_FIELDS:
                values[key] = value
        return values

    def stop(self) -> None:
        if not self.active:
            return
        self.active = False
        self.dropped += len(self.pending)
        self.pending.clear()
        self.outcome_requests.clear()
        for event, callback in (
            ("request", self._request),
            ("response", self._response),
            ("requestfinished", self._finished),
            ("requestfailed", self._request_failed),
            ("framenavigated", self._navigation),
        ):
            with contained(self._mark_incomplete):
                self.page.remove_listener(event, callback)

    def stock(
        self, confirmed: int, unconfirmed: int, *, complete: bool
    ) -> dict[str, Any]:
        with contained(self._mark_incomplete):
            self.decode(MAX_FINISH_DECODES)
        self.dropped += len(self.responses)
        self.responses.clear()
        snapshots = []
        last_at: dict[int, dict[str, int]] = {}
        observations: dict[str, list[tuple[int, int]]] = {}
        for snapshot in self.snapshots:
            position = snapshot.after_attempt
            snapshots.append(
                {
                    "after_attempt": position,
                    "observed_at": snapshot.observed_at.isoformat(),
                    "values": snapshot.values,
                }
            )
            last_at[position] = snapshot.values
            for key, value in snapshot.values.items():
                observations.setdefault(key, []).append((position, value))

        fields = {}
        for key, history in observations.items():
            first_position, first = history[0]
            last_position, last = history[-1]
            delta = last - first if len(history) > 1 else None
            comparable = (
                complete
                and delta is not None
                and first_position == 0
                and last_position == self.position
            )
            fields[key] = {
                "first": first,
                "last": last,
                "delta": delta,
                "matches_confirmed": delta == -confirmed if comparable else None,
                "matches_confirmed_and_unconfirmed": (
                    delta == -(confirmed + unconfirmed) if comparable else None
                ),
            }
        attempts = {}
        for position, after in last_at.items():
            if position > 0 and (before := last_at.get(position - 1)):
                shared_values = {
                    key: {"before": before[key], "after": after[key]}
                    for key in before.keys() & after.keys()
                }
                if shared_values:
                    attempts[str(position)] = shared_values
        return {
            "available": bool(snapshots),
            "dropped_snapshots": self.dropped,
            "undecodable_snapshots": self.undecodable,
            "snapshots_without_integers": self.without_integers,
            "omitted_large_fields": sorted(self.large_fields),
            "snapshots": snapshots,
            "fields": fields,
            "attempts": attempts,
        }


class ShadowRun:
    def __init__(self, reporter: Any, syncer: Any, logger: Any) -> None:
        self.reporter = reporter
        self.logger = logger
        self.started = datetime.now(WIB)
        # Read once, so the check uses exactly the limits that the run recorded at its
        # start. None: a limit is not valid, and the check refuses to read.
        self.settings: Settings | None = None
        with suppress(RekapError):
            self.settings = Settings.from_environment()
        # True once the check starts to read Rekap Penjualan with these limits.
        self.limits_used = False
        self.completed = False
        self.evidence_incomplete = False
        self.pilot: PilotObserver | None = None
        self.pilot_evidence: dict[str, Any] | None = None
        self.pilot_submitted = False
        self.pilot_counts = {"confirmed": 0, "unconfirmed": 0, "pre_submit_failures": 0}
        self.pilot_unclassified = 0
        # Customers the Rekap settlement fence held before the sale: no row by design.
        self.pilot_fenced = 0
        self.pilot_post_submit_other = 0
        self.pilot_state = "not_started"
        self.failed_step: str | None = None
        self.ui_reads_refused = 0
        self.ui_reads_failed = 0
        self.ui_reads_failed_by_class: dict[FailureClass, int] = dict.fromkeys(
            FAILURE_CLASS_NAMES, 0
        )
        self.failure_class: FailureClass | None = None
        # The exception that ended the step, kept apart from the guard's own
        # class in `failure_class` (review RRS2).
        self.step_failure_class: FailureClass | None = None
        self.guard_failure_request: GuardRequest | None = None
        # The reader's goto diagnostics (DEC-074, F693), from allow-lists only.
        self.guard_aborts: dict[AbortBranch, dict[GuardRequest, int]] = {
            branch: dict.fromkeys(GUARD_REQUEST_NAMES, 0) for branch in ABORT_BRANCHES
        }
        self.first_navigation_stop: NavigationStop | None = None
        self.goto_error_category: GotoError | None = None
        self.goto_error_detach_hint: bool | None = None
        self.dashboard_status_class: StatusClass | None = None
        self.dashboard_redirect: bool | None = None
        self.goto_navigations: dict[DocumentKind, int] = dict.fromkeys(
            DOCUMENT_KINDS, 0
        )
        self.guard_aborts_by_source: dict[RequestSource, int] = dict.fromkeys(
            REQUEST_SOURCES, 0
        )
        self.first_refused_navigation_class: str | None = None
        self.first_refused_navigation_source: str | None = None
        self.first_refused_navigation_phase: str | None = None
        self.first_refused_reader_navigation_class: str | None = None
        self.first_refused_reader_navigation_source: str | None = None
        self.first_refused_reader_navigation_phase: str | None = None
        self.intended_dashboard_seen = False
        self.intended_dashboard_status_class: str | None = None
        # Puzzle-attempt bucket of each confirmed sale, by attempt position.
        self.pilot_confirmed: dict[int, PuzzleBucket] = {}
        self.clicks: dict[str, PreClick] = {}
        # Phase 2, set by the account runner only with settlement on.
        self.settlement: RunSettlement | None = None
        self.receipts: ReceiptRecorder | None = None
        self.settlement_result: SettlementResult | None = None
        self.event_id: Callable[[], str | None] = getattr(
            syncer, "shadow_active_event_id", lambda: None
        )

    def observe_session(self, session: Any, shop_url: str) -> None:
        def failed() -> None:
            self.pilot_state = "failed"

        with contained(failed):
            if interaction_debug_enabled() or getenv("DEBUG") or getenv("PWDEBUG"):
                self.pilot_state = "disabled_debug"
                return
            pilot = PilotObserver(session.require_page(), shop_url)
            self.pilot = pilot
            self.pilot_state = "active"
            with contained(pilot._mark_incomplete):
                pilot.install()

    def observe_attempts(self, processor: Any) -> None:
        pilot = self.pilot
        if pilot is None:
            return
        with contained(pilot._mark_incomplete):
            process = processor.process_single_nik

            def observed_process(nik: str) -> None:
                start_rows = None
                start_fenced = None
                with contained(pilot._mark_incomplete):
                    # Between customers: read the bodies before later traffic
                    # evicts them, then open the next attempt position.
                    pilot.decode()
                with contained(pilot._mark_incomplete):
                    pilot.position += 1
                    self.pilot_submitted = False
                    start_rows = len(self.reporter.rows)
                    start_fenced = len(getattr(processor, "fenced_customers", ()))
                try:
                    process(nik)
                finally:
                    with contained(pilot._mark_incomplete):
                        fenced = len(getattr(processor, "fenced_customers", ()))
                        if (
                            start_fenced is not None
                            and fenced > start_fenced
                            and start_rows == len(self.reporter.rows)
                        ):
                            self.pilot_fenced += 1
                        else:
                            self._count_attempt(start_rows)
                    with contained(pilot._mark_incomplete):
                        pilot.decode()

            processor.process_single_nik = observed_process

    def _count_attempt(self, start_rows: int | None) -> None:
        rows = self.reporter.rows
        if start_rows is None or len(rows) != start_rows + 1:
            self.pilot_unclassified += 1
        elif rows[-1].status == "completed":
            self.pilot_counts["confirmed"] += 1
            if self.pilot is not None:
                self.pilot_confirmed[self.pilot.position] = puzzle_bucket(
                    getattr(rows[-1], "puzzle_attempts", None)
                )
        elif rows[-1].error_label == SALE_UNCONFIRMED:
            self.pilot_counts["unconfirmed"] += 1
        elif not self.pilot_submitted:
            self.pilot_counts["pre_submit_failures"] += 1
        else:
            self.pilot_post_submit_other += 1

    def _finish_pilot(self) -> None:
        if self.pilot_evidence is not None:
            return
        pilot = self.pilot
        confirmed = self.pilot_counts["confirmed"]
        unconfirmed = self.pilot_counts["unconfirmed"]
        stock: dict[str, Any] = {
            "available": False,
            "dropped_snapshots": 0,
            "undecodable_snapshots": 0,
            "snapshots_without_integers": 0,
            "omitted_large_fields": [],
            "fields": {},
            "attempts": {},
            "snapshots": [],
        }
        receipts: dict[str, int] = {}
        receipt_kinds = {
            kind: {"attempts": 0, "navigations": 0} for kind in RECEIPT_KINDS
        }
        receipt_match = None
        missing: dict[PuzzleBucket, int] = dict.fromkeys(PUZZLE_BUCKETS, 0)
        receipt_attempts = 0
        attempts_observed = 0
        complete = False
        if pilot is not None:
            with contained(pilot._mark_incomplete):
                pilot.stop()
                receipts = {
                    str(index): pilot.receipts.get(index, 0)
                    for index in range(1, pilot.position + 1)
                }
                if 0 in pilot.receipts:
                    receipts["0"] = pilot.receipts[0]
                # A router replace on the receipt page navigates twice.
                receipt_attempts = sum(count > 0 for count in receipts.values())
                receipt_kinds = {
                    kind: {
                        "attempts": sum(count > 0 for count in counts.values()),
                        "navigations": sum(counts.values()),
                    }
                    for kind, counts in pilot.receipt_kinds.items()
                }
                attempts_observed = pilot.position
                # A confirmed sale without the receipt route is no evidence
                # against the sale (F671); count it by its puzzle attempts.
                for position, bucket in self.pilot_confirmed.items():
                    if not pilot.receipts.get(position):
                        missing[bucket] += 1
                stock = pilot.stock(
                    confirmed,
                    unconfirmed,
                    complete=not pilot.incomplete and not self.pilot_unclassified,
                )
            complete = not pilot.incomplete and not self.pilot_unclassified
            receipt_match = receipt_attempts == confirmed if complete else None
        # Mirrors `matches_confirmed`: no verdict from an incomplete observation.
        retry_only = missing["1"] == 0 and missing["unknown"] == 0 if complete else None
        self.pilot_evidence = {
            "observer": self.pilot_state,
            "attempts_observed": attempts_observed,
            "attempt_counts": self.pilot_counts,
            "post_submit_other": self.pilot_post_submit_other,
            "unclassified_attempts": self.pilot_unclassified,
            **({"fenced_attempts": self.pilot_fenced} if self.pilot_fenced else {}),
            "observation_complete": complete,
            "stock": stock,
            "receipts": {"by_attempt": receipts, "matches_confirmed": receipt_match},
            "receipt_attempts": receipt_attempts,
            # Counts only, never a transaction ID. Both kinds feed `receipts`.
            "receipt_kinds": receipt_kinds,
            # Confirmed sales whose position saw no receipt route (F671).
            "receipts_missing": {
                "by_puzzle_attempts": missing,
                "missing_only_after_retry": retry_only,
            },
        }

    def pre_click(
        self, number: str, started_at: str, customer: CustomerInformation
    ) -> None:
        self.pilot_submitted = True
        try:
            self.clicks[number] = PreClick(
                event_id_value(self.event_id()),
                started_at,
                datetime.now(WIB),
                customer.nama_pengguna,
                customer.jenis_pengguna,
            )
            self._log_pre_click(self.clicks[number])
        except KeyboardInterrupt, SystemExit:
            raise
        except BaseException:  # noqa: BLE001 - audit evidence cannot affect the sale click.
            self.evidence_incomplete = True

    def _log_pre_click(self, click: PreClick) -> None:
        """Keep the click for settlement after this process ends (`rekap_history`).

        A missing record only holds its day, so a failure here is not this run's
        evidence failure.
        """
        if click.event_id is None:
            return
        with contained():
            log_pre_click(
                Path(self.reporter.run_dir),
                click.event_id,
                click.started_at,
                click.timestamp,
            )

    def attempts(self, finished: datetime, *, review: bool) -> list[Attempt]:
        result = []
        reported: set[str] = set()
        for row in self.reporter.rows:
            confirmed = row.status == "completed"
            if not confirmed and row.error_label != SALE_UNCONFIRMED:
                continue
            click = self.clicks.get(row.nik)
            try:
                start = boundary(row.started_at)
                # The terminal reporter stores seconds only. Include that whole second.
                end = boundary(row.finished_at) + timedelta(seconds=1)
                pre_click = click.timestamp if click is not None else None
            except RekapError:
                start, end, pre_click = self.started, finished, None
            result.append(
                Attempt(
                    click.event_id if click is not None else None,
                    row.nik,
                    row.nama_pengguna,
                    row.jenis_pengguna,
                    start,
                    pre_click,
                    end,
                    confirmed,
                )
            )
            reported.add(row.nik)
        if review and self.clicks:
            # When reporting failed, the last pre-click still identifies the stopped attempt.
            number = next(reversed(self.clicks))
            click = self.clicks[number]
            if number not in reported:
                result.append(
                    Attempt(
                        click.event_id,
                        number,
                        click.name,
                        click.category,
                        boundary(click.started_at),
                        click.timestamp,
                        finished,
                        False,
                    )
                )
        return result

    def run(self, session: Any, shop_url: str, *, review: bool = False) -> None:
        """Compare once. The account run never sees an error from this check."""
        with contained(self._failed):
            self._run(session, shop_url, review=review)

    def after_return(self, reason: str | None, session: Any, shop_url: str) -> None:
        """Compare after process_all_niks returned, unless the run stopped early.

        A graceful stop is skipped entirely: the owner is waiting and the GUI
        force-kills the backend after its stop timeout. The later reconcile-only
        command covers stopped runs.
        """
        with contained(self._failed):
            if reason in (DASHBOARD_UNUSABLE, STOPPED_BY_OWNER):
                self._skip(reason)
            else:
                self._run(session, shop_url, review=False)

    def after_review(self, error: BaseException, session: Any, shop_url: str) -> None:
        """Check an unconfirmed sale unless the session is already gone."""
        with contained(self._failed):
            if session_expired(error):
                self._skip("session_lost")
            else:
                self._run(session, shop_url, review=True)

    def after_crash(self, error: BaseException) -> None:
        with contained(self._failed):
            self._skip("session_lost" if session_expired(error) else "run_crashed")

    def _failed(self) -> None:
        if not self.completed:
            self._skip("shadow_failed")

    def _run(self, session: Any, shop_url: str, *, review: bool) -> None:
        reader: BrowserReader | None = None
        comparison = Comparison([], Settings())
        try:
            finished = datetime.now(WIB)
            pilot = self.pilot
            if review and pilot is not None:
                # Sync Playwright delivers queued events while in a browser call.
                with contained():
                    pilot.page.wait_for_timeout(REVIEW_SETTLE_MS)
            outcome_in_flight = bool(pilot and pilot.outcome_requests)
            with contained():
                self._finish_pilot()
            attempts = self.attempts(finished, review=review)
            if self.settings is None:
                raise RekapError("invalid_settings")
            comparison = Comparison(attempts, self.settings)
            if review and outcome_in_flight:
                raise RekapError("review_outcome_in_flight")
            if not session.prepare_rekap_shadow():
                raise RekapError("diagnostics_or_guard_unavailable")
            reader = BrowserReader(
                session.require_page(), shop_url, comparison.settings
            )
            reader.install()
            self.limits_used = True
            comparison.run(reader, self.started, finished)
            self._settle(reader, comparison.settings)
        except RekapError as exc:
            reason = str(exc)
            comparison.reasons.add(
                reason if reason in REASON_CODES else "shadow_failed"
            )
        except KeyboardInterrupt, SystemExit:
            raise
        except BaseException as error:  # noqa: BLE001 - never log Playwright errors or affect the run.
            comparison.reasons.add("shadow_failed")
            # Only the class, from a fixed list; never the message (F670).
            self.failure_class = failure_class(error)
            self.step_failure_class = self.failure_class
        finally:
            if reader is not None:
                if reader.failed_step in FAILED_STEPS:
                    self.failed_step = reader.failed_step
                if type(reader.ui_reads_refused) is int:
                    self.ui_reads_refused = reader.ui_reads_refused
                if type(reader.ui_reads_failed) is int:
                    self.ui_reads_failed = reader.ui_reads_failed
                by_class = reader.ui_reads_failed_by_class
                if isinstance(by_class, dict):
                    for name in FAILURE_CLASS_NAMES:
                        count = by_class.get(name)
                        if type(count) is int and count >= 0:
                            self.ui_reads_failed_by_class[name] = count
                if reader.guard_failure_request in GUARD_REQUESTS:
                    self.guard_failure_request = reader.guard_failure_request
                # The reader's own stop code, which a Playwright error from
                # goto would otherwise hide (F670).
                for stopped in (reader.failure, reader.restarted_after):
                    if stopped in READER_FAILURES:
                        comparison.reasons.add(stopped)
                # The guard's first exception caused what followed.
                if reader.failure_class in FAILURE_CLASSES:
                    self.failure_class = reader.failure_class
                try:
                    reader.finish()
                except Exception:  # noqa: BLE001 - the account owns context teardown.
                    comparison.reasons.add("reader_tab_close_failed")
                # After finish, so requests it blocked are counted too.
                with contained():
                    self._take_goto_facts(reader)
            self._write(comparison)

    def _settle(self, reader: BrowserReader, settings: Settings) -> None:
        """Settle this run's held sales with the same reader. Never raises."""
        settlement = self.settlement
        if settlement is None:
            return
        failure: FailureClass | None = None
        try:
            result = settlement.settle(reader, settings, self.receipts)
        except KeyboardInterrupt, SystemExit:
            raise
        except BaseException as error:  # noqa: BLE001 - an unsettled sale stays held.
            result = SettlementResult("failed")
            failure = failure_class(error)
        self.settlement_result = result
        with suppress(Exception):
            self.logger.bind(
                event="account.rekap_settlement",
                state=result.state,
                verdicts=result.verdicts,
                reasons=result.reasons,
                failure_class=failure,
            ).info("Rekap settlement")

    def _take_goto_facts(self, reader: BrowserReader) -> None:
        """Copy the reader's goto diagnostics, keeping allow-listed values only."""
        aborts = reader.guard_aborts
        if isinstance(aborts, dict):
            for branch in ABORT_BRANCHES:
                kinds = aborts.get(branch)
                if isinstance(kinds, dict):
                    for kind in GUARD_REQUEST_NAMES:
                        count = kinds.get(kind)
                        if type(count) is int and count >= 0:
                            self.guard_aborts[branch][kind] = count
        documents = reader.goto_navigations
        if isinstance(documents, dict):
            for document in DOCUMENT_KINDS:
                count = documents.get(document)
                if type(count) is int and count >= 0:
                    self.goto_navigations[document] = count
        if reader.first_navigation_stop in NAVIGATION_STOPS:
            self.first_navigation_stop = reader.first_navigation_stop
        if reader.goto_error_category in GOTO_ERRORS:
            self.goto_error_category = reader.goto_error_category
        if type(reader.goto_error_detach_hint) is bool:
            self.goto_error_detach_hint = reader.goto_error_detach_hint
        if reader.dashboard_status_class in STATUS_CLASSES:
            self.dashboard_status_class = reader.dashboard_status_class
        if type(reader.dashboard_redirect) is bool:
            self.dashboard_redirect = reader.dashboard_redirect
        sources = reader.guard_aborts_by_source
        if isinstance(sources, dict):
            for request_source in REQUEST_SOURCES:
                count = sources.get(request_source)
                if type(count) is int and count >= 0:
                    self.guard_aborts_by_source[request_source] = count
        (
            self.first_refused_navigation_class,
            self.first_refused_navigation_source,
            self.first_refused_navigation_phase,
        ) = _refused_navigation_facts(
            reader.first_refused_navigation_class,
            reader.first_refused_navigation_source,
            reader.first_refused_navigation_phase,
            REFUSED_NAVIGATION_SOURCES,
        )
        (
            self.first_refused_reader_navigation_class,
            self.first_refused_reader_navigation_source,
            self.first_refused_reader_navigation_phase,
        ) = _refused_navigation_facts(
            reader.first_refused_reader_navigation_class,
            reader.first_refused_reader_navigation_source,
            reader.first_refused_reader_navigation_phase,
            frozenset({"reader_main_frame"}),
        )
        if type(reader.intended_dashboard_seen) is bool:
            self.intended_dashboard_seen = reader.intended_dashboard_seen
        status = reader.intended_dashboard_status_class
        if (
            self.intended_dashboard_seen
            and isinstance(status, str)
            and status in STATUS_CLASSES
        ):
            self.intended_dashboard_status_class = status

    def _goto_facts(self) -> dict[str, Any]:
        return {
            "guard_aborts": {
                branch: dict(kinds) for branch, kinds in self.guard_aborts.items()
            },
            "first_navigation_stop": self.first_navigation_stop,
            "goto_error_category": self.goto_error_category,
            "goto_error_detach_hint": self.goto_error_detach_hint,
            "dashboard_status_class": self.dashboard_status_class,
            "dashboard_redirect": self.dashboard_redirect,
            "goto_navigations": dict(self.goto_navigations),
            "guard_aborts_by_source": dict(self.guard_aborts_by_source),
            "first_refused_navigation_class": self.first_refused_navigation_class,
            "first_refused_navigation_source": self.first_refused_navigation_source,
            "first_refused_navigation_phase": self.first_refused_navigation_phase,
            "first_refused_reader_navigation_class": self.first_refused_reader_navigation_class,
            "first_refused_reader_navigation_source": self.first_refused_reader_navigation_source,
            "first_refused_reader_navigation_phase": self.first_refused_reader_navigation_phase,
            "intended_dashboard_seen": self.intended_dashboard_seen,
            "intended_dashboard_status_class": self.intended_dashboard_status_class,
        }

    def skip(self, reason: str) -> None:
        """Record why no comparison ran, at most once and without raising."""
        with contained(self._failed):
            self._skip(reason)

    def _skip(self, reason: str) -> None:
        if self.completed:
            return
        comparison = Comparison([], Settings())
        comparison.reasons.add(reason)
        self._write(comparison)

    def _write(self, comparison: Comparison) -> None:
        self.completed = True
        if self.evidence_incomplete:
            comparison.reasons.add("pre_click_evidence_unavailable")
        payload = comparison.payload()
        payload["limits_used"] = self.limits_used
        payload["failed_step"] = self.failed_step
        payload["ui_reads_refused"] = self.ui_reads_refused
        payload["ui_reads_failed"] = self.ui_reads_failed
        payload["failure_class"] = self.failure_class
        payload["step_failure_class"] = self.step_failure_class
        payload["guard_failure_request"] = self.guard_failure_request
        payload["ui_reads_failed_by_class"] = dict(self.ui_reads_failed_by_class)
        payload.update(self._goto_facts())
        unavailable = bool(
            comparison.reasons
            & {
                "session_lost",
                "reader_tab_open_failed",
                "reader_tab_refused",
                "redirect_blocked",
                "shop_throttled",
                "review_outcome_in_flight",
            }
        )
        status_fields = {"comparison_status": "unavailable"} if unavailable else {}
        payload.update(status_fields)
        with contained():
            self._finish_pilot()
        pilot_evidence = self.pilot_evidence
        if pilot_evidence is not None:
            payload["pilot_evidence"] = pilot_evidence
        pending: Path | None = None
        try:
            folder = Path(self.reporter.run_dir)
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=folder,
                prefix=".rekap-shadow-",
                delete=False,
            ) as stream:
                pending = Path(stream.name)
                json.dump(payload, stream, indent=2)
                stream.write("\n")
            pending.replace(folder / "rekap-shadow.json")
        except Exception:  # noqa: BLE001 - artifact failure is aggregate-only telemetry.
            comparison.reasons.add("shadow_artifact_write_failed")
        finally:
            if pending is not None:
                with suppress(OSError):
                    pending.unlink(missing_ok=True)
        with suppress(Exception):
            aggregate = comparison.payload()
            pilot_aggregate = {}
            if pilot_evidence is not None:
                receipt_match = pilot_evidence["receipts"]["matches_confirmed"]
                pilot_aggregate = {
                    "observer": pilot_evidence["observer"],
                    "attempt_counts": pilot_evidence["attempt_counts"],
                    "post_submit_other": pilot_evidence["post_submit_other"],
                    "undecodable_snapshots": pilot_evidence["stock"][
                        "undecodable_snapshots"
                    ],
                    "stock_available": pilot_evidence["stock"]["available"],
                    "stock_snapshots": len(pilot_evidence["stock"]["snapshots"]),
                    "receipt_comparison_available": receipt_match is not None,
                }
                if receipt_match is not None:
                    pilot_aggregate["receipt_matches_confirmed"] = receipt_match
                gaps = pilot_evidence["receipts_missing"]
                pilot_aggregate["receipts_missing"] = gaps["by_puzzle_attempts"]
                pilot_aggregate["receipt_missing_only_after_retry"] = gaps[
                    "missing_only_after_retry"
                ]
            self.logger.bind(
                event="account.rekap_shadow",
                counts=aggregate["counts"],
                reasons=aggregate["reasons"],
                failed_step=self.failed_step,
                ui_reads_refused=self.ui_reads_refused,
                ui_reads_failed=self.ui_reads_failed,
                failure_class=self.failure_class,
                step_failure_class=self.step_failure_class,
                guard_failure_request=self.guard_failure_request,
                ui_reads_failed_by_class=dict(self.ui_reads_failed_by_class),
                **self._goto_facts(),
                **status_fields,
                pilot=pilot_aggregate,
            ).info("Rekap shadow comparison")
