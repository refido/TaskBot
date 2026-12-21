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
from src.api.http.db2_preview_routes import register_db2_preview
from src.api.http.diagnostics_routes import install_diagnostics
from src.api.http.recovery_action_routes import install as install_recovery
from src.api.http.recovery_correction_routes import install as install_correction
from src.api.http.standalone_run_routes import install_standalone_runs
from src.api.http.switches import OPTIONAL_SWITCHES, all_switches_on

TOKEN = "t" * 32
STANDALONE = "TASKBOT_API_STANDALONE_RUNS"
DIAGNOSTICS = "TASKBOT_API_DIAGNOSTICS"
DB2 = "TASKBOT_API_DB2_PREVIEW"
RECOVERY = "TASKBOT_API_RECOVERY_ACTIONS"
MANUAL = "TASKBOT_REKAP_MANUAL_CORRECTION"
# A switch that needs another one on; the others stand alone.
NEEDS: dict[str, dict[str, str]] = {MANUAL: {RECOVERY: "1"}}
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
    assert OPTIONAL_SWITCHES == (RECOVERY, STANDALONE, DIAGNOSTICS, DB2, MANUAL)
    assert all_switches_on() == {
        STANDALONE: "1",
        DIAGNOSTICS: "1",
        DB2: "1",
        RECOVERY: "1",
        MANUAL: "1",
    }


@pytest.mark.parametrize(
    "environ",
    [
        None,
        {},
        {STANDALONE: "0", DIAGNOSTICS: "0", DB2: "0", RECOVERY: "0", MANUAL: "0"},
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


@pytest.mark.parametrize("switch", [STANDALONE, DIAGNOSTICS, DB2, RECOVERY, MANUAL])
def test_each_switch_adds_exactly_its_own_routes(switch: str) -> None:
    needed = NEEDS.get(switch, {})
    plain = _operations(_app(needed or None))
    added = _operations(_app({**needed, switch: "1"})) - plain
    assert added == SWITCHED_ROUTES[switch]


def test_every_switch_on_adds_every_switched_route() -> None:
    added = _operations(_app(all_switches_on())) - _operations(_app(None))
    assert added == set().union(*SWITCHED_ROUTES.values())


@pytest.mark.parametrize("switch", [STANDALONE, DIAGNOSTICS, RECOVERY, MANUAL])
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


def test_install_functions_read_only_their_own_switch() -> None:
    app = create_app(Mock(), token=TOKEN)
    assert install_standalone_runs(app, {DIAGNOSTICS: "1"}) is False
    assert install_diagnostics(app, {STANDALONE: "1"}) is False
    assert install_standalone_runs(app, {DIAGNOSTICS: "yes"}) is False
    assert register_db2_preview(app, {STANDALONE: "1", DIAGNOSTICS: "1"}) is False
    assert install_standalone_runs(app, {DB2: "1"}) is False
    assert install_diagnostics(app, {DB2: "1"}) is False
    assert register_db2_preview(app, {DIAGNOSTICS: "yes"}) is False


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
