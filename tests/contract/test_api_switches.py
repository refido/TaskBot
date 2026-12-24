"""One switch shape for the optional API features (parity wave 1b integration).

`create_app(..., environ=None)` installs no optional feature. With a mapping, each feature
reads and validates its own switch from it; `api_server.py` passes the mapping it read its
settings from. Every value here is synthetic.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI

from src.api.http import create_app
from src.api.http.database_maintenance_routes import install as install_maintenance
from src.api.http.db2_preview_routes import register_db2_preview
from src.api.http.diagnostics_routes import install_diagnostics
from src.api.http.owner_action_routes import install as install_owner_actions
from src.api.http.recovery_action_routes import install as install_recovery
from src.api.http.recovery_correction_routes import install as install_correction
from src.api.http.standalone_run_routes import install_standalone_runs
from src.api.http.switches import OPTIONAL_SWITCHES, all_switches_on
from src.shared.owner_passphrase import Verifier

TOKEN = "t" * 32
STANDALONE = "TASKBOT_API_STANDALONE_RUNS"
DIAGNOSTICS = "TASKBOT_API_DIAGNOSTICS"
DB2 = "TASKBOT_API_DB2_PREVIEW"
RECOVERY = "TASKBOT_API_RECOVERY_ACTIONS"
MANUAL = "TASKBOT_REKAP_MANUAL_CORRECTION"
MAINTENANCE = "TASKBOT_API_DB_MAINTENANCE"
# Not a 1 or 0: a verifier turns the owner's actions on.
OWNER = "TASKBOT_OWNER_ACTION_VERIFIER"
A_VERIFIER = f"scrypt$32768$8$1${'00' * 16}${'00' * 32}"
EXPORT = "TASKBOT_API_SESSION_EXPORT"
CAPTURE = "TASKBOT_API_REKAP_CAPTURE"
# A switch that needs another one on; the others stand alone.
NEEDS: dict[str, dict[str, str]] = {
    MANUAL: {RECOVERY: "1"},
    EXPORT: {OWNER: A_VERIFIER},
    CAPTURE: {OWNER: A_VERIFIER},
}
# The operations each switch adds, and nothing else.
SWITCHED_ROUTES: dict[str, set[tuple[str, str]]] = {
    RECOVERY: {
        ("/v1/recovery/events/{event_id}/confirmed", "post"),
        ("/v1/recovery/events/{event_id}/no-sale", "post"),
        ("/v1/recovery/events/{event_id}/drain", "post"),
        ("/v1/recovery/jobs/{job_id}", "get"),
    },
    MANUAL: {
        ("/v1/recovery/corrections", "get"),
        ("/v1/recovery/events/{event_id}/correction-preview", "get"),
        ("/v1/recovery/events/{event_id}/corrections", "post"),
        ("/v1/recovery/corrections/jobs", "get"),
        ("/v1/recovery/corrections/jobs/{job_id}", "get"),
        ("/v1/recovery/corrections/jobs/{job_id}/cancel", "post"),
    },
    STANDALONE: {
        ("/v1/standalone-runs", "get"),
        ("/v1/standalone-runs/{report_run_id}", "get"),
    },
    DIAGNOSTICS: {("/v1/diagnostics/logging", "get")},
    DB2: {
        ("/v1/operators/{operator_id}/db2-preview", "get"),
        ("/v1/operators/{operator_id}/db2-preview/manual-comparison", "post"),
        ("/v1/operators/{operator_id}/db2-preview/day-comparisons", "post"),
        ("/v1/db2-preview/day-comparisons/{comparison_id}/close", "post"),
        ("/v1/db2-preview/day-comparisons/{comparison_id}", "delete"),
    },
    MAINTENANCE: {
        ("/v1/database/init", "post"),
        ("/v1/runs/{run_id}/sync-report", "post"),
        ("/v1/maintenance/jobs/{job_id}", "get"),
        ("/v1/maintenance/jobs/{job_id}/cancel", "post"),
    },
    OWNER: {
        ("/v1/owner-actions/challenges", "post"),
        ("/v1/owner-actions/challenges/{challenge_id}/close", "post"),
    },
    EXPORT: {
        ("/v1/operators/{operator_id}/session-exports", "post"),
        ("/v1/session-exports/jobs/{job_id}", "get"),
        ("/v1/session-exports", "get"),
        ("/v1/session-exports/{export_name}", "delete"),
    },
    CAPTURE: {
        ("/v1/operators/{operator_id}/rekap-captures", "post"),
        ("/v1/rekap-captures/jobs/{job_id}", "get"),
    },
}


def _operations(app: FastAPI) -> set[tuple[str, str]]:
    return {
        (path, method)
        for path, item in app.openapi()["paths"].items()
        for method in item
    }


def _app(environ: Mapping[str, str] | None) -> FastAPI:
    return create_app(Mock(), token=TOKEN, environ=environ)


def test_the_switch_list_is_defined_once_with_both_features() -> None:
    assert OPTIONAL_SWITCHES == (
        RECOVERY,
        STANDALONE,
        DIAGNOSTICS,
        DB2,
        MANUAL,
        MAINTENANCE,
        OWNER,
        EXPORT,
        CAPTURE,
    )
    assert all_switches_on() == {
        STANDALONE: "1",
        DIAGNOSTICS: "1",
        DB2: "1",
        RECOVERY: "1",
        MANUAL: "1",
        MAINTENANCE: "1",
        OWNER: A_VERIFIER,
        EXPORT: "1",
        CAPTURE: "1",
    }


@pytest.mark.parametrize(
    "environ",
    [
        None,
        {},
        {
            STANDALONE: "0",
            DIAGNOSTICS: "0",
            DB2: "0",
            RECOVERY: "0",
            MANUAL: "0",
            MAINTENANCE: "0",
            OWNER: "",
            EXPORT: "0",
            CAPTURE: "0",
        },
        # Without a passphrase nothing that signs in to the shop exists.
        {EXPORT: "1"},
        {EXPORT: "1", OWNER: " "},
        {CAPTURE: "1"},
        {CAPTURE: "1", OWNER: " "},
    ],
)
def test_no_mapping_or_every_switch_off_installs_no_optional_route(
    environ: Mapping[str, str] | None,
) -> None:
    plain = create_app(Mock(), token=TOKEN)
    operations = _operations(_app(environ))
    assert operations == _operations(plain)
    for routes in SWITCHED_ROUTES.values():
        assert not routes & operations
    assert _app(environ).openapi() == plain.openapi()


@pytest.mark.parametrize(
    "switch",
    [
        STANDALONE,
        DIAGNOSTICS,
        DB2,
        RECOVERY,
        MANUAL,
        MAINTENANCE,
        OWNER,
        EXPORT,
        CAPTURE,
    ],
)
def test_each_switch_adds_exactly_its_own_routes(switch: str) -> None:
    needed = NEEDS.get(switch, {})
    plain = _operations(_app(needed or None))
    on = all_switches_on()[switch]
    added = _operations(_app({**needed, switch: on})) - plain
    assert added == SWITCHED_ROUTES[switch]


def test_every_switch_on_adds_every_switched_route() -> None:
    added = _operations(_app(all_switches_on())) - _operations(_app(None))
    assert added == set().union(*SWITCHED_ROUTES.values())


@pytest.mark.parametrize(
    "switch",
    [STANDALONE, DIAGNOSTICS, RECOVERY, MANUAL, MAINTENANCE, EXPORT, CAPTURE],
)
@pytest.mark.parametrize("value", ["yes", "2", "on"])
def test_an_invalid_switch_value_stops_the_app_naming_the_variable(
    switch: str, value: str
) -> None:
    with pytest.raises(ValueError, match=switch) as raised:
        _app({switch: value})
    assert value not in str(raised.value)


# The DB2 switch's own name contains "2", so its message is checked without the name.
@pytest.mark.parametrize("value", ["yes", "2", "on"])
def test_an_invalid_db2_switch_value_stops_the_app_naming_the_variable(
    value: str,
) -> None:
    with pytest.raises(ValueError, match=DB2) as raised:
        _app({DB2: value})
    assert value not in str(raised.value).replace(DB2, "")


@pytest.mark.parametrize("value", ["1", " TRUE ", "true"])
def test_install_functions_accept_the_on_values(value: str) -> None:
    for install, switch in (
        (install_standalone_runs, STANDALONE),
        (install_diagnostics, DIAGNOSTICS),
        (register_db2_preview, DB2),
        (install_recovery, RECOVERY),
        (install_maintenance, MAINTENANCE),
    ):
        app = create_app(Mock(), token=TOKEN)
        assert install(app, {switch: value}) is True
        assert SWITCHED_ROUTES[switch] <= _operations(app)


@pytest.mark.parametrize("value", ["", "0", "false", " FALSE "])
def test_install_functions_leave_the_app_alone_for_the_off_values(value: str) -> None:
    for install, switch in (
        (install_standalone_runs, STANDALONE),
        (install_diagnostics, DIAGNOSTICS),
        (register_db2_preview, DB2),
        (install_recovery, RECOVERY),
        (install_maintenance, MAINTENANCE),
    ):
        app = create_app(Mock(), token=TOKEN)
        before = app.openapi()
        app.openapi_schema = None
        assert install(app, {switch: value}) is False
        assert app.openapi() == before


@pytest.mark.parametrize("value", ["true", " TRUE ", "yes"])
def test_the_manual_correction_switch_is_exactly_1_or_0(value: str) -> None:
    # The worker and the recovery CLI read only "1" as on; the API agrees.
    with pytest.raises(ValueError, match=MANUAL):
        _app({RECOVERY: "1", MANUAL: value})


@pytest.mark.parametrize("recovery", [None, "0", "false"])
def test_manual_correction_needs_recovery_actions(recovery: str | None) -> None:
    environ = {MANUAL: "1"} if recovery is None else {MANUAL: "1", RECOVERY: recovery}
    with pytest.raises(ValueError, match=RECOVERY):
        _app(environ)
    app = create_app(Mock(), token=TOKEN)
    with pytest.raises(ValueError, match=MANUAL):
        install_correction(app, environ)
    assert not SWITCHED_ROUTES[MANUAL] & _operations(app)


@pytest.mark.parametrize("value", ["", "0", " 0 "])
def test_manual_correction_off_leaves_the_app_alone(value: str) -> None:
    app = create_app(Mock(), token=TOKEN)
    before = app.openapi()
    app.openapi_schema = None
    assert install_correction(app, {RECOVERY: "1", MANUAL: value}) is False
    assert app.openapi() == before
    assert not getattr(app.state, "manual_correction", False)


def test_manual_correction_on_installs_its_routes() -> None:
    app = create_app(Mock(), token=TOKEN)
    assert install_correction(app, {RECOVERY: "true", MANUAL: " 1 "}) is True
    assert SWITCHED_ROUTES[MANUAL] <= _operations(app)
    assert app.state.manual_correction is True


@pytest.mark.parametrize(
    "value", ["1", "0", "true", "yes", "synthetic owner phrase", A_VERIFIER[:-1]]
)
def test_a_value_that_is_no_verifier_stops_the_app(value: str) -> None:
    """Also "0": an owner who writes it expects "off", and an empty value is that."""
    with pytest.raises(ValueError, match=OWNER) as raised:
        _app({OWNER: value})
    assert len(value) == 1 or value not in str(raised.value)


@pytest.mark.parametrize("value", [None, "", "  "])
def test_without_a_verifier_no_feature_can_ask_the_owner(value: str | None) -> None:
    app = create_app(Mock(), token=TOKEN)
    before = app.openapi()
    app.openapi_schema = None
    assert install_owner_actions(app, {} if value is None else {OWNER: value}) is False
    assert app.openapi() == before
    assert app.state.owner_actions is None


def test_nobody_knows_the_passphrase_of_the_document() -> None:
    """The all-switches value is public. It must not work for somebody who copies it."""
    verifier = Verifier.parse(all_switches_on()[OWNER])
    for guess in ("", "0" * 12, "password1234", "synthetic owner phrase"):
        assert not verifier.accepts(guess)


def test_install_functions_read_only_their_own_switch() -> None:
    app = create_app(Mock(), token=TOKEN)
    assert install_standalone_runs(app, {DIAGNOSTICS: "1"}) is False
    assert install_diagnostics(app, {STANDALONE: "1"}) is False
    assert install_standalone_runs(app, {DIAGNOSTICS: "yes"}) is False
    assert register_db2_preview(app, {STANDALONE: "1", DIAGNOSTICS: "1"}) is False
    assert install_standalone_runs(app, {DB2: "1"}) is False
    assert install_diagnostics(app, {DB2: "1"}) is False
    assert register_db2_preview(app, {DIAGNOSTICS: "yes"}) is False
    assert install_maintenance(app, {RECOVERY: "1", DB2: "yes"}) is False
    assert install_owner_actions(app, {MAINTENANCE: "1", DB2: "yes"}) is False


def test_api_server_passes_the_mapping_it_read_its_settings_from(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import api_server

    source = {
        "TASKBOT_API_HOST": "127.0.0.1",
        "TASKBOT_API_PORT": "10902",
        "TASKBOT_API_TOKEN": "synthetic-switch-shape-test-token",
        "DB_HOST": "127.0.0.1",
        "DB_PORT": "55432",
        "DB_NAME": "taskbot_switch_test_cafe0000",
        STANDALONE: "1",
    }
    monkeypatch.setattr(api_server, "load_environment", lambda **_: source)
    monkeypatch.setattr(api_server.AppDatabase, "for_api", Mock())
    monkeypatch.setattr(api_server.PreviewDatabase, "for_api", Mock(return_value=None))
    monkeypatch.setattr(api_server, "recovery_directory", lambda: tmp_path)
    factory = Mock()
    monkeypatch.setattr(api_server, "create_app", factory)
    monkeypatch.setattr(api_server.uvicorn, "run", Mock())
    api_server.main()
    factory.assert_called_once()
    assert factory.call_args.kwargs["environ"] is source
