"""The observed sale result (`TransactionOutcome`) and the unconfirmed-sale error.

Shared by the sales check page and the customer loop. Moved from
`src/application/models/` in Phase R6.

Since DEC-073 a `completed` outcome also carries `SaleRouteDiagnostics`: the class
of the page route and of the container that held the return-home button. Every
field is a fixed allow-listed value, never a URL, path, query or page text.
"""

from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import parse_qs, urlsplit

SALE_UNCONFIRMED = "sale_unconfirmed"
DASHBOARD_UNUSABLE = "dashboard_unusable"
STOPPED_BY_OWNER = "stopped_by_owner"
# The reason of a held sale: the return-home button showed off the receipt route
# on the first puzzle attempt (DEC-073, F694).
COMPLETED_OFF_RECEIPT_ROUTE = "completed_off_receipt_route"


class CustomerFenceError(RuntimeError):
    """The Rekap settlement fence could not be read; the run stops before the sale.

    Here rather than in the customer loop so the account runner can recognise it
    without importing the browser workflow (DEC-091).
    """


# The sale receipt route (DEC-067, F651) and the customer-history receipt route
# (F535). Both carry a `transactionId` query key.
SALE_RECEIPT_PATH = "/merchant/app/sale/struk"
DETAIL_RECEIPT_PATH = "/merchant/app/transaction-detail"
SALE_PAGE_PATH = "/merchant/app/sale"

RouteClass = Literal["receipt", "sale_page", "other", "not_read"]
ContainerClass = Literal["dialog", "page", "not_read"]
ReceiptWait = Literal["none", "le_500ms", "le_1000ms", "le_2000ms", "timeout"]
ReviewFlag = Literal["none", "off_receipt_first_attempt"]


def classify_sale_route(url: object) -> RouteClass:
    """Return the route class of a page URL; the URL itself is never kept."""
    if not isinstance(url, str):
        return "not_read"
    parts = urlsplit(url)
    query = parse_qs(parts.query, keep_blank_values=True)
    has_transaction = bool(query.get("transactionId", [""])[0])
    if parts.path == SALE_RECEIPT_PATH and has_transaction:
        return "receipt"
    if (
        parts.path == DETAIL_RECEIPT_PATH
        and query.get("receipt") == ["true"]
        and has_transaction
    ):
        return "receipt"
    if parts.path.rstrip("/") == SALE_PAGE_PATH:
        return "sale_page"
    return "other"


def receipt_wait_bucket(waited_ms: float) -> ReceiptWait:
    """Bucket how long the route took to become the receipt route."""
    if waited_ms <= 0:
        return "none"
    if waited_ms <= 500:
        return "le_500ms"
    if waited_ms <= 1000:
        return "le_1000ms"
    return "le_2000ms"


@dataclass(frozen=True, slots=True)
class SaleRouteDiagnostics:
    """Where the return-home button was seen (DEC-073). Allow-listed values only."""

    route: RouteClass
    route_settled: RouteClass
    container: ContainerClass
    receipt_wait: ReceiptWait
    review_flag: ReviewFlag = "none"

    def log_fields(self) -> dict[str, str]:
        return {
            "outcome_route": self.route,
            "outcome_route_settled": self.route_settled,
            "return_home_container": self.container,
            "receipt_wait": self.receipt_wait,
            "review_flag": self.review_flag,
        }


@dataclass(frozen=True, slots=True)
class TransactionOutcome:
    """Observed sale result, independent of CAPTCHA completion.

    These are observation states, not new persisted report statuses. Business
    rejections retain the reporter's existing skip categories. `diagnostics` is
    evidence about the result, not part of it, so it is left out of equality.
    """

    status: Literal["completed", "blocked", "unknown"]
    reason: str = ""
    evidence: str = ""
    diagnostics: SaleRouteDiagnostics | None = field(default=None, compare=False)

    @property
    def success_confirmed(self) -> bool:
        return self.status == "completed" and bool(self.evidence.strip())


def requires_receipt_review(outcome: TransactionOutcome, puzzle_attempts: int) -> bool:
    """DEC-073: a completion off the receipt route on the first puzzle attempt is held.

    After a puzzle retry the sale stands on any route (F696). An outcome without
    diagnostics (no route was read by the sale page) is never held.
    """
    diagnostics = outcome.diagnostics
    return (
        diagnostics is not None
        and diagnostics.route_settled != "receipt"
        and puzzle_attempts < 2
    )


class TransactionConfirmationError(RuntimeError):
    """A submitted sale has no confirmed outcome; automatic replay is unsafe."""


class UnconfirmedSaleRequiresReview(RuntimeError):
    """Stop the operator until the submitted sale's receipt has been checked."""

    def __init__(self) -> None:
        super().__init__(
            "Check the submitted sale in Rekap Penjualan before running this operator again."
        )
