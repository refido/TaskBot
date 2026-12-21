"""Keep private files out of Git-based agent checkpoints, whatever branch is checked out.

Orca rewind checkpoints (``refs/orca/checkpoints/*``) are built with
``git read-tree HEAD`` and ``git add -A`` into a temporary index. Every untracked
file that Git does not ignore is stored in the object database. The tracked
``.gitignore`` only protects while a branch that carries its rules is checked
out; ``main`` and ``development`` ignore only ``.env``. This script manages one
marked block in ``$GIT_COMMON_DIR/info/exclude``. Git applies that file in every
worktree and on every branch, and it is never committed or pushed.

The block is a subset of the private-artifact rules in the tracked
``.gitignore``, so on ``forge`` it changes nothing. Tracked files are never
affected by ignore rules.

Commands (run from anywhere inside the repository)::

    python scripts/checkpoint_privacy_guard.py status   # exit 1 if missing or stale
    python scripts/checkpoint_privacy_guard.py install  # add or refresh the block
    python scripts/checkpoint_privacy_guard.py verify   # status plus a synthetic canary check

``verify`` only asks Git about synthetic path names; it never opens or lists real
files.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

BEGIN = (
    "# >>> taskbot checkpoint privacy guard (scripts/checkpoint_privacy_guard.py) >>>"
)
END = "# <<< taskbot checkpoint privacy guard <<<"

# Keep in step with the private-artifact section of the tracked .gitignore.
# test_checkpoint_privacy_guard checks that .gitignore ignores every canary too.
RULES: tuple[str, ...] = (
    "# Dotenv variants: only the shape template is published.",
    ".env",
    ".env.*",
    "*.env",
    "!/.env.example",
    "# Raw SQL, dumps, backups and saved query results.",
    "*.sql",
    "*.sql.gz",
    "*.sql.zip",
    "*.dump",
    "*.pgdump",
    "*.backup",
    "*.bak",
    "backup/",
    "reports*",
    "data_puzzle",
    "*.csv",
    "*.tsv",
    "*.xlsx",
    "*.xls",
    "*.sqlite",
    "*.sqlite3",
    "*.db",
    "# Browser and session state.",
    "*storage_state*",
    "*storage-state*",
    "*storageState*",
    "*.har",
    "cookies*.json",
    "# Credentials and keys.",
    "pgpass.conf",
    ".pgpass",
    "*pgpass",
    "*.pem",
    "*.key",
    "*.pfx",
    "*.p12",
    "credentials*.json",
    "secrets*.json",
    ".claude/settings.local.json",
)

# Synthetic names only. Each must be ignored by the block alone.
CANARY_IGNORED: tuple[str, ...] = (
    ".env",
    ".env.local",
    ".env.test",
    ".env.production",
    ".env.backup-2026",
    "config/staging.env",
    "nested/dir/.env.local",
    "scripts/lookup.sql",
    "docs/activities/query.sql",
    "db_query/new-migration.sql",
    "exports/rows.sql.gz",
    "exports/rows.sql.zip",
    "dump/taskbot.dump",
    "dump/taskbot.pgdump",
    "dump/taskbot.backup",
    "settings.bak",
    "backup/anything.txt",
    "reports/run/output.json",
    "reports_old/output.txt",
    "data_puzzle/raw.txt",
    "exports/customers.csv",
    "exports/customers.tsv",
    "exports/customers.xlsx",
    "exports/customers.xls",
    "local.sqlite",
    "local.sqlite3",
    "local.db",
    "session/storage_state.json",
    "session/storage-state.json",
    "session/storageState.json",
    "session/capture.har",
    "session/cookies-shop.json",
    "pgpass.conf",
    ".pgpass",
    "user.pgpass",
    "tls/server.pem",
    "tls/server.key",
    "tls/client.pfx",
    "tls/client.p12",
    "credentials-shop.json",
    "secrets.json",
    ".claude/settings.local.json",
)

# Synthetic names that must stay capturable.
CANARY_KEPT: tuple[str, ...] = (
    ".env.example",
    "src/environment.py",
    "docs/notes.md",
    "tests/unit/test_new.py",
    "gui/src/main.rs",
    "envelope.txt",
)


# Variables that point Git at another repository, index or object store, or
# inject configuration. Inherited values (for example inside a Git hook) must
# never redirect these commands to the active repository.
_REDIRECTING_GIT_VARS = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_NAMESPACE",
        "GIT_PREFIX",
        "GIT_QUARANTINE_PATH",
        "GIT_CONFIG_PARAMETERS",
        "GIT_CONFIG_COUNT",
    }
)


def git_environment() -> dict[str, str]:
    """The process environment without variables that redirect Git."""
    return {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in _REDIRECTING_GIT_VARS
        and not key.upper().startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
    } | {"GIT_OPTIONAL_LOCKS": "0"}


def block_bytes() -> bytes:
    return ("\n".join((BEGIN, *RULES, END)) + "\n").encode("utf-8")


def git(args: Sequence[str], cwd: Path, stdin: str | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=git_environment(),
        check=False,
    )
    # check-ignore exits 1 when nothing matched; that is a valid answer.
    if result.returncode not in (0, 1) or (
        result.returncode == 1 and args[0] != "check-ignore"
    ):
        raise RuntimeError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout


def repo_root(cwd: Path) -> Path:
    """The top of the working tree that contains cwd (any subdirectory works)."""
    return Path(git(["rev-parse", "--show-toplevel"], cwd).strip())


def exclude_path(cwd: Path) -> Path:
    """Return the shared info/exclude path (the common dir, so all worktrees)."""
    raw = git(["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd).strip()
    return Path(raw) / "info" / "exclude"


def split_block(data: bytes) -> tuple[bytes, bytes | None, bytes]:
    """Split file bytes into (before, managed block or None, after), byte for byte."""
    lines = data.splitlines(keepends=True)
    begin, end_marker = BEGIN.encode("utf-8"), END.encode("utf-8")
    starts = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == begin]
    ends = [i for i, line in enumerate(lines) if line.rstrip(b"\r\n") == end_marker]
    if not starts and not ends:
        return data, None, b""
    if len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0]:
        raise RuntimeError(
            "info/exclude has a damaged or duplicated guard block; fix it by hand"
        )
    start, end = starts[0], ends[0]
    return (
        b"".join(lines[:start]),
        b"".join(lines[start : end + 1]),
        b"".join(lines[end + 1 :]),
    )


def _same_block(block: bytes) -> bool:
    return block.replace(b"\r\n", b"\n").rstrip(b"\n") == block_bytes().rstrip(b"\n")


def is_current(path: Path) -> bool:
    if not path.is_file():
        return False
    _, block, _ = split_block(path.read_bytes())
    return block is not None and _same_block(block)


def install(path: Path) -> bool:
    """Add or refresh the block. Return True when the file changed.

    Bytes outside the block are kept exactly. Only when the file does not end
    with a newline is one added before a new block, so the marker starts a line.
    """
    original = path.read_bytes() if path.is_file() else b""
    before, block, after = split_block(original)
    if block is not None and _same_block(block):
        return False
    if before and not before.endswith(b"\n"):
        before += b"\n"
    updated = before + block_bytes() + after
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="exclude.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(updated)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return True


def ignored_names(cwd: Path, names: Sequence[str]) -> set[str]:
    """Ask Git which of the given synthetic names are ignored (no file access)."""
    out = git(
        ["check-ignore", "--no-index", "-z", "--stdin"],
        cwd,
        stdin="\0".join(names) + "\0",
    )
    return {name for name in out.split("\0") if name}


def canary_failures(cwd: Path) -> list[str]:
    """Check the canaries against the repository's full ignore stack.

    The names are relative to the top of the working tree, whatever cwd is.
    """
    ignored = ignored_names(repo_root(cwd), (*CANARY_IGNORED, *CANARY_KEPT))
    failures = [
        f"not ignored: {name}" for name in CANARY_IGNORED if name not in ignored
    ]
    failures += [f"wrongly ignored: {name}" for name in CANARY_KEPT if name in ignored]
    return failures


def block_only_failures() -> list[str]:
    """Check the canaries against the block alone, in a throwaway repository.

    The empty .gitignore stands for a branch without the private rules.
    """
    with tempfile.TemporaryDirectory(prefix="checkpoint-guard-") as tmp:
        root = Path(tmp)
        git(["init", "-q"], root)
        # Point the personal excludes file at nothing so only the block counts.
        git(["config", "core.excludesFile", str(root / "no-personal-excludes")], root)
        install(exclude_path(root))
        return canary_failures(root)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument(
        "command", choices=("status", "install", "verify"), nargs="?", default="status"
    )
    parser.add_argument(
        "--repo", type=Path, default=Path.cwd(), help="any path inside the repository"
    )
    args = parser.parse_args(argv)
    path = exclude_path(args.repo)

    if args.command == "install":
        changed = install(path)
        print(f"{'installed' if changed else 'already current'}: {path}")
        return 0

    current = is_current(path)
    print(f"guard block {'current' if current else 'MISSING or STALE'}: {path}")
    if args.command == "status":
        return 0 if current else 1

    failures = [f"block only, {item}" for item in block_only_failures()]
    failures += [f"repository, {item}" for item in canary_failures(args.repo)]
    for item in failures:
        print(item)
    total = len(CANARY_IGNORED) + len(CANARY_KEPT)
    print(f"canaries: {total} names, {len(failures)} failures")
    return 0 if current and not failures else 1


if __name__ == "__main__":
    sys.exit(main())
