# Structure Phase R8 · Split the transaction reporter by job (fourth R8 iteration)

- **What is true now.** `src/reporting/transaction_report_coordinator.py` (1,492 lines) is split by job. `TransactionReporter` inherits three mixins and keeps the result recording, including the stage → CSV → JSONL → queue order, the run files and the metadata (40 methods). The read-only views, the specific skip reasons and the console summary moved word for word ([F235](#f235--verified--the-split-moved-code-word-for-word-and-is-the-same-code-at-run-time)). Branch `structure/r8-split-reporter`, from `forge` at `f7ba8a3`. Waits for owner review.
- **Found and fixed on the way.** A test that reads method signatures at run time showed that the R8 mixins (also those already merged) evaluated annotations differently from their original modules, and that five annotations added in R4, R6 and R7 could not be evaluated at all. Both are fixed ([F236](#f236--verified--annotations-evaluate-as-in-the-original-modules-supersedes-part-of-f223-f227-and-f232), [F237](#f237--verified--five-annotations-from-r4-r6-and-r7-evaluate-again-supersedes-part-of-f212-and-f217)).
- **Behavior.** Unchanged. The golden master passes, the 40 failing tests are exactly those of `forge` (Structure Q32), and one more test lost the reach of a stand-in while passing ([F238](#f238--verified--no-new-test-failure-one-test-lost-a-stand-in-while-passing)).

| Module | Holds | Methods | Lines |
| --- | --- | --- | --- |
| [`transaction_report_coordinator.py`](../../src/reporting/transaction_report_coordinator.py) | `TransactionReporter`: start, complete, skip, error, retries, workflow events, the files, the metadata and the database queue | 40 | 1,022 |
| [`transaction_report_queries.py`](../../src/reporting/transaction_report_queries.py) | `TransactionReportQueries`: the summary and the views by status, skip type, error, retries and workflow events | 23 | 247 |
| [`transaction_report_skips.py`](../../src/reporting/transaction_report_skips.py) | `TransactionReportSkips`: one method per skip reason | 9 | 235 |
| [`transaction_report_console.py`](../../src/reporting/transaction_report_console.py) | `TransactionReportConsole`: `print_summary` and its sections | 11 | 106 |

**What kept the coordinator large.** The golden-master harness replaces `now_iso` on this module (`entry.py`: `reporter.now_iso=lambda:fixed.isoformat()`) so that timestamps are fixed. A moved method would read the real clock, and the golden master, the blocking proof, would fail for a reason unrelated to behavior. So every method that reads `now_iso` stays, among them `write_files` and `_write_meta` and the result recording.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline forge..structure/r8-split-reporter
git diff --stat forge structure/r8-split-reporter -- tests uv.lock
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected: the commits in [Rollback](#rollback) plus the docs commit, an empty diff, `247 files already formatted`, `All checks passed!`, `Success: no issues found in 244 source files` and `Summary: 0 issues in 0 files`.

The verification folder is `structure-r8reporter2-defd9831` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification` (`reference` = `forge` `f7ba8a3`, `current` = `b3f0b5c`). `structure-r8reporter-2f5406ac` holds the first test run, before the annotation fix.

## F235 · VERIFIED · The split moved code word for word and is the same code at run time

**Evidence.** The split script of the earlier iterations, now also reading attribute types from annotated assignments (`self.rows: list[TransactionRow] = []`) and collecting attributes from every method (the paths come from `_setup_directories`):

```text
original methods: 83 | methods after split: 83
methods whose text changed: []
{'TransactionReporter': 40, 'TransactionReportQueries': 23, 'TransactionReportSkips': 9, 'TransactionReportConsole': 11}
```

The run-time probe (bytecode, constants, names, nested code, global-name resolution and, since F236, evaluated annotations), `forge` against the split: `methods with any difference: 0`. Ruff's safe fix removed from the coordinator only names that the moved code alone used (the console-summary print functions, `row_queries`, `NIKValidationError` and the skip-type constants). `asdict`, `log_print`, `logger`, `now_iso`, `meta_payload`, `MetricsCalculator`, `TransactionRow` and `BatchSyncCallback`, which tests and the harness read or replace on this module, stay; a scan of the tests' `reporting.` and `reporter_module.` accesses found no reader of a removed name.

## F236 · VERIFIED · Annotations evaluate as in the original modules (supersedes part of F223, F227 and F232)

**Claim.** The first test run of this split failed `tests/unit/test_reporter_row_queries.py::test_reporter_public_signature[get_nik_parsing_failure_report]`, which calls `inspect.signature` on a reporter method:

```text
>   def get_nik_parsing_failure_report(self) -> dict[str, Any]:
E   NameError: name 'Any' is not defined
```

The mixins imported names used only in annotations under `if TYPE_CHECKING:`. In a module without `from __future__ import annotations`, Python 3.14 evaluates annotations when code reads them, so the name must exist at run time. The original modules imported those names normally. The earlier run-time probe compared bytecode and globals but not annotations, and a search for annotation readers had missed `from inspect import signature`.

**Evidence.** The probe now also evaluates every method's annotations. Before the fix, against the pre-R8 code (`7c80fb4`): 27 `Dashboard` methods (`ERROR NameError: name 'Locator' is not defined` and similar), every moved prechecks method (the original module has postponed annotations, so its annotations were strings like `'str'`, while the mixins produced `<class 'str'>`), and 17 reporter methods. Commit `75660e1` makes each mixin follow its original: the prechecks mixins get `from __future__ import annotations`; the dashboard and reporter mixins import the annotation names at run time, from the same source as the original. After the fix, against `7c80fb4`:

```text
== Dashboard: methods with any difference: 0
== TransactionPrechecksService: methods with any difference: 1   (TransactionBlockerOutcome's new home, F232)
== TransactionReporter: methods with any difference: 0
```

## F237 · VERIFIED · Five annotations from R4, R6 and R7 evaluate again (supersedes part of F212 and F217)

**Claim.** A scan that imports every module under `src` and evaluates the annotations of every function and method found eight that fail; before R6 (`d9aed99`) there were four. Five were added by this restructuring: `sales_page.Penjualan._read_customer_information_value` (`Locator`), `CustomerTypeModal.__init__` (`LocatorAssertions`), `process_account` (`_AccountRun`) and `TransactionProcessor._log_transaction_stage` (`Any`) from the R6 and R7 annotations, and `QuotaDeliveryReport.configure_quota_journal` (`Callable`) from R4. F212 and F217 said that annotations change nothing at run time because no code reads them; that was true of the application code, but tests do read signatures (F236).

**Evidence.** Commit `0d7f8a7` imports those names at run time from packages the modules already import, and defines `_AccountRun` at run time. The scan then lists only the three functions in `src/shared/logging_utils.py` that annotate with loguru's `Record`, which exists only for type checkers; the original code before the restructuring (`5c38ca4`, `src/logging_utils.py`) already had them, so they are pre-existing and left as they are.

This conflicts with the letter of the agent rule "type-only imports go under `if TYPE_CHECKING:`" (§5): in a module without postponed annotations, a name used in a function annotation is read at run time whenever code inspects the signature. Structure Q33 asks the owner to confirm the approach.

## F238 · VERIFIED · No new test failure; one test lost a stand-in while passing

**Evidence.** `suite.ps1` in `structure-r8reporter2-defd9831`; the focused selection is the 15 test files that use the reporter or the report modules:

| Stage | Focused | Full suite |
| --- | --- | --- |
| `reference` (`forge`) | `2 failed, 783 passed in 38.09s` | `40 failed, 1412 passed in 54.38s` |
| `current` (`b3f0b5c`) | `2 failed, 783 passed in 38.40s` | `40 failed, 1412 passed in 53.65s` |

`same failing tests as forge: True | same messages: True | count 40`: all are the second iteration's (Structure Q32). The diagnostic plugin of the second iteration, run on the three files that replace `log_print`, `logger`, `asdict` or `now_iso` on the reporter, found one affected test: `tests/contract/test_reporter_aggregation.py::test_event_indexing_is_incremental` replaces `asdict` and runs the moved `get_retry_report`; it passes with and without mirroring, so its assertions do not depend on that call. It joins the test-plan list of [R8 second iteration F230](2026-11-27-structure-r8-dashboard-by-job.md#f230--partial--deferred-test-work-for-the-test-plan). (The plugin run needs its own `--basetemp`; without it, pytest's default temporary folder was not writable and 93 tests errored at setup.)

## F239 · VERIFIED · The golden master passes, and logs change only where Q4, Q24 and Q25 allow

**Evidence.** `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases, the unchanged receipt and recovery lines, fault injections 6 times at each stage. Logs (R5 script): `application.log` equal in all 7 cases, all 1,549 JSON records equal, console output equal in 6 and in the 7th equal except frame paths and lines. The allowed changes: `log_print` caller fields (Q25), for example `transaction_report_coordinator -> transaction_report_console: 42 records`, plus line shifts in the modules whose imports the annotation fixes changed; traceback frame lines (Q24) in the coordinator, `report_syncer.py`, `process_account.py` and the customer loop.

**Docs.** `30eac2c` updates the coordinator's docstring; `b3f0b5c` retargets the guide and README links (`check_guide_links.ps1`: 145 code links, 0 off their line). The three new modules are on the strict list (`f82f5c6`).

## Rollback

Revert `b3f0b5c` (links), `30eac2c` (docstring), `f82f5c6` (strict list), `0d7f8a7` (R4, R6, R7 annotations), `75660e1` (mixin annotations) and `ef4d4c4` (the split). `75660e1` also corrects the merged iterations; revert it only together with them.

## Open items

- **Owner review of the reporter split.** The owner approved the annotation import approach on November 27 and revised the agent rules (`18ee5a5`). [Structure Q33](../plans/2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions)
- **One more test for the test plan (F238).**
- **Next R8 iterations:** `operator_store.py`, `puzzle_solver.py`, `interaction_diagnostics.py` and `transaction_processor.py`.

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
