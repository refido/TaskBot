"""Release customers held for `NIK parsing failed` after the owner's check.

A dry run is the default and writes nothing. It reads the held rows of every operator table,
parses each number again with nik_region_mapping.json read from disk now, and prints the
counts and a review token. --apply TOKEN releases, in one transaction, every held number
that parses now, and only while the held rows still give that token. A number that still
fails stays held.
"""

# The docstring above is the --help description.
#
# Status Q1 and DEC-090. The queue holds a `NIK parsing failed` row with a review reason,
# and a not-sold settlement does not requeue it (`status_rules`, rule `owner_review`).
# Correcting the mapping file releases nobody, because the stored description stays. This
# command is the one release step:
#
# - Fresh mapping: `read_region_mapping` reads the file on every call. A long-running
#   process keeps the mapping it loaded first (`load_region_mapping` is an `lru_cache`).
# - Stale review: the token is a hash of every held row (table, number, `UPDATED_TIME`) and
#   its parse result. --apply locks the held rows, computes the token again and refuses
#   when it differs, for example after a run or another release changed a row, or after
#   the mapping changed again.
# - Race: the rows stay locked until commit. A sync that writes a newer outcome for the
#   same customer waits and then replaces the row as usual.
# - Only `STATUS_CODE_DESCRIPTION` changes, to `NIK parsing failed, released after owner
#   check`. Code, quota, times, problem text and conflict flag stay as they were, so quota
#   rules and history do not change. The queue offers the customer by its usual rules.
#
# - Like the queue SQL, it compares the description without surrounding spaces, so a
#   padded `NIK parsing failed` the queue holds can also be released.
# - --apply releases every held number that parses now, in every operator table, exactly
#   the set the dry run counted. There is no partial selection.
# - The commit is checked on its own. If the database does not confirm it, the outcome is
#   unknown: exit 4, never an automatic replay. A retry with the same token is refused
#   anyway once the rows changed.
#
# It works on the legacy `OPERATOR_<n>` tables that the queue reads, with the login of
# the configured database. It prints numbers only with --show: masked unless `MASK` is
# explicitly off, and a malformed number is always masked. It logs nothing.

from __future__ import annotations

import argparse
import hashlib
import sys
from collections import Counter
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import psycopg2

from src.database.app_store.batch_store import operator_tables
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.shared.environment import load_environment
from src.shared.nik_parser import (
    DEFAULT_MAPPING_PATH,
    NIKValidationError,
    RegionMapping,
    parse_nik,
    read_region_mapping,
)
from src.shared.status_rules import NIK_PARSING_FAILED, NIK_PARSING_RELEASED

if TYPE_CHECKING:
    from psycopg2.extensions import connection

    from src.database.app_store.connection import Cursor

EXIT_OK = 0
EXIT_DATABASE = 1
EXIT_REFUSED = 2
EXIT_UNCERTAIN = 4

HELD = NIK_PARSING_FAILED.description
RELEASED = NIK_PARSING_RELEASED.description
_COLUMNS = ("NIK", "UPDATED_TIME", "STATUS_CODE_DESCRIPTION")
_TOKEN_LENGTH = 12


class StaleReview(Exception):
    """The held rows or their parse results changed since the dry run."""


@dataclass(frozen=True, slots=True)
class HeldCustomer:
    table: str
    number: int
    updated_at: datetime | None
    failure: str | None
    """The field that still fails to parse, or None when the number parses now."""


@dataclass(frozen=True, slots=True)
class ReleasePlan:
    held: tuple[HeldCustomer, ...]

    @property
    def releasable(self) -> tuple[HeldCustomer, ...]:
        return tuple(customer for customer in self.held if customer.failure is None)

    @property
    def failures(self) -> Counter[str]:
        return Counter(
            customer.failure for customer in self.held if customer.failure is not None
        )

    @property
    def token(self) -> str:
        digest = hashlib.sha256()
        for customer in self.held:
            stamp = (
                "" if customer.updated_at is None else customer.updated_at.isoformat()
            )
            digest.update(
                f"{customer.table}|{customer.number}|{stamp}|{customer.failure or ''}\n".encode()
            )
        return digest.hexdigest()[:_TOKEN_LENGTH]


def _parse_failure(number: int, mapping: RegionMapping) -> str | None:
    try:
        parse_nik(str(number), mapping)
    except NIKValidationError as exc:
        return exc.field
    return None


def _has_columns(cursor: Cursor, table: str) -> bool:
    cursor.execute(
        "SELECT count(*) FROM pg_catalog.pg_attribute WHERE NOT attisdropped "
        "AND attrelid = to_regclass(%s) AND attname = ANY(%s::text[])",
        (f'public."{table}"', list(_COLUMNS)),
    )
    (present,) = cursor.fetchone()
    return bool(present == len(_COLUMNS))


def read_plan(cursor: Cursor, mapping: RegionMapping, *, lock: bool) -> ReleasePlan:
    """Every held row of every operator table, with its parse result under `mapping`."""
    held: list[HeldCustomer] = []
    for table in operator_tables(cursor):
        if not _has_columns(cursor, table):
            continue
        # `operator_tables` returns only names matching `OPERATOR_<n>`; quoting is safe.
        cursor.execute(
            f'SELECT "NIK", "UPDATED_TIME" FROM public."{table}" '
            'WHERE BTRIM("STATUS_CODE_DESCRIPTION") = %s ORDER BY "NIK"'
            + (" FOR UPDATE" if lock else ""),
            (HELD,),
        )
        held.extend(
            HeldCustomer(
                table, int(number), updated_at, _parse_failure(number, mapping)
            )
            for number, updated_at in cursor.fetchall()
        )
    return ReleasePlan(tuple(held))


def apply_release(cursor: Cursor, mapping: RegionMapping, token: str) -> ReleasePlan:
    """Release the numbers that parse now, if the held rows still give `token`.

    Run inside one transaction: the caller commits on return and rolls back on error.
    """
    plan = read_plan(cursor, mapping, lock=True)
    if plan.token != token:
        raise StaleReview
    for customer in plan.releasable:
        cursor.execute(
            f'UPDATE public."{customer.table}" SET "STATUS_CODE_DESCRIPTION" = %s '
            'WHERE "NIK" = %s AND BTRIM("STATUS_CODE_DESCRIPTION") = %s '
            'AND "UPDATED_TIME" IS NOT DISTINCT FROM %s',
            (RELEASED, customer.number, HELD, customer.updated_at),
        )
        if cursor.rowcount != 1:
            raise StaleReview
    return plan


def _connect(manager: OperatorDatabaseManager, *, read_only: bool) -> connection:
    config = manager.config
    opened = psycopg2.connect(  # type: ignore[no-untyped-call]  # psycopg2 ships no type annotations
        host=config.host,
        port=config.port,
        dbname=config.name,
        user=config.user,
        password=config.password,
        connect_timeout=5,
        application_name="taskbot-nik-release",
        options="-c statement_timeout=30000 -c lock_timeout=5000",
    )
    opened.set_session(readonly=read_only)
    return opened


def masks_numbers(source: Mapping[str, str]) -> bool:
    """Mask unless `MASK` explicitly turns masking off (`AppSettings` reads it the same way).

    An empty, missing or invalid value masks: the default is private.
    """
    return source.get("MASK", "").strip().casefold() not in {"0", "false", "off", "no"}


def shown_number(number: int, *, mask: bool) -> str:
    """A held number for --show: in full only when masking is off.

    A well-formed number is masked like `display_nik`. A malformed one, for example 15
    digits, keeps only its last two digits, and one of four digits or fewer none, so it
    never prints in full.
    """
    text = str(number)
    if not mask:
        return text
    if len(text) == 16:
        return f"{text[:6]}****{text[-6:]}"
    if len(text) <= 4:
        return "*" * len(text)
    return "*" * (len(text) - 2) + text[-2:]


def _print_plan(plan: ReleasePlan, *, show: bool, mask: bool = True) -> None:
    print(f"Held for {HELD}: {len(plan.held)}")
    print(
        f"Parse now: {len(plan.releasable)} | Still failing: {sum(plan.failures.values())}"
    )
    for field, count in sorted(plan.failures.items()):
        print(f"  still failing on {field}: {count}")
    if show:
        for customer in plan.held:
            result = (
                "parses now"
                if customer.failure is None
                else f"still fails on {customer.failure}"
            )
            print(
                f"  {customer.table}  {shown_number(customer.number, mask=mask)}  {result}"
            )


def _parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        metavar="TOKEN",
        help=(
            "Release every held number in every operator table that parses now, "
            "with the token of the dry run"
        ),
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help=(
            "Also list each held number and its result in this terminal, masked "
            "unless MASK is off"
        ),
    )
    return parser.parse_args(argv)


def _error(message: str) -> None:
    print(message, file=sys.stderr)


def main(
    argv: list[str] | None = None,
    *,
    mapping_path: Path = DEFAULT_MAPPING_PATH,
    environ: Mapping[str, str] | None = None,
) -> int:
    args = _parse_arguments(argv)
    try:
        mapping = read_region_mapping(mapping_path)
    except NIKValidationError as exc:
        _error(f"Cannot read the region mapping: {exc.reason}")
        return EXIT_REFUSED
    command = "uv run python -m src.database.operator_quota_store.nik_parsing_release"
    try:
        source = load_environment(environ, load_env_file=environ is None)
        manager = OperatorDatabaseManager.from_env(
            source, load_env_file=False, require_operator_targets=False
        )
    except ValueError, KeyError, OSError:
        # The message may name a setting's value; print none of it.
        _error(
            "The database settings are missing or invalid. Check the DB_ settings. "
            "Nothing was read or changed."
        )
        return EXIT_REFUSED
    try:
        opened = _connect(manager, read_only=args.apply is None)
    except psycopg2.Error as exc:
        _error(
            f"Could not connect (SQLSTATE {exc.pgcode or 'unavailable'}). "
            "Nothing was read or changed."
        )
        return EXIT_DATABASE
    try:
        try:
            with opened.cursor() as cursor:
                if args.apply is None:
                    plan = read_plan(cursor, mapping, lock=False)
                else:
                    plan = apply_release(cursor, mapping, args.apply)
        except StaleReview:
            with suppress(psycopg2.Error):
                opened.rollback()
            _error(
                "The held customers or their results changed since your review. "
                f"Nothing was released. Run `{command}` again and check the new result."
            )
            return EXIT_REFUSED
        except psycopg2.Error as exc:
            # Nothing was committed, so the database keeps every row as it was.
            with suppress(psycopg2.Error):
                opened.rollback()
            _error(
                f"Could not read or release (SQLSTATE {exc.pgcode or 'unavailable'}). "
                "Nothing was released."
            )
            return EXIT_DATABASE
        try:
            opened.commit()
        except psycopg2.Error as exc:
            if args.apply is None:
                _error(
                    f"The dry run ended with a database error (SQLSTATE "
                    f"{exc.pgcode or 'unavailable'}). Nothing was changed."
                )
                return EXIT_DATABASE
            # The commit may or may not have reached the database. Never replay it.
            _error(
                "The database did not confirm the release, so it may or may not be "
                "saved. Do not run --apply again. Run the dry run to see which "
                f"customers are still held: `{command}`"
            )
            return EXIT_UNCERTAIN
    finally:
        # The outcome is settled before this point; a failing close changes nothing.
        with suppress(psycopg2.Error):
            opened.close()
    _print_plan(plan, show=args.show, mask=masks_numbers(source))
    if args.apply is not None:
        print(f"Released: {len(plan.releasable)}. The queue may offer them again.")
    elif plan.releasable:
        print(f"Review token: {plan.token}")
        print(f"To release all of them: {command} --apply {plan.token}")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
