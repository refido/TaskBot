from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database.customer_anomalies import (
    UNREADABLE_SALE_TIME,
    MonthHistoryError,
)
from src.database.manual_report_sync import ManualSync, sync_saved_report
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.report_resync import ReportRefused
from src.shared.logging_utils import configure_logging, logger

# Why `sync-report` stored nothing, and what to do. Never with a value from the report.
REFUSALS = {
    "report_missing": "The report file does not exist.",
    "report_unreadable": "The report, its summary.json or its corrections cannot be "
    "read. Compare the sales in Rekap Penjualan.",
    "report_unsafe": "The report, or a file beside it, is a folder or a link.",
    "report_too_large": "The report is larger than 32 MiB.",
    "report_format": "Name an items.jsonl, items.csv or items_snapshot.json file.",
    "report_mismatch": "The file mixes rows of several runs or operators, or is not a "
    "report. Synchronize each operator's own report.",
    "report_masked": "The report has masked customer numbers. Different customers can "
    "share the visible digits, so TaskBot never guesses one.",
    "report_changed": "The report or its corrections changed just now. Try again.",
    "report_in_other_table": "Another operator table already has results of this report. "
    "Check which table the operator used.",
    "sale_time_unreadable": UNREADABLE_SALE_TIME,
    "operator_unknown": "No configured operator matches the report. Check "
    "NAME_OPERATORS_<n> and OPERATOR_<n>_ID, or name the table with --table.",
    "table_not_configured": "The table given with --table has no configured operator.",
    "table_layout_differs": "An operator table is old or unknown, so TaskBot cannot see "
    "what it knows.",
    "archive_unreadable": "This login may not see which customers deduplication removed. "
    "Install migration 011 with its grants.",
    "writer_permissions": "This login may not read or change a table that the check needs.",
    "operator_busy": "The operator has a running run. Try again after it.",
    "journal_busy": "Another TaskBot program uses the operator's quota journal. Try "
    "again after it.",
    "journal_events_outstanding": "The operator has a sale without a final outcome. "
    "Settle it first: uv run python -m src.database.quota_delivery.recover_quota "
    "<operator> list",
    "journal_unavailable": "The operator's quota journal cannot be verified. Check the "
    "operator in Recovery.",
    "maintenance_busy": "A deduplication is working. Try again after it.",
    "database_busy": "Another program holds the operator table, or synchronizes a report. "
    "Try again.",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Initialize TaskBot PostgreSQL tables and sync report rows."
    )
    subparsers = parser.add_subparsers(dest="command")

    subparsers.add_parser(
        "init",
        help="Create the configured database if needed, then create OPERATOR_1 and OPERATOR_2.",
    )

    sync_parser = subparsers.add_parser(
        "sync-report",
        help="Sync an items CSV, JSONL, or snapshot JSON report into an operator table. "
        "A sale that the database may already know is held.",
    )
    sync_parser.add_argument(
        "report_path", help="Path to items.csv, items.jsonl, or items_snapshot.json."
    )
    sync_parser.add_argument(
        "--table",
        choices=("OPERATOR_1", "OPERATOR_2"),
        help="Force all report rows into a specific table.",
    )

    return parser


def _held_rows(result: ManualSync) -> list[str]:
    """What the owner must know when rows were held."""
    if not result.held:
        return []
    lines = [
        "Held rows changed nothing. A quota can be too low: compare Rekap Penjualan."
    ]
    if not result.history_installed:
        lines.append(
            "Without the monthly history (migration 010) no missing sale can be added."
        )
    if not result.corrections_known:
        lines.append(
            "Without the summary.json beside the report no missing sale can be added."
        )
    if not result.journals_readable:
        lines.append(
            "A quota journal on this PC cannot be read, and it may hold these sales. No "
            "missing sale can be added. Check the operators in Recovery."
        )
    if result.sale_waits:
        lines.append(
            "A customer of this report has a sale without a final outcome in another quota "
            "journal on this PC, so that customer's missing sale was not added. Settle it "
            "with the operator and the database settings of its run, then try again."
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    command = args.command or "init"
    logging_meta = configure_logging(app_name="db_management")

    logger.bind(
        event="db_management.started",
        command=command,
        report_path=str(getattr(args, "report_path", "")),
        table_name=getattr(args, "table", None),
        run_id=logging_meta["run_id"],
        json_log_path=logging_meta["json_log_path"],
        db_json_log_path=logging_meta["db_json_log_path"],
    ).info("Database management command started")

    try:
        require_targets = command == "sync-report"
        manager = OperatorDatabaseManager.from_env(
            require_operator_targets=require_targets
        )

        if command == "init":
            manager.ensure_database_and_tables()
            logger.bind(
                event="db_management.finished",
                command=command,
            ).info("Database management command finished")
            print("Database and OPERATOR_1/OPERATOR_2 tables are ready.")
            return 0

        if command == "sync-report":
            result = sync_saved_report(
                manager, Path(args.report_path), table_name=args.table
            )
            stored = result.updated + result.sales_added
            logger.bind(
                event="db_management.finished",
                command=command,
                report_path=str(args.report_path),
                table_name=args.table,
                processed=result.rows,
                inserted_or_updated=stored,
                skipped=result.rows - stored,
                sales_added=result.sales_added,
                unchanged=result.unchanged,
                held=result.held,
            ).info("Database management command finished")
            print(
                "Report sync complete: "
                f"processed={result.rows}, "
                f"inserted_or_updated={stored}, "
                f"skipped={result.rows - stored}, "
                f"source={args.report_path}"
            )
            print(
                f"sales_added={result.sales_added}, "
                f"unchanged={result.unchanged}, held={result.held}"
            )
            for line in _held_rows(result):
                print(line)
            return 0
    except ReportRefused as exc:
        logger.bind(
            event="db_management.refused",
            command=command,
            report_path=str(getattr(args, "report_path", "")),
            table_name=getattr(args, "table", None),
            code=exc.code,
        ).warning("Report sync refused")
        print(f"Nothing was stored. {REFUSALS[exc.code]}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - CLI boundary logs every failure.
        logger.bind(
            event="db_management.failed",
            command=command,
            report_path=str(getattr(args, "report_path", "")),
            table_name=getattr(args, "table", None),
            json_log_path=logging_meta["json_log_path"],
            db_json_log_path=logging_meta["db_json_log_path"],
        ).exception("Database management command failed")
        if isinstance(exc, MonthHistoryError):
            print(exc, file=sys.stderr)  # It says how to retry, without customer data.
        print(
            "Database management failed. "
            f"See DB log file: {logging_meta['db_json_log_path']}",
            file=sys.stderr,
        )
        return 1

    parser.error(f"Unsupported command: {command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
