# Structure Phase R8 · Finish splitting the dashboard page by job (second R8 iteration)

- **What is true now.** The dashboard page object is split by job into one class and five mixins. `Dashboard` keeps the locators, stock and profile, the zero-stock pop-up, navigation and the helpers its mixins share (12 methods); customer entry, customer type and the customer-data prompts moved word for word to three new mixins ([F227](#f227--verified--the-second-split-moved-code-word-for-word-and-the-code-is-unchanged-at-run-time)). Branch `structure/r8-dashboard-by-job`, from `forge` at `f4326c2`. Waits for owner review.
- **Owner decision applied.** Structure Q32 (2026-11-27): tests may fail during the restructuring when the only cause is a test replacing a name on a module the code moved out of; the golden master and the other tests stay blocking ([F228](#f228--verified--the-owner-accepted-test-failures-caused-only-by-moved-patch-targets)).
- **Behavior.** Unchanged. Every `Dashboard` method has the same bytecode and resolves every global name to the same object as on `forge`, and the golden master passes ([F231](#f231--verified--the-golden-master-passes-and-logs-change-only-where-q4-q24-and-q25-allow)).
- **Tests.** 40 tests now fail and 32 more pass while testing less, all because their stand-in for `expect` or `log_print` on `dashboard_page` no longer reaches a moved method; with the stand-in also applied to the mixins, all 188 tests of those files pass ([F229](#f229--verified--72-tests-lost-a-stand-in-40-of-them-fail-and-the-cause-is-proven-for-all)). They are listed for the later test plan ([F230](#f230--partial--deferred-test-work-for-the-test-plan)).

| Module | Holds | Methods | Lines |
| --- | --- | --- | --- |
| [`dashboard_page.py`](../../src/web_automation/pages/dashboard_page.py) | `Dashboard`: locators, stock and profile, zero-stock pop-up, navigation, shared helpers | 12 | 636 |
| [`dashboard_customer_entry.py`](../../src/web_automation/pages/dashboard_customer_entry.py) | `DashboardCustomerEntry`: `catat_penjualan`, the waits for the sale form or a precheck pop-up | 6 | 298 |
| [`dashboard_customer_type.py`](../../src/web_automation/pages/dashboard_customer_type.py) | `DashboardCustomerType`: choosing the customer type (*Jenis Pelanggan*) | 17 | 364 |
| [`dashboard_customer_data_prompts.py`](../../src/web_automation/pages/dashboard_customer_data_prompts.py) | `DashboardCustomerDataPrompts`: *Perbarui Data Pelanggan* and the NIB reminder | 9 | 463 |
| [`dashboard_precheck_dialogs.py`](../../src/web_automation/pages/dashboard_precheck_dialogs.py) | `DashboardPrecheckDialogs` (first iteration) | 28 | 481 |
| [`dashboard_interaction_debug.py`](../../src/web_automation/pages/dashboard_interaction_debug.py) | `DashboardInteractionDebug` (first iteration) | 12 | 192 |
| [`dashboard_texts.py`](../../src/web_automation/pages/dashboard_texts.py) | shop texts and outcome types (first iteration) | — | 114 |

Most of `dashboard_page.py` is now its `__init__` (402 lines of locators, built in one method). Splitting it would change the order in which the locators are created, which is a logic change, not a split.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..structure/r8-dashboard-by-job
git diff --stat forge structure/r8-dashboard-by-job -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the commits in [Rollback](#rollback) plus the docs commit, an empty diff, `242 files already formatted`, `All checks passed!`, `Success: no issues found in 239 source files` and `Summary: 0 issues in 0 files`. `uv run --locked pytest` (isolated, see F229) reports the 40 known failures.

Verification folders under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`: `structure-r8dashboard2-d5ce7036` (`current` = the split, `ce2a3dc`) and `structure-r8dashboard2final-e180f829` (`current` = final code); both compare with `reference` = `forge` (`f4326c2`).

## F227 · VERIFIED · The second split moved code word for word, and the code is unchanged at run time

**Evidence.** Commit `ce2a3dc` (generalized split script, the same rules as the first iteration, [R8 F222](2026-11-27-structure-r8-split-dashboard-page.md#f222--verified--the-split-moved-code-word-for-word)). Against the original 84 methods on `forge` before R8:

```text
original methods: 84 | methods after split: 84
methods whose text changed: []
{'Dashboard': 12, 'DashboardPrecheckDialogs': 28, 'DashboardInteractionDebug': 12, 'DashboardCustomerEntry': 6, 'DashboardCustomerType': 17, 'DashboardCustomerDataPrompts': 9}
```

The run-time probe of [R8 F223](2026-11-27-structure-r8-split-dashboard-page.md#f223--verified--at-run-time-every-method-is-the-same-code-reading-the-same-objects), `forge` against the final code:

```text
MRO after:  ['Dashboard', 'DashboardCustomerEntry', 'DashboardCustomerType', 'DashboardCustomerDataPrompts', 'DashboardPrecheckDialogs', 'DashboardInteractionDebug', 'BasePage', 'object']
old path is new module: True
methods before: 89 | after: 89 | same names: True
methods with any difference: 0
```

The mixins call each other's methods (for example the customer type calls `_debug_pause` and `get_visible_precheck_modal`). Each declares, under `if TYPE_CHECKING:` in its class body, the locators it reads and the methods it calls from other classes, with signatures copied from their definitions; mypy prints `Success: no issues found in 239 source files` with all six modules on the strict list (`a06b39b`). `dashboard_page.py` lost only module-level names that the moved code alone used (for example `CustomerTypeModal`, `_NIB_CONTINUE_ATTEMPTS`); `expect` and `log_print` stay, because remaining methods use them, and no test reads or replaces the removed names there.

Superseded in part by [F236](2026-11-27-structure-r8-split-reporter.md#f236--verified--annotations-evaluate-as-in-the-original-modules-supersedes-part-of-f223-f227-and-f232): the probe did not compare evaluated annotations, which differed.

## F228 · VERIFIED · The owner accepted test failures caused only by moved patch targets

**Claim.** The temporary pytest exception (agent rules §5) lets a phase continue past a newly failing test only when the owner decision permits it and evidence explains the entire failure. The applicable decisions are "Modernization Q7 · How are tests handled while the code is restructured?" and "Structure Q13 · Stop running the existing tests, or only stop fixing and writing them?", plus the new "Structure Q32 · May the restructuring leave tests failing when their patch targets move?", in [`docs/plans/2026-11-26-plan-owner-questions-and-answers.md`](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions). The phase plan is [`docs/plans/2026-11-25-plan-project-structure.md`](../plans/2026-11-25-plan-project-structure.md#phases-proof-and-rollback), Phase R8.

The owner wrote on 2026-11-27 that failing current tests are acceptable when the restructuring gets better, because the tests will be reworked anyway. The agent proposed, and records here, the limits: only failures whose whole cause is a test's replacement of a module-level name not reaching moved code are accepted; each is listed for the test plan; behavior is still proven by the golden master (blocking), the run-time identity probe and all other tests; any other failure stops the phase.

## F229 · VERIFIED · 72 tests lost a stand-in, 40 of them fail, and the cause is proven for all

**Evidence.** `suite.ps1` in `structure-r8dashboard2-d5ce7036`:

| Stage | Focused (20 files) | Full suite |
| --- | --- | --- |
| `reference` (`forge`) | `889 passed in 40.77s` | `1452 passed in 53.91s` |
| `current` (`ce2a3dc`) | `40 failed, 849 passed in 39.29s` | `40 failed, 1412 passed in 53.82s` |
| final (`structure-r8dashboard2final-e180f829`, `419123c`) | — | `40 failed, 1412 passed in 51.95s`, the same 40 tests |

The same 40 tests fail in both runs: 19 in `tests/unit/test_customer_type_modal.py`, 19 in `tests/unit/test_dashboard_nib.py` and 2 in `tests/unit/test_page_objects.py`. 38 fail with `ValueError: Unsupported type: <class ...>` and 2 assert on that error: Playwright's real `expect` rejects the tests' fake locators, which the tests' stand-in `expect` accepted.

A diagnostic pytest plugin, loaded only for this check (`-p r8_patch_reach`, no test file changed), wraps each test's `monkeypatch` fixture. In record mode it notes when a test replaces `expect` or `log_print` on `dashboard_page` and a mixin function that reads that name runs; in mirror mode it also applies the replacement to the mixin modules. On the five files that replace these names:

```text
mirror=0: 40 failed, 148 passed
mirror=1: 188 passed
tests whose patch no longer reaches a moved method: 72
  of them failing: 40 | still passing: 32
failing tests not explained by lost reach: []
```

So the whole failure of each of the 40 is the stand-in not reaching the moved method, and the moved code works when it gets the same stand-in. The 32 that still pass now run the real function in the moved methods instead of their stand-in; their assertions do not depend on the replaced calls.

## F230 · PARTIAL · Deferred test work for the test plan

The later test plan has to update these 72 tests so their stand-ins reach the moved methods, for example by replacing `expect` and `log_print` on the module that defines the method under test, or by injecting them. Per file (failing / passing but no longer reaching):

| Test file | Failing | Passing, stand-in no longer reaches |
| --- | --- | --- |
| `tests/unit/test_customer_type_modal.py` | 19 | 3 |
| `tests/unit/test_dashboard_nib.py` | 19 | 9 |
| `tests/unit/test_page_objects.py` | 2 | 0 |
| `tests/unit/test_customer_data_close_wrapper.py` | 0 | 20 |

The moved methods involved: `catat_penjualan`, `select_jenis_pelanggan`, `select_jenis_pelanggan_if_needed`, `_customer_type_modal_component`, `_find_customer_type_choice`, `detect_perbarui_data_pelanggan_if_needed`, `detect_perbarui_data_nib_pelanggan_if_needed`, `attempt_continue_perbarui_data_nib_pelanggan`, `_dismiss_nib_tutup_with_confirmation` and `close_perbarui_data_pelanggan_if_needed`. The full per-test list is `patch-reach-mirror0.jsonl` in `structure-r8dashboard2-d5ce7036`. **PARTIAL** because the fix itself is deferred.

Until then, the behavior these tests covered is proven by the run-time identity probe (F227), by the mirror run (F229) and by the golden master, whose dummy-shop runs enter every customer through `catat_penjualan` and include a customer-update case (`updates`).

## F231 · VERIFIED · The golden master passes, and logs change only where Q4, Q24 and Q25 allow

**Evidence.** In `structure-r8dashboard2-d5ce7036` (`current` = `ce2a3dc`): `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, 5 minutes, `RAW PASS` for all 7 cases, the unchanged receipt and recovery lines, and fault injections 6 times at each of the three stages. In `structure-r8dashboard2final-e180f829` (final code, bytecode identical to `ce2a3dc`): the same `PASS` line, `RAW PASS` for all 7 cases and the same fault counts.

**Logs** (R5 script): `application.log` and console output equal in all 7 cases, all 1,549 JSON records equal. Only `log_print` caller fields changed (Q25):

```text
Q25 source_module src.web_automation.pages.dashboard_page -> src.web_automation.pages.dashboard_customer_entry: 120 records
Q25 source_module src.web_automation.pages.dashboard_page -> src.web_automation.pages.dashboard_customer_type: 12 records
Q25 source_module src.web_automation.pages.dashboard_page -> src.web_automation.pages.dashboard_customer_data_prompts: 15 records
Q25 source_module src.web_automation.pages.dashboard_page (line only): 33 records
```

**Guide links.** `419123c` traces each link into `dashboard_page.py` to the same line inside the same method in its new module; `check_guide_links.ps1` printed `code links checked: 145, symbol not on its line: 0`.

## Rollback

Revert `419123c` (guide links), `5361bb4` (docstring), `a06b39b` (strict list) and `ce2a3dc` (the split). Reverting the split also makes the 40 tests pass again.

## Open items

- **Owner review of this R8 iteration.**
- **72 tests for the test plan (F230).**
- **Next R8 iteration:** `transaction_prechecks.py`.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
