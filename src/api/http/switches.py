"""The optional API features and their start-up switches, listed once.

`create_app(..., environ=mapping)` calls each feature's install function with the mapping
the API process loaded at start; each one reads and validates only its own switch (an
invalid value raises `ValueError` naming the variable). With `environ=None` no optional
feature is installed. `scripts/export_openapi.py` and the OpenAPI tests import
`all_switches_on` from here to build `docs/api/openapi-all-switches.json`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from fastapi import FastAPI

from src.api.http import (
    database_maintenance_routes,
    db2_preview_routes,
    diagnostics_routes,
    owner_action_routes,
    recovery_action_routes,
    recovery_correction_routes,
    rekap_capture_routes,
    session_export_routes,
)
from src.api.http.standalone_run_routes import install_standalone_runs
from src.api.standalone_runs import SWITCH as STANDALONE_RUNS_SWITCH
from src.controllers.recovery_actions import SWITCH as RECOVERY_ACTIONS_SWITCH
from src.shared.owner_passphrase import VARIABLE as OWNER_ACTION_VERIFIER

Installer = Callable[[FastAPI, Mapping[str, str]], bool]

# In installation order. Add a new optional feature here and nowhere else.
OPTIONAL_FEATURES: tuple[tuple[str, Installer], ...] = (
    (RECOVERY_ACTIONS_SWITCH, recovery_action_routes.install),
    (STANDALONE_RUNS_SWITCH, install_standalone_runs),
    (diagnostics_routes.SWITCH, diagnostics_routes.install_diagnostics),
    (db2_preview_routes.SWITCH, db2_preview_routes.register_db2_preview),
    # Needs the recovery actions switch on; the worker applies each correction.
    (recovery_correction_routes.SWITCH, recovery_correction_routes.install),
    # The worker reads the same switch and refuses what waits when it is off there.
    (database_maintenance_routes.SWITCH, database_maintenance_routes.install),
    # Not a 1 or 0: the verifier itself turns it on. The features that need the owner's
    # confirmation come after it.
    (OWNER_ACTION_VERIFIER, owner_action_routes.install),
    (session_export_routes.SWITCH, session_export_routes.install),
    (rekap_capture_routes.SWITCH, rekap_capture_routes.install),
)
# For the document only. Nobody knows a passphrase whose hash is all zeros.
_NOBODYS_VERIFIER = f"scrypt$32768$8$1${'0' * 32}${'0' * 64}"
OPTIONAL_SWITCHES: tuple[str, ...] = tuple(name for name, _ in OPTIONAL_FEATURES)


def all_switches_on() -> dict[str, str]:
    """A start mapping with every optional API switch on (for the all-switches document)."""
    return {
        **dict.fromkeys(OPTIONAL_SWITCHES, "1"),
        OWNER_ACTION_VERIFIER: _NOBODYS_VERIFIER,
    }


def install_optional_features(app: FastAPI, environ: Mapping[str, str]) -> None:
    for _, install in OPTIONAL_FEATURES:
        install(app, environ)
