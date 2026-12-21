"""Every customer status TaskBot stores, with its table code and its queue rule.

One table for the whole chain (status plan P1, DEC-089, DEC-090). The operator-table sync
maps a report item status with `rule_for`. Tests check the queue SQL
(`db_query/queries/db2-customer-selection-preview.sql`) and
`batch_store.REQUEUE_BLOCKED_STATUSES` against `QUEUE_RULES`, so a description added here
needs its queue rule in both places.

Queue rules, as the queue SQL applies them to the stored description:

- `never`: the customer is never offered again, also after a not-sold settlement.
- `owner_review`: the same, with a review reason, until the owner changes the row.
- `next_month`: offered again from the next month.
- `next_day`: offered again from the next day. Quota rules still apply.

Stored rows keep their old description, so a description is never removed: a retired one
stays in `QUEUE_RULES` with its rule (`Transaction skipped`).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

type QueueRule = Literal["never", "owner_review", "next_month", "next_day"]
type Fallback = Literal["unknown_skip", "error_text", "unknown_status"]


@dataclass(frozen=True, slots=True)
class StatusRule:
    code: int
    description: str
    queue: QueueRule


SUCCESSFUL = StatusRule(200, "Transaction successful", "next_day")
NIK_PARSING_FAILED = StatusRule(422, "NIK parsing failed", "owner_review")
# Written only by the owner's release step (`nik_parsing_release`), never by a sync.
NIK_PARSING_RELEASED = StatusRule(
    422, "NIK parsing failed, released after owner check", "next_day"
)
# Status Q3: a skip type without its own entry waits for the owner's decision.
UNKNOWN_SKIP = StatusRule(400, "Unknown skip, needs owner check", "owner_review")
# Status Q4 keeps both fallbacks. Code 500 never replaces an existing row (DEC-086).
TRANSACTION_ERROR = StatusRule(500, "Transaction error", "next_day")
UNKNOWN_STATUS = StatusRule(520, "Unknown transaction status", "next_day")
# Written for every unknown skip type before DEC-090. Only stored rows still carry it.
RETIRED_SKIPPED = StatusRule(400, "Transaction skipped", "never")

# Keys are lowercase: the sync lowercases a status first, and some producers write mixed
# case (`classification.py`).
ITEM_STATUSES = MappingProxyType(
    {
        "completed": SUCCESSFUL,
        "success": SUCCESSFUL,
        "successful": SUCCESSFUL,
        "skipped_max_kuota": StatusRule(409, "Max kuota reached", "next_month"),
        "skipped_out_of_stock": StatusRule(
            409, "Sellable stock unavailable", "next_day"
        ),
        "skipped_cannot_transact": StatusRule(
            409, "Unable to perform transaction", "never"
        ),
        "skipped_fraud": StatusRule(409, "NIK blocked due to suspected fraud", "never"),
        "skipped_not_registered": StatusRule(404, "Consumer not registered", "never"),
        "skipped_registration_request_limited": StatusRule(
            429, "Consumer registration request limit reached", "next_day"
        ),
        "failed_puzzle_solve": StatusRule(422, "Puzzle solving failed", "next_day"),
        "skipped_nik_parsing_failed": NIK_PARSING_FAILED,
        # Status Q2: its own description, never queued again as before.
        "skipped_nik_mismatch": StatusRule(400, "Consumer NIK mismatch", "never"),
        "skipped_need updated customer data": StatusRule(
            422, "Consumer data needs update", "never"
        ),
        "skipped_nik is not yet 17 years old": StatusRule(
            422, "Consumer is under 17", "never"
        ),
        "skipped_the registered customer's nik is invalid": StatusRule(
            422, "Registered consumer NIK is invalid", "never"
        ),
        "skipped_customers cannot transact at this base": StatusRule(
            409, "Consumer cannot transact at this base", "never"
        ),
        # DEC-089 T1: never queued again, also after a not-sold settlement.
        "skipped_the customer's nik indicates an unusual transaction at another base with an unusual distance and close time.": StatusRule(
            409, "Unusual transaction at another base", "never"
        ),
        "error": TRANSACTION_ERROR,
    }
)

_FALLBACKS: dict[Fallback, StatusRule] = {
    "unknown_skip": UNKNOWN_SKIP,
    "error_text": TRANSACTION_ERROR,
    "unknown_status": UNKNOWN_STATUS,
}

# Every description a row can hold, with its queue rule.
QUEUE_RULES = MappingProxyType(
    {
        rule.description: rule.queue
        for rule in (
            *ITEM_STATUSES.values(),
            *_FALLBACKS.values(),
            NIK_PARSING_RELEASED,
            RETIRED_SKIPPED,
        )
    }
)


def descriptions(queue: QueueRule) -> frozenset[str]:
    """The stored descriptions with this queue rule."""
    return frozenset(
        description for description, rule in QUEUE_RULES.items() if rule == queue
    )


def normalize(status: object) -> str:
    """The status as the sync reads it: trimmed and lowercased, `unknown` when empty."""
    return str(status or "").strip().lower() or "unknown"


def fallback_of(status: str) -> Fallback | None:
    """Which fallback maps this lowercased status, or None when it has its own entry.

    The order is fixed: a `skipped_*` status that contains `error` is an unknown skip.
    """
    if status in ITEM_STATUSES:
        return None
    if status.startswith("skipped_"):
        return "unknown_skip"
    if "error" in status:
        return "error_text"
    return "unknown_status"


def rule_for(status: str) -> StatusRule:
    """The table code, description and queue rule of a lowercased item status."""
    fallback = fallback_of(status)
    return ITEM_STATUSES[status] if fallback is None else _FALLBACKS[fallback]


def fallback_counts(counts: Mapping[str, int]) -> dict[str, int]:
    """How many report items fell to each fallback, by raw item status (Status Q4).

    The run report shows these so a status without its own entry stays visible.
    """
    totals: dict[str, int] = dict.fromkeys(_FALLBACKS, 0)
    for status, count in counts.items():
        fallback = fallback_of(normalize(status))
        if fallback is not None:
            totals[fallback] += count
    return totals
