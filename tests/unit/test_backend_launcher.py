from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock

import pytest


def test_api_server_observes_stop_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import api_server

    stop = tmp_path / "stop"
    source = {
        "TASKBOT_API_HOST": "127.0.0.1",
        "TASKBOT_API_PORT": "10901",
        "TASKBOT_API_TOKEN": "synthetic-backend-launcher-test-token",
        "DB_HOST": "127.0.0.1",
        "DB_PORT": "55432",
        "DB_NAME": "taskbot_quota_test_cafe0000",
    }
    monkeypatch.setattr(api_server, "load_environment", lambda **_: source)
    monkeypatch.setattr(api_server.AppDatabase, "for_api", Mock())
    monkeypatch.setattr(api_server.PreviewDatabase, "for_api", Mock(return_value=None))
    monkeypatch.setattr(api_server, "recovery_directory", lambda: tmp_path)
    monkeypatch.setattr(api_server, "create_app", Mock())
    server = Mock()
    server.should_exit = False

    def serve() -> None:
        stop.touch()
        deadline = time.monotonic() + 3
        while not server.should_exit and time.monotonic() < deadline:
            time.sleep(0.01)
        assert server.should_exit is True

    server.run.side_effect = serve
    monkeypatch.setattr(api_server.uvicorn, "Server", Mock(return_value=server))
    api_server.main(stop)
    server.run.assert_called_once_with()


def test_gui_launcher_rotates_output_and_stops_both_children(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[2]
    shutil.copyfile(repo / "taskbot_serve.py", tmp_path / "taskbot_serve.py")
    control = tmp_path / "control"
    local = tmp_path / "local"
    for directory in (control, local):
        directory.mkdir()
    child = """
import sys
import time
from pathlib import Path
stop = Path(sys.argv[2])
name = Path(__file__).stem
for _ in range(280):
    print('fixture stdout ' + 'x' * 4096)
print(f'{name} fixture stderr', file=sys.stderr, flush=True)
(stop.parent / f'{name}.ready').touch()
while not stop.exists():
    time.sleep(0.01)
print(f'{name} stopped', flush=True)
"""
    names = ("api_server", "api_worker")
    for name in names:
        (tmp_path / f"{name}.py").write_text(child, encoding="utf-8")
    secret = "synthetic-launcher-token-should-not-be-logged"
    launcher = subprocess.Popen(
        [
            sys.executable,
            str(tmp_path / "taskbot_serve.py"),
            "--gui-control",
            str(control),
        ],
        cwd=tmp_path,
        env={
            **os.environ,
            "LOCALAPPDATA": str(local),
            "PYTHON_DOTENV_DISABLED": "1",
            "TASKBOT_API_TOKEN": secret,
        },
    )
    try:
        deadline = time.monotonic() + 15
        while not all((control / f"{name}.ready").exists() for name in names):
            assert launcher.poll() is None and time.monotonic() < deadline
            time.sleep(0.03)
        (control / "stop").touch()
        assert launcher.wait(timeout=10) == 0
        assert (control / "backend.log.1").is_file()
        contents = "".join(
            path.read_text(encoding="utf-8") for path in control.glob("backend.log*")
        )
        assert "fixture stdout" in contents
        for name in names:
            assert f"{name} fixture stderr" in contents
            assert f"{name} stopped" in contents
        assert secret not in contents
    finally:
        (control / "stop").touch()
        if launcher.poll() is None:
            try:
                launcher.wait(timeout=5)
            except subprocess.TimeoutExpired:
                launcher.kill()
                launcher.wait(timeout=5)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_force_is_confined_to_launcher_job(tmp_path: Path) -> None:
    script = Path(__file__).resolve().parents[2] / "taskbot_serve.py"
    shutil.copyfile(script, tmp_path / script.name)
    control = tmp_path / "control"
    control.mkdir()
    for name in ("api_server.py", "api_worker.py"):
        (tmp_path / name).write_text(
            "import time\nfrom pathlib import Path\n"
            "Path(__file__).with_suffix('.ready').touch()\ntime.sleep(12)\n",
            encoding="utf-8",
        )
    with subprocess.Popen(
        [sys.executable, str(tmp_path / script.name), "--gui-control", str(control)],
        cwd=tmp_path,
    ) as launcher:
        deadline = time.monotonic() + 6
        while len(list(tmp_path.glob("*.ready"))) != 2:
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert (control / "job-ready").is_file()
        (control / "force").touch()
        time.sleep(0.6)
        assert launcher.poll() is None
        (control / "stop").touch()
        assert launcher.wait(timeout=5) == 1


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
def test_gui_launcher_process_applies_the_limit_once_its_gui_closes(
    tmp_path: Path,
) -> None:
    """F746 through a real process: the GUI's end is the end of the launcher's stdin."""
    source = (Path(__file__).resolve().parents[2] / "taskbot_serve.py").read_text(
        encoding="utf-8"
    )
    short = source.replace("STOP_LIMIT_SECONDS = 180.0", "STOP_LIMIT_SECONDS = 2.5")
    short = short.replace("KILL_LIMIT_SECONDS = 10.0", "KILL_LIMIT_SECONDS = 1.0")
    assert short.count("STOP_LIMIT_SECONDS = 2.5") == 1
    assert short.count("KILL_LIMIT_SECONDS = 1.0") == 1
    (tmp_path / "taskbot_serve.py").write_text(short, encoding="utf-8")
    control = tmp_path / "control"
    local = tmp_path / "local"
    for directory in (control, local):
        directory.mkdir()
    obedient = (
        "import sys, time\nfrom pathlib import Path\nstop = Path(sys.argv[2])\n"
        "Path(__file__).with_suffix('.ready').touch()\n"
        "while not stop.exists():\n    time.sleep(0.02)\n"
    )
    stubborn = (
        "import time\nfrom pathlib import Path\n"
        "Path(__file__).with_suffix('.ready').touch()\ntime.sleep(60)\n"
    )
    (tmp_path / "api_server.py").write_text(obedient, encoding="utf-8")
    (tmp_path / "api_worker.py").write_text(stubborn, encoding="utf-8")
    with subprocess.Popen(
        [
            sys.executable,
            str(tmp_path / "taskbot_serve.py"),
            "--gui-control",
            str(control),
        ],
        cwd=tmp_path,
        env={**os.environ, "LOCALAPPDATA": str(local), "PYTHON_DOTENV_DISABLED": "1"},
        stdin=subprocess.PIPE,
    ) as launcher:
        assert launcher.stdin is not None
        try:
            deadline = time.monotonic() + 15
            while len(list(tmp_path.glob("*.ready"))) != 2:
                assert launcher.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
            (control / "stop").touch()
            # Past the 1.5 s left to the programs: while the GUI is there, only the
            # owner's force stop ends the wait.
            time.sleep(3.0)
            assert launcher.poll() is None
            assert not (control / "finished").exists()
            closed = time.monotonic()
            launcher.stdin.close()
            assert launcher.wait(timeout=15) == 1
            took = time.monotonic() - closed
            assert 1.3 <= took <= 3.5, took
            assert (control / "finished").read_text(encoding="ascii") == "forced\n"
        finally:
            if launcher.poll() is None:
                (control / "force").touch()
                try:
                    launcher.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    launcher.kill()
                    launcher.wait(timeout=5)
