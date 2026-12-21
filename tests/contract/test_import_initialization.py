"""Fresh-process import contracts: pytest's warmed sys.modules cannot hide cycles."""

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def run_python(code):
    result = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(
    "module",
    [
        "src.web_automation.browser_session.playwright_session",
        "src.web_automation.pages.dashboard_page",
        "src.web_automation.pages.customer_update_page",
        "src.shared.customer_workflow",
        "src.business_workflow.customer_transaction.transaction_prechecks",
        "src.business_workflow.operator_run.account_runner",
        "src.business_workflow.customer_transaction.transaction_processor",
        "src.reporting.transaction_report_coordinator",
        "src.puzzle_solving.slider_movement",
    ],
)
def test_direct_module_import_in_fresh_process(module):
    run_python(f"import importlib; importlib.import_module({module!r})")


@pytest.mark.parametrize(
    "path",
    [
        "tests/unit/test_playwright_session.py",
        "tests/unit/test_dashboard_nib.py",
        "tests/unit/test_customer_data_close_wrapper.py",
        "tests/unit/test_customer_workflow.py",
    ],
)
def test_isolated_pytest_collection(path):
    result = subprocess.run(
        [sys.executable, "-m", "pytest", path, "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_importing_application_model_does_not_eagerly_initialize_services():
    # The customer-workflow model is shared by the page automation and the
    # business workflow; importing it must load neither (import-cycle guard).
    run_python("""
        import sys
        from src.shared.customer_workflow import CustomerUpdateData
        loaded = [
            name
            for name in sys.modules
            for layer in ("src.web_automation", "src.business_workflow")
            if name == layer or name.startswith(layer + ".")
        ]
        assert loaded == [], loaded
    """)
