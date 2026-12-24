"""Rekap settlement: the decision table and its durable, exactly-once application.

Phase 2 of the Rekap reconciliation (DEC-055). `decide` is the pure settlement
decision table from `docs/plans/2026-12-06-plan-rekap-settlement-continuation.md`.
`Settlement` applies one decision per journal event in the plan's order: persist
the decision, publish report and batch effects, call W2's
deferred resolver, then mark the settlement complete. Every step is replayable by
the journal event ID, which is a delivery event UUID and never a shop identity.

Terms:

- *Hold* (`Verdict.HOLD`): an attempted sale that cannot be proved stays
  Unverified, fenced and recoverable. Nothing is resolved in the journal.
- *Audit hold* (`Verdict.AUDIT_HOLD`): evidence contradicts a terminal local
  outcome. The outcome and any posted quota stay intact and the operator/day
  is flagged for review.
- *Count rule* (DEC-062): for one customer on one WIB day, N is the number of
  Rekap rows inside any TaskBot attempt window and M the sales already recorded
  as sold. Unconfirmed attempts may settle as sold only up to N - M, in attempt
  order, so one shop row never settles two events.

Everything is off unless `TASKBOT_REKAP_SETTLEMENT=1`. The negative (no-sale)
rule needs `TASKBOT_REKAP_NO_SALE=1` *and* an explicit `NoSaleRule` and
`StockRule` whose numbers come from the owner's pilot; none has a default.
"""

from __future__ import annotations

import hashlib
import os
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from typing import Literal, Protocol

from src.business_workflow.operator_run.rekap_matching import (
    WIB,
    Attempt,
    RekapError,
    RekapRow,
)
from src.business_workflow.operator_run.rekap_shadow import Settings
from src.database.quota_delivery import rekap_settlement_store as _store
from src.database.quota_delivery.rekap_settlement_store import (
    RULE_VERSION_SEPARATOR,
    Checkpoint,
    SettlementCommand,
    SettlementRecord,
    SettlementState,
    SettlementStore,
)

# The settlement vocabulary, re-exported for P5 (canonical, review RQ1).
VERDICTS: tuple[str, ...] = _store.VERDICTS
FINAL_VERDICTS: frozenset[str] = _store.FINAL_VERDICTS
HOLD_VERDICTS: frozenset[str] = _store.HOLD_VERDICTS
REASON_CODES: frozenset[str] = _store.REASON_CODES


def settlement_enabled() -> bool:
    return os.environ.get("TASKBOT_REKAP_SETTLEMENT", "0").strip() == "1"


def no_sale_enabled() -> bool:
    return os.environ.get("TASKBOT_REKAP_NO_SALE", "0").strip() == "1"


class Local(StrEnum):
    """The local processing outcome of the attempt."""

    CONFIRMED = "confirmed"
    UNCONFIRMED = "unconfirmed"
    NO_SALE = "no_sale"
    UNKNOWN = "unknown"


class Search(StrEnum):
    """The exact customer-number search over every touched WIB day."""

    UNIQUE = "unique"
    EMPTY = "empty"
    AMBIGUOUS = "ambiguous"
    UNAVAILABLE = "unavailable"
    NOT_NEEDED = "not_needed"


class Detail(StrEnum):
    MATCH = "match"
    NONE = "none"
    CONFLICT = "conflict"
    UNAVAILABLE = "unavailable"


class Stock(StrEnum):
    """Attempt-scoped stock pair. Unknown until the owner approves a rule."""

    DECREMENT = "decrement"
    UNCHANGED = "unchanged"
    CONFLICT = "conflict"
    UNKNOWN = "unknown"


class Receipt(StrEnum):
    LINKED = "linked"
    ABSENT = "absent"
    UNLINKED = "unlinked"
    CONFLICT = "conflict"


class Verdict(StrEnum):
    SOLD = "sold"
    NOT_SOLD = "not_sold"
    HOLD = "unverified_hold"
    AUDIT_HOLD = "audit_hold"


FINAL = frozenset({Verdict.SOLD, Verdict.NOT_SOLD})


@dataclass(frozen=True)
class Evidence:
    local: Local
    search: Search
    detail: Detail
    stock: Stock
    receipt: Receipt


@dataclass(frozen=True)
class StockRule:
    """The owner's approved stock signal. Every field is set from pilot evidence.

    `unchanged_with_positive` says how an unchanged pair affects otherwise
    sufficient positive evidence (row 12): `None` holds, `"conflict"` treats the
    pair as conflicting, `"unavailable"` treats it as corroboration unavailable.
    """

    field: str
    version: str
    unchanged_with_positive: Literal["conflict", "unavailable"] | None = None

    def __post_init__(self) -> None:
        if not self.field or not self.version:
            raise ValueError("A stock rule needs its approved field and version")


@dataclass(frozen=True)
class NoSaleRule:
    """The owner's approved negative rule. There is no default for any value."""

    visibility_horizon_seconds: int
    exact_rechecks: int
    version: str

    def __post_init__(self) -> None:
        if self.visibility_horizon_seconds <= 0:
            raise ValueError("The visibility horizon must be positive")
        if self.exact_rechecks <= 0:
            raise ValueError("At least one fresh exact recheck is required")
        if not self.version:
            raise ValueError("A no-sale rule needs a version")


@dataclass(frozen=True)
class Policy:
    """A versioned rule set. The default approves neither stock nor no sale."""

    version: str
    stock_rule: StockRule | None = None
    no_sale_rule: NoSaleRule | None = None
    no_sale_enabled: bool = False

    @property
    def rule_version(self) -> str:
        parts = [self.version]
        if self.stock_rule is not None:
            parts.append(self.stock_rule.version)
        if self.no_sale_rule is not None:
            parts.append(self.no_sale_rule.version)
        return RULE_VERSION_SEPARATOR.join(parts)


@dataclass(frozen=True)
class Approval:
    """What the owner approved: the rules, and the read limits they were proved with."""

    policy: Policy
    skew: int
    window_seconds: int


# The owner approved the read limits of pilot 6 on 2026-12-15 (DEC-088): the
# defaults, 5 s of clock difference and 300 s per attempt, which matched all 200
# confirmed sales. The policy settles sold only: it has no stock rule and no
# no-sale rule. `approved_policy` refuses any other limits. Nothing settles before
# migration 007, and every settlement write needs `TASKBOT_REKAP_SETTLEMENT=1`:
# in a run, and for `scripts.rekap_reconcile --apply`. `TASKBOT_REKAP_RECOVERY=1`
# alone allows only the command's dry run.
APPROVED: Approval | None = Approval(
    Policy("pilot6-2026-12-15"), skew=5, window_seconds=300
)


def approved_policy(settings: Settings) -> Policy | None:
    """The owner's policy, or `None` without approval or with other read limits."""
    if APPROVED is None or (settings.skew, settings.window_seconds) != (
        APPROVED.skew,
        APPROVED.window_seconds,
    ):
        return None
    return APPROVED.policy


@dataclass(frozen=True)
class NegativeChecks:
    """Facts the negative rule needs, gathered by a fresh complete re-read."""

    seconds_since_attempt: float | None
    fresh_day_complete: bool
    exact_rechecks: int


@dataclass(frozen=True)
class Ruling:
    verdict: Verdict
    row: int
    reason: str
    rule_version: str


_REASONS = {
    1: "receipt_conflict",
    2: "search_ambiguous",
    3: "detail_conflict",
    4: "stock_conflict",
    5: "provenance_unknown",
    6: "no_sale_search_hit",
    7: "no_sale_detail_match",
    8: "no_sale_receipt_observed",
    9: "no_sale_stock_decrement",
    10: "local_no_sale",
    11: "exact_detail_match",
    12: "unchanged_stock_undecided",
    14: "negative_rule_unsatisfied",
    15: "insufficient_evidence",
}
_POSITIVE_LOCAL = {Local.CONFIRMED, Local.UNCONFIRMED}


def _normalized_stock(evidence: Evidence, rule: StockRule | None) -> Stock:
    if rule is None:
        # Before approval any raw value, including an apparent decrement, is Unknown.
        return Stock.UNKNOWN
    if (
        evidence.stock is Stock.UNCHANGED
        and evidence.local in _POSITIVE_LOCAL
        and evidence.search is Search.UNIQUE
        and evidence.detail is Detail.MATCH
        and evidence.receipt in {Receipt.LINKED, Receipt.ABSENT}
    ):
        if rule.unchanged_with_positive == "conflict":
            return Stock.CONFLICT
        if rule.unchanged_with_positive == "unavailable":
            return Stock.UNKNOWN
    return evidence.stock


def _table_row(evidence: Evidence) -> int:
    local, search, detail, stock, receipt = (
        evidence.local,
        evidence.search,
        evidence.detail,
        evidence.stock,
        evidence.receipt,
    )
    if receipt is Receipt.CONFLICT:
        return 1
    if search is Search.AMBIGUOUS:
        return 2
    if detail is Detail.CONFLICT:
        return 3
    if stock is Stock.CONFLICT:
        return 4
    if local is Local.UNKNOWN:
        return 5
    if local is Local.NO_SALE:
        if search is Search.UNIQUE:
            return 6
        if detail is Detail.MATCH:
            return 7
        if receipt in {Receipt.LINKED, Receipt.UNLINKED}:
            return 8
        if stock is Stock.DECREMENT:
            return 9
        return 10
    positive_receipt = receipt in {Receipt.LINKED, Receipt.ABSENT}
    if search is Search.UNIQUE and detail is Detail.MATCH and positive_receipt:
        if stock in {Stock.DECREMENT, Stock.UNKNOWN}:
            return 11
        if stock is Stock.UNCHANGED:
            return 12
    if (
        local is Local.UNCONFIRMED
        and search is Search.EMPTY
        and detail is Detail.NONE
        and receipt is Receipt.ABSENT
    ):
        if stock is Stock.UNCHANGED:
            return 13
        if stock in {Stock.DECREMENT, Stock.UNKNOWN}:
            return 14
    return 15


def _negative_reason(policy: Policy, negative: NegativeChecks | None) -> str | None:
    rule = policy.no_sale_rule
    # Both halves are required: the caller's approved policy and the
    # environment switch `TASKBOT_REKAP_NO_SALE` read here (review RQ1 D1).
    if not policy.no_sale_enabled or not no_sale_enabled():
        return "no_sale_switch_off"
    if rule is None or policy.stock_rule is None:
        return "no_sale_rule_unset"
    if negative is None:
        return "no_sale_checks_missing"
    if (
        negative.seconds_since_attempt is None
        or negative.seconds_since_attempt < rule.visibility_horizon_seconds
    ):
        return "visibility_horizon_pending"
    if not negative.fresh_day_complete:
        return "fresh_day_incomplete"
    if negative.exact_rechecks < rule.exact_rechecks:
        return "exact_rechecks_incomplete"
    return None


def decide(
    evidence: Evidence,
    policy: Policy,
    *,
    day_safe: bool,
    negative: NegativeChecks | None = None,
) -> Ruling:
    """Classify one event. The first matching table row wins."""
    stock = _normalized_stock(evidence, policy.stock_rule)
    normalized = replace(evidence, stock=stock)
    row = _table_row(normalized)
    terminal = evidence.local in {Local.CONFIRMED, Local.NO_SALE}
    hold = Verdict.AUDIT_HOLD if terminal else Verdict.HOLD
    version = policy.rule_version
    if row == 10:
        # A definitive local no sale keeps its classification even when the
        # day is unavailable, as long as nothing contradicts it.
        return Ruling(Verdict.NOT_SOLD, row, _REASONS[row], version)
    if row == 13:
        reason = _negative_reason(policy, negative)
        if reason is not None:
            return Ruling(hold, row, reason, version)
        if not day_safe:
            return Ruling(hold, row, "day_unsafe", version)
        return Ruling(Verdict.NOT_SOLD, row, "no_sale_rule_met", version)
    if row == 11:
        if not day_safe:
            return Ruling(hold, row, "day_unsafe", version)
        return Ruling(Verdict.SOLD, row, _REASONS[row], version)
    return Ruling(hold, row, _REASONS[row], version)


# ---------------------------------------------------------------------------
# Inputs from W1, the shadow comparison, P2 (receipt), P4 (day) and the journal.
# ---------------------------------------------------------------------------


def search_detail_from_shadow(verdict: str, reason: str) -> tuple[Search, Detail]:
    """Map a shadow comparison result to the exact-search and detail inputs.

    Only the exact-search path (`search_detail_matched`) is `Unique` plus
    `Match`. A masked snapshot match (`confirmed_matched`) is not an exact
    search, and `no_match_yet` is only `Empty` plus `None`, never a verdict.
    """
    if verdict == "match" and reason == "search_detail_matched":
        return Search.UNIQUE, Detail.MATCH
    if verdict == "no_match_yet":
        return Search.EMPTY, Detail.NONE
    if verdict == "ambiguous":
        if reason == "detail_conflict":
            return Search.UNIQUE, Detail.CONFLICT
        return Search.AMBIGUOUS, Detail.NONE
    return Search.UNAVAILABLE, Detail.UNAVAILABLE


def receipt_from_navigation_count(count: int, *, local: Local) -> Receipt:
    """W1 counts receipt navigations without identity, so never `Linked`.

    One navigation after a confirmed or attempted sale is the expected return
    path, so it is `Absent`. After a local no sale any observed receipt is
    `Unlinked`, so row 8 flags it for review. Two or more are `Unlinked`.
    """
    if count == 0:
        return Receipt.ABSENT
    if count == 1 and local is not Local.NO_SALE:
        return Receipt.ABSENT
    return Receipt.UNLINKED


@dataclass(frozen=True)
class StockPair:
    """One attempt-scoped before/after pair of a products-response field (W1)."""

    field: str
    before: int
    after: int
    comparable: bool


def stock_from_pair(pair: StockPair | None, rule: StockRule | None) -> Stock:
    if rule is None or pair is None or not pair.comparable or pair.field != rule.field:
        return Stock.UNKNOWN
    if pair.after == pair.before - 1:
        return Stock.DECREMENT
    if pair.after == pair.before:
        return Stock.UNCHANGED
    return Stock.CONFLICT


@dataclass(frozen=True)
class DetailIdentity:
    """The canonical shop identity of the validated detail transaction.

    `transaction_id` (the detail `transactionId` UUID) links the receipt
    capture. `receipt_number` is the distinct `transactionIdUnique`.
    """

    transaction_id: str
    receipt_number: str


@dataclass(frozen=True)
class ReceiptCapture:
    """P2 contract: the receipt identity recorded at the confirmed outcome.

    `transaction_id` is `None` when the capture was malformed. `in_scope` is
    false for a foreign origin or a different authenticated scope.
    """

    event_id: str
    transaction_id: str | None
    in_scope: bool


def receipt_from_capture(
    capture: ReceiptCapture | None, detail: DetailIdentity | None, *, event_id: str
) -> Receipt:
    if capture is None:
        return Receipt.ABSENT
    if capture.event_id != event_id or not capture.in_scope:
        return Receipt.CONFLICT
    if capture.transaction_id is None or detail is None:
        return Receipt.UNLINKED
    if capture.transaction_id != detail.transaction_id:
        return Receipt.CONFLICT
    return Receipt.LINKED


@dataclass(frozen=True)
class DayResult:
    """P4 contract: the validated day-total and history check for one WIB day."""

    day: date
    complete: bool
    reason: str


def day_safe(results: Iterable[DayResult], days: Sequence[date]) -> bool:
    """Every touched WIB day must have a complete, safe result."""
    by_day = {result.day: result for result in results}
    return bool(days) and all(day in by_day and by_day[day].complete for day in days)


def shop_time(row: RekapRow) -> datetime:
    """The validated shop sale time of a Rekap row, in WIB, to the microsecond."""
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    return (epoch + timedelta(microseconds=row.timestamp // 1000)).astimezone(WIB)


def local_from_checkpoint(checkpoint: Checkpoint | None, operator_id: str) -> Local:
    """Only a complete, open, deferred checkpoint is an attempted sale.

    Legacy events without provenance, foreign operators and recorded outcomes
    are `Unknown`, which always holds for manual review.
    """
    if (
        checkpoint is None
        or not checkpoint.deferred
        or checkpoint.state != 0
        or not checkpoint.nik
        or checkpoint.operator_id != operator_id
        or not checkpoint.started_at
    ):
        return Local.UNKNOWN
    try:
        started = datetime.fromisoformat(checkpoint.started_at)
    except ValueError:
        return Local.UNKNOWN
    return Local.UNCONFIRMED if started.utcoffset() is not None else Local.UNKNOWN


# ---------------------------------------------------------------------------
# Ports: W2's journal (implemented by `DatabaseReportSyncer`) and P5's effects.
# ---------------------------------------------------------------------------


class JournalPort(Protocol):
    def deferred_checkpoint(self, event_id: str) -> Checkpoint | None:
        """The deferred event, or `None` once its journal row is gone."""

    def resolve_deferred(self, event_id: str, *, confirmed_at: str | None) -> None:
        """W2's resolver. It deletes the journal row and lifts the fence."""

    def delivered(self, event_id: str) -> bool:
        """Whether PostgreSQL holds the quota receipt for this event."""


class EffectsPort(Protocol):
    """P5 contract: report correction and batch hold or release per event.

    `publish` makes the effects durable and idempotent, keyed by the journal
    event ID, and marks them pending. `acknowledge` marks them final after
    the journal is resolved. Both may be called again on replay.
    """

    def publish(self, command: SettlementCommand) -> None: ...

    def acknowledge(self, event_id: str) -> None: ...


class SettlementDisabled(RuntimeError):
    """`TASKBOT_REKAP_SETTLEMENT` is off."""


class SettlementMismatch(RuntimeError):
    """The journal state contradicts the stored decision. Needs review."""


class SettlementHeld(RuntimeError):
    """A stored final decision cannot be applied now. The event stays fenced.

    The message is one of the reason codes, for example
    `month_boundary_unsupported` or `host_offset_not_wib`.
    """


def host_utc_offset() -> timedelta | None:
    """The host's current UTC offset. The quota writer's month is machine-local."""
    return datetime.now().astimezone().utcoffset()


_WIB_OFFSET = timedelta(hours=7)


@dataclass(frozen=True)
class SettlementContext:
    operator_id: str
    destination: str
    run_id: str | None = None
    item_ref: str | None = None
    cross_month_approved: bool = False


@dataclass(frozen=True)
class PeerAttempt:
    """One unconfirmed TaskBot attempt for the customer on the day."""

    event_id: str
    started_at: str
    has_row: bool = True


@dataclass(frozen=True)
class CustomerDay:
    """The count rule's evidence for one customer on one operator's WIB day.

    `rows_in_windows` is N: the Rekap rows for the customer whose time lies in
    any TaskBot attempt window of the day (the existing window and skew rules),
    so a staff counter sale outside the windows is not counted.
    `distinct_rows` is false when those rows cannot be told apart.
    `confirmed_sales` counts the locally confirmed sales for the customer that
    day. `attempts` lists every unconfirmed attempt, including the one being
    decided and those already settled; the store tells which are sold.
    """

    rows_in_windows: int
    distinct_rows: bool
    confirmed_sales: int
    attempts: tuple[PeerAttempt, ...]


def count_ruling(
    day: CustomerDay,
    event_id: str,
    *,
    local: Local,
    settled_sold: set[str],
    settled_not_sold: Collection[str] = (),
) -> tuple[Verdict, str] | None:
    """The DEC-062 count rule. `None` means the count allows a sale.

    M is the confirmed sales plus the attempts already settled as sold. Fewer
    rows than sales is an audit hold. An unconfirmed attempt sells only when it
    ranks, by attempt time, within the N - M rows left for the attempts not yet
    sold.
    """
    recorded = day.confirmed_sales + len(
        settled_sold & {peer.event_id for peer in day.attempts}
    )
    if day.rows_in_windows < recorded:
        return Verdict.AUDIT_HOLD, "count_below_recorded"
    if local is Local.CONFIRMED or event_id in settled_sold:
        return None
    if not day.distinct_rows:
        return Verdict.HOLD, "count_rows_ambiguous"
    # Only attempts that still compete for a row wait in line: not those
    # already sold, settled not sold, or without a row in their own window.
    waiting: list[tuple[datetime, str]] = []
    for peer in day.attempts:
        if (
            peer.event_id in settled_sold
            or peer.event_id in settled_not_sold
            or not peer.has_row
        ):
            continue
        try:
            started = datetime.fromisoformat(peer.started_at)
        except ValueError:
            return Verdict.HOLD, "count_evidence_missing"
        if started.utcoffset() is None:
            return Verdict.HOLD, "count_evidence_missing"
        waiting.append((started, peer.event_id))
    ranked = [name for _, name in sorted(waiting)]
    if event_id not in ranked:
        return Verdict.HOLD, "count_evidence_missing"
    if ranked.index(event_id) >= day.rows_in_windows - recorded:
        return Verdict.HOLD, "count_exceeded"
    return None


def screen(observations: Sequence[Observation]) -> list[Observation]:
    """Turn different shop rows that claim one shop transaction into detail conflicts.

    The shop then contradicts itself, and nothing says which attempt made the sale. Two
    attempts that share one row are left to the count rule.
    """
    rows: dict[str | None, set[str]] = {}
    for found in observations:
        if found.shop_row is not None:
            key = transaction_key(found.canonical_id)
            rows.setdefault(key, set()).add(found.shop_row.report_id)
    return [
        replace(found, detail=Detail.CONFLICT, shop_row=None)
        if found.canonical_id is not None
        and len(rows.get(transaction_key(found.canonical_id), ())) > 1
        else found
        for found in observations
    ]


def transaction_key(canonical_id: str | None) -> str | None:
    """A digest that recognises a shop transaction without storing its ID."""
    if canonical_id is None:
        return None
    return hashlib.sha256(canonical_id.lower().encode()).hexdigest()


def _wib_day(started_at: str | None) -> date | None:
    if started_at is None:
        return None
    try:
        started = datetime.fromisoformat(started_at)
    except ValueError:
        return None
    return started.astimezone(WIB).date() if started.utcoffset() is not None else None


def customer_day_from_attempts(
    attempts: Sequence[Attempt],
    rows: Iterable[RekapRow],
    *,
    day: date,
    skew: int,
    limit: int,
) -> CustomerDay | None:
    """Build the count rule's evidence for one customer on one WIB day.

    `attempts` are that customer's TaskBot attempts and `rows` the Rekap rows
    for the day. A row counts once, and only when an attempt's existing window
    and identity rules (`Attempt.candidates`) select it, so a counter sale
    outside every window is not counted. `None` means the evidence cannot be
    built (an unusable window, identity or event ID) and the attempt holds.
    """
    todays = [a for a in attempts if a.started.astimezone(WIB).date() == day]
    day_rows = [row for row in rows if row.day == day]
    counted: dict[str, RekapRow] = {}
    peers: list[PeerAttempt] = []
    confirmed = 0
    try:
        for attempt in todays:
            start, end = attempt.window(skew, limit)
            if start.astimezone(WIB).date() != end.astimezone(WIB).date():
                # Deliberate hold: the Rekap rows of the next day (or the day
                # before) are outside this day's snapshot.
                return None
            own = attempt.candidates(day_rows, skew, limit)
            for row in own:
                counted[row.report_id] = row
            if attempt.confirmed:
                confirmed += 1
            elif attempt.event_id is None:
                return None
            else:
                peers.append(
                    PeerAttempt(
                        attempt.event_id, attempt.started.isoformat(), bool(own)
                    )
                )
    except RekapError:
        return None
    times = [row.timestamp for row in counted.values()]
    return CustomerDay(
        rows_in_windows=len(counted),
        distinct_rows=len(set(times)) == len(times),
        confirmed_sales=confirmed,
        attempts=tuple(peers),
    )


@dataclass(frozen=True)
class Observation:
    """Classified evidence for one event, gathered under the read guard."""

    search: Search
    detail: Detail
    stock: Stock
    receipt: Receipt
    day_safe: bool
    negative: NegativeChecks | None = None
    shop_row: RekapRow | None = field(default=None, repr=False)
    customer_day: CustomerDay | None = None
    # Why an available detail could not be used, when the owner can act on it. It only
    # names the hold; the decision table does not read it.
    detail_reason: str | None = None
    # The shop transaction UUID of a matching detail. Private: the store keeps only a
    # digest of it, so that one shop transaction settles one event.
    canonical_id: str | None = field(default=None, repr=False)


_ATTEMPT_EFFECTS = ("report", "batch", "quota")
_HOLD_EFFECTS = ("report", "batch")
_AUDIT_EFFECTS = ("audit",)


class Settlement:
    """Apply settlement decisions exactly once under the journal's writer lease."""

    def __init__(
        self,
        store: SettlementStore,
        journal: JournalPort,
        effects: EffectsPort,
        *,
        context: SettlementContext,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        enabled: Callable[[], bool] = settlement_enabled,
        host_offset: Callable[[], timedelta | None] = host_utc_offset,
    ) -> None:
        self.store = store
        self.journal = journal
        self.effects = effects
        self.context = context
        self.clock = clock
        self.enabled = enabled
        self.host_offset = host_offset

    def _month_reason(self, sold_at: datetime) -> str | None:
        now = self.clock().astimezone(WIB)
        if (sold_at.year, sold_at.month) != (now.year, now.month) and (
            not self.context.cross_month_approved
        ):
            return "month_boundary_unsupported"
        return None

    def _host_reason(self) -> str | None:
        # The existing quota writer computes the month start from the naive
        # machine-local clock (F576). Fail closed unless the host runs at WIB.
        return None if self.host_offset() == _WIB_OFFSET else "host_offset_not_wib"

    def screen(self, observations: Sequence[Observation]) -> list[Observation]:
        """Compare the evidence of one session before any of it is decided."""
        return screen(observations)

    def plan(
        self,
        event_id: str,
        observation: Observation,
        policy: Policy,
        *,
        local: Local | None = None,
        customer_number: str | None = None,
        item_started_at: str | None = None,
    ) -> SettlementCommand:
        """Classify the evidence and build the command, without side effects.

        `customer_number` and `item_started_at` describe the item when there is
        no journal checkpoint (a locally confirmed sale); otherwise the
        checkpoint supplies them.
        """
        context = self.context
        checkpoint = self.journal.deferred_checkpoint(event_id)
        if local is None:
            local = local_from_checkpoint(checkpoint, context.operator_id)
        if checkpoint is not None:
            customer_number = checkpoint.nik
            item_started_at = checkpoint.started_at
        evidence = Evidence(
            local,
            observation.search,
            observation.detail,
            observation.stock,
            observation.receipt,
        )
        ruling = decide(
            evidence,
            policy,
            day_safe=observation.day_safe,
            negative=observation.negative,
        )
        verdict, reason = ruling.verdict, ruling.reason
        if reason == "insufficient_evidence" and observation.detail_reason is not None:
            reason = observation.detail_reason
        hold = Verdict.AUDIT_HOLD if local is Local.CONFIRMED else Verdict.HOLD
        sold_at: datetime | None = None
        if verdict is Verdict.SOLD:
            if observation.shop_row is None:
                verdict, reason = hold, "shop_row_missing"
            else:
                sold_at = shop_time(observation.shop_row)
                if month := self._month_reason(sold_at):
                    verdict, reason = hold, month
                elif not self._within_attempt(sold_at, item_started_at):
                    # W2's resolver rejects such a time after the decision is
                    # immutable (review RQ1 D3), so hold before recording.
                    verdict, reason = hold, "shop_time_outside_attempt"
                elif counted := self._count_ruling(
                    event_id,
                    observation.customer_day,
                    local,
                    customer_number,
                    item_started_at,
                ):
                    verdict, reason = counted
                elif self.store.claimed(
                    transaction_key(observation.canonical_id), event_id
                ):
                    verdict, reason = hold, "detail_conflict"
        if (
            verdict in FINAL
            and local is not Local.NO_SALE
            and (host := self._host_reason())
        ):
            verdict, reason = hold, host
        effects: tuple[str, ...]
        if verdict in FINAL and local is Local.UNCONFIRMED:
            effects = _ATTEMPT_EFFECTS
        elif verdict is Verdict.HOLD:
            effects = _HOLD_EFFECTS
        else:
            effects = _AUDIT_EFFECTS
        return SettlementCommand(
            event_id=event_id,
            operator_id=context.operator_id,
            destination=context.destination,
            run_id=context.run_id,
            item_ref=context.item_ref,
            local=local.value,
            verdict=verdict.value,
            row=ruling.row,
            reason=reason,
            rule_version=ruling.rule_version,
            evidence_time=self.clock().isoformat(),
            shop_time=sold_at.isoformat()
            if verdict is Verdict.SOLD and sold_at
            else None,
            effects=effects,
            item_started_at=item_started_at,
            customer_number=customer_number,
            transaction_key=transaction_key(observation.canonical_id)
            if verdict is Verdict.SOLD
            else None,
        )

    def _count_ruling(
        self,
        event_id: str,
        day: CustomerDay | None,
        local: Local,
        customer_number: str | None,
        item_started_at: str | None,
    ) -> tuple[Verdict, str] | None:
        confirmed = local is Local.CONFIRMED
        if day is None:
            # A confirmed sale's own sale is already recorded locally.
            return None if confirmed else (Verdict.HOLD, "count_evidence_missing")
        listed = {peer.event_id for peer in day.attempts}
        stored_confirmed = 0
        stored_sold: set[str] = set()
        started = _wib_day(item_started_at)
        if customer_number and started is not None:
            for stored in self.store.sold_for_customer_day(customer_number, started):
                if stored.local == Local.CONFIRMED.value:
                    stored_confirmed += 1
                else:
                    stored_sold.add(stored.event_id)
        elif not confirmed:
            return Verdict.HOLD, "count_evidence_missing"
        if not confirmed and (
            not stored_sold <= listed or stored_confirmed > day.confirmed_sales
        ):
            # The caller's list would undercount M, so a row could sell twice.
            return Verdict.HOLD, "count_evidence_missing"
        not_sold = self.store.not_sold_among(listed)
        return count_ruling(
            day,
            event_id,
            local=local,
            settled_sold=stored_sold | self.store.sold_among(listed),
            settled_not_sold=not_sold,
        )

    def _within_attempt(self, sold_at: datetime, started: str | None) -> bool:
        """The shop time must lie in [attempt start, now], as W2 requires."""
        if sold_at > self.clock():
            return False
        if started is None:
            return True
        try:
            start = datetime.fromisoformat(started)
        except ValueError:
            return False
        return start.utcoffset() is not None and start <= sold_at

    def settle(
        self,
        event_id: str,
        observation: Observation,
        policy: Policy,
        *,
        local: Local | None = None,
        customer_number: str | None = None,
        item_started_at: str | None = None,
    ) -> SettlementRecord:
        """Decide once and apply. A stored final decision is replayed, not redone.

        A stored hold is replaced only by a different decision. The evidence
        time alone does not count, so an unchanged hold is not republished.
        """
        if not self.enabled():
            raise SettlementDisabled("Rekap settlement is disabled")
        existing = self.store.get(event_id)
        if existing is None or existing.command.verdict not in FINAL:
            command = self.plan(
                event_id,
                observation,
                policy,
                local=local,
                customer_number=customer_number,
                item_started_at=item_started_at,
            )
            if existing is None or (
                replace(command, evidence_time=existing.command.evidence_time)
                != existing.command
            ):
                self.store.record(command)
        self.replay(event_id)
        record = self.store.get(event_id)
        if record is None:
            raise SettlementMismatch(f"Settlement {event_id} vanished")
        return record

    def replay(self, event_id: str) -> SettlementState:
        """Resume a stored decision from its last durable step."""
        if not self.enabled():
            raise SettlementDisabled("Rekap settlement is disabled")
        record = self.store.get(event_id)
        if record is None:
            raise ValueError(f"No stored settlement for {event_id}")
        command, state = record.command, record.state
        if state is SettlementState.DECIDED:
            # Step 2: report and batch effects become durable first.
            self.effects.publish(command)
            self.store.advance(event_id, SettlementState.PUBLISHED)
            state = SettlementState.PUBLISHED
        if command.verdict not in FINAL:
            return state  # A hold stays fenced and recoverable.
        if state is SettlementState.PUBLISHED:
            if "quota" in command.effects:
                self._resolve(command)
            self.store.advance(event_id, SettlementState.RESOLVED)
            state = SettlementState.RESOLVED
        if state is SettlementState.RESOLVED:
            self.effects.acknowledge(event_id)
            self.store.complete(event_id)
            state = SettlementState.COMPLETE
        return state

    def _resolve(self, command: SettlementCommand) -> None:
        # Step 3: W2's resolver delivers a sale (or records no sale) and
        # deletes the journal row, which lifts the operator fence.
        sold = command.verdict == Verdict.SOLD
        if self.journal.deferred_checkpoint(command.event_id) is None:
            # The resolver already ran before a crash. Confirm it matches.
            if self.journal.delivered(command.event_id) != sold:
                raise SettlementMismatch(
                    f"Quota event {command.event_id} left the journal with an "
                    "outcome that differs from its settlement"
                )
            return
        # Check again at apply time: a replay can run after the WIB month
        # rolled over or on another host (review RQ1 D2 and F576).
        if (
            sold
            and command.shop_time is not None
            and (month := self._month_reason(datetime.fromisoformat(command.shop_time)))
        ):
            raise SettlementHeld(month)
        if host := self._host_reason():
            raise SettlementHeld(host)
        self.journal.resolve_deferred(
            command.event_id, confirmed_at=command.shop_time if sold else None
        )

    def replay_pending(self) -> dict[str, SettlementState]:
        """Resume every unfinished settlement. A held one keeps its state."""
        states = {}
        for record in self.store.pending():
            event_id = record.command.event_id
            try:
                states[event_id] = self.replay(event_id)
            except SettlementHeld:
                current = self.store.get(event_id)
                states[event_id] = current.state if current else record.state
        return states
