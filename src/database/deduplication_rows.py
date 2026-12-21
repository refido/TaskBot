"""Read complete row fingerprints and apply a verified subset under table locks."""

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from src.database.app_store.connection import Cursor
from src.database.customer_selection_preview import LOWOKWARU_PREFIX

TABLE_NAMES = ("OPERATOR_1", "OPERATOR_2")
_TABLES = ('public."OPERATOR_1"', 'public."OPERATOR_2"')
RULE_VERSION = 2
_FINGERPRINT = "encode(sha256(convert_to(to_jsonb(op)::text, 'UTF8')), 'hex')"
_PAIR_ID_KEY = secrets.token_bytes(32)


class DedupeRefusal(Exception):
    def __init__(self, code: str, pair_id: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.pair_id = pair_id


@dataclass(frozen=True, slots=True)
class RowDetails:
    fingerprint: str
    updated_at: datetime | None
    last_transaction_at: datetime | None
    previous_transaction_at: datetime | None
    quota: int | None
    status_code: int | None
    status_description: str | None


@dataclass(frozen=True, slots=True)
class Pair:
    number: int
    first: RowDetails
    second: RowDetails

    @property
    def pair_id(self) -> str:
        fingerprints = f"{self.first.fingerprint}:{self.second.fingerprint}".encode()
        return hmac.digest(_PAIR_ID_KEY, fingerprints, "sha256").hex()

    @property
    def area(self) -> str:
        return "inside" if str(self.number).startswith(LOWOKWARU_PREFIX) else "outside"

    @property
    def keep_slot(self) -> int | None:
        first, second = self.first.updated_at, self.second.updated_at
        if first is None or second is None or first == second:
            return None
        return 0 if first > second else 1

    def held_reason(self, pending: set[int] | None) -> str | None:
        if self.first.updated_at is None or self.second.updated_at is None:
            return "missing_update_time"
        if self.keep_slot is None:
            return "tied_update_time"
        kept, removed = (
            (self.first, self.second)
            if self.keep_slot == 0
            else (self.second, self.first)
        )
        kept_sales = [
            sale
            for sale in (kept.last_transaction_at, kept.previous_transaction_at)
            if sale is not None
        ]
        removed_sales = [
            sale
            for sale in (removed.last_transaction_at, removed.previous_transaction_at)
            if sale is not None
        ]
        if removed_sales and (not kept_sales or max(removed_sales) > max(kept_sales)):
            return "newer_sale_on_older_row"
        if pending is None:
            return "journal_unavailable"
        if self.number in pending:
            return "journal_event_outstanding"
        return None

    def signature(self) -> list[str | int]:
        return [self.number, self.first.fingerprint, self.second.fingerprint]

    def keyed_signature(self, key: bytes) -> str:
        return hmac.digest(key, json.dumps(self.signature()).encode(), "sha256").hex()


type Allocation = dict[str, list[int]]


def read_pairs(cursor: Cursor, numbers: list[int] | None = None) -> list[Pair]:
    cursor.execute(
        """
        SELECT a."NIK",
            encode(sha256(convert_to(to_jsonb(a)::text, 'UTF8')), 'hex'),
            a."UPDATED_TIME" AT TIME ZONE 'Asia/Jakarta',
            a."LAST_TRANSACTION_TIME" AT TIME ZONE 'Asia/Jakarta',
            a."PREVIOUS_TRANSACTION_TIME" AT TIME ZONE 'Asia/Jakarta',
            a."KUOTA", a."STATUS_CODE", a."STATUS_CODE_DESCRIPTION",
            encode(sha256(convert_to(to_jsonb(b)::text, 'UTF8')), 'hex'),
            b."UPDATED_TIME" AT TIME ZONE 'Asia/Jakarta',
            b."LAST_TRANSACTION_TIME" AT TIME ZONE 'Asia/Jakarta',
            b."PREVIOUS_TRANSACTION_TIME" AT TIME ZONE 'Asia/Jakarta',
            b."KUOTA", b."STATUS_CODE", b."STATUS_CODE_DESCRIPTION"
        FROM public."OPERATOR_1" AS a
        JOIN public."OPERATOR_2" AS b USING ("NIK")
        WHERE %s::bigint[] IS NULL OR a."NIK" = ANY(%s::bigint[])
        ORDER BY a."NIK"
        """,
        (numbers, numbers),
    )
    return [
        Pair(row[0], RowDetails(*row[1:8]), RowDetails(*row[8:15]))
        for row in cursor.fetchall()
    ]


def read_allocation(cursor: Cursor) -> Allocation:
    allocation: Allocation = {"inside": [], "outside": []}
    for table in _TABLES:
        cursor.execute(
            f"""
            SELECT count(*) FILTER (WHERE left("NIK"::text, 6) = %s), count(*)
            FROM {table}
            """,
            (LOWOKWARU_PREFIX,),
        )
        inside, total = cursor.fetchone()
        allocation["inside"].append(inside)
        allocation["outside"].append(total - inside)
    return allocation


def snapshot_id(
    pairs: list[Pair], pending: set[int] | None, allocation: Allocation
) -> str:
    state = [[pair.pair_id, pair.held_reason(pending)] for pair in pairs]
    return hashlib.sha256(
        json.dumps([RULE_VERSION, state, allocation], sort_keys=True).encode()
    ).hexdigest()


def lock_tables(cursor: Cursor) -> None:
    cursor.execute(
        'LOCK TABLE public."OPERATOR_1", public."OPERATOR_2" IN SHARE ROW EXCLUSIVE MODE'
    )


def check_schema(cursor: Cursor) -> None:
    cursor.execute(
        """
        SELECT count(*) = 2 AND bool_and(
            c.relkind = 'r' AND NOT c.relrowsecurity
            AND EXISTS (
                SELECT FROM pg_catalog.pg_attribute AS a
                JOIN pg_catalog.pg_index AS i ON i.indrelid = a.attrelid
                WHERE a.attrelid = c.oid AND a.attname = 'NIK'
                  AND a.atttypid = 'bigint'::regtype AND NOT a.attisdropped
                  AND i.indisprimary AND i.indisvalid AND i.indnkeyatts = 1 AND i.indkey[0] = a.attnum
            )
            AND EXISTS (
                SELECT FROM pg_catalog.pg_attribute AS a
                WHERE a.attrelid = c.oid AND a.attname = 'UPDATED_TIME'
                  AND a.atttypid = 'timestamp without time zone'::regtype AND NOT a.attisdropped
            )
            AND NOT EXISTS (
                SELECT FROM pg_catalog.pg_constraint WHERE confrelid = c.oid AND contype = 'f'
            )
            AND NOT EXISTS (
                SELECT FROM pg_catalog.pg_trigger WHERE tgrelid = c.oid AND NOT tgisinternal
            )
            AND NOT EXISTS (SELECT FROM pg_catalog.pg_rewrite WHERE ev_class = c.oid)
        )
        FROM pg_catalog.pg_class AS c
        WHERE c.oid IN ('public."OPERATOR_1"'::regclass, 'public."OPERATOR_2"'::regclass)
        """
    )
    if not cursor.fetchone()[0]:
        raise DedupeRefusal("unsupported_table_schema")


def archive_and_delete(
    cursor: Cursor,
    *,
    job_id: str,
    plan_id: str,
    selected: list[dict[str, Any]],
) -> list[int]:
    deleted: list[int] = []
    for slot, table in enumerate(_TABLES):
        approvals = [item for item in selected if item["remove_slot"] == slot]
        cursor.execute(
            f"""
            INSERT INTO taskbot_app.dedupe_archive (job_id, plan_id, source_table, customer_number, approval, row_data)
            SELECT %s, %s, %s, op."NIK",
                   (item - ARRAY['number', 'fingerprint', 'keeper_fingerprint', 'remove_slot'])
                       || jsonb_build_object('owner_confirmed', true),
                   to_jsonb(op)
            FROM {table} AS op
            JOIN jsonb_array_elements(%s::jsonb) AS item ON op."NIK" = (item->>'number')::bigint
            """,
            (job_id, plan_id, TABLE_NAMES[slot], json.dumps(approvals)),
        )
        if cursor.rowcount != len(approvals):
            raise DedupeRefusal("archive_count_mismatch")
        deleted.append(len(approvals))
    for slot, table in enumerate(_TABLES):
        numbers = [item["number"] for item in selected if item["remove_slot"] == slot]
        cursor.execute(
            f'DELETE FROM {table} WHERE "NIK" = ANY(%s::bigint[])', (numbers,)
        )
        if cursor.rowcount != deleted[slot]:
            raise DedupeRefusal("delete_count_mismatch")
    return deleted


def verify_keepers(cursor: Cursor, selected: list[dict[str, Any]]) -> None:
    for slot, table in enumerate(_TABLES):
        expected = {
            item["number"]: item["keeper_fingerprint"]
            for item in selected
            if item["remove_slot"] != slot
        }
        cursor.execute(
            f'SELECT op."NIK", {_FINGERPRINT} FROM {table} AS op WHERE op."NIK" = ANY(%s::bigint[])',
            (list(expected),),
        )
        if dict(cursor.fetchall()) != expected:
            raise DedupeRefusal("keeper_changed")
