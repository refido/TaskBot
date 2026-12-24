"""Run the GUI's Recovery page against the real API, database, journals and worker handler.

Builds the GUI's test program in this checkout's own target folder, gives
`tests/contract/test_gui_recovery_postgres.py` a fresh database, and fails unless every test
in it ran and passed.
"""

import argparse
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from evidence import dump
from isolation import (
    PROJECT,
    check_dotenv,
    disposable_database,
    run_child,
    system_environment,
)

TESTS = 2


def build() -> Path:
    """The GUI's library test program, built from this checkout.

    A target folder that checkouts share can hold another checkout's program, so a
    `CARGO_TARGET_DIR` or a Cargo setting never decides where this one goes.
    """
    gui = PROJECT / "gui"
    target = gui / "target"
    command = "cargo test --locked --lib --no-run --message-format=json --target-dir"
    result = subprocess.run(
        [*command.split(), str(target)],
        cwd=gui,
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    messages = [json.loads(line) for line in result.stdout.splitlines()]
    (program,) = [
        Path(message["executable"])
        for message in messages
        if message["reason"] == "compiler-artifact"
        and Path(message["target"]["src_path"]) == gui / "src/lib.rs"
        and message["profile"]["test"]
        and message["executable"]
    ]
    if not program.is_relative_to(target):
        raise SystemExit(f"FAIL gui_recovery: built outside {target}: {program}")
    return program


def run(cluster: Path, scratch: Path, password: str) -> None:
    program = build()
    scratch.mkdir()
    profile, temp = scratch / "local", scratch / "tmp"
    profile.mkdir()
    temp.mkdir()
    report = scratch / "junit.xml"
    with disposable_database(
        cluster, password, "direct", accounts=((),), clear_operator_tables=True
    ) as database:
        code = run_child(
            [
                sys.executable,
                "-m",
                "pytest",
                "--basetemp",
                str(scratch / "pytest"),
                "--junitxml",
                str(report),
                str(PROJECT / "tests/contract/test_gui_recovery_postgres.py"),
                "-q",
                "--tb=short",
            ],
            PROJECT,
            {
                **system_environment(),
                "APPDATA": str(profile),
                "LOCALAPPDATA": str(profile),
                "USERPROFILE": str(profile),
                "TEMP": str(temp),
                "TMP": str(temp),
                "PYTHON_DOTENV_DISABLED": "1",
                "PYTHONUTF8": "1",
                "PGUSER": "postgres",
                "PGPASSWORD": password,
                "TASKBOT_QUOTA_TEST_DB": database,
                "TASKBOT_GUI_TEST_PROGRAM": str(program),
            },
            scratch / "pytest.log",
        )
    suite = ET.parse(report).getroot().find("testsuite")
    assert suite is not None
    counts = {
        name: int(suite.attrib[name])
        for name in ("tests", "failures", "errors", "skipped")
    }
    dump(scratch / "result.json", {"exit": code, **counts})
    if code or counts != {"tests": TESTS, "failures": 0, "errors": 0, "skipped": 0}:
        raise SystemExit(f"FAIL gui_recovery: exit {code}, {counts}: {scratch}")
    print(f"PASS gui_recovery: {TESTS} of {TESTS} tests ran: {scratch}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    scratch = parser.parse_args().artifact.resolve()
    if os.name != "nt" or os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        parser.error("Run it with tests/harness/run.ps1 on the isolated test host")
    check_dotenv(PROJECT)
    cluster = Path(os.environ["LOCALAPPDATA"], "TaskBot", "phase1-pg18").resolve()
    run(cluster, scratch, os.environ.pop("PILOT_DB_PASSWORD"))


if __name__ == "__main__":
    main()
