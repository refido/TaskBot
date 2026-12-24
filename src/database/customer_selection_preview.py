"""Show the proposed customer order in the operator's local terminal."""

import argparse
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date
from getpass import GetPassWarning, getpass
from pathlib import Path
from typing import TYPE_CHECKING, cast
from warnings import catch_warnings, simplefilter

import psycopg2

from src.database import customer_anomalies
from src.shared.logging_utils import logger

if TYPE_CHECKING:
    from psycopg2.extensions import cursor

PREVIEW_OPERATOR_TABLES = {1: 'public."OPERATOR_1"', 2: 'public."OPERATOR_2"'}
LOWOKWARU_PREFIX = "357305"
_QUERY_PATH = (
    Path(__file__).resolve().parents[2]
    / "db_query/queries/db2-customer-selection-preview.sql"
)

# Check effective role privileges before reading customer rows. The connection
# also marks the transaction read-only, independently of role configuration.
_CHECK_PREVIEW_ACCESS = """
    SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Jakarta')::date,
           current_setting('transaction_read_only') = 'on'
           AND NOT (rolsuper OR rolcreaterole OR rolcreatedb OR rolreplication OR rolbypassrls)
           AND (
               SELECT COUNT(*) = 2 AND BOOL_AND(
                   has_table_privilege(c.oid, 'SELECT')
                   AND NOT has_table_privilege(
                       c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER, MAINTAIN'
                   )
                   AND NOT has_any_column_privilege(c.oid, 'INSERT, UPDATE, REFERENCES')
                   AND NOT pg_has_role(c.relowner, 'MEMBER')
               )
               FROM pg_catalog.pg_class AS c
               WHERE c.oid IN ('public."OPERATOR_1"'::regclass, 'public."OPERATOR_2"'::regclass)
                 AND c.relkind IN ('r', 'p')
           )
    FROM pg_catalog.pg_roles
    WHERE rolname = current_user
"""

type PreviewRow = tuple[int | None, int, str, str]


class PreviewAccessError(Exception):
    """The current role cannot run a read-only operator preview."""


@dataclass(frozen=True)
class OutsideSales:
    inside: int
    outside: int
    closed: bool

    @property
    def capacity(self) -> int:
        return max(0, self.inside - self.outside)

    @property
    def gate(self) -> str | None:
        if self.closed or (self.outside > 0 and self.outside >= self.inside):
            return "Outside selection closed for this month"
        if self.capacity == 0:
            return "Next outside sale would exceed 50%"
        return None

    def reaches_target(self, offered: int) -> bool:
        projected_outside = self.outside + offered
        projected_total = self.inside + projected_outside
        return projected_total > 0 and 10 * projected_outside >= 3 * projected_total


def _preview_day(db_cursor: cursor) -> date:
    db_cursor.execute(_CHECK_PREVIEW_ACCESS)
    result = cast("tuple[date, bool] | None", db_cursor.fetchone())
    if result is None or not result[1]:
        raise PreviewAccessError(
            "Use a dedicated SELECT-only preview role for both operator tables."
        )
    return result[0]


def read_anomalies(db_cursor: cursor, operator: int, business_day: date) -> list[int]:
    """The customers whom the three-month rule keeps out of this operator's queue.

    Refuses when it cannot see them: only the owner puts such a customer back in the queue.
    """
    history = customer_anomalies.read_history(
        db_cursor, operator=operator, business_day=business_day
    )
    if history.unseen:
        raise PreviewAccessError(
            "The preview login cannot read the monthly customer history, so customers who "
            "wait for the owner cannot be left out. Run public.taskbot_grant_month_history "
            "(migration 010) for this login."
        )
    if history.state == "unreadable":
        logger.bind(event="database.month_history.unreadable").warning(
            "The preview login cannot read the monthly customer history. Once three "
            "complete months exist, there is no database queue without it"
        )
    return [customer.customer_number for customer in history.customers]


def preview_statement(
    *,
    operator: int,
    business_day: date,
    first_processing_day: bool,
    outside_sales: OutsideSales | None,
    anomalies: list[int],
) -> tuple[str, dict[str, object]]:
    """Bind the DB2 classifier for either area using fixed operator tables."""
    # Only the fixed, quoted identifiers are interpolated. Bind every input value.
    statement = _QUERY_PATH.read_text(encoding="utf-8").format(
        operator_table=PREVIEW_OPERATOR_TABLES[operator],
        other_operator_table=PREVIEW_OPERATOR_TABLES[3 - operator],
    )
    return statement, {
        "business_day": business_day,
        "first_processing_day": first_processing_day,
        "area_prefix": LOWOKWARU_PREFIX,
        "inside": outside_sales is None,
        "outside_gate": None if outside_sales is None else outside_sales.gate,
        "outside_capacity": 0 if outside_sales is None else outside_sales.capacity,
        "anomalies": anomalies,
        "anomaly_reason": customer_anomalies.REVIEW_REASON,
    }


def read_preview(
    db_cursor: cursor,
    *,
    operator: int,
    business_day: date,
    first_processing_day: bool,
    outside_sales: OutsideSales | None,
) -> list[PreviewRow]:
    """Read one area's queue and review reasons in an authorized snapshot."""
    statement, parameters = preview_statement(
        operator=operator,
        business_day=business_day,
        first_processing_day=first_processing_day,
        outside_sales=outside_sales,
        anomalies=read_anomalies(db_cursor, operator, business_day),
    )
    db_cursor.execute(statement, parameters)
    return cast("list[PreviewRow]", db_cursor.fetchall())


def _parse_arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument(
        "--user", required=True, help="Dedicated PostgreSQL preview login"
    )
    parser.add_argument(
        "--operator", required=True, type=int, choices=tuple(PREVIEW_OPERATOR_TABLES)
    )
    parser.add_argument("--area", choices=("inside", "outside"), default="inside")
    parser.add_argument(
        "--first-processing-day",
        action="store_true",
        help="Today is the first processing day of the WIB month for this operator",
    )
    comparison = parser.add_mutually_exclusive_group()
    comparison.add_argument(
        "--compare-day",
        action="store_true",
        help="Compare opening and closing queues in memory and show aggregate changes",
    )
    comparison.add_argument(
        "--compare-manual",
        action="store_true",
        help="Compare a privately entered manual list with the same-length eligible preview",
    )
    parser.add_argument(
        "--confirmed-monthly-sales",
        type=int,
        nargs=2,
        metavar=("INSIDE", "OUTSIDE"),
        help="Confirmed sales for this operator in the current WIB month",
    )
    parser.add_argument(
        "--outside-state",
        choices=("open", "closed"),
        help="Whether outside selection has already closed this WIB month",
    )
    args = parser.parse_args(argv)
    counts = args.confirmed_monthly_sales
    if args.area == "outside":
        if counts is None or min(counts) < 0 or args.outside_state is None:
            parser.error(
                "Outside preview requires non-negative monthly sales and --outside-state."
            )
    elif counts is not None or args.outside_state is not None:
        parser.error("Monthly sales and outside state apply only to --area outside.")
    if not sys.stdout.isatty():
        parser.error("Open the preview in an interactive terminal.")
    if args.compare_day and not sys.stdin.isatty():
        parser.error("Keep an interactive terminal open for the two daily captures.")
    if args.compare_manual and not sys.stdin.isatty():
        parser.error("Enter the manual list in an interactive terminal.")
    return args


@contextmanager
def preview_snapshot(
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    statement_timeout_ms: int | None = None,
) -> Iterator[tuple[cursor, date]]:
    """Check both operator tables before reading through the passfile login."""
    with closing(
        psycopg2.connect(  # type: ignore[no-untyped-call]  # psycopg2 ships no type annotations
            host=host,
            port=port,
            dbname=database,
            user=user,
            connect_timeout=5,
            application_name="taskbot-preview",
            options="-c search_path=pg_catalog"
            + (
                f" -c statement_timeout={int(statement_timeout_ms)}"
                if statement_timeout_ms is not None
                else ""
            ),
        )
    ) as connection:
        connection.set_session(isolation_level="REPEATABLE READ", readonly=True)
        with connection.cursor() as db_cursor:
            if statement_timeout_ms is not None:
                db_cursor.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (str(statement_timeout_ms),),
                )
            yield db_cursor, _preview_day(db_cursor)


def capture_preview(
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    operator: int,
    first_processing_day: bool = False,
    outside_sales: OutsideSales | None = None,
) -> tuple[date, list[PreviewRow]]:
    """Read one operator queue with the dedicated preview login."""
    with preview_snapshot(host=host, port=port, database=database, user=user) as (
        db_cursor,
        business_day,
    ):
        return business_day, read_preview(
            db_cursor,
            operator=operator,
            business_day=business_day,
            first_processing_day=first_processing_day,
            outside_sales=outside_sales,
        )


def _capture_preview(
    args: argparse.Namespace, outside_sales: OutsideSales | None
) -> tuple[date, list[PreviewRow]]:
    return capture_preview(
        host=args.host,
        port=args.port,
        database=args.database,
        user=args.user,
        operator=args.operator,
        first_processing_day=args.first_processing_day,
        outside_sales=outside_sales,
    )


def _describe_rule(history: customer_anomalies.History) -> str:
    """Say whether the three-month rule works, so an empty result is not misread."""
    if history.state == "not_installed":
        return "Three-month rule: off. Migration 010 is not installed."
    if history.state == "unreadable":
        return (
            "Three-month rule: off. The preview login cannot read the monthly history. "
            "Once three complete months exist, there is no queue without it."
        )
    text = ""
    if history.state == "stopped":
        text = "recording is stopped for this operator. "
    elif history.state == "collecting" and history.recording_since is not None:
        since = history.recording_since.astimezone(customer_anomalies.WIB).date()
        text = (
            f"recording since {since}, so this operator has three complete months "
            f"on {history.first_review_day} at the earliest. "
        )
    # Months of the other operator can hold a customer back in every state.
    waiting = len(history.customers)
    who = "1 customer waits" if waiting == 1 else f"{waiting} customers wait"
    return f"Three-month rule: {text}{who} for the owner."


def _closing_outside_sales() -> OutsideSales:
    while True:
        fields = input(
            "After final sync, enter confirmed monthly inside and outside sales "
            "and the outside state (open or closed): "
        ).split()
        if len(fields) == 3 and fields[2] in {"open", "closed"}:
            try:
                inside, outside = map(int, fields[:2])
            except ValueError:
                pass
            else:
                if min(inside, outside) >= 0:
                    return OutsideSales(inside, outside, fields[2] == "closed")
        print("Enter two non-negative counts followed by open or closed.")


def _compare_day(
    args: argparse.Namespace,
    opening_day: date,
    opening_rows: list[PreviewRow],
    outside_sales: OutsideSales | None,
) -> int:
    print(f"{opening_day} WIB | Operator {args.operator} | {args.area} Lowokwaru")
    print("Opening queue captured in memory.")
    if outside_sales is None:
        input("Press Enter after the operator's final database sync: ")
    else:
        outside_sales = _closing_outside_sales()
    closing_day, closing_rows = _capture_preview(args, outside_sales)
    if closing_day != opening_day:
        print("The WIB date changed. Start a new same-day comparison.", file=sys.stderr)
        return 1

    opening_queue = {
        number: reason for pos, number, _, reason in opening_rows if pos is not None
    }
    closing_queue = {
        number: reason for pos, number, _, reason in closing_rows if pos is not None
    }
    retained = opening_queue.keys() & closing_queue.keys()
    reasons_changed = {
        number for number in retained if opening_queue[number] != closing_queue[number]
    }
    stable = retained - reasons_changed
    opening_order = [number for number in opening_queue if number in stable]
    closing_order = [number for number in closing_queue if number in stable]
    removed = opening_queue.keys() - closing_queue.keys()
    closing_reasons = {number: reason for _, number, _, reason in closing_rows}
    removal_reasons = Counter(
        closing_reasons.get(number, "Absent from selected area") for number in removed
    )

    print(f"Eligible before and after: {len(opening_queue)} → {len(closing_queue)}")
    print(
        f"Added: {len(closing_queue.keys() - opening_queue.keys())} | Removed: {len(removed)}"
    )
    for reason, count in sorted(removal_reasons.items()):
        print(f"  {reason}: {count}")
    print(f"Retained with a changed eligibility reason: {len(reasons_changed)}")
    order = "unchanged" if opening_order == closing_order else "changed"
    print(f"Relative order {order} among {len(stable)} retained with the same reason.")
    return 0


def _compare_manual(
    args: argparse.Namespace, business_day: date, rows: list[PreviewRow]
) -> int:
    print(f"{business_day} WIB | Operator {args.operator} | {args.area} Lowokwaru")
    try:
        with catch_warnings():
            simplefilter("error", GetPassWarning)
            raw = getpass("Paste the comma-separated manual customer list (hidden): ")
    except GetPassWarning as exc:
        raise PreviewAccessError(
            "Use a terminal that can hide the manual list."
        ) from exc
    manual = [part.strip() for part in raw.split(",") if part.strip()]
    if not manual or any(
        not (number.isascii() and number.isdecimal()) for number in manual
    ):
        raise PreviewAccessError(
            "Enter a nonempty comma-separated list of decimal customer numbers."
        )

    preview = [str(number) for position, number, _, _ in rows if position is not None]
    prefix = preview[: len(manual)]
    manual_order = list(dict.fromkeys(manual))
    manual_members, prefix_members = set(manual_order), set(prefix)
    shared = manual_members & prefix_members
    manual_only = manual_members - prefix_members
    manual_shared = [number for number in manual_order if number in shared]
    prefix_shared = [number for number in prefix if number in shared]

    preview_rows = {
        str(number): (position, reason) for position, number, _, reason in rows
    }
    reasons: Counter[str] = Counter()
    for number in manual_only:
        position, reason = preview_rows.get(number, (None, "Absent from selected area"))
        reasons[
            "Eligible below compared prefix" if position is not None else reason
        ] += 1

    print(
        f"Manual entries: {len(manual)} | Duplicate entries: {len(manual) - len(manual_members)}"
    )
    print(f"Eligible preview: {len(preview)} | Compared prefix: {len(prefix)}")
    print(
        f"Shared: {len(shared)} | Manual only: {len(manual_only)} | Preview only: {len(prefix_members - manual_members)}"
    )
    for reason, count in sorted(reasons.items()):
        print(f"  {reason}: {count}")
    order = "matches" if manual_shared == prefix_shared else "differs"
    print(f"Relative order {order} for {len(shared)} shared customers.")
    print(
        "Exact list match."
        if manual == prefix
        else "List differences require operator review."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_arguments(argv)
    outside_sales = None
    if args.area == "outside":
        inside, outside = args.confirmed_monthly_sales
        outside_sales = OutsideSales(
            inside, outside, closed=args.outside_state == "closed"
        )
    try:
        business_day, rows = _capture_preview(args, outside_sales)
        if args.compare_day:
            return _compare_day(args, business_day, rows, outside_sales)
        if args.compare_manual:
            return _compare_manual(args, business_day, rows)
        with preview_snapshot(
            host=args.host, port=args.port, database=args.database, user=args.user
        ) as (db_cursor, today):
            history = customer_anomalies.read_history(
                db_cursor, operator=args.operator, business_day=today
            )
    except EOFError, KeyboardInterrupt:
        if args.compare_manual:
            print("Manual comparison ended before a list was entered.", file=sys.stderr)
            return 1
        if not args.compare_day:
            raise
        print("Daily comparison ended before the closing capture.", file=sys.stderr)
        return 1
    except PreviewAccessError as exc:
        print(exc, file=sys.stderr)
        return 1
    except psycopg2.Error as exc:
        print(
            f"Could not read the preview (SQLSTATE {exc.pgcode or 'unavailable'}).",
            file=sys.stderr,
        )
        return 1

    offered = sum(position is not None for position, *_ in rows)
    print(f"{business_day} WIB | Operator {args.operator} | {args.area} Lowokwaru")
    print(f"{offered} eligible | {len(rows) - offered} for review")
    print(_describe_rule(history))
    if outside_sales is not None and outside_sales.reaches_target(offered):
        print(
            "Warning: current or projected outside sales reach the 30% monthly target."
        )
    for position, customer_number, customer_name, reason in rows:
        label = f"{position:>5}" if position is not None else "Review"
        print(f"{label}  {customer_number}  {customer_name!r}  {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
