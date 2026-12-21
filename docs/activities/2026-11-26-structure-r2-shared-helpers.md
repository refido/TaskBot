# Structure Phase R2 · Move the shared helpers

- **What is true now.** Settings, the dotenv loader, the account configuration, logging, privacy masking, path helpers, the run context and the customer number parser live in `src/shared/`. Every old import path still works and returns the very same module ([F173](#f173--verified--every-old-path-returns-the-moved-module-itself)). Branch `structure/r2-shared-helpers`, from `forge` at `5c38ca4`. Waits for owner review.
- **Behavior.** Unchanged. The golden master passed after the move and at the final revision. The text log is identical apart from its clock readings, and the JSON logs change only the module name of 912 records, as Structure Q4 allows ([F178](#f178--verified--the-golden-master-passes-after-the-move-and-at-the-end), [F179](#f179--verified--logs-change-only-where-structure-q4-allows)). All 1,452 tests pass, and no test changed ([F177](#f177--verified--all-1452-existing-tests-pass-and-no-test-changed)).
- **Owner answers applied.** Structure Q17 (both extra modules go to `shared`) and Q18 (`warn_redundant_casts` on for the whole project). Q16 is in the plan’s allowed-imports table.
- **New questions.** Structure Q19 (the per-move contract test) and Q20 (the Ruff exemption that blocks R3), in the [owner questions](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions).

| Today | Old path (still works until R10) |
| --- | --- |
| [`src/shared/config.py`](../../src/shared/config.py) | `src/config.py` |
| [`src/shared/environment.py`](../../src/shared/environment.py) | `src/infrastructure/config/environment.py` |
| [`src/shared/settings.py`](../../src/shared/settings.py) | `src/infrastructure/config/settings.py` |
| [`src/shared/logging_utils.py`](../../src/shared/logging_utils.py) | `src/logging_utils.py` |
| [`src/shared/privacy.py`](../../src/shared/privacy.py) | `src/privacy.py` |
| [`src/shared/path_utils.py`](../../src/shared/path_utils.py) | `src/path_utils.py` |
| [`src/shared/run_context.py`](../../src/shared/run_context.py) | `src/application/dto/run_context.py` |
| [`src/shared/nik_parser.py`](../../src/shared/nik_parser.py) | `nik_parser.py` |

The package files `src/infrastructure/config/__init__.py` and `src/application/dto/__init__.py` stay. They now import from `src.shared`.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..structure/r2-shared-helpers
git log --follow --oneline -- src/shared/privacy.py | Select-Object -Last 1
git diff --stat 5c38ca4 -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the five R2 commits, then `504b968 feat: Implement automatic update data based on parsher` (history followed through the move), an empty diff for tests and the lock file, `157 files already formatted`, `All checks passed!`, `Success: no issues found in 154 source files` and `Summary: 0 issues in 0 files`.

The golden master and test results are in the verification folders on the test cluster `taskbot_phase1` at `127.0.0.1:55432`:

```powershell
$verification = Join-Path $env:LOCALAPPDATA 'TaskBot\phase1-pg18\verification'
foreach ($name in 'structure-r2move-a9d1c57b', 'structure-r2final-27c84006') {
    Get-Content (Join-Path $verification "$name\revisions.txt")
    Get-Content (Join-Path $verification "$name\goldens.log") -Tail 1
}
Get-Content (Join-Path $verification 'structure-r2final-27c84006\r2-full.log') -Tail 1
```

## F172 · VERIFIED · The moved modules compute the same paths as before

**Claim.** Four modules compute a path from their own file location. Moving a file one or two folders changes what `Path(__file__).parents[n]` points at, so each `n` was changed to keep the same resolved path. Nothing else in the moved files changed in the move commit `02f026b`.

**Evidence.** The new lines:

```text
src/shared/environment.py:16:DOTENV_PATH = Path(__file__).resolve().parents[2] / ".env"
src/shared/logging_utils.py:44:_PROJECT_ROOT = Path(__file__).resolve().parents[2]
src/shared/nik_parser.py:13:DEFAULT_MAPPING_PATH = Path(__file__).resolve().parents[2] / "nik_region_mapping.json"
src/shared/run_context.py:16:_PROJECT_ROOT = Path(__file__).resolve().parents[2]
```

The old lines were `parents[3]`, `parents[1]`, `.parent` and `parents[3]`. A script imported each module through its old path and printed the value relative to the project root. It only builds the path and opens no file, so the real `.env` was not read. Before the move (at `5c38ca4`) and after it:

```text
src.infrastructure.config.environment.DOTENV_PATH = <root>/.env
src.logging_utils._PROJECT_ROOT = <root>/.
src.application.dto.run_context._PROJECT_ROOT = <root>/.
nik_parser.DEFAULT_MAPPING_PATH = <root>/nik_region_mapping.json
```

`git show --stat -M -C 02f026b` lists every moved file as a rename, for example `src/{ => shared}/privacy.py | 0` and `src/{ => shared}/config.py | 0`. The four files with a path fix show `2 +-`. A test in a throwaway repository confirmed that `git log --follow` keeps the full history when the old path gets a stand-in in the same commit. The R2 checkout shows the same: `git log --follow` on `src/shared/privacy.py` reaches commit `504b968`.

## F173 · VERIFIED · Every old path returns the moved module itself

**Claim.** Each old path is a short stand-in module. It imports the public names from the new module (so mypy and editors see them), then replaces itself in `sys.modules` with the moved module. `import src.privacy` and `from src import privacy` therefore return the module object of `src.shared.privacy`.

**Why not a plain re-export.** Tests replace private names on the module object they import ([structure plan F135](../plans/2026-11-25-plan-project-structure.md#f135--verified--tests-swap-out-names-on-the-module-that-uses-them)). Four of them do it through an R2 module:

```text
tests/unit/test_environment.py:29:    monkeypatch.setattr(environment, "DOTENV_PATH", path)
tests/unit/test_logging_utils.py:140:    monkeypatch.setattr(logging_utils, "_PROJECT_ROOT", tmp_path)
tests/unit/test_privacy.py:10:    monkeypatch.setattr(privacy, "_private_values", set())
tests/unit/test_reporter_row_queries.py:190:    monkeypatch.setattr(privacy, "_private_values", {"query-secret"})
```

With a plain re-export, these replacements would change the stand-in, and the moved code would not see them. With the stand-in returning the moved module, they change the module the code reads. All four tests pass ([F177](#f177--verified--all-1452-existing-tests-pass-and-no-test-changed)).

**Evidence.** The stand-in for privacy, `src/privacy.py` (37 lines), ends with:

```text
10:from src.shared import privacy as _moved_module
11:from src.shared.privacy import (
37:sys.modules[__name__] = _moved_module
```

A check in a fresh Python process imported all eight old and new paths and asserted `old is new` and `sys.modules[old] is new`. It also asserted that `from src import privacy`, `from src.infrastructure.config import environment`, the package re-export `src.infrastructure.config.AppSettings` and `src.application.dto.RunContext` give the moved objects. Output: `old path is new module: 8 of 8, plus package re-exports`.

The stand-ins name Phase R10 in their docstrings and print nothing, so stderr is unchanged (Structure Q11).

## F174 · VERIFIED · All importers use the new paths, and import order changed only for the shared modules

**Claim.** Commit `65a1649` changed 56 import lines in 33 files under `src/` and in `main.py`, `scripts/db_management.py` and `user_sessions.py` to the `src.shared` path. Tests keep the old paths (Structure Q3). After the change, `git grep` finds no old-path import outside `tests/` and the stand-ins.

**Import order.** The new module names sort differently, so Ruff reported 11 unsorted import blocks (I001). Its safe fix (`ruff check --fix .`, full rule set) moved only the `src.shared` lines. Other imports moved only past a shared line, so their order relative to each other is unchanged. For example, in `main.py`, `from src.orchestration.transaction_processor import TransactionProcessor` now stands above the shared imports instead of between them. Moving a shared import earlier or later cannot change behavior:

- The shared modules import only the standard library, third-party packages and each other.
- At import time they only compile regular expressions and create a `ContextVar`, a set, a lock and `logger = _base_logger.patch(...)`, which returns a new logger object and changes no global loguru set-up (an `ast` scan of every top-level statement in `src/shared/`).

**Why behavior is unchanged.** The fresh-process import test (21 cases) passes, and the golden master at the final revision passes (F178).

## F175 · VERIFIED · Sixteen of seventeen R2 modules joined the mypy strict list

**Claim.** Per-move checklist step 7 adds new modules to the strict list when `mypy .` passes with them listed. Commit `91596c5` adds `src.shared`, seven of the eight moved modules and all eight old-path stand-ins.

**Evidence.** With all 17 listed, `mypy .` printed one error:

```text
src\shared\logging_utils.py:110: error: Function is missing a return type annotation  [no-untyped-def]
```

That is `def operator_logging_context(operator_id: str):`, a `@contextmanager` function. Adding the annotation would change a signature only to satisfy mypy, which agent rules §5 do not allow in a move, so `src.shared.logging_utils` stays off the list for a later modernization task. With the other 16 listed, `mypy .` printed `Success: no issues found in 154 source files`.

**Docstrings.** Commit `a24a05c` gives each moved module a docstring saying what it is for and who calls it. `src/shared/nik_parser.py` already had one. Each “who calls it” was taken from `git grep` of the importers.

## F176 · VERIFIED · warn_redundant_casts is on for the whole project

**Claim.** The owner answered Structure Q18: enable `warn_redundant_casts` in the global `[tool.mypy]` section. Commit `261b26e` adds it and updates the strict-list comment.

**Evidence.** `uv run --locked mypy .` after the change: `Success: no issues found in 154 source files`. mypy options never reach runtime, and the golden master at `261b26e` passes (F178).

Corrected by [F180](#f180--verified--warn_redundant_casts-was-also-added-inside-the-strict-list): the commit also put the flag inside the strict list.

## F177 · VERIFIED · All 1,452 existing tests pass, and no test changed

**Claim.** The agent rules still make step 4 of the gate blocking, because the Q13 exception is not yet in the rule files. It passed on both code revisions. `git diff --stat 5c38ca4 -- tests uv.lock` prints nothing.

**Evidence.** `suite.ps1` from the verification folders (snapshot with no `.env`, dotenv loading off, a fresh database on the test cluster, the default PostgreSQL port blocked):

| Revision | Focused tests | Full suite |
| --- | --- | --- |
| `02f026b` (move) | `38 passed in 12.18s` (import initialization, privacy, logging, environment) | `1452 passed in 56.11s` |
| `261b26e` (final) | `93 passed in 13.18s` (the same, plus `test_reporter_row_queries.py`) | `1452 passed in 65.48s (0:01:05)` |

The focused tests are the files that patch an R2 module through its old path (F173), plus the fresh-process import test.

**No new contract test.** Checklist step 6 asks for a new test that checks old path `is` new path. Modernization Q7 and Structure Q13 defer new tests. R2 therefore proves the identity with the one-off check in F173 and adds no test. Structure Q19 asks which rule wins.

## F178 · VERIFIED · The golden master passes after the move and at the end

**Claim.** The pair harness of R1 ([F169](2026-11-26-structure-r1-safety-rails.md#f169--verified--the-golden-master-was-recorded-twice-at-the-starting-revision-with-identical-results)) compared the R2 starting revision with the move commit and with the final revision.

| Folder | `reference` | `current` | Result |
| --- | --- | --- | --- |
| `structure-r2move-a9d1c57b` | `5c38ca4` | `02f026b` (move) | `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5.7 minutes |
| `structure-r2final-27c84006` | `5c38ca4` | `261b26e` (final) | same line, 5.7 minutes |

Both runs also printed `All receipt columns matched: [('clean', 1), ('permanent', 1), ('jsonl', 1), ('db_once', 1), ('db_always', 0), ('updates', 5), ('common', 8)]`, `DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical` and `RAW PASS` for all 7 cases.

The import-update commit `65a1649` was not run separately. The final run covers it, because it is the only other code change between the move and the final revision besides docstrings and mypy options.

## F179 · VERIFIED · Logs change only where Structure Q4 allows

**Claim.** Structure Q4 accepts a change of `name`, `module`, `file` and `line` in the JSON logs only. The text log and all business reports must stay byte-identical. Business reports matched byte for byte (F178).

**Text log.** Even two runs of the same revision differ in `application.log`, because each line starts with the clock time. A script compared each pair after replacing that leading timestamp, and nothing else, with `<time>`:

| Folder | Result for all 7 cases |
| --- | --- |
| `structure-r1a-1d1138d5` (same revision twice, R1) | identical after removing the timestamp |
| `structure-r2move-a9d1c57b` | identical after removing the timestamp |
| `structure-r2final-27c84006` | identical after removing the timestamp |

**JSON logs.** A second script compared all 1,273 records of `application.jsonl` and `database/database_events.jsonl` per run pair, field by field and in order. It set aside the fields that differ between two runs of the same revision: `time`, `elapsed`, `process`, `thread` and `extra.timestamp_iso`, plus the Q4 fields. The remaining differences in the final run are the same as in the R1 same-revision baseline, key by key and count by count (`same varying keys and counts as the same-revision baseline: True`). The varying keys are `connection_database` and `db_name` (each run has its own database), `reference_time` (the clock) and `exception_traceback`. All 12 tracebacks are equal once the snapshot folder, the run folder and the database name are masked, so no traceback passes through a moved file.

**Module names that changed** (Q4 asks each phase doc to record them):

```text
src.logging_utils -> src.shared.logging_utils: 912 records
```

These are the records written by `log_print`, which lives in the moved module. No other module name changed.

## F180 · VERIFIED · warn_redundant_casts was also added inside the strict list

Corrects [F176](#f176--verified--warn_redundant_casts-is-on-for-the-whole-project).

**Claim.** Commit `261b26e` added `warn_redundant_casts = true` twice: in `[tool.mypy]` as intended, and inside the strict-list override. The `sed` command matched both `warn_unused_ignores = true` lines. mypy accepted the configuration but printed a warning, which F176 missed because only the last output line was read. Commit `010e1fd` removes the second line.

**Evidence.** Found while checking Phase R3. `uv run --locked mypy .` at `261b26e`:

```text
pyproject.toml: [module = "src.shared.settings"]: Per-module sections should only specify per-module flags (warn_redundant_casts)
Success: no issues found in 154 source files
```

After `010e1fd`, the same command prints only `Success: no issues found in 154 source files`, and `grep -n warn_redundant_casts pyproject.toml` finds the global line 29 and the comment on line 39. The global setting is unchanged, so the type checking is the same as F176 describes. mypy options never reach runtime, so the golden master result (F178) still applies.

## Rollback

Revert the commits in reverse order: `010e1fd` (strict-list fix), `261b26e` (Q18), `91596c5` (strict list), `a24a05c` (docstrings), `65a1649` (imports), `02f026b` (move). Each revert leaves a working state, because the old paths work throughout.

## Open items

- **Approved.** The owner approved R2 on 2026-11-26 (Structure Q21), and it was merged into `forge` (`10bf6ba`).
- **Structure Q19 · the per-move contract test.** [Question](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions)
- **Structure Q20 · the Ruff exemption for the puzzle code.** Phase R3 moves `src/vision/` and `src/pipelines/slider/`. `pyproject.toml` exempts exactly those two folders from `RUF046`, so the exemption must move with them. That is a config change, so R3 waits for this answer.
- **Agent rules.** `CLAUDE.md` and `AGENTS.md` §4 cite `src/infrastructure/config/environment.py:L15-L58` for the dotenv loader. The file is now `src/shared/environment.py`, and the function spans lines 21–64. The old path still works. The owner updates the rule files (F166 of R1).
- **`src.shared.logging_utils`** joins the strict list when its `@contextmanager` function gets a return annotation, in a later modernization task.
- **File names.** The moved modules keep their names (`config.py`, `logging_utils.py`, `path_utils.py`). More expressive names are a separate, later decision.
- **The where-to-look guide and the glossary** link to the new paths. The link check reported `code links checked: 145, symbol not on its line: 0`.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
