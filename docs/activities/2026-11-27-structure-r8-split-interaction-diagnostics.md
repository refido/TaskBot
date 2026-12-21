# Structure Phase R8 · Split the interaction diagnostics by job (seventh R8 iteration)

- **What is true now.** `src/web_automation/page_observation/interaction_diagnostics.py` (881 lines) is split by job into five modules. The sanitizers and the page scripts moved word for word to two modules, and the page probing and network recording to two mixins of `InteractionDiagnostics` ([F247](#f247--verified--code-moved-word-for-word-and-is-the-same-code-at-run-time)). Branch `structure/r8-split-interaction-diagnostics`, from `forge` at `0aa1992`. Waits for owner review.
- **Behavior.** Unchanged. The run-time comparison finds only the new home of the sanitizers (F247), and the golden master passes ([F249](#f249--verified--the-golden-master-passes)).
- **Tests.** 4 more tests fail, and 1 more passes while testing less, because their stand-in for `logger` on `interaction_diagnostics` no longer reaches the moved code (Structure Q32). With the stand-in also applied where the code lives now, all 21 tests of that file pass ([F248](#f248--verified--4-new-failures-and-1-weaker-pass-all-from-the-moved-logger-patch-target)).

| Module | Holds | Lines |
| --- | --- | --- |
| [`interaction_diagnostics.py`](../../src/web_automation/page_observation/interaction_diagnostics.py) | The settings flags, attaching diagnostics to a page, `InteractionDiagnostics`: start and stop, screenshots, pause, the failure log | 275 |
| [`interaction_page_probing.py`](../../src/web_automation/page_observation/interaction_page_probing.py) | `InteractionPageProbing`: the visible dialogs, buttons and radios, target locator matches, state polling | 308 |
| [`interaction_network_recording.py`](../../src/web_automation/page_observation/interaction_network_recording.py) | `InteractionNetworkRecording`: the request and response handlers, pending requests at cleanup, the recorded resource types | 193 |
| [`diagnostic_sanitizing.py`](../../src/web_automation/page_observation/diagnostic_sanitizing.py) | `sanitize_diagnostic_text`, `sanitize_diagnostic_message`, `sanitize_diagnostic_url` and their patterns | 87 |
| [`interaction_dom_scripts.py`](../../src/web_automation/page_observation/interaction_dom_scripts.py) | The three scripts run in the page, the probe timeout | 154 |

`interaction_diagnostics.py` still provides every name in its `__all__`, and the old path `src/infrastructure/interaction_diagnostics.py` (kept until R10) is still the same module object. No code outside `page_observation/` reads the 11 private names that moved.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..structure/r8-split-interaction-diagnostics
git diff --stat forge structure/r8-split-interaction-diagnostics -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the commits in [Rollback](#rollback) plus the docs commit, an empty diff, `258 files already formatted`, `All checks passed!`, `Success: no issues found in 255 source files` and `Summary: 0 issues in 0 files`. The verification folder is `structure-r8diag-6bd258c3` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` (`reference` = `forge` at `0aa1992`, `current` = `57ae624`).

## F247 · VERIFIED · Code moved word for word and is the same code at run time

**Evidence.**

- **Top-level moves** (`cd85cd1`, and the resource-types constant in `62321e3`): `moved definitions: 15 | text changed: []`. At run time, the 3 moved functions have equal bytecode, constants, names, nested code and annotations (`functions and methods compared: 3 | with any difference: []`). The old module still provides the 3 public sanitizers and `_NETWORK_RESOURCE_TYPES` as the same objects.
- **The mixins** (`62321e3`): `original methods: 21 | methods after split: 21 | methods whose text changed: []`, as `{'InteractionDiagnostics': 8, 'InteractionPageProbing': 4, 'InteractionNetworkRecording': 9}`.
- **`InteractionDiagnostics` against `forge`** (bytecode, sorted constants, names, nested code, globals and evaluated annotations of all 21 methods): `MRO after: ['InteractionDiagnostics', 'InteractionPageProbing', 'InteractionNetworkRecording', 'object']`, `old path is new module: True`. 9 methods differ, all in one field: the globals `sanitize_diagnostic_text`, `sanitize_diagnostic_message` and `sanitize_diagnostic_url` now resolve to `diagnostic_sanitizing`. With that module name normalised: `differing fields: {'globals'} | methods still different after normalising the sanitizer module: []`. The page scripts read through the globals are the same strings.

The new modules keep the original's `from __future__ import annotations` (Structure Q33). All four are on the strict list (`691b6c7`), like `interaction_diagnostics.py`. The mixin imports sit in the top import block of `interaction_diagnostics.py`; the mixin modules do not import it, so the import order of the other modules does not change.

## F248 · VERIFIED · 4 new failures and 1 weaker pass, all from the moved `logger` patch target

**Evidence.** `suite.ps1`; the focused selection is the test files that use the diagnostics, the browser session or the account runner, `test_dashboard_nib.py` and the import test:

| Stage | Focused | Full suite |
| --- | --- | --- |
| `reference` (`forge`) | `19 failed, 173 passed` | `51 failed, 1401 passed in 64.94s` |
| `current` (`57ae624`) | `23 failed, 169 passed` | `55 failed, 1397 passed in 64.18s` |

The 51 failures on `forge` are the same tests with the same messages as in the sixth iteration (snapshot folder and object addresses normalised), the earlier R8 decisions (Structure Q32). Full suite against `forge`: `new failures: 4 | now passing: 0 | message changed: 0`. The 4 are in `tests/unit/test_interaction_diagnostics.py`, whose `recording_logger` fixture replaces `logger` on the module. No other test replaces a name on it. The diagnostic plugin of the second iteration, on that file:

```text
mirror=0: 4 failed, 17 passed   affected tests: 5
mirror=1: 21 passed             affected tests: 5
mirror=0 failures not among the affected tests: []
```

| Test | Moved code that logs | Now |
| --- | --- | --- |
| `test_dom_state_logs_every_required_control_without_raw_secrets` | `debug_interaction_state` | fails |
| `test_target_logging_captures_count_node_identity_and_center_hit_test` | `debug_target_locator` | fails |
| `test_polling_observes_full_twenty_seconds_and_logs_only_transitions` | `poll_state_changes` | fails |
| `test_network_diagnostics_log_only_sanitized_metadata_and_timing` | `_record_request_event`, `_log_pending_requests` and a nested `record` | fails |
| `test_repeated_probe_failure_is_logged_once_per_unchanged_error` | `poll_state_changes` | passes, but no longer sees the moved code's log records |

The per-test list is `patch-reach-mirror1.jsonl` in the verification folder. The behavior these tests cover is proven through the mirror run and the run-time comparison (F247). The golden master runs with interaction debugging off, so it shows only that the split imports and runs.

## F249 · VERIFIED · The golden master passes

**Evidence.** `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases, the unchanged receipt and recovery lines (`DB failure then recovery: [quota, receipts, pending] [2, 0, 1] -> [3, 1, 0] ; second drain identical`). Logs (R5 script): `application.log` and console output equal in all 7 cases, all 1,549 JSON records equal, no module renames and no changed traceback frames. The first attempt stopped before any run with `NotADirectoryError`, because the new verification folder lacked the empty `checkout` folder the runs use as working directory; it was created and the whole comparison was run again.

## F250 · VERIFIED · Comments, docstring and links

`b0139e0` updates the docstring of `interaction_diagnostics.py`. `57ae624` corrects the comment above the mypy-only declarations in the three puzzle mixins of the sixth iteration: it still said "page object", the wording the fifth iteration had corrected in the other mixins (`e8406c6`). Comment lines only. No guide or README link points into the split module; `check_guide_links.ps1` printed `code links checked: 145, symbol not on its line: 0`.

## Rollback

Revert `57ae624` (puzzle comments), `b0139e0` (docstring), `691b6c7` (strict list), `62321e3` (the mixins) and `cd85cd1` (the top-level moves).

## Open items

- **Owner review.**
- **5 tests for the test plan (F248)**, in addition to the earlier R8 lists.
- **Last R8 iteration:** `transaction_processor.py`.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
