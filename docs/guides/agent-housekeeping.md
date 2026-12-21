# Disk housekeeping for agent tools

**Status 2026-12-08.** [`scripts/cleanup.ps1`](../../scripts/cleanup.ps1)
deletes the rebuildable leftovers that Claude Code, Codex and Orca leave on
this machine. The first cleanup on 2026-12-08 freed 32.5 GB on drive C:.

## Why the disk fills up

Every Claude Code session gets its own scratchpad folder under
`%LOCALAPPDATA%\Temp\claude\<project id>\<session id>\`. Claude Code does not
delete it when the session ends.

Agents that build or test the GUI crate put a `CARGO_TARGET_DIR` in that
scratchpad, as the [agent rules](../../AGENTS.md#tooling)
require. One GUI target directory takes 0.4–4 GB. By 2026-12-08 about 200
sessions had left 39 GB there, mostly Cargo output (`.rlib`, `.o`, `.rmeta`,
`.pdb`, `.exe`). In WinDirStat this shows up as a large
`AppData\Local\Temp\claude`.

## Run it

Run from the repository root in PowerShell. Preview first:

```powershell
powershell -File scripts\cleanup.ps1 -DryRun
```

Then delete:

```powershell
powershell -File scripts\cleanup.ps1
```

| Parameter | Default | Effect |
| --- | --- | --- |
| `-DryRun` | off | Lists what would be deleted and its size. Deletes nothing. |
| `-IdleHours <n>` | `6` | Keeps any folder with a file changed in the last *n* hours. Raise it, for example to `24`, when agents are working right now. |
| `-Verbose` | off | Also lists the folders kept because they are still in use. |

Administrator rights are not needed. Close Orca first if you also want its
browser caches cleaned.

## What it deletes

A folder is deleted only when no file inside it changed within `-IdleHours`.
The script never follows a junction or symlink out of a target.

| Target | Why it is safe to delete |
| --- | --- |
| `%LOCALAPPDATA%\Temp\claude\*\<session>` | Scratchpads of finished sessions: Cargo builds, task output, screenshots. A session that is still running keeps writing, so it stays. |
| `gui\target` in the repository | Cargo output, rebuilt by the next build. |
| `.mypy_cache`, `.ruff_cache`, `__pycache__`, `.pytest_*` in the repository | Tool caches and pytest temp folders, recreated on demand. |
| `%USERPROFILE%\.codex\.tmp`, `%USERPROFILE%\.codex\cache` | Codex temp files and caches. |
| `%APPDATA%\orca\logs` (files older than 1 day past the cutoff) | Orca logs. |
| `%APPDATA%\orca\Cache`, `Code Cache`, `GPUCache`, `GrShaderCache`, `ShaderCache`, `DawnGraphiteCache`, `DawnWebGPUCache` | Orca's built-in browser caches. Skipped while Orca is running, because their files are locked. |

## What it never touches

- Settings, credentials and memory: `%USERPROFILE%\.claude\settings.json`,
  `.credentials.json`, `projects\*\memory\`, `%USERPROFILE%\.codex\auth.json`,
  `config.toml` and the `*.sqlite` files.
- Session history: `%USERPROFILE%\.claude\projects\` and
  `%USERPROFILE%\.codex\sessions\`.
- Installed programs and runtimes: `%USERPROFILE%\.codex\packages`,
  `.sandbox-bin`, `plugins`, and `%APPDATA%\orca\agent-runtimes`.
- Orca worktrees under `%USERPROFILE%\orca\workspaces\TaskBot\`, and the
  repository's `backup\` folder.

## Read the output

Each deleted folder prints one line with its size and reason. The last lines
give the total freed (or, with `-DryRun`, the total that would be freed), the
number of folders kept because they are in use, and the free space on C:.

A line ending in `[not fully deleted: locked or access denied, … left]` means
some files stayed. Two causes are known:

- **A running program holds the file.** Close it, or run the script again
  later.
- **The Codex sandbox created the folder.** The empty `.pytest_mypy_before`,
  `.pytest_mypy_focused` and `.pytest_phase3_focus` folders in the repository
  root deny access even to their owner. Remove them from PowerShell run as
  Administrator:

  ```powershell
  cd D:\MyProject\TaskBot
  foreach ($d in '.pytest_mypy_before', '.pytest_mypy_focused', '.pytest_phase3_focus') {
      takeown /f $d /r /d y
      icacls $d /grant "${env:USERNAME}:F" /t
      Remove-Item $d -Recurse -Force
  }
  ```

The script always exits with code 0.

## Clean up by hand

These hold more space but need a decision, so the script leaves them alone:

| Folder | Size on 2026-12-08 | Before deleting |
| --- | --- | --- |
| Orca worktrees, `%USERPROFILE%\orca\workspaces\TaskBot\<name>` | 0.4–4 GB each | Check that the branch is merged into `forge` (`git merge-base --is-ancestor refido/<name> forge`) and that `git status` in the worktree is clean. Remove the worktree from Orca or with `git worktree remove`. A worktree's own `gui\target` can go at any time. |
| `%USERPROFILE%\.codex\sessions` | 330 MB | Codex conversation history. Deleting it means old Codex sessions cannot be resumed. |
| `%USERPROFILE%\.claude\projects\<folder>` for removed worktrees | 1–11 MB each | Claude Code conversation history for that folder. Never delete a `memory\` folder. |
| `backup\` in the repository | 7.7 GB | Owned by the owner. |

## Keep private files out of checkpoints

Orca saves a rewind checkpoint of the repository at each agent turn. It uses
Git (`git add -A` into a temporary index), so every untracked file that Git
does not ignore is copied into `.git/objects`. The private rules in the tracked
`.gitignore` exist only on `forge`; `main` and `development` ignore just `.env`.
Orca has no setting to exclude files. See
[F777](../activities/2026-12-17-checkpoint-privacy-guard.md).

[`scripts/checkpoint_privacy_guard.py`](../../scripts/checkpoint_privacy_guard.py)
writes the same rules into `.git/info/exclude`, which Git applies on every
branch and in every worktree and never commits. Run it once per clone:

```powershell
python scripts\checkpoint_privacy_guard.py install
python scripts\checkpoint_privacy_guard.py verify
```

`verify` exits 1 when the block is missing or out of date, or when a
synthetic canary name is not ignored. It asks Git about names only and never
opens real files. When the private section of `.gitignore` changes, update
`RULES` in the script and run `install` again.

## Run it on a schedule

To run it weekly, register a Windows scheduled task:

```powershell
$action  = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument '-NoProfile -File D:\MyProject\TaskBot\scripts\cleanup.ps1 -IdleHours 24'
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 9am
Register-ScheduledTask -TaskName 'TaskBot agent cleanup' -Action $action -Trigger $trigger
```

`-IdleHours 24` keeps a margin for a long agent run that is still going.
