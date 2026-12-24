"""Request and response models of the operator API. The OpenAPI document comes from these.

Every request model forbids unknown fields and uses strict types, so a JSON number is never
accepted where a string is expected. All examples are synthetic.
"""

from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    WithJsonSchema,
    model_validator,
)

from src.controllers.rekap_capture_files import ClickFailure, StoppedReason
from src.controllers.rekap_correction import ALL_CHECKS, CheckName
from src.database.operator_customer_views import SEARCH_LIMIT, SearchArea, SearchSort
from src.shared.owner_passphrase import MAX_LENGTH
from src.shared.wait_times import (
    LOGIN_STOCK,
    PUZZLE_IMAGE,
    PUZZLE_RESULT,
    SALE_RESULT,
    WAIT_TIMES,
    WaitProblem,
    WaitTime,
)

_STRICT = ConfigDict(extra="forbid", strict=True)
OperatorId = Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,63}$", examples=["operator_01"])


class ErrorItem(BaseModel):
    position: int | None = Field(
        default=None, description="Position in a list, from 1."
    )
    field: str | None = Field(default=None, description="The request field concerned.")
    reason: str


class ErrorBody(BaseModel):
    code: str = Field(examples=["invalid_input"])
    message: str
    items: list[ErrorItem] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    """Every error. It never contains a customer number, email, PIN, token or path."""

    error: ErrorBody


class Health(BaseModel):
    status: Literal["ok"]


# --- Settings ----------------------------------------------------------------------------


_NOT_INSTALLED = " null until migration 013 is installed; runs then keep the default."
_NO_PROOF = " A longer wait does not prove that no sale happened."


class WaitRangeOut(BaseModel):
    """What one wait time may be. All values are seconds."""

    field: str = Field(examples=[SALE_RESULT.field])
    default_seconds: float = Field(description="Also the lowest allowed value.")
    slow_from_seconds: float = Field(
        description="Suggested from here when the connection or the shop is slow."
    )
    slow_to_seconds: float = Field(description="Suggested up to here.")
    maximum_seconds: float


class SettingWarning(BaseModel):
    """A value that was replaced. The value that was sent is never repeated."""

    field: str = Field(examples=[SALE_RESULT.field])
    reason: WaitProblem
    used_seconds: float = Field(description="The default, which was saved instead.")


def _wait_ranges() -> list[WaitRangeOut]:
    return [
        WaitRangeOut(
            field=wait.field,
            default_seconds=wait.default_seconds,
            slow_from_seconds=wait.slow_seconds[0],
            slow_to_seconds=wait.slow_seconds[1],
            maximum_seconds=wait.maximum_seconds,
        )
        for wait in WAIT_TIMES
    ]


class SettingsOut(BaseModel):
    url_application: str = Field(examples=["https://your-app.example"])
    headless: bool
    mask_nik: bool = Field(
        title="Mask customer numbers",
        description="Mask customer numbers in reports, logs and the API.",
    )
    max_concurrent_accounts: int | None = Field(description="null means no cap.")
    customer_update_min_interval_seconds: float
    customer_update_jitter_seconds: float
    max_batch_size: int
    batch_retention_days: int
    max_attempts: int = Field(
        description="Attempts per customer after technical failures."
    )
    database_queue_enabled: bool = Field(
        description="Off until the DB6 cutover is approved."
    )
    wait_puzzle_result_seconds: float | None = Field(
        description="How long the puzzle may take to disappear after the slider is "
        "released, on every attempt." + _NOT_INSTALLED + _NO_PROOF
    )
    wait_puzzle_image_seconds: float | None = Field(
        description="How long each of the first two puzzle pictures may take after the "
        "sale click. Later attempts keep the default." + _NOT_INSTALLED
    )
    wait_sale_result_seconds: float | None = Field(
        description="How long the return-home button may take after the puzzle."
        + _NOT_INSTALLED
    )
    wait_login_stock_seconds: float | None = Field(
        description="How long the stock figure may take after a run's first login."
        + _NOT_INSTALLED
    )
    wait_ranges: list[WaitRangeOut] = Field(
        default_factory=_wait_ranges,
        description="The default, the suggestion for a slow connection or shop, and the "
        "maximum of each wait time.",
    )
    warnings: list[SettingWarning] = Field(
        default_factory=list,
        description="Only after a change: the wait times whose value was invalid and was "
        "replaced by the default.",
    )
    version: int = Field(description="Send it back in If-Match when changing settings.")
    updated_at: datetime


def _wait_schema(wait: WaitTime) -> WithJsonSchema:
    return WithJsonSchema(
        {
            "anyOf": [
                {
                    "type": "number",
                    "minimum": wait.default_seconds,
                    "maximum": wait.maximum_seconds,
                },
                {"type": "null"},
            ],
            "description": f"Seconds. Default {wait.default_seconds:g}. Suggested for a "
            f"slow connection or shop: {wait.slow_seconds[0]:g} to "
            f"{wait.slow_seconds[1]:g}. null, or anything else that is sent here, saves "
            "the default instead and is named in `warnings`.",
        }
    )


class SettingsPatch(BaseModel):
    """Only the fields to change; `max_concurrent_accounts: null` removes the cap.

    Changes apply to runs that start afterwards. An invalid wait time (`wait_*`) is not
    refused: its default is saved and `warnings` in the answer says so. Every other invalid
    field refuses the whole change.
    """

    model_config = _STRICT

    url_application: str | None = None
    headless: bool | None = None
    mask_nik: bool | None = Field(default=None, title="Mask customer numbers")
    max_concurrent_accounts: int | None = Field(default=None, ge=1)
    customer_update_min_interval_seconds: float | None = Field(default=None, ge=0)
    customer_update_jitter_seconds: float | None = Field(default=None, ge=0)
    max_batch_size: int | None = Field(default=None, ge=1, le=50_000)
    batch_retention_days: int | None = Field(default=None, ge=1, le=3650)
    max_attempts: int | None = Field(default=None, ge=1, le=10)
    database_queue_enabled: bool | None = None
    # Any JSON value: the controller replaces an invalid one by the default (DEC-107).
    wait_puzzle_result_seconds: Annotated[Any, _wait_schema(PUZZLE_RESULT)] = None
    wait_puzzle_image_seconds: Annotated[Any, _wait_schema(PUZZLE_IMAGE)] = None
    wait_sale_result_seconds: Annotated[Any, _wait_schema(SALE_RESULT)] = None
    wait_login_stock_seconds: Annotated[Any, _wait_schema(LOGIN_STOCK)] = None


class SettingsChange(BaseModel):
    version: int
    changed_at: datetime
    changes: dict[str, dict[str, Any]]


# --- Operators ---------------------------------------------------------------------------


class OperatorOut(BaseModel):
    operator_id: str = Field(examples=["operator_01"])
    display_name: str = Field(examples=["First Operator"])
    legacy_table: str = Field(examples=["OPERATOR_1"], description="The quota table.")
    active: bool
    has_credentials: bool
    credentials_updated_at: datetime | None
    created_at: datetime
    updated_at: datetime


class CustomerStateOut(BaseModel):
    nik: str = Field(
        title="Customer number",
        description="Customer number, masked according to the current mask_nik setting.",
        examples=["357305****000001"],
    )
    name: str | None = Field(
        description="Customer name as stored.", examples=["Example Customer"]
    )
    updated_at: datetime | None = Field(
        description="Last recorded process/update time as a UTC instant.",
        examples=["2026-11-30T17:00:00Z"],
    )
    status_description: str | None = Field(
        description="Last stored status description.", examples=["Max kuota reached"]
    )
    status_code: int | None = Field(
        description="Last stored numeric status code.", examples=[0]
    )
    last_transaction_at: datetime | None = Field(
        description="Last recorded sale time as a UTC instant.",
        examples=["2026-11-29T05:00:00Z"],
    )
    quota: int | None = Field(description="Stored KUOTA value.", examples=[2])


class QueuePreviewRowOut(CustomerStateOut):
    position: int | None = Field(
        description="One-based processing position. Null means the row is held for review.",
        examples=[1],
    )
    reason: str = Field(
        description="DB2 priority or review reason.", examples=["New customer"]
    )


class QueuePreviewOut(BaseModel):
    business_day: date = Field(
        description="WIB date used by DB2.", examples=["2026-12-01"]
    )
    first_processing_day: bool = Field(
        description="Whether the first-processing-day priority was applied.",
        examples=[False],
    )
    eligible_count: int = Field(
        description="Total eligible inside-area records before applying the limit.",
        examples=[120],
    )
    total_count: int = Field(
        description="Total inside-area records, including rows held for review, before applying the limit.",
        examples=[123],
    )
    rows: list[QueuePreviewRowOut] = Field(
        description="Up to 100 inside-area records in DB2 order, eligible first."
    )


class AnomalyRowOut(CustomerStateOut):
    """One customer that the three-month rule keeps out of the database queue."""

    review_id: uuid.UUID = Field(
        description="Names this review in the return request. It is not a customer number."
    )
    fingerprint: str = Field(
        description="What the owner reviewed. Send it back in If-Match.",
        examples=["0" * 64],
    )
    first_month: date = Field(
        description="First day of the streak's first WIB month.",
        examples=["2027-01-01"],
    )
    last_month: date = Field(
        description="First day of the streak's last WIB month.", examples=["2027-03-01"]
    )
    month_count: int = Field(
        description="Months in the streak, at least 3.", examples=[3]
    )


class AnomalyListOut(BaseModel):
    business_day: date = Field(
        description="WIB date of this reading.", examples=["2027-04-01"]
    )
    recording: Literal[
        "not_installed", "unreadable", "stopped", "collecting", "active"
    ] = Field(
        description="Whether the rule can work. `not_installed`: migration 010 is "
        "missing. `unreadable`: the preview login has no access, and once three complete "
        "months exist there is no database queue either. `stopped`: the owner "
        "stopped the recording for this operator. `collecting`: this operator does not "
        "have three complete months yet. In both, a customer can still wait because of "
        "months recorded for the other operator."
    )
    recording_since: datetime | None = Field(
        description="When the monthly recording began for this operator."
    )
    first_review_day: date | None = Field(
        description="The first WIB day on which this operator can have three complete "
        "months.",
        examples=["2027-04-01"],
    )
    limit: int = Field(description="Maximum rows on this page.", examples=[100])
    offset: int = Field(description="Number of rows to skip.", examples=[0])
    total: int = Field(description="Customers waiting for the owner.", examples=[1])
    rows: list[AnomalyRowOut] = Field(description="Oldest streak first.")


class AnomalyReturnIn(BaseModel):
    model_config = _STRICT

    decision: Literal["return_to_queue"] = Field(
        description="The explicit confirmation: the owner reviewed this customer and "
        "returns them to the queue. No other value is accepted."
    )
    source: Literal["gui", "api", "cli"] = Field(
        default="api",
        description="The client's own label. It does not prove who decided.",
    )


class AnomalyReturnOut(BaseModel):
    review_id: uuid.UUID
    returned_at: datetime
    counts_again_from: date = Field(
        description="The first WIB month that can count toward a new streak.",
        examples=["2027-05-01"],
    )


class DailyCustomerListOut(BaseModel):
    day: date = Field(description="WIB date queried.", examples=["2026-12-01"])
    limit: int = Field(
        description="Maximum number of rows on this page.", examples=[100]
    )
    offset: int = Field(description="Number of rows to skip.", examples=[0])
    total: int = Field(description="Total matching rows for the day.", examples=[1])
    rows: list[CustomerStateOut] = Field(
        description="Inside-area records in ascending updated_at and customer number order."
    )


def parse_wib_day(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, str):
        day = date.fromisoformat(value)
        if day.isoformat() == value:
            return day
    raise ValueError("Enter a date as YYYY-MM-DD.")


type WibDay = Annotated[date | None, BeforeValidator(parse_wib_day)]
type LegacyInteger = Annotated[int, Field(strict=True, ge=-(2**31), le=2**31 - 1)]


class CustomerSearchIn(BaseModel):
    model_config = _STRICT

    operator_ids: list[Annotated[str, OperatorId]] | None = Field(
        default=None,
        min_length=1,
        max_length=2,
        description="Registry IDs to search. Omit to search both legacy tables.",
        examples=[["operator_01"]],
    )
    area: SearchArea = Field(
        default="all",
        description="Outside applies the saved status exclusions and KUOTA <= 5.",
        examples=["outside"],
    )
    statuses: (
        list[Annotated[str, Field(max_length=200, pattern=r"^[^\x00]*$")]] | None
    ) = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Exact STATUS_CODE_DESCRIPTION values. Empty text matches a blank status.",
        examples=[["Max kuota reached"]],
    )
    exclude_statuses: (
        list[Annotated[str, Field(max_length=200, pattern=r"^[^\x00]*$")]] | None
    ) = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Exact STATUS_CODE_DESCRIPTION values to exclude. Exclusions take precedence over inclusions.",
        examples=[["Consumer not registered"]],
    )
    status_codes: list[LegacyInteger] | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description="Exact integer STATUS_CODE values.",
        examples=[[409, 422]],
    )
    quota_min: LegacyInteger | None = Field(
        default=None, description="Inclusive KUOTA lower bound.", examples=[1]
    )
    quota_max: LegacyInteger | None = Field(
        default=None, description="Inclusive KUOTA upper bound.", examples=[5]
    )
    max_quota_min: LegacyInteger | None = Field(
        default=None, description="Inclusive MAX_KUOTA lower bound.", examples=[2]
    )
    max_quota_max: LegacyInteger | None = Field(
        default=None, description="Inclusive MAX_KUOTA upper bound.", examples=[10]
    )
    updated_from: WibDay = Field(
        default=None,
        description="First WIB date to include (YYYY-MM-DD).",
        examples=["2026-12-01"],
    )
    updated_to: WibDay = Field(
        default=None,
        description="Last WIB date to include (YYYY-MM-DD).",
        examples=["2026-12-02"],
    )
    customer_numbers: list[Annotated[str, Field(pattern=r"^[0-9]{16}$")]] | None = (
        Field(
            default=None,
            min_length=1,
            max_length=100,
            description="One to 100 customer numbers as 16 ASCII digits each. Send only in the JSON body.",
            examples=[["0000000000000001"]],
        )
    )
    sort: SearchSort = Field(
        default="updated_newest",
        description="Order by updated time, or by MAX_KUOTA ascending and latest update first. Ties use source table and numeric customer number.",
        examples=["updated_newest"],
    )
    limit: int = Field(
        default=SEARCH_LIMIT,
        ge=1,
        le=SEARCH_LIMIT,
        description="Maximum rows per page.",
        examples=[100],
    )
    offset: int = Field(
        default=0,
        ge=0,
        le=2**63 - 1,
        description="Matching rows to skip.",
        examples=[0],
    )

    @model_validator(mode="after")
    def check_ranges_and_operators(self) -> Self:
        if self.operator_ids is not None and len(set(self.operator_ids)) != len(
            self.operator_ids
        ):
            raise ValueError("Operator IDs must be distinct.")
        for minimum, maximum in (
            (self.quota_min, self.quota_max),
            (self.max_quota_min, self.max_quota_max),
        ):
            if minimum is not None and maximum is not None and minimum > maximum:
                raise ValueError(
                    "Quota lower bounds must not exceed their upper bounds."
                )
        if (
            self.updated_from is not None
            and self.updated_to is not None
            and self.updated_from > self.updated_to
        ):
            raise ValueError("The starting day must not follow the ending day.")
        return self


class CustomerSearchRowOut(CustomerStateOut):
    source_table: str = Field(
        description="Legacy table containing the row.", examples=["OPERATOR_1"]
    )


class CustomerSearchOut(BaseModel):
    limit: int = Field(
        description="Maximum number of rows on this page.", examples=[100]
    )
    offset: int = Field(description="Number of matching rows skipped.", examples=[0])
    total: int = Field(
        description="Total matching records across the selected tables before paging.",
        examples=[1],
    )
    rows: list[CustomerSearchRowOut] = Field(
        description="Matching customer records in the requested sort order."
    )


class CustomerStatusGroupOut(BaseModel):
    source_table: str = Field(
        description="Legacy table containing this group.", examples=["OPERATOR_1"]
    )
    operator: str | None = Field(
        description="Stored OPERATOR value.", examples=["Example Operator"]
    )
    conflict: bool | None = Field(description="Stored CONFLICT flag.", examples=[False])
    status_code: int | None = Field(
        description="Stored numeric status code.", examples=[409]
    )
    status_description: str | None = Field(
        description="Stored status description.", examples=["Max kuota reached"]
    )
    count: int = Field(description="Number of rows in this group.", examples=[10])


class CustomerStatusCountsOut(BaseModel):
    totals: dict[str, int] = Field(
        description="Row counts per table, including empty tables.",
        examples=[{"OPERATOR_1": 10, "OPERATOR_2": 0}],
    )
    groups: list[CustomerStatusGroupOut] = Field(
        description="Counts for each combination of source table, stored operator, conflict, status code and status description."
    )


type DedupeFingerprint = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type DedupeTable = Literal["OPERATOR_1", "OPERATOR_2"]


class DedupeApprovalIn(BaseModel):
    model_config = _STRICT

    pair_id: DedupeFingerprint
    operator_approved: bool = Field(
        description="The affected operator approved this transfer."
    )


class DedupePlanIn(BaseModel):
    model_config = _STRICT

    snapshot_id: DedupeFingerprint
    selections: list[DedupeApprovalIn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def check_approvals(self) -> Self:
        if not all(item.operator_approved for item in self.selections):
            raise ValueError("Operator approval is required for each selected pair.")
        return self


class DedupeConfirmIn(BaseModel):
    model_config = _STRICT

    owner_confirmed: bool = Field(
        description="The owner confirms the exact planned deletions."
    )
    no_cli_active: bool = Field(
        description="No CLI run is active. Keep it stopped until the maintenance job finishes."
    )

    @model_validator(mode="after")
    def check_confirmation(self) -> Self:
        if not self.owner_confirmed or not self.no_cli_active:
            raise ValueError("Confirm the plan and that no CLI run is active.")
        return self


class DedupePairRefOut(BaseModel):
    pair_id: DedupeFingerprint
    nik: str = Field(
        title="Customer number",
        description="Customer number using the current display mask.",
    )
    area: Literal["inside", "outside"]


class DedupeSideOut(BaseModel):
    updated_at: datetime | None
    last_transaction_at: datetime | None
    previous_transaction_at: datetime | None
    quota: int | None
    status_code: int | None
    status_description: str | None


class DedupePairOut(DedupePairRefOut):
    keep_table: DedupeTable | None
    safe: bool
    held_reason: str | None
    operator_1: DedupeSideOut
    operator_2: DedupeSideOut


type DedupeAllocation = dict[Literal["inside", "outside"], tuple[int, int]]


class DedupePreviewOut(BaseModel):
    snapshot_id: DedupeFingerprint = Field(
        description="Use this snapshot ID when paging and planning."
    )
    total: int
    limit: int
    offset: int
    allocation: DedupeAllocation = Field(
        description="Per-area row counts in OPERATOR_1, OPERATOR_2 order."
    )
    rows: list[DedupePairOut]


class DedupePlanOut(BaseModel):
    plan_id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    selected_count: int
    allocation_before: DedupeAllocation
    allocation_after: DedupeAllocation


def _only_true(value: object) -> object:
    if value is not True:
        raise ValueError("Confirm the request.")
    return value


class MaintenanceConfirmIn(BaseModel):
    """No path, table, database or upload: the server knows them from its own records."""

    model_config = _STRICT

    # A plain Literal[True] also accepts the number 1.
    owner_confirmed: Annotated[Literal[True], BeforeValidator(_only_true)] = Field(
        description="The owner reviewed this request. No other value is accepted."
    )


class TableCountsOut(BaseModel):
    created: int
    existing: int


class SyncCountsOut(BaseModel):
    rows: int = Field(description="Report rows. The other four numbers add up to it.")
    updated: int = Field(description="Customers whose latest status was missing.")
    sales_added: int = Field(description="Sales that were missing, added to the quota.")
    unchanged: int = Field(description="Rows the database already knew.")
    held: int = Field(
        description="Rows left alone, because the database may know them in another form "
        "or somebody removed the customer. Nothing was changed for them."
    )


class MaintenanceJobOut(BaseModel):
    job_id: uuid.UUID
    kind: Literal["database_init", "report_sync"]
    status: Literal[
        "queued",
        "running",
        "succeeded",
        "failed",
        "refused",
        "expired",
        "interrupted",
        "cancelled",
    ]
    operator_id: str | None = Field(description="Only for a report synchronization.")
    run_id: uuid.UUID | None = Field(description="Only for a report synchronization.")
    report_run_id: str | None = Field(description="The report that is synchronized.")
    operator_table: str | None = Field(description="The table recorded at the request.")
    result_code: str | None = Field(description="A fixed code once the job has ended.")
    tables: TableCountsOut | None = Field(
        description="After a successful initialization."
    )
    report: SyncCountsOut | None = Field(
        description="After a successful synchronization."
    )
    waits: int = Field(description="Polls on which something else was busy.")
    queued_at: datetime
    expires_at: datetime = Field(description="A job still queued then never starts.")
    started_at: datetime | None
    finished_at: datetime | None


class DedupeJobOut(BaseModel):
    job_id: uuid.UUID
    plan_id: uuid.UUID
    status: Literal["queued", "succeeded", "refused", "cancelled"]
    queued_at: datetime
    finished_at: datetime | None
    admission_wait_polls: int = Field(
        default=0, description="Polls deferred by a busy maintenance lock."
    )
    result: dict[str, Any] | None = Field(
        description="Deletion counts and allocation, or a refusal reason and optional folder count."
    )
    reappeared_pairs: list[DedupePairRefOut] | None = Field(
        default=None,
        description="Selected pairs that now overlap again. Present on successful job status.",
    )


class OperatorCreate(BaseModel):
    model_config = _STRICT

    operator_id: str = OperatorId
    display_name: str = Field(min_length=1, max_length=200, examples=["First Operator"])
    legacy_table: str | None = Field(
        default=None,
        pattern=r"^OPERATOR_[1-9][0-9]{0,5}$",
        description="Omit to take the next free OPERATOR_<n>.",
    )
    active: bool = True
    email: SecretStr | None = Field(
        default=None, examples=["first.operator@example.com"]
    )
    pin: SecretStr | None = Field(default=None, examples=["123456"])


class OperatorPatch(BaseModel):
    model_config = _STRICT

    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    legacy_table: str | None = Field(
        default=None, pattern=r"^OPERATOR_[1-9][0-9]{0,5}$"
    )
    active: bool | None = None


class CredentialsIn(BaseModel):
    """Write-only. Stored encrypted; no route ever returns them."""

    model_config = _STRICT

    email: SecretStr = Field(examples=["first.operator@example.com"])
    pin: SecretStr = Field(examples=["123456"])


class OperatorDeleted(BaseModel):
    operator_id: str
    result: Literal["deleted", "deactivated"] = Field(
        description="An operator with batches or runs is deactivated instead of deleted."
    )


# --- Batches -----------------------------------------------------------------------------


CustomerNumbers = Annotated[
    str,
    Field(
        max_length=900_000,
        description=(
            "Comma-separated, like NIK_n in .env, at most max_batch_size entries. Each "
            "entry must be exactly 16 ASCII digits, with no spaces; any other entry is "
            "skipped, not rejected."
        ),
        examples=["0000000000000001,0000000000000002,0000000000000003"],
    ),
]


class BatchCreate(BaseModel):
    model_config = _STRICT

    customer_numbers: CustomerNumbers


class BatchCounts(BaseModel):
    pending: int = 0
    in_run: int = 0
    done: int = 0
    skipped: int = 0
    held: int = Field(
        default=0,
        exclude_if=lambda value: value == 0,
        description="Items whose sale stayed Unverified under Rekap settlement; never "
        "retried. Omitted when zero.",
    )
    skip_reasons: dict[str, int] = Field(
        default_factory=dict, examples=[{"already_in_database": 1, "invalid_format": 2}]
    )
    outcomes: dict[str, int] = Field(default_factory=dict, examples=[{"completed": 10}])


class BatchOut(BaseModel):
    batch_id: uuid.UUID
    operator_id: str
    status: Literal["open", "finished", "expired"]
    total_count: int = Field(
        description="All entries of the list, skipped ones included."
    )
    pending_count: int = Field(description="Entries still to be processed.")
    counts: BatchCounts
    submitted_at: datetime
    last_activity_at: datetime
    finished_at: datetime | None


class BatchItemOut(BaseModel):
    position: int
    customer_number: str | None = Field(
        description="Shown like the report files (masked when mask_nik is on); null for "
        "an invalid or empty entry, whose value is never stored."
    )
    state: Literal["pending", "in_run", "done", "skipped", "held"] = Field(
        description="held: the sale stayed Unverified under Rekap settlement; the item "
        "is never retried and keeps its batch open."
    )
    skip_reason: str | None
    outcome: str | None
    attempts: int


# --- Runs --------------------------------------------------------------------------------


RunArea = Literal["inside", "outside"]
OperatorIdValue = Annotated[str, OperatorId]


class OutsideSalesIn(BaseModel):
    """Confirmed sales for this WIB month and the operator's outside selection state."""

    model_config = _STRICT

    inside: int = Field(ge=0)
    outside: int = Field(ge=0)
    closed: bool


class RunCreate(BaseModel):
    model_config = _STRICT

    source: Literal["batch", "database_queue"] = "batch"
    # FastAPI validates the parsed JSON object, so a strict UUID would refuse the string.
    batch_id: uuid.UUID | None = Field(default=None, strict=False)
    max_items: int | None = Field(
        default=None, ge=1, le=50_000, description="Omit to take all pending items."
    )
    first_processing_day: bool = Field(
        default=False, description="database_queue only: the month-start priorities."
    )

    area: RunArea = Field(default="inside", description="database_queue only.")
    outside_sales: OutsideSalesIn | None = Field(
        default=None, description="Required for outside selection."
    )


class RunAllCreate(BaseModel):
    model_config = _STRICT

    area: RunArea = Field(default="inside", description="Database mode only.")
    first_processing_day: bool = Field(default=False, description="Database mode only.")
    max_items: int | None = Field(default=None, ge=1, le=50_000)
    outside_sales: dict[OperatorIdValue, OutsideSalesIn] = Field(
        default_factory=dict,
        description="Confirmed sales by operator for outside selection.",
    )
    customer_numbers: dict[OperatorIdValue, CustomerNumbers] = Field(
        default_factory=dict, description="Inline batches by operator in input mode."
    )
    operator_ids: list[OperatorIdValue] | None = Field(
        default=None, min_length=1, description="Omit to consider all operators."
    )
    # Sent as null or empty it is refused: it must never fall back to a run of all
    # operators. Only an omitted field means that no batch is named.
    batch_ids: dict[OperatorIdValue, Annotated[uuid.UUID, Field(strict=False)]] = Field(
        default_factory=dict,
        min_length=1,
        description="One open batch by operator, with the database switch on or off. "
        "Takes only `max_items` beside it. If one batch cannot run, nothing is queued.",
    )


class RekapSettlementOut(BaseModel):
    revision: int = Field(description="Number of recorded settlement decisions.")
    publication: Literal["complete", "pending"] = Field(
        description="pending while the summary has not yet been rebuilt with the "
        "latest decisions."
    )
    outcomes: dict[str, int] = Field(
        description="Decisions for sold, not_sold, unverified_hold and audit_hold."
    )
    held: int = Field(
        description="Unverified sales held from retry: undecided or decided as unverified_hold."
    )
    audit_holds: int = Field(
        description="Terminal local outcomes flagged for review; the outcome is kept."
    )
    effective_counts: dict[str, int] = Field(
        description="Status counts after applying the decisions. A sale settled as "
        "not sold counts as no_sale."
    )
    reason_counts: dict[str, int] = Field(
        description="Counts of settlement reason codes."
    )


class RekapHoldOut(BaseModel):
    run_id: uuid.UUID = Field(description="The application run that held the sale.")
    held_at: datetime = Field(
        description="When the hold was published, in WIB (+07:00).",
        examples=["2026-12-05T23:59:00+07:00"],
    )
    customer_number: str = Field(
        description="Masked: the first six and last six digits, the middle four hidden.",
        examples=["999900****000001"],
    )
    age_seconds: int = Field(description="Whole seconds since `held_at`.")
    overdue: bool = Field(
        description="True from 00:00 WIB on the day after the hold day. Computed from the exact hold time, not from `age_seconds`, which is informational."
    )


class RekapOperatorHoldsOut(BaseModel):
    operator_id: str
    open_count: int = Field(description="All open holds of this operator.")
    overdue_count: int = Field(
        description="Open holds from an earlier WIB day: a hold made on day D is overdue from 00:00 WIB on day D+1 (needs action)."
    )
    oldest_age_seconds: int | None = Field(description="Age of the oldest open hold.")
    holds: list[RekapHoldOut] = Field(
        description="Oldest first, at most `limit` per operator; counts are totals."
    )


class RekapHoldsOut(BaseModel):
    """Open Rekap holds. A hold never expires on its own (Operator API Q25, DEC-063)."""

    enabled: bool = Field(
        description="False when `TASKBOT_REKAP_SETTLEMENT` is off: nothing was read."
    )
    checked_at: datetime = Field(description="The time of this reading, in WIB.")
    operators: list[RekapOperatorHoldsOut]


class RunOutcomeCountsOut(BaseModel):
    """One run's outcome split; null means the count could not be read, never zero."""

    requested: int | None = Field(
        description="Customers the run was asked to process (held ones excluded)."
    )
    processed: int | None
    remaining: int | None = Field(description="Requested but not processed.")
    completed: int | None
    transaction_errors: int | None = Field(
        description="Sale attempts that ended in an error or a failed puzzle."
    )
    customers_skipped: int | None = Field(
        description="Customers skipped by a shop rule, without out of stock."
    )
    out_of_stock: int | None = Field(
        description="Customers skipped because the sellable stock was empty."
    )
    unconfirmed: int | None = Field(
        description="Sales whose result was not confirmed (sale_unconfirmed)."
    )


class RekapFenceOut(BaseModel):
    """The run's Rekap hold checks and in-run settlement, as counts and codes."""

    selection_held: int | None = Field(
        description="Customers the database selection left out for a Rekap hold."
    )
    sale_step_held: int | None = Field(
        description="Customers left out during the run, before their lookup or just "
        "before the sale (rekap_hold_skipped)."
    )
    fence_failed: bool | None = Field(
        description="The holds could not be read and the run stopped (rekap_fence_failed)."
    )
    settlement_state: (
        Literal[
            "nothing_held",
            "policy_unapproved",
            "read_failed",
            "settled",
            "apply_failed",
            "failed",
        ]
        | None
    ) = Field(description="The in-run settlement's state; null when it did not run.")


class RunDiagnosisOut(BaseModel):
    """Why the run ended as it did. `status` and `status_reason` stay the technical record."""

    cause: str = Field(
        description="A fixed code: queued, running, cancelled, database_queue_disabled, "
        "all_completed, nothing_to_process, stopped_by_owner, dashboard_unusable, "
        "customer_outcomes, worker_error, rekap_fence_failed, account_failed, "
        "preparation_failed, worker_stopped, previous_quota_recovered, "
        "sale_unconfirmed or review_required.",
        examples=["customer_outcomes"],
    )
    error_type: str | None = Field(
        description="The exception class name for worker_error and preparation_failed.",
        examples=["SettlementSourceUnsupportedError"],
    )
    factors: list[str] = Field(
        description="What kept a finished run from completed: transaction_errors, "
        "sale_unconfirmed, customers_skipped, out_of_stock, queue_remaining, rekap_held, "
        "rekap_fence_failed, outcomes_unavailable."
    )
    outcomes: RunOutcomeCountsOut
    rekap_fence: RekapFenceOut | None = Field(
        description="Null when settlement was off for the run or the report is unreadable."
    )
    rekap_shadow: dict[str, int | None] | None = Field(
        description="Rekap shadow verdict counts (match, no_match_yet, ambiguous, error); "
        "null when shadow is off or unreadable, a verdict null when its count is."
    )


class RunOut(BaseModel):
    run_id: uuid.UUID
    operator_id: str
    source: Literal["batch", "database_queue"]
    batch_id: uuid.UUID | None
    max_items: int | None
    first_processing_day: bool
    area: RunArea | None = Field(
        default=None, description="Null on batch and legacy inside runs."
    )
    outside_sales: OutsideSalesIn | None = None
    status: Literal[
        "queued",
        "running",
        "completed",
        "completed_with_errors",
        "failed",
        "needs_review",
        "cancelled",
    ]
    status_reason: str | None
    settings_version: int | None
    report_run_id: str | None = Field(
        description="The report folder's run ID once started."
    )
    execution_status: str | None
    persistence_status: str | None
    counts: dict[str, Any] | None
    submitted_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    rekap_settlement: RekapSettlementOut | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The run summary's Rekap settlement block, on the run detail only. "
        "Omitted when settlement is disabled or there is nothing to settle; status "
        "and status_reason keep the original outcome.",
    )
    diagnosis: RunDiagnosisOut | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Why the run ended as it did, on the run detail of a run that is "
        "neither queued nor running.",
    )


class RunSkipped(BaseModel):
    operator_id: str
    reason: str


class RunAllOut(BaseModel):
    mode: Literal["input", "database_queue"]
    runs: list[RunOut]
    skipped: list[RunSkipped]


class RunItemOut(BaseModel):
    """One row of the run's items.jsonl, with the report's own masking."""

    run_id: str | None = None
    operator_id: str | None = None
    operator: str | None = None
    nik: str | None = Field(default=None, title="Customer number")
    nama_pengguna: str | None = None
    jenis_pengguna: str | None = None
    status: str | None = None
    started_at: str | None = None
    finished_at: str | None = None
    duration_seconds: float | None = None
    puzzle_solved: bool | None = None
    puzzle_attempts: int | None = None
    puzzle_retry_count: int | None = None
    puzzle_retry_process: Any = None
    url: str | None = None
    error: str | None = None
    error_label: str | None = None
    reason: str | None = None
    effective_status: str | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Status after Rekap settlement; only with settlement enabled.",
    )
    effective_error_label: str | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Error label after Rekap settlement; only with settlement enabled.",
    )
    rekap_held: bool | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The sale stays Unverified and fenced; only with settlement enabled.",
    )
    rekap_audit: bool | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="A terminal local outcome flagged for review; only with settlement "
        "enabled.",
    )


class OperatorTotalsOut(BaseModel):
    operator_id: str
    status: str | None
    completed: int
    skipped: int
    failed: int
    requested: int | None
    processed: int | None
    remaining: int | None
    results_found: bool


class RunTotalsOut(BaseModel):
    run_id: str
    status: str
    started_at: str | None
    ended_at: str | None
    finished: bool
    completed: int
    skipped: int
    failed: int
    operators: list[OperatorTotalsOut]


class RekapShadowOut(BaseModel):
    counts: dict[str, int] = Field(
        description="Counts for match, no_match_yet, ambiguous and error."
    )
    reason_counts: dict[str, int] = Field(
        description="Attempt reason counts, plus one for each run reason absent from attempts."
    )
    rereads: int = Field(description="Total rereads across report days.")
    max_visible_after_seconds: float | None = Field(
        description="Largest measured visibility delay, or null if none was measured."
    )


class RekapLimitsOut(BaseModel):
    """The seven read limits of one run's Rekap check, as the run had them."""

    seconds: int = Field(
        description="Total time limit of the check (TASKBOT_REKAP_SECONDS)."
    )
    requests: int = Field(
        description="Most data requests of the check (TASKBOT_REKAP_REQUESTS)."
    )
    interval_ms: int = Field(
        description="Least time between two data requests, in milliseconds "
        "(TASKBOT_REKAP_INTERVAL_MS)."
    )
    rereads: int = Field(
        description="Most repeat reads of a report day (TASKBOT_REKAP_REREADS)."
    )
    reread_seconds: int = Field(
        description="Seconds to wait before each repeat read "
        "(TASKBOT_REKAP_REREAD_SECONDS)."
    )
    skew: int = Field(
        description="Seconds added to each side of a sale attempt when matching "
        "(TASKBOT_REKAP_SKEW)."
    )
    window_seconds: int = Field(
        description="Longest sale attempt that can still be matched "
        "(TASKBOT_REKAP_WINDOW_SECONDS)."
    )


class RekapPolicyOut(BaseModel):
    """What the run itself recorded at its start, whatever this backend is set to now."""

    status: Literal["on", "invalid_limits", "not_started", "off"] = Field(
        description="on: the check runs after the last customer. invalid_limits: switched "
        "on, but a limit is not valid, so nothing is read. not_started: switched on, but "
        "the check could not start and the run sells without it. off: switched off."
    )
    limits: RekapLimitsOut | None = Field(description="Null unless the status is on.")
    limits_used: bool | None = Field(
        description="True when the check started to read Rekap Penjualan with these "
        "limits, false when it ended before that. Null while that is not known: the run "
        "is not finished, or it was cut short."
    )


class RunSummaryOut(BaseModel):
    """The safe aggregates from the most recent readable operator summary."""

    run_id: uuid.UUID
    operator_id: str
    status: str
    status_reason: Literal["dashboard_unusable"] | None = None
    running: bool
    started_at: datetime | None
    last_updated_at: datetime | None
    progress: dict[str, int | float]
    counts: dict[str, int]
    summary: dict[str, int | float]
    performance: dict[str, int | float]
    puzzle_metrics: dict[str, int | float]
    breakdown_by_status: dict[str, dict[str, int | float]]
    skip_reasons: dict[str, int]
    error_metrics: dict[str, int | float]
    error_frequency: dict[str, int]
    error_labels: dict[str, int]
    retry_counts: dict[str, int | float]
    retry_by_process: dict[str, int]
    retry_by_trigger: dict[str, int]
    workflow_counts: dict[str, int | float]
    parsing_failures: dict[str, int | float]
    parsing_failure_reasons: dict[str, int]
    customer_groups: dict[str, int]
    rekap_shadow: RekapShadowOut | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Omitted when shadow is disabled or the run has no readable shadow artifact.",
    )
    rekap_policy: RekapPolicyOut | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="The Rekap check settings this run had. Omitted when the run did not "
        "record them: the check and settlement were both off, or the run is from an older "
        "version. Omitted does not mean off.",
    )
    rekap_settlement: RekapSettlementOut | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Omitted when settlement is disabled, its artifact is unreadable "
        "or the run has nothing to settle. The legacy fields keep the original outcomes.",
    )


class RunReviewOut(BaseModel):
    hold_count: int | None = Field(
        description="Events to settle, including an undeferred event that stopped the run."
    )
    stop_cause: str
    recovery_path: Literal["/v1/recovery"]


class RunSummaryWithReview(RunSummaryOut):
    review: RunReviewOut


class SummaryCustomersOut(BaseModel):
    run_id: uuid.UUID
    group: str
    limit: int
    offset: int
    total: int
    allows_reveal: bool
    settings_version: int
    customers: list[str]


# --- Worker and daily evidence --------------------------------------------------------


class WorkerStatusOut(BaseModel):
    supervisor_lock: Literal["held", "absent"] = Field(
        description="Whether a worker supervisor holds its database lock. Held shows "
        "that a supervisor process is alive; it does not prove that it can claim or "
        "finish runs."
    )
    running_runs: int = Field(description="Runs marked running now.")
    queued_runs: int = Field(description="Runs waiting for the worker.")
    checked_at: datetime


class EvidenceRunOut(BaseModel):
    run_id: uuid.UUID
    operator_id: str
    status: str
    diagnosis: RunDiagnosisOut
    held: int | None = Field(
        description="Unverified sales still held after settlement; null when settlement "
        "is off or unreadable."
    )


class EvidenceOperatorOut(BaseModel):
    """One operator's sums. A null sum means no run could be read for it, never zero."""

    operator_id: str
    runs: int
    finished_runs: int
    statuses: dict[str, int]
    outcomes: dict[str, int | None] = Field(
        description="Sums over the runs whose count could be read; null when none could."
    )
    unreadable: dict[str, int] = Field(
        description="Per outcome, the finished runs whose count could not be read."
    )
    rekap_fence_runs: int = Field(
        description="Runs with Rekap hold facts; the three sums below cover only these."
    )
    selection_held: int | None
    sale_step_held: int | None
    fence_failed_runs: int | None
    settlement_states: dict[str, int] = Field(
        description="In-run settlement states, did_not_run included."
    )
    rekap_shadow_runs: int = Field(
        description="Runs whose shadow counts could all be read; only these are summed."
    )
    rekap_shadow: dict[str, int] | None
    held_runs: int = Field(description="Runs whose settlement block could be read.")
    held: int | None


class RunEvidenceOut(BaseModel):
    """Aggregates of one WIB day's runs; no customer number or free text."""

    day: date
    runs: int
    partial: bool = Field(description="True when more runs exist than were read.")
    statuses: dict[str, int]
    causes: dict[str, int]
    operators: list[EvidenceOperatorOut]
    items: list[EvidenceRunOut]


# --- Manual correction (TASKBOT_REKAP_MANUAL_CORRECTION) --------------------------------


class CorrectionIn(BaseModel):
    model_config = _STRICT
    decision: Literal["no_sale"]
    checks: list[CheckName] = Field(
        max_length=len(ALL_CHECKS),
        description="The checks the owner did in Rekap Penjualan, from the preview's "
        "required_checks.",
    )
    source: Literal["gui", "api"] = "api"


# --- Owner actions (TASKBOT_OWNER_ACTION_VERIFIER) ---------------------------------------


class OwnerChallengeIn(BaseModel):
    model_config = _STRICT

    action: Literal["session_export", "rekap_capture"]
    operator_id: str = OperatorId
    day: WibDay = Field(
        default=None,
        description="The WIB day of a Rekap capture. A session export has none.",
        examples=["2026-12-06"],
    )


class OwnerChallengeOut(BaseModel):
    challenge_id: uuid.UUID
    confirmation_text: str = Field(
        description="The owner types this text, exactly.",
        examples=["capture operator_01 2026-12-06"],
    )
    expires_at: datetime


class OwnerCloseIn(BaseModel):
    model_config = _STRICT

    action: Literal["session_export", "rekap_capture"]


class OwnerCloseOut(BaseModel):
    job_id: uuid.UUID | None = Field(
        description="The job that the request queued. `null`: it queued none, and it "
        "cannot do so later."
    )


class OwnerConfirmationIn(BaseModel):
    """The owner's answer to a challenge. The passphrase belongs in the body, never in a
    URL or a header, and no response contains it."""

    model_config = _STRICT

    # FastAPI validates the parsed JSON object, so a strict UUID would refuse the string.
    challenge_id: uuid.UUID = Field(strict=False)
    confirmation_text: str = Field(
        max_length=200, examples=["capture operator_01 2026-12-06"]
    )
    owner_passphrase: SecretStr = Field(max_length=MAX_LENGTH)


def _customer_number(value: SecretStr) -> SecretStr:
    if re.fullmatch(r"[0-9]{16}", value.get_secret_value()) is None:
        raise ValueError("A customer number has 16 digits.")
    return value


type SearchedNumber = Annotated[
    SecretStr,
    AfterValidator(_customer_number),
    WithJsonSchema(
        {
            "type": "string",
            "format": "password",
            "pattern": "^[0-9]{16}$",
            "writeOnly": True,
        }
    ),
]


class RekapCaptureIn(OwnerConfirmationIn):
    day: WibDay = Field(
        default=None,
        description="The confirmed WIB day, from 31 days ago to today. It is needed.",
        examples=["2026-12-06"],
    )
    search: SearchedNumber | None = Field(
        default=None,
        description="One customer number to search for, or `null`. It is kept only in the "
        "memory of the worker, until the capture starts. A repeated request does not send "
        "it again and cannot change it.",
    )


type RekapCaptureResult = Literal[
    "completed",
    "incomplete",
    "leak_refused",
    "search_lost",
    "target_refused",
    "operator_changed",
    "operator_busy",
    "operator_without_credentials",
    "credentials_unreadable",
    "journal_needs_check",
    "previous_login_not_ended",
    "browser_missing",
    "capture_failed",
    "files_unavailable",
    "took_too_long",
    "login_not_ended",
    "worker_stopped",
    "interrupted",
    "expired",
    "capability_disabled",
    "writer_permissions",
    "database_connection_lost",
    "database_timeout",
    "database_error",
    "internal_error",
]


class RekapCaptureCountsOut(BaseModel):
    """What the capture counted. Nothing in it comes from a page."""

    pages: int
    requests: int
    blocked_non_get: int = Field(
        description="Requests that could change something at the shop. None of them left."
    )
    incomplete: bool
    stopped_reason: StoppedReason
    click_failure_detail: ClickFailure | None
    search_rows: int | None = Field(
        description="How many rows the shop showed for the searched number. `null`: no "
        "search, or no clear answer."
    )


class RekapCaptureJobOut(BaseModel):
    """One request for a Rekap capture. The captured files are never sent."""

    job_id: uuid.UUID
    operator_id: str
    day: date
    search: bool = Field(description="Whether a customer number was searched.")
    state: Literal[
        "queued",
        "running",
        "succeeded",
        "failed",
        "refused",
        "expired",
        "interrupted",
    ]
    result_code: RekapCaptureResult | None = Field(
        description="A fixed code once the job has ended. `incomplete`: the capture "
        "stopped early and was stored all the same."
    )
    counts: RekapCaptureCountsOut | None = Field(
        description="After a capture that was stored or refused for a leak."
    )
    leak_hits: dict[str, int] | None = Field(
        description="After `leak_refused`: how many values each check found. Nothing was "
        "stored then.",
        examples=[{"private_values": 1}],
    )
    capture_name: str | None = Field(
        description="After success: the folder on the worker's PC, under "
        "`TaskBot/rekap-capture`. The owner may have deleted it already.",
        examples=["20261224_101500_000001"],
    )
    queued_at: datetime
    expires_at: datetime = Field(
        description="A job that no worker started by then expires."
    )
    started_at: datetime | None
    finished_at: datetime | None


type SessionExportResult = Literal[
    "exported",
    "operator_changed",
    "operator_busy",
    "operator_without_credentials",
    "credentials_unreadable",
    "journal_needs_check",
    "previous_login_not_ended",
    "browser_missing",
    "export_failed",
    "files_unavailable",
    "took_too_long",
    "login_not_ended",
    "worker_stopped",
    "interrupted",
    "expired",
    "capability_disabled",
    "writer_permissions",
    "database_connection_lost",
    "database_timeout",
    "database_error",
    "internal_error",
]
type SessionExportFile = Literal[
    "cookies_enriched.json",
    "cookies_playwright.json",
    "cookies_cdp.json",
    "cookies_sqlite.json",
    "storage_state.json",
    "web_storage.json",
    "network_xhr.json",
    "session_summary.json",
]


class SessionExportJobOut(BaseModel):
    """One request for a session export. Nothing in it comes from the shop."""

    job_id: uuid.UUID
    operator_id: str
    state: Literal[
        "queued",
        "running",
        "succeeded",
        "failed",
        "refused",
        "expired",
        "interrupted",
    ]
    result_code: SessionExportResult | None = Field(
        description="A fixed code once the job has ended."
    )
    export_name: str | None = Field(
        description="After success. The export may be deleted already."
    )
    queued_at: datetime
    expires_at: datetime = Field(
        description="A job that no worker started by then expires."
    )
    started_at: datetime | None
    finished_at: datetime | None


class SessionExportCountsOut(BaseModel):
    cookie_count: int
    xhr_count: int
    local_storage_items: int
    session_storage_items: int
    storage_origins: int


class SessionExportOut(BaseModel):
    """A retained export: its name and five counts, never its content or its path."""

    export_name: str = Field(examples=["operator_01.20261223-214500"])
    operator_id: str
    created_at: datetime
    expires_at: datetime = Field(
        description="It is not listed any more then. A running worker deletes it within "
        "five minutes, one that starts later at its start."
    )
    files: list[SessionExportFile]
    counts: SessionExportCountsOut


class SessionExportsOut(BaseModel):
    exports: list[SessionExportOut] = Field(description="The newest first.")
