"""Checkpoint privacy guard: canary files in throwaway repositories only.

``capture`` repeats the Git steps of an Orca rewind checkpoint (Orca 1.4.312):
``read-tree HEAD`` and ``add -A`` into a temporary index, then ``write-tree``.
All files are synthetic and live under pytest's temporary directory. Every test
runs with GIT_DIR, GIT_WORK_TREE and GIT_INDEX_FILE pointing at a decoy repository
and checks that the decoy is untouched, so inherited variables cannot redirect a
write into an active repository.
"""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from scripts import checkpoint_privacy_guard as guard

REPO_ROOT = Path(__file__).resolve().parents[2]
CANARY_TEXT = "SYNTHETIC-CANARY-NOT-A-SECRET\n"


def run_git(cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=guard.git_environment() | (env or {}),
        check=True,
    )
    return result.stdout


def fingerprint(git_dir: Path) -> str:
    """Hash every file name and its bytes under a .git directory."""
    digest = hashlib.sha256()
    for path in sorted(p for p in git_dir.rglob("*") if p.is_file()):
        digest.update(path.relative_to(git_dir).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


@pytest.fixture(autouse=True)
def decoy_repository(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Path]:
    decoy = tmp_path_factory.mktemp("decoy")
    subprocess.run(
        ["git", "init", "-q", str(decoy)], check=True, env=guard.git_environment()
    )
    before = fingerprint(decoy / ".git")
    monkeypatch.setenv("GIT_DIR", str(decoy / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(decoy))
    monkeypatch.setenv("GIT_INDEX_FILE", str(decoy / ".git" / "index"))
    ignore_all = decoy / "ignore-everything"
    ignore_all.write_text("*\n", encoding="utf-8")
    # If this leaked through, every canary would be ignored and tests would fail.
    monkeypatch.setenv(
        "GIT_CONFIG_PARAMETERS", f"'core.excludesfile'='{ignore_all.as_posix()}'"
    )
    yield decoy
    assert fingerprint(decoy / ".git") == before, (
        "a test wrote into the decoy repository"
    )


def make_repo(root: Path, gitignore: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    run_git(root, "init", "-q")
    run_git(root, "config", "user.name", "canary")
    run_git(root, "config", "user.email", "canary@example.invalid")
    run_git(root, "config", "core.autocrlf", "false")
    # Hermetic: no personal excludes file may hide or add ignore matches.
    run_git(root, "config", "core.excludesFile", str(root / "no-personal-excludes"))
    (root / ".gitignore").write_text(gitignore, encoding="utf-8")
    (root / ".env.example").write_text("DB_NAME=<name>\n", encoding="utf-8")
    (root / "tracked").mkdir()
    (root / "tracked" / "allowed.sql").write_text("select 1;\n", encoding="utf-8")
    run_git(root, "add", "-f", ".")
    run_git(root, "commit", "-q", "-m", "base")
    return root


def write_canaries(root: Path, names: tuple[str, ...]) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(CANARY_TEXT, encoding="utf-8")


def capture(worktree: Path, scratch: Path) -> set[str]:
    """Build a checkpoint tree the way Orca does and return its paths."""
    scratch.mkdir(exist_ok=True)
    index = scratch / "orca-checkpoint-index"
    env = {"GIT_INDEX_FILE": str(index)}
    run_git(worktree, "read-tree", "HEAD", env=env)
    run_git(
        worktree,
        "-c",
        "core.autocrlf=false",
        "-c",
        "core.safecrlf=false",
        "add",
        "-A",
        "--",
        ".",
        env=env,
    )
    tree = run_git(worktree, "write-tree", env=env).strip()
    return set(
        run_git(worktree, "ls-tree", "-r", "--name-only", "-z", tree).split("\0")
    ) - {""}


# A branch whose .gitignore predates the private rules (like main and development).
OLD_BRANCH_GITIGNORE = ".env\n__pycache__/\n"


def test_without_guard_old_branch_captures_private_canaries(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo", OLD_BRANCH_GITIGNORE)
    write_canaries(repo, guard.CANARY_IGNORED)
    captured = capture(repo, tmp_path / "scratch")
    leaked = set(guard.CANARY_IGNORED) & captured
    # The gap the guard closes: everything except the plain .env is captured.
    assert leaked == set(guard.CANARY_IGNORED) - {".env"}


def test_guard_keeps_private_canaries_out_of_checkpoint(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo", OLD_BRANCH_GITIGNORE)
    assert guard.install(guard.exclude_path(repo)) is True
    write_canaries(repo, guard.CANARY_IGNORED + guard.CANARY_KEPT)
    (repo / "tracked" / "allowed.sql").write_text("select 2;\n", encoding="utf-8")
    captured = capture(repo, tmp_path / "scratch")

    assert set(guard.CANARY_IGNORED) & captured == set()
    assert set(guard.CANARY_KEPT) <= captured
    # Tracked files are never affected by ignore rules, whatever their extension.
    assert "tracked/allowed.sql" in captured
    assert (
        run_git(repo, "status", "--porcelain", "--", "tracked").strip()
        == "M tracked/allowed.sql"
    )


def test_guard_applies_in_linked_worktree(tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "repo", OLD_BRANCH_GITIGNORE)
    linked = tmp_path / "linked"
    run_git(repo, "worktree", "add", "-q", str(linked), "-b", "side")
    # Installing from the linked worktree writes the shared common-dir file.
    path = guard.exclude_path(linked)
    assert path == guard.exclude_path(repo)
    guard.install(path)
    write_canaries(linked, guard.CANARY_IGNORED)
    assert set(guard.CANARY_IGNORED) & capture(linked, tmp_path / "scratch") == set()


def test_tracked_gitignore_covers_every_canary(tmp_path: Path) -> None:
    """The block must stay a subset of the tracked rules, so forge is unchanged."""
    repo = tmp_path / "repo"
    repo.mkdir()
    run_git(repo, "init", "-q")
    run_git(repo, "config", "core.excludesFile", str(repo / "no-personal-excludes"))
    (repo / ".gitignore").write_bytes((REPO_ROOT / ".gitignore").read_bytes())

    assert guard.canary_failures(repo) == []


def test_block_alone_passes_canaries() -> None:
    assert guard.block_only_failures() == []


def test_install_is_idempotent_and_preserves_other_lines(tmp_path: Path) -> None:
    path = tmp_path / "info" / "exclude"
    path.parent.mkdir()
    path.write_bytes(b"# default comment\n.claude/worktrees/")

    assert guard.install(path) is True
    first = path.read_bytes()
    assert guard.install(path) is False
    assert path.read_bytes() == first
    assert first == b"# default comment\n.claude/worktrees/\n" + guard.block_bytes()
    assert guard.is_current(path)


def test_install_keeps_outside_bytes_exactly(tmp_path: Path) -> None:
    """CRLF lines, non-UTF-8 bytes and text after the block survive unchanged."""
    path = tmp_path / "exclude"
    head = b"# owner rule\r\n*.tmp\r\nlatin-\xe9-name\n"
    tail = b"after-1\r\nafter-2"
    path.write_bytes(head)

    assert guard.install(path) is True
    assert path.read_bytes() == head + guard.block_bytes()

    path.write_bytes(
        head
        + guard.BEGIN.encode()
        + b"\r\nold-rule\r\n"
        + guard.END.encode()
        + b"\r\n"
        + tail
    )
    assert guard.install(path) is True
    assert path.read_bytes() == head + guard.block_bytes() + tail


def test_install_refreshes_stale_block_in_place(tmp_path: Path) -> None:
    path = tmp_path / "exclude"
    path.write_bytes(f"before\n{guard.BEGIN}\nold-rule\n{guard.END}\nafter\n".encode())
    assert not guard.is_current(path)

    assert guard.install(path) is True

    data = path.read_bytes()
    assert data == b"before\n" + guard.block_bytes() + b"after\n"
    assert b"old-rule" not in data


@pytest.mark.parametrize(
    "content",
    [
        f"{guard.BEGIN}\n.env\n",
        f"{guard.END}\n{guard.BEGIN}\n",
        f"{guard.BEGIN}\n{guard.END}\n{guard.BEGIN}\n{guard.END}\n",
    ],
)
def test_damaged_block_is_refused(tmp_path: Path, content: str) -> None:
    path = tmp_path / "exclude"
    path.write_bytes(content.encode())

    with pytest.raises(RuntimeError, match="damaged or duplicated"):
        guard.install(path)
    assert path.read_bytes() == content.encode()


def test_cli_status_and_verify_exit_codes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = make_repo(tmp_path / "repo", OLD_BRANCH_GITIGNORE)

    assert guard.main(["status", "--repo", str(repo)]) == 1
    assert guard.main(["verify", "--repo", str(repo)]) == 1
    assert guard.main(["install", "--repo", str(repo)]) == 0
    assert guard.main(["status", "--repo", str(repo)]) == 0
    assert guard.main(["verify", "--repo", str(repo)]) == 0
    out = capsys.readouterr().out
    total = len(guard.CANARY_IGNORED) + len(guard.CANARY_KEPT)
    assert f"canaries: {total} names, 0 failures" in out


def test_verify_from_a_subdirectory_checks_names_from_the_top(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Regression: --repo <subdir> made .env.example look nested and ignored."""
    repo = make_repo(tmp_path / "repo", OLD_BRANCH_GITIGNORE)
    sub = repo / "tracked"
    assert guard.main(["install", "--repo", str(sub)]) == 0

    assert guard.main(["verify", "--repo", str(sub)]) == 0
    out = capsys.readouterr().out
    assert "wrongly ignored" not in out
    assert guard.canary_failures(sub) == []
