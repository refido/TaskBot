# Checkpoint privacy guard · 2026-12-17

**Objective.** Stop private dotenv, SQL, dump, backup and export files from being
stored again by Orca rewind checkpoints, without changing global settings or
other projects. Synthetic canaries only. No real file was read, moved or
captured. Counts only below: no path value, object ID or content.

## F777 · VERIFIED · Checkpoints follow the ignore rules of the checked-out branch

**Mechanism (Orca 1.4.312, read from the installed application code).** A
rewind checkpoint runs `git read-tree HEAD` into a temporary index, then
`git add -A -- .` and `git write-tree`, and stores the commit under
`refs/orca/checkpoints/<scope>/turn-<id>`. Index caches live in
`.git/orca-checkpoint-indexes/`. Every untracked file that Git does not ignore
goes into the object store. Orca has no checkpoint setting, exclude list or
per-folder opt-out in this version. The only skip is a folder without `.git`.
Ignore rules (`.gitignore`, `$GIT_COMMON_DIR/info/exclude`,
`core.excludesFile`) are therefore the effective control.

**Cause.** The private rules are only in the tracked `.gitignore` of `forge`,
added on 2026-12-17 (`3983e5a`, `3b17eb8`). `main` and `development` ignore
`.env` but no other dotenv variant, no raw SQL outside `db_query/`, and no
exports. Before that commit `forge` had the same gap.

**Proven versus plausible.** Proven: the capture sequence above, the rule gap
on `main` and `development` (canary tests below), and that a name-only check
of the main folder's ignored entries under the `main` rules finds 4
dotenv-named entries that would become capturable. Plausible but not proven:
that earlier dotenv and raw SQL objects in the local store came from such a
checkpoint. The store does not record which tool wrote an object or when, and
those objects were removed in an earlier local cleanup.

**Fix.** `scripts/checkpoint_privacy_guard.py` manages one marked block in
`$GIT_COMMON_DIR/info/exclude`. Git applies that file on every branch and in
every linked worktree, and never commits or pushes it. The block is a subset
of the private section of the tracked `.gitignore`, so on `forge` nothing
changes. Tracked files are never affected by ignore rules.

## Verification

| Check | Result |
| --- | --- |
| Focused tests `tests/unit/test_checkpoint_privacy_guard.py` (synthetic canaries in pytest temp repositories, Orca's Git sequence) | 13 passed. Without the guard, an old-branch `.gitignore` lets 41 of 42 private canaries into the checkpoint tree. With it, 0 are captured, 6 ordinary canaries and a changed tracked `.sql` file are kept, and a linked worktree is covered too. `verify` from a subdirectory checks names from the top of the tree. Install keeps CRLF and non-UTF-8 bytes outside the block |
| Inherited Git variables | Every test runs with `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and `GIT_CONFIG_PARAMETERS` pointing at a decoy repository. The decoy's `.git` fingerprint is unchanged after each test |
| Mutations (each reverted) | Drop the `.env.*` rule: 5 of 13 fail. Check names from the given folder instead of the top: 1 fails. Keep inherited Git variables: 6 fail and 7 report a changed decoy. Normalise line endings outside the block: 1 fails |
| Where tests ran | A worktree outside the main folder, with no dotenv file, and `PYTHON_DOTENV_DISABLED=1`. An earlier run of the focused tests, and a full-suite run stopped before it finished, used a worktree nested inside the main folder. Code reads dotenv only from its own checkout root, and that worktree had none; the earlier runs did not trace file reads |
| `ruff format --check`, `ruff check`, `mypy .` (module added to the strict list) | Pass |
| Install in the TaskBot repository, then `verify` from the main folder, one of its subdirectories and the task worktree | Exit 0 each time: block current; 48 canaries, 0 failures (block alone in a throwaway repository, and the full ignore stack). Bytes before the block are unchanged |
| Main folder: ignored entries before and after the install | Identical (52 entries). Capturable untracked files: 0. Tracked files matching an ignore rule: 0 |
| The same ignored entries under the `main`, `development` and `forge` rules plus the block | 0 private entries capturable. Only `node_modules/` stays capturable under the old rules (not private) |
| Checkpoint metadata before and after the install: 252 Orca refs, 12 Codex refs, 69 Orca index files | Same counts. 0 private paths in Orca refs. Codex refs: 4 distinct SQL paths, all tracked earlier in `forge` history. 1 index file holds private-looking names. No checkpoint was taken between install and this recheck, so a post-install checkpoint is still to be checked |

The index file with names is a leftover temporary index from 2026-12-11
(`orca-checkpoint-index-<uuid>` directly under `.git`). It lists paths under a
removed scratch folder: 300 tabular, 209 SQLite and 1 dotenv name. Of its
274 distinct blob IDs, 272 are absent from the object store. The 2 present
ones are reachable from refs and therefore not new. Orca removes only stale
`.lock` files there, so this file stays until someone deletes it.

## Open risks

- The guard matches names and extensions. A private file with an unusual name
  in a folder that is not ignored can still be captured.
- A fresh clone has no `info/exclude` block until `install` runs in it.
- Codex turn-diff checkpoints (`refs/codex/turn-diffs/*`) were not traced. If
  they also use `git add`, the block covers them too; this is unverified.
- The leftover temporary index is not deleted. It holds names only.
