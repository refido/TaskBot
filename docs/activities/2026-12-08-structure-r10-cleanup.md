# Structure Phase R10 · Remove the old import paths and dead code

Branch `refido/structure-r10-cleanup`, based on local `forge` at `2170ee1`.
Agent D (Opus, high effort). Nothing here contacted the real shop; the golden
master used the loopback dummy shop and synthetic records.

- **What is true now.** The old import paths are gone: 87 files, the root
  `nik_parser.py` and 86 stand-ins or re-export packages under `src/`
  (`src.config`, `src.logging_utils`, `src.path_utils`, `src.privacy`,
  `src.application.dto`, `.models`, `.services`, `.use_cases.process_account`,
  `src.infrastructure.browser`, `.config`, `.database`,
  `.interaction_diagnostics`, `.reporting`, `src.orchestration`,
  `src.pipelines`, `src.vision` and `src.web`). No file under `src`, `scripts`,
  the GUI, the API or the guides names one ([F680](#f680--verified--no-old-import-path-is-left-outside-historical-notes)).
- **Callers.** Almost all callers were tests. The others were the in-repo
  golden-master entry, the GUI rehearsal archive list, the mypy strict list,
  `README.md`, docstrings and the guides. The archived Phase 1 golden-master
  scripts outside the repository are the one caller that cannot change
  ([F682](#f682--verified--the-archived-golden-master-scripts-are-an-outside-caller)).
- **Dead code.** Three private session helpers, seven private customer-type
  helpers, `Dashboard.detect_zero_stock_modal`, an unused constant and an
  unused import are removed, along with the `Helpers` class name and the
  re-exports kept only for the stand-ins. What could not be proved unused is
  listed under [Candidates kept](#candidates-kept).
- **Behavior.** The golden master is identical on the branch and on `forge`
  ([F685](#f685--verified--the-golden-master-is-identical-on-the-branch-and-on-forge)).
  The full suite changes only by the retired cases and the new helper tests
  ([F684](#f684--verified--the-full-suite-changes-only-by-the-retired-and-new-cases)),
  and every retargeted patch changes the same object as before
  ([F681](#f681--verified--every-retargeted-patch-still-reaches-the-symbol-the-code-reads)).

## Inventory

The inventory script parsed every Python file outside `.venv` and searched every
text file for the 87 old module names, in import statements, `importlib` and
`__import__` calls, string module names, `monkeypatch` and `mock.patch` targets,
`pyproject.toml`, PowerShell, batch and command files, the GUI, `api_worker.py`,
`api_server.py`, `taskbot_serve.py`, `main.py` and the guides.

| Where | Callers found |
| --- | --- |
| Tests | 45 test files: imports, 12 fresh-import parameters, string patch targets, subprocess scripts and `importlib` names |
| `tests/harness/entry.py` | The in-repo golden-master entry imported `src.application.services` |
| `tests/harness/replay_external.py` | Copied the root `nik_parser.py` into both staged trees |
| `gui/rehearsal/run_gui_runs_rehearsal.py` | Listed `nik_parser.py` in its `git archive` paths |
| `pyproject.toml` | 65 old modules in the mypy strict list |
| `README.md`, docstrings, guides | Named old files or commands |
| `scripts/`, `main.py`, `api_*`, `taskbot_serve.py`, the GUI Rust code, `.ps1`, `.bat`, `.cmd` | None |
| Archived Phase 1 scripts (outside the repository) | `entry.py`, `faults.py` and `observe.py` import ten old modules |

Kept as live code, not old paths: `src/application/use_cases/export_session.py`,
`src/infrastructure/sessions/`, `user_sessions.py`, the re-exports in
`src/application/use_cases/__init__.py` and `src/infrastructure/sessions/__init__.py`,
and the compatibility names in `main.py`.

## Removed

One old package or command per commit. Each commit retargets the callers,
deletes the files and removes them from the mypy strict list.

| Commit | Removed |
| --- | --- |
| `fa3c90b` | Retargets and retires the old-path cases in `tests/contract/test_import_initialization.py` |
| `d2772c4` | The root `nik_parser.py`. The staged archived reference still gets its own copy |
| `f33ce6f` | `src.config`, `src.logging_utils`, `src.path_utils`, `src.privacy` |
| `30f2eb6` | `src.application.dto` and the run-context re-exports in `src/application/__init__.py` |
| `12700a7` | `src.application.models` |
| `16c5b7b` | `src.application.services` and the lazy service exports |
| `5b262de` | `src.application.use_cases.process_account` |
| `5dbf4a7` | `src.infrastructure.browser` |
| `6fe53ac` | `src.infrastructure.config` |
| `94ac3d9` | The old quota recovery command `python -m src.infrastructure.database.recover_quota` |
| `71ee10b` | `src.infrastructure.database` |
| `eca7c94` | `src.infrastructure.interaction_diagnostics` |
| `89c4f5a` | `src.infrastructure.reporting` |
| `64d1502` | `src.orchestration` |
| `01be21d` | `src.pipelines` |
| `002373e` | `src.vision` (no callers) |
| `01337cd` | `src.web` |
| `1e10695` | The class name `Helpers`; `transaction_processor` uses `PuzzleImageCapture` |
| `1bd1020` | Re-exports kept only for the stand-ins, in `dashboard_page.py` and `transaction_prechecks.py` |
| `acd557b` | The lazy export machinery of `src/application/__init__.py` |
| `91d62bb` | Unused private wrappers, `Dashboard.detect_zero_stock_modal` and `LABEL` in `standalone_run_routes.py` |
| `fc5ad21` | Guide and structure plan text |
| `b9d7804` | Adds `tests/harness/old_path_aliases.py` for the archived golden-master scripts ([F682](#f682--verified--the-archived-golden-master-scripts-are-an-outside-caller)) |

Line links in the glossary, `where-to-look.md` and `README.md` that pointed at
lines moved by these removals were corrected in the same commits
([F686](#f686--verified--line-links-moved-by-the-removals-are-corrected)).

## Test mapping

Every test change is a retarget (same check, new path) or a retirement of an
F137 old-is-new case. Nothing else in a test changed.

| File | Case | Before → after | Reason |
| --- | --- | --- | --- |
| `tests/contract/test_import_initialization.py` | `test_direct_module_import_in_fresh_process` | 12 old module parameters → 9 new modules | Retarget; `src.orchestration.browser_session`, `src.web.pages.dashboard` and `src.pipelines.solve_slider` had no new module of their own and are retired |
| same | `test_public_exports_and_identity_after_different_import_orders` (4 parameters) | Retired | F137 old-is-new identity check of the stand-ins |
| same | `test_importing_application_model_does_not_eagerly_initialize_services` | Import of `src.application.models.customer_workflow` → `src.shared.customer_workflow`; the browser-layer check → no `src.web_automation` or `src.business_workflow` module loaded | Retarget under the same test ID (review RR10 S1). The import-cycle guard stays; only the lazy-export lines about `src.application`, now removed, are dropped |
| `tests/unit/test_page_objects.py` | `test_legacy_page_object_modules_reexport_infrastructure_classes` | Retired | F137 old-is-new |
| `tests/unit/test_account_runner.py` | `test_browser_session_shim_reexports_infrastructure_session` | Retired | F137 old-is-new |
| `tests/unit/test_database_report_syncer.py` | Lazy-import parameters and body | `src.infrastructure.database.*`, `src.web.reporter`, `src.application.services.account_runner` → new modules | Retarget. The "not yet imported" check now names the new module, which the stand-in replaced itself with |
| `tests/unit/test_process_accounts.py` | Module under test | `importlib` name → `src.business_workflow.operator_run.process_account` | Retarget |
| `tests/unit/test_success_detector.py` | Two `log_print` patches | `src.pipelines.slider.success` → `src.puzzle_solving.slider_movement.success` | Retarget; the tests assert the recorded lines |
| `tests/contract/test_transaction_processor.py` | Puzzle capture patch | `Helpers` → `PuzzleImageCapture` on `transaction_processor` | Retarget; mutation M1 |
| `tests/unit/test_artifact_metadata.py` | Two cases | `Helpers(...)` → `PuzzleImageCapture(...)` | Retarget |
| `tests/unit/test_customer_workflow.py` | Imports | root `nik_parser` → `src.shared.nik_parser` | Retarget |
| `tests/contract/test_quota_crash_recovery.py` | Child script string | old `src.infrastructure.database` imports → `src.database.quota_delivery` | Retarget |
| 33 other test files | Imports only | Old module → the module the stand-in re-exported | Retarget |
| `tests/unit/test_old_path_aliases.py` | 5 new cases | New | Guards the alias helper (F682); RR10 N2 and N3 added two |

## Candidates kept

| Candidate | Why kept |
| --- | --- |
| The "Temporary compatibility wrappers" in `src/web_automation/pages/dashboard_precheck_dialogs.py` | Reached through composed names, `getattr(dashboard, f"close_{kind}_if_needed")`; removing them failed 6 and errored 68 cases of `test_simple_warning_modal.py` ([F683](#f683--verified--the-precheck-compatibility-wrappers-are-reached-by-composed-names)) |
| `src/database/operator_quota_store/normalized_operator_store.py` | No caller in the repository, but the DB4 rehearsal harness outside it selects this manager |
| `tests/harness/old_path_aliases.py` | Needed by the archived Phase 1 scripts. Exit condition: re-recording the Phase 1 archives with the new paths retires it ([F682](#f682--verified--the-archived-golden-master-scripts-are-an-outside-caller)). Removed on 2026-12-09 after the re-record ([E2](2026-12-09-golden-archive-rerecord.md)) |
| "Moved from `src/application/models/` in Phase R6" in `src/shared/customer_workflow.py` and `src/shared/transaction_outcome.py` | Historical docstring lines |
| Old paths in older activity notes and handoffs | Historical notes stay as written. The plan bodies no longer link to removed files: 30 links point at the current file and line, 4 that name the old path as history are code spans ([RR10 fix-up](#fix-up-after-review-rr10)) |
| `src/application/` with only `use_cases/export_session.py` | Live code for `user_sessions.py`, not an old path |
| Ruff `ARG` and `RUF100` hits | Interface parameters and intentional `noqa` comments |

## F680 · VERIFIED · No old import path is left outside historical notes

The final search ran `git grep -E` for every removed module, in dotted and
slash form, for the root `nik_parser` and for the class name `Helpers`, over the
whole repository.

- **Outside `docs/`:** the two "Moved from `src/application/models/`" docstring
  lines (historical), the comment in `tests/harness/replay_external.py` that
  says why the archived reference tree still gets `nik_parser.py`, and the alias
  table in `tests/harness/old_path_aliases.py` and its test.
- **Under `docs/`:** activity notes and handoffs, which stay as written, and plan
  bodies, which name old paths only as history, without a link
  ([RR10 fix-up](#fix-up-after-review-rr10)). `docs/guides/` has no hit.
- **Commands.** `python -m src.infrastructure.database.recover_quota --help` now
  fails with `No module named 'src.infrastructure.database'` (exit 1). The four
  documented commands, `scripts.db_management`, `scripts.rekap_capture`,
  `scripts.rekap_shadow_evidence` and `src.database.quota_delivery.recover_quota`,
  print their help and exit 0.
- **Imports.** All 192 modules under `src` and `scripts`, plus `main`,
  `user_sessions`, `api_server`, `api_worker` and `taskbot_serve`, import in a
  fresh interpreter each.

## F681 · VERIFIED · Every retargeted patch still reaches the symbol the code reads

A pytest plugin recorded, for every `monkeypatch.setattr` and `mock.patch`,
the object really changed (a module by its real `__name__`, a class by module
and qualified name) and the attribute. It ran over the 45 test files that
changed or patch a moved module, on `forge` at `2170ee1` and on the branch.

- Both runs record 2775 patches.
- Compared by test, kind, object and attribute, one pair differs:
  `test_solve_puzzle_stops_after_five_attempts` patches `PuzzleImageCapture`
  instead of `Helpers` on the same `transaction_processor` module. That is the
  intended rename in `1e10695`.
- **Mutation M1.** With `_get_puzzle_service` importing the real
  `PuzzleImageCapture` locally, so the module attribute is no longer read,
  that test failed. The patch reaches the name the code reads. Restored.

Retargeted string targets, such as `src.puzzle_solving.slider_movement.success.log_print`,
name the module object the old string reached through the stand-in, so the
records are equal.

## F682 · VERIFIED · The archived golden-master scripts are an outside caller

The Phase 1 golden master replays archived scripts from
`acceptedgold-37984ff0` (and `acceptedcrash-45a12f05` and `workers-53009644` in
other modes) against the project copy. Their `entry.py`, `faults.py` and
`observe.py` import ten old modules: `src.orchestration.transaction_processor`,
`src.application.services.puzzle_service`, `src.application.dto.run_context`,
`src.web.reporter`, `src.infrastructure.reporting.analytics` and
`.file_writer`, and `src.infrastructure.database.operator_store`,
`.report_syncer`, `.quota_journal` and `.recover_quota`. With the stand-ins
removed, the first branch run failed in `matrix.py` because no current run
produced output. The archives must not change.

Coordinator decision (option a): `tests/harness/old_path_aliases.py` holds an
explicit table of only those ten names and their six missing parent packages.
Each maps to the module the deleted stand-in replaced itself with. The staged
`entry.py` installs it with the staged tree, before anything imports `src`;
`faults.py` and `observe.py` run in that process. An alias is registered only
when the staged tree has no module at that name, and the finder is last in
`sys.meta_path`, so the archived reference tree imports its own files. Nothing
under `src` or `scripts` imports it.

Three checks:

1. **Same result as forge.** The golden master passes on the branch
   ([F685](#f685--verified--the-golden-master-is-identical-on-the-branch-and-on-forge)).
2. **Aliases cannot hide a difference.** With `FileWriter.public_row_payload`
   mutated to write `jenis_pengguna` as `mutated`, the golden master fails on
   the first pair: `AssertionError: ('clean', ['operators/operator_01/items.csv',
   'operators/operator_01/items.jsonl', 'operators/operator_01/items_snapshot.json'])`.
   The run dropped its two databases; the file was restored.
3. **No use in `src` or `scripts`.** `tests/unit/test_old_path_aliases.py`
   checks that no file under `src` or `scripts` names the helper or an aliased
   path; the final search agrees ([F680](#f680--verified--no-old-import-path-is-left-outside-historical-notes)).

The unit test also checks that every alias is the new module object and that
a tree with the old file gets no alias. Mutations: dropping the tree check,
not installing the alias, and adding `# src.web.reporter` to
`src/shared/run_context.py` each failed one case (3 killed).

Re-recording the Phase 1 archives with the new paths retires the helper.

**Update 2026-12-09 (E2, DEC-070).** The archives were re-recorded as
`acceptedgold-c3305501`, `acceptedcrash-c3305501` and `workers-f54735a0`,
which differ from the old ones only in their import lines. Every replay mode
gave the same business outputs on the old and the new archives, and the helper,
its staging and `tests/unit/test_old_path_aliases.py` were then removed. The old
archives stay unchanged as the rollback. See the
[golden archive re-record](2026-12-09-golden-archive-rerecord.md).

## F683 · VERIFIED · The precheck compatibility wrappers are reached by composed names

The first dead-code pass removed the wrappers marked "Temporary compatibility
wrappers" in `dashboard_precheck_dialogs.py`, because no static caller named
them. `test_simple_warning_modal.py` then failed 6 cases and errored 68: the
tests build the name with `getattr(dashboard, f"close_{kind}_if_needed")`. The
file was restored unchanged. The wrappers are listed under
[Candidates kept](#candidates-kept); a later task can retarget those tests first.

## F684 · VERIFIED · The full suite changes only by the retired and new cases

The full default suite ran on the branch at `b9d7804` and was compared by
test ID with the `forge` `2170ee1` baseline using
`python -m scripts.compare_junit`.

| Run | Total | Passed | Failed | Skipped |
| --- | --- | --- | --- | --- |
| `forge` `2170ee1` | 2958 | 2842 | 0 | 116 |
| Branch `b9d7804` | 2951 | 2835 | 0 | 116 |
| Branch after the RR10 fix-up | 2954 | 2838 | 0 | 116 |

No new failures, no new skips, no changed status or failure message.
`compare_junit` exits 1 because IDs vanished. At `b9d7804`, 23 IDs vanished.
After the [RR10 fix-up](#fix-up-after-review-rr10), one of them is back under
its own ID, so 22 vanish and 14 cases are retargeted in all:

- **14 retargeted.** 13 carry new IDs: 9 `test_direct_module_import_in_fresh_process`
  parameters and 4 `test_fresh_import_identity_and_no_database_initialization`
  parameters now name the new modules. They are among the added IDs. One keeps
  its ID: `test_importing_application_model_does_not_eagerly_initialize_services`
  now imports `src.shared.customer_workflow` (RR10 S1).
- **9 retired (F137 old-is-new).** 3 fresh-import parameters with no new
  module of their own (`src.orchestration.browser_session`,
  `src.pipelines.solve_slider`, `src.web.pages.dashboard`), the 4
  `test_public_exports_and_identity_after_different_import_orders` parameters,
  `test_browser_session_shim_reexports_infrastructure_session` and
  `test_legacy_page_object_modules_reexport_infrastructure_classes`.

The other added IDs are the cases in `tests/unit/test_old_path_aliases.py`:
3 at `b9d7804` and 5 after RR10 N2 and N3. At `b9d7804`,
2958 − 23 + 16 = 2951. After the fix-up, 2958 − 22 + 18 = 2954.

## F685 · VERIFIED · The golden master is identical on the branch and on forge

`tests/harness/replay_external.ps1 -Mode golden`, with every switch off, ran
on `forge` at `2170ee1` (a detached worktree) and on the branch at `b9d7804`.
Both exit 0 and print the same comparison lines (24 of them, compared with
`diff`):

- `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`;
- `RAW PASS` for 7 cases with 8 files each;
- `DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical`;
- `Dropped 14 disposable databases`.

The first branch attempt (`golden-branch`) failed before the helper existed
(F682). The second (`golden-branch2`) failed connecting while the cluster was
still recovering after its start; it compared nothing.

## F686 · VERIFIED · Line links moved by the removals are corrected

Removing re-exports and private methods moved lines that the glossary,
`where-to-look.md` and `README.md` link to by `#L` anchor. Each moved link
was checked against the new line and corrected in the commit that moved it:
`dashboard_page.py` (L70, L87, L90, L198), `transaction_prechecks.py` (L152,
L628) and `dashboard_customer_type.py` (L73, L110).

## F687 · VERIFIED · One interaction-diagnostics case fails only in a subset order

`test_browser_network_diagnostics_sanitizes_loopback_fetch_events[chromium]`
in `tests/unit/test_interaction_diagnostics.py` fails when only the 45 audit
files run: the recorded name is `<redacted>_fetch` instead of `fixture_fetch`.
It fails the same way on `forge` at `2170ee1` and passes in both full suites,
so it depends on test order and is not caused by R10. Not investigated
further; this task changes no behavior there.

## Verification

Commands from the project root, in Windows PowerShell 5.1, with
`PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA` and a scratch
`--basetemp`. Evidence folder: `r10-cleanup-claude-20261208` under
`%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`.

| Check | `forge` `2170ee1` | Branch |
| --- | --- | --- |
| `uv run --locked ruff format --check .` | 414 files already formatted | 329 files already formatted |
| `uv run --locked ruff check .` | All checks passed | All checks passed |
| `uv run --locked mypy .` | no issues in 406 source files | no issues in 321 source files |
| Full suite (`python -m pytest`) | 2842 passed, 116 skipped | 2835 passed, 116 skipped (F684) |
| Golden master, every switch off | `golden-forge`: PASS | `golden-branch3`: PASS, same lines (F685) |
| Golden master with a business-output mutation | | `golden-branch-mutation`: fails (F682) |
| Patch audit, 45 files | 2775 records | 2775 records, one intended difference (F681) |
| Import smoke, `src` and `scripts` | | 192 of 192 |
| `--help` of documented commands | | 4 of 4 exit 0 (F680) |
| `npm run --silent lint:md` | | 0 issues |
| RR10 fix-up: `ruff format --check .`, `ruff check .`, `mypy .` | | 329 files already formatted; All checks passed; no issues in 321 source files |
| RR10 fix-up: `test_import_initialization.py`, `test_old_path_aliases.py` | | 14 passed; 5 passed |
| RR10 fix-up: full suite | | 2954 collected: 2838 passed, 116 skipped, 0 failed, in 15:14. By test ID against the 2951 IDs RR10 collected at `26571c8`: none gone, 3 added (the restored S1 case and the two new alias cases) |
| RR10 fix-up: `test_transaction_processor.py` alone, 3 runs, 15-minute limit each | | No hang: 75 passed each time, in 6.7 s, 6.0 s and 6.9 s |
| RR10 fix-up: link check over tracked Markdown | | 0 links to removed files outside activity notes and handoffs (34 before) |
| RR10 fix-up: `markdownlint-cli2` on the changed Markdown | | 0 issues in 5 files |

Mutations:

| ID | Change | Result |
| --- | --- | --- |
| M1 | `_get_puzzle_service` imports the real `PuzzleImageCapture` locally | `test_solve_puzzle_stops_after_five_attempts` fails (killed) |
| M2 | `old_path_aliases.install` ignores the staged tree | `test_old_paths_present_in_the_tree_are_never_aliased` fails (killed) |
| M3 | The alias loader does not replace the module | `test_missing_old_paths_import_the_new_modules` fails (killed) |
| M4 | `# src.web.reporter` added to `src/shared/run_context.py` | `test_src_and_scripts_never_use_the_helper_or_the_old_paths` fails (killed) |
| M5 | `FileWriter.public_row_payload` writes `jenis_pengguna` as `mutated` | Golden master fails at pair `clean` (killed) |
| M6 | `import src.web_automation.pages` added to `src/shared/customer_workflow.py` | `test_importing_application_model_does_not_eagerly_initialize_services` fails with `['src.web_automation', 'src.web_automation.pages']` (killed; RR10 S1) |
| M7 | `import src.business_workflow` added to `src/shared/customer_workflow.py` | Same case fails with `['src.business_workflow']` (killed; RR10 S1) |
| M8 | `old_path_aliases.install` inserts the finder first in `sys.meta_path` | Survived the 4 cases before RR10 N3; `test_the_alias_finder_runs_after_every_other_finder` now fails (killed) |

Every mutation was reverted; `git status` was clean afterwards. The PostgreSQL
test cluster was started detached once, waited out its recovery without a
restart, and was left running.

## Fix-up after review RR10

Review RR10 (Claude Opus 5.5) approved R10 with nits. Commits `70160bd` to
`b69860f` and the note commit after them fix S1, S2, N1, N2 and N3. No file
under `src/` changed, so the golden master was not rerun.

- **S1 · The import-cycle guard is retargeted, not retired.**
  `test_importing_application_model_does_not_eagerly_initialize_services`
  keeps its name and test ID: the customer-workflow model is still the
  application model, and the business workflow holds the services. In a fresh
  interpreter (the file's `run_python`) it imports `CustomerUpdateData` from
  `src.shared.customer_workflow` and asserts that no `src.web_automation` and
  no `src.business_workflow` module is loaded. Only the lazy-export lines about
  `src.application` are dropped. It passes; M6 and M7 are killed.
- **S2 · Plan bodies no longer link to removed files.** A link check compared
  every relative link in the tracked Markdown files with the trees at
  `2170ee1` and at the branch head, and listed targets that existed at
  `2170ee1` and are gone now. Before: 34 links in three plan bodies (22 in the
  structure plan, 10 in the database customer-selection plan, 2 in the
  modernization plan) and 104 in 13 older activity notes.
  - 30 links describe code that still exists. Each now points at the new file
    and at the line holding the same code the old anchor named at the commit
    that wrote the link. Two labels that carried a file and line,
    `reporter.py:963` and `report_syncer.py:55`, now name the new file and
    line.
  - 4 links name the old path as history and are now code spans: the old
    dashboard import (twice), the `Helpers` class and the database sync's
    reporter import, which no longer exists.
  - After the edit, the check finds 0 dead links outside activity notes and
    handoffs. The older activity notes stay as written.
  - Not changed: `[Lazy exports](../../src/application/__init__.py#L3)` in the
    structure plan's F134. The file exists, so the link is not dead, but the
    lazy exports it describes were removed in `acd557b`.
- **N1.** The `Helpers` deferral line in the Playwright test migration plan now
  says that R10 made the switch in `1e10695`. The Q&A line is the
  coordinator's.
- **N2.** The `aliases` fixture's teardown, now the helper `remove_aliases`,
  also deletes each old name from its parent package. The new case
  `test_removing_the_aliases_leaves_no_old_name_behind` failed first with
  `AssertionError: src.orchestration` (the attribute left on `src`) and passes
  after the fix; it also asserts `hasattr(src, "web")` is false.
- **N3.** The new case `test_the_alias_finder_runs_after_every_other_finder`
  asserts that after `install` the finder is `sys.meta_path[-1]` and every
  earlier finder keeps its place. M8 survived the four earlier cases and is
  killed by it.
- **The review's one hang** in `tests/contract/test_transaction_processor.py`
  did not come back: three runs of that file alone, each under a 15-minute
  limit, passed 75 tests in 6.7 s, 6.0 s and 6.9 s. No finding is recorded.

## Limitations

- The golden master ran in `golden` mode only. The crash, recovery and
  worker modes stage the same `entry.py` and so get the aliases, but they were
  not run here.
- The precheck wrappers and `normalized_operator_store.py` stay; see
  [Candidates kept](#candidates-kept).
- `src/application/` remains as a package holding only the user-session
  export. Moving that export is a structure change, not dead-code removal.
- Existing leak, not caused by R10: `tests/contract/test_user_sessions.py`
  calls `run_user_session_export` without an output folder, so each run leaves
  an empty `reports/sessions/<date>/<time>` folder in the working directory
  (and an empty `reports_phase6_contract` folder). R10 changed only one import
  line of that test. The folders under `reports/` were left in place; the
  empty `reports_phase6_contract` folder was removed.

## Progress

- 2026-12-08: inventory, 22 removal commits, docs, the alias helper for the
  archived scripts and the verification runs. Waits for owner review.
- 2026-12-09: fix-up after review RR10 (S1, S2, N1, N2, N3); the
  transaction-processor hang did not recur. Waits for the coordinator's merge.
