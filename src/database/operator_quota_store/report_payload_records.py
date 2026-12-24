"""Turn report rows into operator-table records: reading, status mapping and parsing.

Reads CSV, JSONL and JSON report files, maps each status to its table status code, and
builds `OperatorDbRecord` from a report payload. Moved word for word out of
`operator_store.py` in Phase R8; `OperatorDatabaseManager` uses it for every sync.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from src.shared import status_rules

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path
    from typing import Any

    from src.database.operator_quota_store.operator_targets import OperatorTarget


TIMESTAMP_FORMAT = "%Y%m%d %H%M%S"

_NAME_FIELDS = (
    "nama_pengguna",
    "NAMA_PENGGUNA",
    "namaPengguna",
    "nama",
    "NAMA",
    "name",
    "NAME",
    "customer_name",
    "customerName",
)

_CUSTOMER_TYPE_FIELDS = (
    "jenis_pengguna",
    "JENIS_PENGGUNA",
    "jenisPengguna",
)

SALE_STATUSES = frozenset({"completed", "success", "successful"})


@dataclass(frozen=True, slots=True)
class ReportStatusMapping:
    status_code: int
    description: str


def _mapping(rule: status_rules.StatusRule) -> ReportStatusMapping:
    return ReportStatusMapping(rule.code, rule.description)


# Derived from `status_rules`, the one table of every status and its queue rule.
_STATUS_MAPPINGS = {
    status: _mapping(rule) for status, rule in status_rules.ITEM_STATUSES.items()
}

_DEFAULT_SKIPPED_MAPPING = _mapping(status_rules.UNKNOWN_SKIP)

_DEFAULT_ERROR_MAPPING = _mapping(status_rules.TRANSACTION_ERROR)

_DEFAULT_UNKNOWN_MAPPING = _mapping(status_rules.UNKNOWN_STATUS)


@dataclass(frozen=True, slots=True)
class OperatorDbRecord:
    operator: str
    nik: int
    nama_konsumer: str
    kuota_delta: int
    status_code: int
    status_code_description: str
    problem: str
    conflict: bool
    event_time: datetime
    jenis_pengguna: str = ""
    # False when the row had no readable time and `event_time` is the sync time instead.
    event_time_known: bool = True

    @classmethod
    def from_report_payload(
        cls,
        payload: Mapping[str, Any],
        target: OperatorTarget,
    ) -> OperatorDbRecord:
        status = _normalize_status(payload.get("status"))
        is_successful = counts_toward_quota(status)
        status_mapping = _map_report_status(status)
        problem = "" if is_successful else _build_problem(payload)
        reported_time = read_report_time(payload)

        return cls(
            operator=target.operator_name,
            nik=_parse_nik(payload.get("nik") or payload.get("NIK")),
            nama_konsumer=_extract_name(payload),
            kuota_delta=1 if is_successful else 0,
            status_code=status_mapping.status_code,
            status_code_description=status_mapping.description,
            problem=problem,
            conflict=bool(problem),
            event_time=reported_time
            or _normalize_datetime(datetime.now().astimezone()),
            event_time_known=reported_time is not None,
            jenis_pengguna=_extract_first_text(payload, _CUSTOMER_TYPE_FIELDS),
        )


@dataclass(frozen=True, slots=True)
class PreviousTransactionReport:
    table_name: str
    operator: str
    nik: int
    previous_transaction_time: datetime
    current_transaction_time: datetime
    kuota_before: int


@dataclass(frozen=True, slots=True)
class SyncSummary:
    source: str
    processed: int = 0
    inserted_or_updated: int = 0
    skipped: int = 0
    previous_transactions: tuple[PreviousTransactionReport, ...] = ()


def read_report_payloads(path: Path) -> Iterable[Mapping[str, Any]]:
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        yield from _read_jsonl_report(path)
        return

    if suffix == ".csv":
        yield from _read_csv_report(path)
        return

    if suffix == ".json":
        yield from _read_json_report(path)
        return

    raise ValueError(f"Unsupported report file type: {path.suffix}")


def _read_jsonl_report(path: Path) -> Iterable[Mapping[str, Any]]:
    with path.open("r", encoding="utf-8") as file_handle:
        for line in file_handle:
            stripped = line.strip()
            if stripped:
                payload = json.loads(stripped)
                if isinstance(payload, Mapping):
                    yield payload


def _read_csv_report(path: Path) -> Iterable[Mapping[str, Any]]:
    with path.open("r", newline="", encoding="utf-8") as file_handle:
        yield from csv.DictReader(file_handle)


def _read_json_report(path: Path) -> Iterable[Mapping[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("items") if isinstance(payload, Mapping) else payload
    if not isinstance(rows, list):
        raise ValueError(  # noqa: TRY004 - malformed report content is a value error.
            "JSON report must be a list or contain an 'items' list."
        )

    for row in rows:
        if isinstance(row, Mapping):
            yield row


def format_db_datetime(value: datetime) -> str:
    return _normalize_datetime(value).strftime(TIMESTAMP_FORMAT)


def counts_toward_quota(status: Any) -> bool:
    return _normalize_status(status) in SALE_STATUSES


def _normalize_status(value: Any) -> str:
    return status_rules.normalize(value)


def _map_report_status(status: str) -> ReportStatusMapping:
    return _mapping(status_rules.rule_for(status))


def _build_problem(payload: Mapping[str, Any]) -> str:
    status = _normalize_status(payload.get("status"))
    reason = str(payload.get("reason", "")).strip()
    error_label = str(payload.get("error_label", "")).strip()
    error = str(payload.get("error", "")).strip()

    details = [part for part in (reason, error_label, error) if part]
    if details:
        return f"{status}: {' | '.join(details)}" if status else " | ".join(details)
    return status or "failed"


def _extract_name(payload: Mapping[str, Any]) -> str:
    return _extract_first_text(payload, _NAME_FIELDS)


def _extract_first_text(payload: Mapping[str, Any], field_names: Iterable[str]) -> str:
    for field_name in field_names:
        value = payload.get(field_name)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _parse_nik(value: Any) -> int:
    if value is None:
        raise ValueError("Report row is missing NIK.")

    normalized = str(value).strip()
    if not normalized.isdigit():
        raise ValueError(f"NIK must be numeric: {value!r}")

    return int(normalized)


def read_report_time(payload: Mapping[str, Any]) -> datetime | None:
    """When the row's outcome happened, in local time, or None when it does not say."""
    return _read_report_datetime(
        payload.get("finished_at")
        or payload.get("updated_time")
        or payload.get("UPDATED_TIME")
        or payload.get("created_time")
        or payload.get("CREATED_TIME")
    )


def _parse_report_datetime(value: Any) -> datetime:
    return _read_report_datetime(value) or _normalize_datetime(
        datetime.now().astimezone()
    )


def _read_report_datetime(value: Any) -> datetime | None:
    raw_value = "" if value is None else str(value).strip()
    for parser in (
        datetime.fromisoformat,
        lambda text: datetime.strptime(text, TIMESTAMP_FORMAT).astimezone(),
    ):
        try:
            return _normalize_datetime(parser(raw_value))
        except ValueError:
            continue

    return None


def _coerce_db_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return _normalize_datetime(value)
    return _parse_report_datetime(value)


def _normalize_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone().replace(tzinfo=None)
