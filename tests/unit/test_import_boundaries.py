"""Services below the API never import it (structure plan, allowed-imports table)."""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# The API service is a consumer. These services sit below it.
BELOW_API = ("business_workflow", "reporting", "database", "shared")


def _imports_api(path: Path) -> list[str]:
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module or ""]
        elif isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        else:
            continue
        found += [
            f"{path.relative_to(ROOT)}:{node.lineno}"
            for name in names
            if name == "src.api" or name.startswith("src.api.")
        ]
    return found


@pytest.mark.parametrize("service", BELOW_API)
def test_service_does_not_import_api(service):
    offenders = [
        hit
        for path in sorted((ROOT / "src" / service).rglob("*.py"))
        for hit in _imports_api(path)
    ]
    assert offenders == []


def test_sale_and_report_modules_do_not_load_api_transitively():
    probe = (
        "import sys\n"
        "import src.reporting.transaction_report_coordinator\n"
        "import src.business_workflow.operator_run.account_runner\n"
        "print(sorted(m for m in sys.modules"
        " if m == 'src.api' or m.startswith('src.api.')))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    assert result.stdout.strip() == "[]"
