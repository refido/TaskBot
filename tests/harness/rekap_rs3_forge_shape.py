"""Re-run RS3's F714 fake-shop reproduction on a chosen reader source.

Copies the tracked files of ``--tree`` (default ``HEAD``) into a fresh folder
under ``--scratch``, optionally restores the two reader modules from
``--reader-from`` (for example ``4974a62``, ``forge`` before RS3), and runs
``tests/integration/rekap_rs3_goto_probe.py`` there with this Python. The
probe drives the loopback fake shop only; it asserts pilot 3's fields and
prints one ``RS3-PROBE`` line per case. The copy is deleted afterwards unless
``--keep`` is given.

Run it as the integration tests are run, with ``PYTHON_DOTENV_DISABLED=1``, a
scratch ``LOCALAPPDATA`` and ``PLAYWRIGHT_BROWSERS_PATH`` set::

    uv run --locked python tests/harness/rekap_rs3_forge_shape.py \\
        --scratch <dir> --reader-from 4974a62
"""

import argparse
import io
import shutil
import subprocess
import sys
import tarfile
from datetime import datetime
from pathlib import Path

READER_MODULES = (
    "src/business_workflow/operator_run/rekap_reader.py",
    "src/business_workflow/operator_run/rekap_run.py",
)
PROBE = "tests/integration/rekap_rs3_goto_probe.py"
PREFIX = "RS3-PROBE"


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True
    ).stdout


def copy_tree(root: Path, tree: str, target: Path) -> None:
    archive = git(root, "archive", "--format=tar", tree)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Re-run RS3's F714 fake-shop reproduction on a reader source."
    )
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--tree", default="HEAD")
    parser.add_argument("--reader-from", default=None)
    parser.add_argument("--keep", action="store_true")
    args = parser.parse_args(argv)

    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").decode().strip())
    tree = git(root, "rev-parse", "--short", args.tree).decode().strip()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    work = args.scratch.resolve() / f"rs3-forge-shape-{stamp}"
    copy = work / "tree"
    copy.mkdir(parents=True)
    try:
        copy_tree(root, tree, copy)
        reader = tree
        if args.reader_from:
            revision = git(root, "rev-parse", "--short", args.reader_from)
            reader = revision.decode().strip()
            for module in READER_MODULES:
                (copy / module).write_bytes(git(root, "show", f"{reader}:{module}"))
        print(f"tree {tree}, reader modules from {reader}", flush=True)
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-p",
                "no:cacheprovider",
                "-q",
                "-s",
                "--basetemp",
                str(work / "basetemp"),
                PROBE,
            ],
            check=False,
            cwd=copy,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        lines = result.stdout.splitlines()
        for line in lines:
            # With -s a probe line can follow pytest's progress dot.
            if PREFIX in line:
                print(line[line.index(PREFIX) :])
            elif line.startswith(("FAILED", "ERROR")):
                print(line)
        print(lines[-1] if lines else "(no pytest output)")
        return result.returncode
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
