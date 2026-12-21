# Structure Phase R1 · Safety rails

- **What is true now.** Phase R1 of the [project structure plan](../plans/2026-11-25-plan-project-structure.md#phases-proof-and-rollback) is done except one step that only the owner can do: writing the approved test rule into `AGENTS.md` and `CLAUDE.md` ([F166](#f166--partial--the-agent-rules-are-tracked-but-the-test-rule-still-has-to-be-written-in)). Branch `structure/r1-safety-rails`, from `forge` at `254bfbf`. No file under `src/` moved or changed.
- **Gate.** All five steps pass on the final revision. Ruff no longer checks `docs/` (Modernization Q11, [F164](#f164--verified--ruff-no-longer-checks-the-docs-folder)), so gate step 1 passes again.
- **Strict list.** `pyproject.toml` has the empty mypy strict list with the 12 per-module strict flags ([F165](#f165--verified--the-mypy-strict-list-exists-and-is-empty)).
- **Imports.** Five import lines in today’s code cross a forbidden boundary of the target layout ([F167](#f167--verified--five-import-lines-cross-a-forbidden-boundary-today)). Three modules have no target service yet ([F168](#f168--verified--three-modules-have-no-target-service-yet)).
- **Golden master.** Recorded twice at the starting revision with identical results, and unchanged by R1 ([F169](#f169--verified--the-golden-master-was-recorded-twice-at-the-starting-revision-with-identical-results), [F170](#f170--verified--r1s-config-changes-leave-the-golden-master-unchanged)). All 1,452 existing tests pass ([F171](#f171--verified--all-1452-existing-tests-pass)).
- **New questions.** Structure Q16–Q18 in the [owner questions](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions).

## How to check

From the project root, in Windows PowerShell 5.1.

```powershell
git log --oneline forge..structure/r1-safety-rails
git diff --stat 254bfbf -- src main.py nik_parser.py user_sessions.py scripts tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the R1 commits listed below, an empty `git diff` (no code, test or lock change), then `148 files already formatted`, `All checks passed!`, `Success: no issues found in 145 source files` and `Summary: 0 issues in 0 files`.

The golden master and the test report run from the local verification folders. They need the `taskbot_phase1` test cluster on `127.0.0.1:55432` (start it with the commands in the [Phase 1 doc](2026-11-23-phase-1-behavior-baseline.md#using-the-test-instance)). Each command creates new databases named `p1w_<folder suffix>_<run id>` or `taskbot_quota_test_<id>` on that cluster only.

```powershell
$verification = Join-Path $env:LOCALAPPDATA 'TaskBot\phase1-pg18\verification'
Get-Content (Join-Path $verification 'structure-r1a-1d1138d5\revisions.txt')
Get-Content (Join-Path $verification 'structure-r1b-aeec5f14\revisions.txt')
Get-Content (Join-Path $verification 'structure-r1a-1d1138d5\goldens.log') -Tail 1
Get-Content (Join-Path $verification 'structure-r1b-aeec5f14\goldens.log') -Tail 1
Get-Content (Join-Path $verification 'structure-r1b-aeec5f14\r1-full.log') -Tail 1
```

To repeat a recording, copy the harness into a new folder named `structure-<label>-<8 hex digits>` with fresh `reference` and `current` snapshots (`git archive <revision> | tar -x -C <folder>`), then run `& (Join-Path <folder> 'pairs.ps1')`. A used folder refuses to run again.

## F164 · VERIFIED · Ruff no longer checks the docs folder

**Claim.** The owner answered Modernization Q11: add `extend-exclude = ["docs"]` under `[tool.ruff]`. Ruff still checks every Python file. Gate step 1, which failed before ([F160](2026-11-26-structure-r0-glossary-and-code-map.md#f160--verified--ruff-format-already-fails-on-two-python-blocks-in-older-docs)), passes.

**Evidence.** Commit `71f197c`. `uv run --locked ruff format --check .` before the change, at `254bfbf`:

```text
unformatted: File would be reformatted
  --> docs\activities\2026-11-26-quota-recovery-tool-findings.md:77:6
unformatted: File would be reformatted
   --> docs\plans\2026-11-25-plan-project-structure.md:191:8
2 files would be reformatted, 168 files already formatted
```

After the change: `146 files already formatted`. Before, Ruff checked 145 `.py` and 25 `.md` files. After, it checks the 145 `.py` files and `README.md`, the only `.md` file outside `docs/` at that point. `ruff check .` printed `All checks passed!` both times. `uv lock --check` printed `Resolved 33 packages`, and `git status` listed only `pyproject.toml`. The count is now 148 because `AGENTS.md` and `CLAUDE.md` became tracked (F166).

**Why behavior is unchanged.** `[tool.ruff]` is read only by Ruff. The golden master confirms it ([F170](#f170--verified--r1s-config-changes-leave-the-golden-master-unchanged)).

## F165 · VERIFIED · The mypy strict list exists and is empty

**Claim.** `pyproject.toml` now has the strict list that agent rules §5 describe ([structure plan F139](../plans/2026-11-25-plan-project-structure.md#f139--contradicted--the-mypy-strict-list-the-rules-describe-does-not-exist)). It is one `[[tool.mypy.overrides]]` block with `module = []` and the strict flags written out one by one, never `strict = true` (Structure Q9). Commit `d435296`.

**Evidence.** mypy 2.4.1’s `mypy --help` says `--strict` enables 13 flags: `--disallow-any-generics, --disallow-subclassing-any, --disallow-untyped-calls, --disallow-untyped-defs, --disallow-incomplete-defs, --check-untyped-defs, --disallow-untyped-decorators, --warn-redundant-casts, --warn-unused-ignores, --warn-return-any, --no-implicit-reexport, --strict-equality, --extra-checks`. The block sets the other 12. `--no-implicit-reexport` is written `implicit_reexport = false`.

`warn_redundant_casts` is global-only. In a per-module section mypy prints `Per-module sections should only specify per-module flags (warn_redundant_casts)`. Turned on in the global section instead, `mypy .` printed `Success: no issues found in 145 source files`. That change was not committed, because it needs approval (Structure Q18).

Three runs of `uv run --locked mypy .`:

| Strict list | Result |
| --- | --- |
| `module = []` (committed) | `Success: no issues found in 145 source files` |
| `module = ["src.infrastructure.database.report_syncer"]` (test only, reverted) | `Found 9 errors in 2 files`: 4 `[no-untyped-def]`, 4 `[no-untyped-call]`, 1 `[attr-defined]` |
| `module = []` again | `Success: no issues found in 145 source files` |

The middle run proves the block takes effect when a module joins. `report_syncer` has untyped methods such as `def _sync(self, manager, report_path, rows, *, event_id=None):` ([report_syncer.py:132](../../src/infrastructure/database/report_syncer.py#L132)).

**Editor warning.** VS Code’s TOML schema marks the empty list: `[] is not valid under any of the schemas listed in the 'oneOf' keyword` (pyproject.toml line 41). mypy accepts it. The warning goes away when the first module joins the list, in Phase R2.

**Why behavior is unchanged.** mypy options never reach runtime. Golden master: F170.

## F166 · PARTIAL · The agent rules are tracked, but the test rule still has to be written in

**Claim.** R1 must write the test rule from Structure Q13 and Modernization Q7 into the agent rules. The rule files were git-ignored, so they are now tracked (Agent rules Q1, approved). Writing the rule itself was blocked.

**Evidence.**

- Commit `50984dd` removes `AGENTS.md` and `CLAUDE.md` from `.gitignore` and adds both files unchanged. `diff AGENTS.md CLAUDE.md` printed nothing, and both have 267 lines.
- The agent’s edits to `CLAUDE.md` were refused by the Claude Code permission check (“Undermining Oversight”). The agent did not try another way. An agent changing its own rules is a decision the owner should take.

**What the owner needs to do.** Add the text below to both files, so they stay identical. Then this finding can be closed.

In §3, change the first STOP condition to:

```text
  - tests or the golden master fail **before** your change (in a restructuring or database
    phase, a test failure is recorded instead; see the exception in §5)
```

In §5, after gate step 5, add:

```text
**Exception for restructuring and database phases** (owner decision, Structure Q13 and
Modernization Q7, in `docs/plans/2026-11-26-plan-owner-questions-and-answers.md`). In a
phase of the project structure plan or the database plan, step 4 reports but does not block:

- Run the focused existing tests for the code the phase touches first, then the full suite.
- List every failing test in the phase doc, with its name and error, as input for the later
  test plan. A failure does not stop the commit.
- Don't write new tests and don't fix tests that a change breaks. The only new tests are
  ones an owner answer asks for by name (for example Database Q12).
- Steps 1–3 and the golden master (step 5) stay blocking.
```

This R1 task already followed that rule: tests ran as a report (F171), and no test was written or changed.

## F167 · VERIFIED · Five import lines cross a forbidden boundary today

**Claim.** Mapping today’s modules to their target services (plan table “Where today’s modules go”) and checking every import against the allowed-imports table gives five forbidden import lines. Structure Q14 decided to review imports, not enforce them with a tool, so this list is the record.

**Evidence.** The review script (below) parsed 99 tracked, non-test Python files with `ast`, including imports inside functions. Output:

```text
files reviewed: 99 | without a target service: 3
cross-service import lines: 39
  business_workflow -> puzzle_solving: 4
  business_workflow -> reporting: 2
  business_workflow -> web_automation: 18
  command_line -> business_workflow: 4
  command_line -> database: 4
  command_line -> reporting: 1
  command_line -> web_automation: 1
  database -> reporting: 1
  session_export -> web_automation: 2
  web_automation -> business_workflow: 2
forbidden import lines: 5
```

Each line opened and checked:

| From → to | Line | Phase that removes it |
| --- | --- | --- |
| `database` → `reporting` | `from src.web.reporter import TransactionReporter` ([report_syncer.py:17](../../src/infrastructure/database/report_syncer.py#L17)) | R4 (plan: pass the needed function in) |
| `web_automation` → `business_workflow` | `from src.application.models.transaction_outcome import TransactionOutcome` ([cek_penjualan_page.py:6](../../src/infrastructure/browser/page_objects/cek_penjualan_page.py#L6)) | R6 (models move to a neutral place first) |
| `web_automation` → `business_workflow` | `from src.application.models.customer_workflow import (` ([customer_update_page.py:7](../../src/infrastructure/browser/page_objects/customer_update_page.py#L7)) | R6 |
| `session_export` → `web_automation` | `from src.infrastructure.browser.page_objects.dashboard_page import Dashboard` ([export_service.py:16](../../src/infrastructure/sessions/export_service.py#L16)) | none yet: the table has no `session_export` row (Structure Q16) |
| `session_export` → `web_automation` | `from src.infrastructure.browser.page_objects.login_page import Login` ([export_service.py:17](../../src/infrastructure/sessions/export_service.py#L17)) | Structure Q16 |

[Structure plan F134](../plans/2026-11-25-plan-project-structure.md#f134--verified--imports-cross-the-layers-in-both-directions) also listed `base_page.py:6` → `src.web.session_state`. In the target layout both files go to `web_automation`, so that import stays inside one service and is allowed.

**Limits.** `grep -rn "import_module\|__import__"` over the application code found no dynamic import, so `ast` sees every import. Six package `__init__.py` files have no target service and were not reviewed as service code. They are re-export modules, for example `src/application/use_cases/__init__.py` re-exports both `export_session` (session export) and `process_account` (business workflow). The move phases replace them with re-exports at the old path.

<details>
<summary>Import review script, as run (Python 3.14.2, `uv run --locked python -I &lt;script&gt; .`)</summary>

```python
"""Review today's imports against the structure plan's allowed-imports table.

Read-only: parses tracked Python files with ast; imports nothing from TaskBot.
Usage: python -I import_boundary_review.py <repo-root>
"""

import ast
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()

# "Where today's modules go" (plan, project structure). Longest prefix wins.
TARGET_SERVICE_BY_PATH_PREFIX = {
    "main.py": "command_line",
    "src/config.py": "shared",
    "src/infrastructure/config/": "shared",
    "src/logging_utils.py": "shared",
    "src/privacy.py": "shared",
    "src/path_utils.py": "shared",
    "src/infrastructure/browser/": "web_automation",
    "src/web/pages/": "web_automation",
    "src/web/session_state.py": "web_automation",
    "src/infrastructure/interaction_diagnostics.py": "web_automation",
    "src/web/helpers.py": "web_automation",
    "src/application/services/puzzle_service.py": "puzzle_solving",
    "src/vision/": "puzzle_solving",
    "src/pipelines/": "puzzle_solving",
    "src/infrastructure/database/": "database",
    "scripts/db_management.py": "database",
    "src/web/reporter.py": "reporting",
    "src/infrastructure/reporting/": "reporting",
    "src/orchestration/": "business_workflow",
    "src/application/services/": "business_workflow",
    "src/application/use_cases/process_account.py": "business_workflow",
    "src/application/models/": "business_workflow",
    "src/web/rate_limiter.py": "business_workflow",
    "src/application/use_cases/export_session.py": "session_export",
    "src/infrastructure/sessions/": "session_export",
    "user_sessions.py": "session_export",
}

# "Which service may import which". Every service may import shared.
ALLOWED_IMPORTS = {
    "command_line": None,  # every service
    "business_workflow": {"web_automation", "puzzle_solving", "database", "reporting"},
    "web_automation": set(),
    "puzzle_solving": set(),
    "database": set(),
    "reporting": set(),
    "api": {"reporting", "database"},
}


def service_of(relative_path: str) -> str | None:
    matches = [p for p in TARGET_SERVICE_BY_PATH_PREFIX if relative_path == p or (p.endswith("/") and relative_path.startswith(p))]
    return TARGET_SERVICE_BY_PATH_PREFIX[max(matches, key=len)] if matches else None


def module_to_path(module: str, known: set[str]) -> str | None:
    base = module.replace(".", "/")
    for candidate in (base + ".py", base + "/__init__.py"):
        if candidate in known:
            return candidate
    return None


def is_type_checking_block(node: ast.AST) -> bool:
    test = getattr(node, "test", None)
    return isinstance(node, ast.If) and (
        (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING")
        or (isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING")
    )


def imports_of(tree: ast.Module, package: str):
    """Yield (imported module, line, kind) with kind in module-level / in-function / type-only."""

    def walk(node, kind):
        for child in ast.iter_child_nodes(node):
            child_kind = kind
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and kind == "module-level":
                child_kind = "in-function"
            if is_type_checking_block(child):
                child_kind = "type-only"
            if isinstance(child, ast.Import):
                for alias in child.names:
                    yield alias.name, child.lineno, child_kind
            elif isinstance(child, ast.ImportFrom):
                if child.level:
                    parts = package.split(".")[: len(package.split(".")) - child.level + 1]
                    base = ".".join(parts + ([child.module] if child.module else []))
                else:
                    base = child.module or ""
                yield base, child.lineno, child_kind
                for alias in child.names:
                    yield base + "." + alias.name, child.lineno, child_kind
            yield from walk(child, child_kind)

    yield from walk(tree, "module-level")


tracked = subprocess.run(["git", "-C", str(ROOT), "ls-files", "*.py"], capture_output=True, text=True, check=True).stdout.split()
known = {p for p in tracked if not p.startswith("tests/")}
unmapped = sorted(p for p in known if service_of(p) is None and not p.endswith("__init__.py"))
violations = []
cross_service = Counter()
for path in sorted(known):
    source_service = service_of(path)
    if source_service is None:
        continue
    module = path.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
    package = module if path.endswith("__init__.py") else module.rsplit(".", 1)[0]
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"), filename=path)
    seen = set()
    for imported, line, kind in imports_of(tree, package):
        target_path = module_to_path(imported, known)
        if target_path is None or (path, line, target_path) in seen:
            continue
        seen.add((path, line, target_path))
        target_service = service_of(target_path)
        if target_service is None or target_service in {source_service, "shared"}:
            continue
        cross_service[(source_service, target_service)] += 1
        allowed = ALLOWED_IMPORTS.get(source_service, set())
        if allowed is not None and target_service not in allowed:
            violations.append((source_service, target_service, f"{path}:{line}", target_path, kind))

print("files reviewed:", len(known), "| without a target service:", len(unmapped))
for path in unmapped:
    print("  NO TARGET SERVICE", path)
print("cross-service import lines:", sum(cross_service.values()))
for (source, target), count in sorted(cross_service.items()):
    print(f"  {source} -> {target}: {count}")
print("forbidden import lines:", len(violations))
for source, target, where, target_path, kind in sorted(violations):
    print(f"  {source} -> {target} | {where} -> {target_path} | {kind}")
```

</details>

## F168 · VERIFIED · Three modules have no target service yet

**Claim.** The plan’s “Where today’s modules go” table names no service for three modules. The review printed:

```text
  NO TARGET SERVICE inspect_env.py
  NO TARGET SERVICE nik_parser.py
  NO TARGET SERVICE src/application/dto/run_context.py
```

**Evidence for where they can go.** `git grep` of the importers, outside `tests/`:

- `run_context.py` is imported by `src/config.py:3` (`from src.application.dto.run_context import AccountRunContext, RunContext`). `src/config.py` goes to `shared`, and `shared` may import no service, so `run_context.py` has to be in `shared` too.
- `nik_parser.py` is imported by `src/application/models/customer_workflow.py:7`, `src/application/services/transaction_prechecks.py:10` and `src/web/reporter.py:14`. The reporter goes to `reporting`, which may import only `shared`.
- `inspect_env.py` is a local tool that opens the real `.env`. Agents never run it (agent rules §4).

The proposal is Structure Q17.

## F169 · VERIFIED · The golden master was recorded twice at the starting revision, with identical results

**Claim.** R1’s “done when” asks for the golden master recorded twice, with both runs identical. Folder `structure-r1a-1d1138d5` ran the Phase 5 pair harness with both snapshots at the starting revision `254bfbf8b5df5e9e542903a7bbf1255400c12961`.

**What the harness does.** It is the harness of Phases 3–5, copied unchanged from `phase5-20261124-d34a5e01` (the pair scripts are byte-identical to the Phase 4 copies except `matrix.py`). For each of 7 cases (`clean`, `permanent`, `jsonl`, `db_once`, `db_always`, `updates`, `common`) it runs the app once per snapshot, against the local dummy shop and a fresh copy of the seeded test database. The browser can reach only the local shop. Any open of a file named `.env*` raises an error, and only the `taskbot_phase1` cluster on `127.0.0.1:55432` is accepted. Fault cases interrupt the JSONL write or the database commit at fixed points. It then requires equal starting and final database tables, shop receipts, workflow events, exit codes and quotas, byte-equal business files, and equal diagnostic event signatures (the Phase 1 rule for logs). The receipt table and a two-step quota recovery are checked afterwards.

**Evidence.** `pairs.ps1` printed, in 5.9 minutes:

```text
PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures
All receipt columns matched: [('clean', 1), ('permanent', 1), ('jsonl', 1), ('db_once', 1), ('db_always', 0), ('updates', 5), ('common', 8)]
DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical
exit: 0
```

`verify-raw.log` printed `RAW PASS <case> 8 files` for all 7 cases. In each pair, the only files that differed were `application.jsonl`, `application.log` and `database/database_events.jsonl`. Their event signatures matched (Phase 1 diagnostic rule: clock readings and process IDs may vary). Each run used its own database, printed before it started, for example `DB 127.0.0.1:55432 p1w_1d1138d5_559899f3aa`.

## F170 · VERIFIED · R1’s config changes leave the golden master unchanged

**Claim.** The agent rules require a golden-master compare for any config change. Folder `structure-r1b-aeec5f14` ran the same harness with `reference` at `254bfbf` and `current` at `50984dda23d9e4545a34c547aac57c7450654173`, the last R1 commit that changes anything outside `docs/`.

**Evidence.** The snapshots differ only in `.gitignore`, `pyproject.toml`, and `AGENTS.md` and `CLAUDE.md` (new in `current`), plus docs (`diff -rq`, excluding `docs`). `pairs.ps1` printed the same three result lines as F169, in 5.8 minutes, with exit code 0 and `RAW PASS` for all 7 cases.

**Across the two folders.** All four runs of each case (two per folder) had equal starting and final databases and equal shop ledgers. Four business files differed between the folders: `items.csv`, `items.jsonl`, `items_snapshot.json` and `summary.json`. The first difference in each is the dummy shop’s address, for example `http://127.0.0.1:8772/home` against `http://127.0.0.1:14181/home`. Each folder starts one shop on a free port, which both of its runs share, so pairs inside a folder match and folders differ only in that number.

## F171 · VERIFIED · All 1,452 existing tests pass

**Claim.** The existing tests ran as a report, first focused, then complete (Structure Q13, Modernization Q7). None failed, so the phase doc has no failures to record for the later test plan.

**Evidence.** `suite.ps1` in `structure-r1b-aeec5f14`, on the `current` snapshot (`50984dd`), with `PYTHON_DOTENV_DISABLED=1`, no `.env` in the snapshot, a fresh database on the test cluster and the default PostgreSQL port blocked (`PGPORT=1`):

```text
DB 127.0.0.1:55432 taskbot_quota_test_4143a94328ec
Stage current. Command: uv run --locked pytest tests/contract/test_import_initialization.py
============================= 21 passed in 10.12s =============================
DB 127.0.0.1:55432 taskbot_quota_test_0860006560c3
Stage current. Command: uv run --locked pytest
======================= 1452 passed in 66.69s (0:01:06) =======================
```

The focused file is the fresh-process import test ([structure plan F137](../plans/2026-11-25-plan-project-structure.md#f137--verified--old-import-paths-already-have-a-safety-test)), because R1’s risk is configuration and import order. JUnit files: `r1-focus-junit.xml` and `r1-full-junit.xml`.

**Note.** The `suite.ps1` that ran is the Phase 5 copy. The agent had read the Phase 4 copy and read the Phase 5 copy only after this run. It has the same safeguards: cluster identity check, fresh database, dotenv disabled, no `.env` in the snapshot. It differs in calling `uv run --locked pytest` with the project’s `.venv` and in writing JUnit files.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.

## Rollback

Each change is its own commit: revert `71f197c` (Ruff exclude), `d435296` (strict list) or `50984dd` (tracked rule files). Docs commits revert separately.

## Open items

- **Owner: write the test rule into the agent rules** (F166). The text is ready above.
- **Structure Q16–Q18.** Session export imports, where `run_context.py` and `nik_parser.py` go, and global `warn_redundant_casts`. [Questions](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions)
- **Agent rules · questions live in the central file.** Confirmed by the owner, but §8–§9 of the rule files still say each plan holds its own questions. Like F166, the owner has to write it in.
- **Phase R2** (move the shared helpers) waits for owner approval of R1, and should wait for Structure Q17, which adds two modules to `shared`.
- **Verification folders** `structure-r1a-1d1138d5` and `structure-r1b-aeec5f14` keep all run outputs. Their databases stay on the test cluster, as for earlier phases.
