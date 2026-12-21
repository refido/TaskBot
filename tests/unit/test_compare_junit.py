import subprocess
import sys
from pathlib import Path

import pytest

COMPARATOR = Path(__file__).resolve().parents[2] / "scripts" / "compare_junit.py"
PASSING_CASE = '<testcase classname="synthetic" name="case"/>'


def run_comparison(
    tmp_path: Path, before: str, after: str
) -> subprocess.CompletedProcess[str]:
    paths = [tmp_path / f"{label}.xml" for label in ("before", "after")]
    for path, cases in zip(paths, (before, after), strict=True):
        path.write_text(f"<testsuite>{cases}</testsuite>", encoding="utf-8")
    return subprocess.run(
        [sys.executable, str(COMPARATOR), *map(str, paths)],
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    ("after", "section"),
    [
        pytest.param("", "Vanished", id="vanished"),
        pytest.param(
            '<testcase classname="synthetic" name="case">'
            '<failure message="assertion failed"/></testcase>',
            "New failures",
            id="new-failure",
        ),
        pytest.param(
            '<testcase classname="synthetic" name="case">'
            '<skipped message="skipped case"/></testcase>',
            "New skips",
            id="new-skip",
        ),
    ],
)
def test_compare_reports_case_changes(tmp_path: Path, after: str, section: str) -> None:
    result = run_comparison(tmp_path, PASSING_CASE, after)

    assert result.returncode == 1
    assert f"{section} (1):\n  synthetic::case\n" in result.stdout


def test_compare_normalizes_only_standalone_temp_path_tokens(tmp_path: Path) -> None:
    def cases(value: int, run: int) -> str:
        return (
            '<testcase classname="synthetic" name="same">'
            f'<failure message="saw /a and value 7 in /tmp/pytest-of-u/pytest-{run}/f"/>'
            '</testcase><testcase classname="synthetic" name="changed">'
            f'<failure message="saw /a and value {value} in /tmp/pytest-of-u/pytest-{run}/f"/>'
            '</testcase><testcase classname="synthetic" name="embedded">'
            f'<failure message="input=x/tmp/pytest-of-u/pytest-{run}/f"/></testcase>'
        )

    result = run_comparison(tmp_path, cases(7, 1), cases(8, 2))

    assert result.returncode == 1
    assert result.stdout.endswith(
        "Changed failure message (2):\n  synthetic::changed\n  synthetic::embedded\n"
    )


def test_compare_exits_two_for_invalid_xml(tmp_path: Path) -> None:
    result = run_comparison(tmp_path, PASSING_CASE, "<testcase")

    assert result.returncode == 2
    assert "error:" in result.stderr
