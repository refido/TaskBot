"""Check the registered callbacks without starting a browser or a database."""

import ast
import importlib
from pathlib import Path
from textwrap import dedent
from unittest.mock import Mock

import pytest

HARNESS = Path(__file__).resolve().parents[1] / "harness"


@pytest.mark.parametrize("staged", [False, True], ids=["entry", "archive-replay"])
def test_harness_websocket_handler_leaves_socket_unconnected(
    tmp_path, monkeypatch, staged
):
    # The harness modules import each other by bare name, as in test_rekap_shadow.
    monkeypatch.syspath_prepend(str(HARNESS))
    replay = importlib.import_module("replay_external")
    # The entry points normally need the golden-master database. Extract the
    # actual registration so this regression check can run entirely offline.
    if staged:
        (tmp_path / "series.py").write_text("SECRET=None\n", encoding="utf-8")
        replacements = []
        monkeypatch.setattr(replay, "patch_shop_listener", lambda _: None)
        monkeypatch.setattr(
            replay, "replace", lambda root, script, old, new: replacements.append(new)
        )
        replay.patch_archive(tmp_path)
        source = dedent(next(new for new in replacements if "route_web_socket" in new))
    else:
        source = (HARNESS / "entry.py").read_text(encoding="utf-8")
    (registration,) = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Call)
        and isinstance(node.value.func, ast.Attribute)
        and node.value.func.attr == "route_web_socket"
    ]
    browser = Mock()
    module = ast.Module(body=[registration], type_ignores=[])
    exec(compile(module, "<harness WebSocket registration>", "exec"), {"ctx": browser})  # noqa: S102 - tracked harness code only.
    browser.route_web_socket.assert_called_once()
    pattern, handler = browser.route_web_socket.call_args.args
    route = Mock()
    assert pattern == "**/*"
    assert handler(route) is None
    assert route.mock_calls == []
