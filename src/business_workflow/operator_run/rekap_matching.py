"""Validate the observed Rekap wire contract and compare one-tube attempts."""

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

WIB = timezone(timedelta(hours=7))
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
TYPES = (
    "Rumah Tangga",
    "Usaha Mikro",
    "Petani Sasaran",
    "Nelayan Sasaran",
    "Pengecer",
    "Subpangkalan",
)
MASK = re.compile(r"([0-9]{3})[^0-9\s]{10}([0-9]{3})", re.ASCII)
STAMP = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})"
    r"(?:\.([0-9]{1,9}))?(\+07:00|Z)"
)
RECEIPT = re.compile(r"LPG[0-9]{6}T([0-9]{13})")
Verdict = Literal["match", "no_match_yet", "ambiguous", "error"]


class RekapError(ValueError):
    """A fixed diagnostic code with no wire data."""


class SaleNotSelectable(RekapError):
    """The page lists the customer more than once, so this sale's detail was not opened.

    It concerns one sale only: the reader can go on with the next one (F845).
    """


def normal_name(value: str) -> str:
    return unicodedata.normalize("NFC", " ".join(value.split()).casefold())


CATEGORY_MAP = {normal_name(category): category for category in TYPES}


def masked(number: str) -> str | None:
    if re.fullmatch(r"[0-9]{16}", number):
        return number[:3] + "*" * 10 + number[-3:]
    return None


def normalized_mask(value: object) -> str:
    match = MASK.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise RekapError("invalid_mask")
    return match[1] + "*" * 10 + match[2]


def instant(value: datetime) -> int:
    if value.utcoffset() is None:
        raise RekapError("attempt_boundary_unavailable")
    elapsed = value - EPOCH
    return (
        elapsed.days * 86400 + elapsed.seconds
    ) * 10**9 + elapsed.microseconds * 1000


def wire_stamp(value: object, *, detail: bool = False) -> tuple[date, int]:
    match = STAMP.fullmatch(value) if isinstance(value, str) else None
    if match is None or match[3] != ("Z" if detail else "+07:00"):
        raise RekapError("invalid_timestamp")
    try:
        # The detail service labels WIB wall time with Z.
        local = datetime.fromisoformat(match[1]).replace(tzinfo=WIB)
    except ValueError:
        raise RekapError("invalid_timestamp") from None
    return local.date(), instant(local) + int((match[2] or "").ljust(9, "0"))


def obj(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise RekapError("invalid_shape")
    return value


def items(value: object) -> list[object]:
    if not isinstance(value, list):
        raise RekapError("invalid_shape")
    return value


def count(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise RekapError("invalid_quantity")
    return value


def string(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise RekapError("invalid_shape")
    return value


def data(payload: object) -> dict[str, object]:
    envelope = obj(payload)
    if envelope.get("success") is not True:
        raise RekapError("unsuccessful_response")
    return obj(envelope.get("data"))


@dataclass(frozen=True)
class RekapRow:
    report_id: str
    mask: str
    name: str
    category: str
    day: date
    timestamp: int
    quantity: int


def report(payload: object, day: date) -> tuple[int, list[RekapRow]]:
    body = data(payload)
    totals = obj(body.get("summaryReport"))
    if not {"sold", "modal", "profit", "gross"} <= totals.keys():
        raise RekapError("invalid_shape")
    sold = count(totals.get("sold"))
    rows = []
    for entry in items(body.get("customersReport")):
        row = obj(entry)
        report_id = string(row.get("customerReportId"))
        if not re.fullmatch(r"[A-Za-z0-9+/=_-]{88}", report_id):
            raise RekapError("invalid_report_id")
        created_day, timestamp = wire_stamp(row.get("createdAt"))
        if created_day != day:
            raise RekapError("report_date_mismatch")
        categories = items(row.get("categories"))
        if len(categories) != 1:
            raise RekapError("invalid_category")
        rows.append(
            RekapRow(
                report_id,
                normalized_mask(row.get("nationalityId")),
                normal_name(string(row.get("name"))),
                string(categories[0]),
                created_day,
                timestamp,
                count(row.get("total")),
            )
        )
    if len({row.report_id for row in rows}) != len(rows):
        raise RekapError("duplicate_report_id")
    if sold != len(rows) or any(row.quantity != 1 for row in rows):
        raise RekapError("report_count_mismatch")
    return sold, rows


def summary(payload: object) -> tuple[int, dict[str, int]]:
    body = data(payload)
    total = count(body.get("totalQuantity"))
    quantities = {}
    for entry in items(body.get("summary")):
        category = obj(entry)
        name = string(category.get("customerType"))
        if name in quantities:
            raise RekapError("duplicate_summary_category")
        quantities[name] = count(category.get("quantity"))
    if quantities.keys() != set(TYPES) or sum(quantities.values()) != total:
        raise RekapError("summary_category_mismatch")
    return total, quantities


def complete(first: object, listing: object, last: object, day: date) -> list[RekapRow]:
    before = summary(first)
    if before != summary(last):
        raise RekapError("unstable_summary")
    sold, rows = report(listing, day)
    if sold != before[0]:
        raise RekapError("summary_count_mismatch")
    observed = Counter(row.category for row in rows)
    if set(observed).difference(TYPES) or any(
        observed[category] != quantity for category, quantity in before[1].items()
    ):
        raise RekapError("report_category_mismatch")
    return rows


@dataclass(frozen=True)
class Attempt:
    event_id: str | None
    number: str
    name: str
    category: str
    started: datetime
    pre_click: datetime | None
    finished: datetime
    confirmed: bool

    def window(self, skew: int, limit: int) -> tuple[datetime, datetime]:
        if (
            self.pre_click is None
            or not self.started <= self.pre_click <= self.finished
        ):
            raise RekapError("attempt_boundary_unavailable")
        if self.finished - self.started > timedelta(seconds=limit):
            raise RekapError("attempt_window_exceeded")
        return self.started - timedelta(seconds=skew), self.finished + timedelta(
            seconds=skew
        )

    def candidates(self, rows: list[RekapRow], skew: int, limit: int) -> list[RekapRow]:
        category = CATEGORY_MAP.get(normal_name(self.category))
        if category is None:
            raise RekapError("unmapped_customer_type")
        name = normal_name(self.name)
        mask = masked(self.number)
        if not name or mask is None:
            raise RekapError("attempt_identity_unavailable")
        start, end = self.window(skew, limit)
        return [
            row
            for row in rows
            if row.mask == mask
            and row.name == name
            and row.category == category
            and instant(start) <= row.timestamp <= instant(end)
        ]


def detail_matches(payload: object, candidate: RekapRow) -> bool:
    body = obj(obj(payload).get("data"))
    transactions = items(body.get("data"))
    meta = obj(body.get("meta"))
    cursor = meta.get("pageCursor")
    if (
        len(transactions) != 1
        or meta.get("endCursor") is not False
        or not isinstance(cursor, str)
        or len(cursor) != 94
    ):
        # Not exactly one sale and the end of the list. Nobody has seen what the shop sends
        # then, so nothing reads further (Rekap pilot Q11).
        raise RekapError("detail_pagination_unverified")
    return transaction_matches(transactions[0], candidate)


def transaction_matches(transaction: object, candidate: RekapRow) -> bool:
    """Whether one listed transaction is the sale of this row, valid and not cancelled."""
    row = obj(transaction)
    raw_id = row.get("transactionIdUnique")
    receipt = RECEIPT.fullmatch(raw_id) if isinstance(raw_id, str) else None
    if receipt is None:
        raise RekapError("invalid_receipt")
    try:
        UUID(string(row.get("transactionId")))
    except ValueError:
        raise RekapError("invalid_receipt") from None
    timestamp = int(receipt[1]) * 10**6
    created_day, created_at = wire_stamp(row.get("createdAt"), detail=True)
    return (
        row.get("isCanceled") is False
        and count(row.get("quantity")) == 1
        and normalized_mask(row.get("nationalityId")) == candidate.mask
        and normal_name(string(row.get("customerName"))) == candidate.name
        and row.get("customerCategory") == candidate.category
        and created_day == candidate.day
        and abs(timestamp - candidate.timestamp) <= 10**9
        and abs(timestamp - created_at) <= 10**9
    )
