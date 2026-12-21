"""Copy today's `.env` values into the database once: `import_environment`.

Runtime settings, operators (ID, display name, table) and their credentials move to
`taskbot_app`; with `include_customer_lists`, each `NIK_n` list becomes a batch. The values
are parsed by the same code the CLI uses (`AppSettings`, `OperatorTargets`), so the result
matches what a CLI run would do. The summary holds counts only, never values.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from typing import Any

from src.controllers import batches, operators, settings
from src.controllers.context import ControllerContext
from src.controllers.errors import InvalidInputError
from src.database.app_store import operator_registry
from src.database.operator_quota_store.operator_targets import OperatorTargets
from src.shared.settings import AppSettings


def import_environment(
    context: ControllerContext,
    source: Mapping[str, str],
    *,
    include_customer_lists: bool = False,
) -> dict[str, Any]:
    app = AppSettings.from_env(source, load_env_file=False)
    targets = OperatorTargets.from_env(source, load_env_file=False)
    changes: dict[str, object] = {
        "headless": app.headless,
        "mask_nik": app.mask_nik,
        "max_concurrent_accounts": app.max_concurrent_accounts,
        "customer_update_min_interval_seconds": _pacing(
            source, "CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS", 1.0
        ),
        "customer_update_jitter_seconds": _pacing(
            source, "CUSTOMER_UPDATE_JITTER_SECONDS", 0.25
        ),
    }
    if app.url_application:
        changes["url_application"] = app.url_application
    current = settings.get_settings(context)
    settings.update_settings(context, changes, expected_version=current.version)

    summary: dict[str, Any] = {
        "operators_created": 0,
        "operators_updated": 0,
        "batches": [],
    }
    for account in app.accounts:
        target = targets.resolve(account.operator_id)
        with context.transaction() as cursor:
            existing = operator_registry.get_operator(cursor, account.operator_id)
        if existing is None:
            operators.create_operator(
                context,
                operator_id=account.operator_id,
                display_name=target.operator_name,
                legacy_table=target.table_name,
                email=account.email_user,
                pin=account.pin_user,
            )
            summary["operators_created"] += 1
        else:
            if existing.legacy_table != target.table_name:
                raise InvalidInputError(
                    f"Operator {account.operator_id} uses {existing.legacy_table} in the "
                    f"database but {target.table_name} in .env; fix one first.",
                    code="legacy_table_mismatch",
                )
            operators.update_operator(
                context, account.operator_id, display_name=target.operator_name
            )
            operators.set_credentials(
                context,
                account.operator_id,
                email=account.email_user,
                pin=account.pin_user,
            )
            summary["operators_updated"] += 1
        if include_customer_lists and account.nik:
            raw = ",".join(account.nik)
            digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
            created = batches.create_batch(
                context,
                account.operator_id,
                raw,
                idempotency_key=f"env-import-{digest}",
            ).batch
            summary["batches"].append(
                {
                    "operator_id": account.operator_id,
                    "total": created.total_count,
                    "pending": created.pending_count,
                    "skipped": created.counts.get("skip_reasons", {}),
                }
            )
    return summary


def _pacing(source: Mapping[str, str], name: str, default: float) -> float:
    """The same rule as `main._nonnegative_env_float`."""
    raw = source.get(name, "").strip()
    if not raw:
        return default
    value = float(raw)
    if not math.isfinite(value) or value < 0:
        raise InvalidInputError(
            f"{name} must be finite and non-negative.", code="invalid_pacing"
        )
    return value
