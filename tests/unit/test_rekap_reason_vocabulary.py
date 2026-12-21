"""The summary's reason allowlist covers every code the shadow runner can emit.

The summary counts only allowlisted codes so customer text never becomes a
key. A code the runner adds without updating the allowlist would otherwise be
dropped from `reason_counts` without any error.
"""

import ast
from pathlib import Path

from src.shared import transaction_outcome
from src.shared.rekap_shadow_summary import REASON_CODES

RUNNER = Path(__file__).resolve().parents[2] / "src/business_workflow/operator_run"


def _codes(node: ast.expr) -> set[str]:
    """String codes a reason expression can take; passthrough variables add none."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.IfExp):
        return _codes(node.body) | _codes(node.orelse)
    if isinstance(node, ast.Name) and node.id.isupper():
        value = getattr(transaction_outcome, node.id)
        assert isinstance(value, str), node.id
        return {value}
    return set()


def _emitted(source: str) -> set[str]:
    codes: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else None
            attr = func.attr if isinstance(func, ast.Attribute) else None
            receiver = (
                func.value.attr
                if isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Attribute)
                else None
            )
            if (
                name == "RekapError"
                or attr in {"skip", "_skip"}
                or (attr == "add" and receiver == "reasons")
            ):
                for arg in node.args[:1]:
                    codes |= _codes(arg)
            for keyword in node.keywords:
                if keyword.arg == "reason":
                    codes |= _codes(keyword.value)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "reason":
                    codes |= _codes(value)
        elif (
            # `if reason in (DASHBOARD_UNUSABLE, ...): self._skip(reason)`
            isinstance(node, ast.Compare)
            and isinstance(node.left, ast.Name)
            and node.left.id == "reason"
            and isinstance(node.ops[0], ast.In)
            and isinstance(node.comparators[0], ast.Tuple)
        ):
            for element in node.comparators[0].elts:
                codes |= _codes(element)
        elif isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Attribute) and target.attr == "failure"
            for target in node.targets
        ):
            codes |= _codes(node.value)
    return codes


def test_runner_reason_codes_are_allowlisted():
    sources = [*sorted(RUNNER.glob("rekap_*.py")), RUNNER / "account_runner.py"]
    emitted = set().union(*(_emitted(p.read_text(encoding="utf-8")) for p in sources))
    # Guard the scan itself: it must keep finding codes from every emit form.
    assert {
        "invalid_mask",
        "session_lost",
        "no_session",
        "stopped_by_owner",
        "shop_throttled",
        "confirmed_matched",
        "not_checked",
    } <= emitted
    assert sorted(emitted - REASON_CODES) == []


def test_allowlist_has_no_code_the_runner_cannot_emit():
    sources = [*sorted(RUNNER.glob("rekap_*.py")), RUNNER / "account_runner.py"]
    emitted = set().union(*(_emitted(p.read_text(encoding="utf-8")) for p in sources))
    assert sorted(REASON_CODES - emitted) == []
