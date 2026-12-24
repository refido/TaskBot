"""Settle or resume one sale in a process of its own, and end that process at one step.

`tests/contract/test_recovery_restart_postgres.py` starts it. The process is terminated by
the system, so no `finally`, no `close` and no flush runs, as when the PC loses power or
the owner ends the worker by force. The database, journal and settlement store are real;
the shop is the synthetic ledger. The caller passes one JSON object, and the database login
in the environment.
"""

from __future__ import annotations

import json
import os
import signal
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from rekap_fixture import RekapLedger
from settlement_run import OPERATOR, LedgerReader, fix_clock

from scripts import rekap_reconcile as command
from src.business_workflow.operator_run import rekap_settlement
from src.controllers import rekap_recovery
from src.controllers.rekap_settlement_effects import RekapSettlementEffects
from src.controllers.stored_outcomes import finish_stored_outcomes, stopped_operators
from src.database.app_store.connection import AppDatabase
from src.database.operator_quota_store.operator_store import OperatorDatabaseManager
from src.database.operator_quota_store.operator_targets import (
    DatabaseConfig,
    OperatorTarget,
    OperatorTargets,
)
from src.database.quota_delivery.quota_journal import QuotaJournal
from src.database.quota_delivery.rekap_settlement_store import (
    SettlementState,
    SettlementStore,
)
from src.database.quota_delivery.report_syncer import DatabaseReportSyncer
from src.shared.settings import AccountSettings, AppSettings

# In the order of the settlement. Each step: where, which method, and whether the process
# ends before or after it.
STEPS: dict[str, tuple[type, str, str]] = {
    "decision stored": (SettlementStore, "record", "after"),
    "batch decided": (rekap_recovery.StoppedRunReport, "apply_settlement", "before"),
    "report corrected": (rekap_recovery.StoppedRunReport, "apply_settlement", "after"),
    "published": (DatabaseReportSyncer, "resolve_deferred", "before"),
    "sale in journal": (QuotaJournal, "deliver_deferred", "before"),
    "quota committed": (DatabaseReportSyncer, "_deliver_event", "after"),
    "journal row deleted": (SettlementStore, "advance", "before"),
    "resolved": (RekapSettlementEffects, "acknowledge", "before"),
    "acknowledged": (RekapSettlementEffects, "acknowledge", "after"),
}


def end_process() -> None:
    """End this process at once: on Windows os.kill() is TerminateProcess()."""
    assert os.name == "nt"
    os.kill(os.getpid(), signal.SIGTERM)


def end_at(patch: pytest.MonkeyPatch, step: str) -> None:
    owner, name, when = STEPS[step]
    real: Callable[..., Any] = getattr(owner, name)

    def ending(*args: Any, **options: Any) -> Any:
        here = name != "advance" or args[2] is SettlementState.RESOLVED
        if here and when == "before":
            end_process()
        result = real(*args, **options)
        if here and when == "after":
            end_process()
        return result

    patch.setattr(owner, name, ending)


def reconcile(spec: dict[str, Any], manager: OperatorDatabaseManager) -> int:
    ledger = RekapLedger()
    if spec["sold_at"] is not None:
        sold_at = datetime.fromisoformat(spec["sold_at"])
        ledger.add(OPERATOR, spec["customer"], when=sold_at)

    @contextmanager
    def shop(*_: Any) -> Iterator[LedgerReader]:
        yield LedgerReader(ledger)

    dependencies = replace(
        command.default_dependencies(OPERATOR),
        settings=lambda: AppSettings(
            url_application="http://127.0.0.1:9",
            accounts=(AccountSettings("operator1@example.invalid", "1", (), OPERATOR),),
        ),
        manager=lambda: manager,
        shop_session=shop,
    )
    argv = ["--operator", OPERATOR, "--run", spec["report_run"], "--apply"]
    return command.main(argv, dependencies=dependencies)


def resume(config: DatabaseConfig) -> int:
    """What the supervisor's recovery lane does for the operator."""
    database = AppDatabase.for_writer(config)
    (operator,) = stopped_operators(database)
    return 0 if finish_stored_outcomes(database, config, operator) else 1


def main(argument: str) -> int:
    spec = json.loads(argument)
    config = DatabaseConfig(
        "127.0.0.1",
        55432,
        os.environ["TASKBOT_QUOTA_TEST_DB"],
        os.environ["PGUSER"],
        os.environ["PGPASSWORD"],
    )
    patch = pytest.MonkeyPatch()
    fix_clock(patch)
    reports = Path(spec["reports"])
    patch.setattr(rekap_recovery, "REPORTS_ROOT", reports)
    patch.setattr(command, "REPORTS_ROOT", reports)
    defaults = rekap_settlement.Settlement.__init__.__kwdefaults__ or {}
    patch.setitem(defaults, "host_offset", lambda: timedelta(hours=7))
    end_at(patch, spec["step"])
    if spec["mode"] == "resume":
        return resume(config)
    target = OperatorTarget("OPERATOR_1", "Fixture", operator_id=OPERATOR)
    return reconcile(spec, OperatorDatabaseManager(config, OperatorTargets((target,))))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1]))
