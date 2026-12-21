"""Use the TaskBot operator API from a terminal (parity P1, G01).

    uv run --locked python -m scripts.taskbot_api [--origin URL] GROUP COMMAND ...

The commands and their API operations are listed in `docs/guides/taskbot-api-cli.md`.
The token comes from `TASKBOT_API_TOKEN` (process environment or the project dotenv
file) or a hidden prompt; it is never an argument. Only `TASKBOT_API_TOKEN` and
`TASKBOT_API_PORT` are read from the dotenv file, and nothing is exported to the process
environment. `PYTHON_DOTENV_DISABLED=1` turns the file off.
"""

from __future__ import annotations

import getpass
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.api.terminal_client import UrllibTransport
from src.api.terminal_commands import Console, run

CLIENT_KEYS = ("TASKBOT_API_TOKEN", "TASKBOT_API_PORT")
_DISABLED = {"1", "true", "t", "yes", "y"}


def client_environment(
    environ: Mapping[str, str], dotenv_path: Path = ROOT / ".env"
) -> dict[str, str]:
    """The two client keys: process environment first, then the dotenv file."""
    values = {key: environ[key] for key in CLIENT_KEYS if environ.get(key, "").strip()}
    disabled = environ.get("PYTHON_DOTENV_DISABLED", "").casefold() in _DISABLED
    if len(values) < len(CLIENT_KEYS) and not disabled and dotenv_path.is_file():
        parsed = dotenv_values(dotenv_path, encoding="utf-8")
        for key in CLIENT_KEYS:
            value = parsed.get(key)
            if key not in values and value and value.strip():
                values[key] = value
    return values


def _confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        sys.stderr.write("No terminal to confirm on; use --yes.\n")
        return False
    sys.stderr.write(question)
    sys.stderr.flush()
    return sys.stdin.readline().strip().casefold() in {"y", "yes"}


def _prompt_secret(label: str) -> str:
    return getpass.getpass(label)


def main(argv: list[str] | None = None) -> int:
    console = Console(
        stdout=sys.stdout,
        stderr=sys.stderr,
        stdin=sys.stdin,
        prompt_secret=_prompt_secret,
        confirm=_confirm,
    )
    environ = client_environment(os.environ)
    return run(
        sys.argv[1:] if argv is None else argv,
        environ=environ,
        console=console,
        transport_factory=UrllibTransport,
    )


if __name__ == "__main__":
    raise SystemExit(main())
