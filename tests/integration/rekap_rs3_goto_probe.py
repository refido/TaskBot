"""RS3 F714 probe: the dashboard goto failures on the fake shop, any source.

Not collected by the normal suite (the name does not start with ``test_``).
``tests/harness/rekap_rs3_forge_shape.py`` runs it on a copy of the tracked
files, optionally with the reader modules restored from another revision such
as ``forge`` before RS3. It asserts only what pilot 3 recorded, so it passes on
both sources, and prints the RS3 fields where the source records them. Every
printed value is a fixed code, a bool or a count from the loopback fake shop.
The interrupt cases restore RS3's shared-tab start in the fixture.
"""

import json
from pathlib import Path

import pytest
from test_rekap_shadow import run_pilot  # noqa: F401 - the fixture, by name.

from src.business_workflow.operator_run import rekap_reader

PREFIX = "RS3-PROBE"
RS3_FIELDS = (
    "guard_aborts",
    "first_navigation_stop",
    "goto_error_category",
    "goto_error_detach_hint",
    "dashboard_status_class",
    "dashboard_redirect",
    "goto_navigations",
)


def test_probe_runs_on_the_copied_source() -> None:
    source = Path(rekap_reader.__file__).resolve()
    assert source.is_relative_to(Path.cwd().resolve())
    print(PREFIX, json.dumps({"rs3_reader": hasattr(rekap_reader, "GOTO_DRAIN_MS")}))


@pytest.mark.parametrize("case", ["interrupt_get", "interrupt_post", "redirect"])
def test_dashboard_goto_failure_fields(run_pilot, case: str) -> None:  # noqa: F811
    run = run_pilot(dashboard_goto=case, legacy_reuse=case != "redirect")
    payload = run.payload
    shown = {
        "case": case,
        "status": run.outcome["status"],
        "submits": run.submit_count,
        "verdict": payload["attempts"][0]["verdict"],
        "failed_step": payload["failed_step"],
        "step_failure_class": payload["step_failure_class"],
        "failure_class": payload["failure_class"],
        "guard_failure_request": payload["guard_failure_request"],
        "reasons": sorted(set(payload["reasons"])),
        "ui_reads_refused": payload["ui_reads_refused"],
        "ui_reads_failed": payload["ui_reads_failed"],
        "shop_dashboard_documents": run.ledger.dashboard_documents,
        "shop_report_documents": run.ledger.report_documents,
        "shop_dashboard_posts": run.ledger.dashboard_posts,
        **{key: payload[key] for key in RS3_FIELDS if key in payload},
    }
    print(PREFIX, json.dumps(shown, sort_keys=True))
    # Pilot 3's shape: the sale is unchanged and the comparison stopped in the
    # dashboard goto with a plain Playwright Error.
    assert shown["status"] == "completed" and shown["submits"] == 1
    assert shown["verdict"] == "error"
    assert shown["failed_step"] == "dashboard"
    assert shown["step_failure_class"] == "Error"
    assert shown["ui_reads_refused"] == shown["ui_reads_failed"] == 0
    assert shown["shop_dashboard_posts"] == 0
    if case == "redirect":
        # Lead (a) is recorded, so it is not pilot 3 (F713).
        assert shown["guard_failure_request"] == "navigation"
        assert shown["reasons"] == ["not_checked", "redirect_blocked", "shadow_failed"]
    else:
        # Lead (b) records nothing more than pilot 3 did (F714).
        assert shown["guard_failure_request"] is None
        assert shown["failure_class"] == "Error"
        assert shown["reasons"] == ["not_checked", "shadow_failed"]
