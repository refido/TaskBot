# Structure Phase R9 · The read-only API boundary: a run's totals

- **What is true now.** [`src/api/`](../../src/api/__init__.py) holds the first read-only API operation, [`read_run_totals(run_id)`](../../src/api/run_totals.py#L84). It is a plain Python function with a typed response model (`RunTotals`, `OperatorTotals`), with no server and no new dependency. It returns a run's status, times and per-operator completed, skipped and failed counts, and never customer numbers ([F256](#f256--verified--the-function-and-its-response-model)). Nothing calls it yet. Its contract test, approved in Structure Q36, passes ([F260](#f260--verified--the-contract-test-structure-q36)). Branch `structure/r9-read-only-api`, stacked on the follow-up plan branch `docs/plan-split-process-single-nik` (`90c0ead`), from `forge` at `1d41413`. Waits for owner review.
- **Behavior.** Adding the API changed nothing: the CLI output, golden files and logs are equal, and no test changed result ([F259](#f259--verified--adding-the-api-changed-no-output-and-no-test)). The one intended change is the removed debug print: the console no longer prints `[DEBUG] key=…` lines ([F261](#f261--verified--the-leftover-debug-print-is-removed)).
- **Correct numbers.** On all 14 golden-master runs (dummy shop, synthetic customers) the API reports what the console's RUN SUMMARY printed. On a synthetic run with errors, failed puzzles and two skip kinds, it reports what the console code computes ([F257](#f257--verified--the-numbers-equal-the-consoles-run-summary)).
- **Owner decisions applied (2026-11-27).** Structure Q36: the fields are approved and the contract test is added. The owner also asked to remove the remaining debug prints, and to write a usage guide before R10.

## How to check

From the project root, in Windows PowerShell 5.1:

```powershell
git log --oneline docs/plan-split-process-single-nik..structure/r9-read-only-api
git diff --stat docs/plan-split-process-single-nik structure/r9-read-only-api
uv run --locked ruff format --check .
uv run --locked ruff check .
uv run --locked mypy .
npm run --silent lint:md
```

Expected:

- **Commits:** those in [Rollback](#rollback), plus the docs commits.
- **Diff:** only `src/api/`, `tests/contract/test_api_run_totals.py`, `main.py`, `pyproject.toml` and docs.
- **Checks:** `263 files already formatted`, `All checks passed!`, `Success: no issues found in 260 source files` and `Summary: 0 issues in 0 files`.

**Verification folder.** It is `structure-r9api-b11b060d` under `%LOCALAPPDATA%\TaskBot\phase1-pg18\verification`, with `reference` = `forge` at `1d41413`. The checks ran in two stages:

- **The API alone.** Files prefixed `r9a-` and the snapshot `current-a11d6ef`. That snapshot was exported before the branch was stacked on the plan branch; `git diff a11d6ef bb8aca4 -- src pyproject.toml` is empty, so it holds the branch's code.
- **With the debug print removed and the contract test added.** The unprefixed files. The golden master ran on `aef7218` and the test runs on `97bcc0c`; `git diff aef7218 97bcc0c -- src main.py` is empty.

The two check scripts, `r9_api_examples.py` and `r9_api_vs_cli.py`, run with a snapshot as working directory:

```powershell
python -I r9_api_examples.py . <verification folder> <verification folder>\api-scratch
python -I r9_api_vs_cli.py <verification folder>\api-scratch-cli
```

## F256 · VERIFIED · The function and its response model

**Claim.** The plan expected the API to reuse "the existing report readers". No such reader exists in `reporting`: the CLI reads each operator's `summary.json` itself, in `main.py` (`_write_run_meta` and `_print_run_summary`). `read_run_totals` therefore reads the files itself. It applies the console's rule: an operator's counts come from the account outcome in `run_meta.json`, else from its `summary.json`; `skipped` adds every `skipped_*` count, and `failed` adds `error` and `failed_puzzle_solve`.

| Field | Meaning |
| --- | --- |
| `run_id`, `status`, `started_at`, `ended_at`, `finished` | From `run_meta.json`; `finished` is false while the status is `running` |
| `completed`, `skipped`, `failed` | Sums over the operators |
| `operators[].operator_id` | The label, such as `operator_01`, never an email |
| `operators[].status`, `requested`, `processed`, `remaining` | From the account outcome; `None` when the run has none |
| `operators[].completed`, `skipped`, `failed` | By the console's rule above |
| `operators[].results_found` | False when neither an account outcome nor a readable `summary.json` exists |

**Evidence.**

- **The documented contract.** The module docstring documents the fields, the privacy rule, and missing and partial runs, where a maintainer reads it.
- **Missing, invalid and partial runs.** `r9_api_examples.py` checks them on synthetic copies:

  ```text
  missing run: RunNotFoundError | invalid ids: ValueError (5 cases)
  running run, one operator without results: ('running', False, 1, True, False)
  unreadable summary.json: no results without an account outcome; counts from the account outcome with one
  unreadable or foreign run_meta.json: RunNotReadableError (3 cases)
  ```

  The run id must match `YYYYMMDD_HHMMSS_xxxx` before any path is built, so an id such as `../…` cannot leave the reports folder.
- **The import rule.** `src/api/run_totals.py` imports only the standard library (`collections.abc`, `dataclasses`, `json`, `pathlib`, `re`, `typing`). That is within the table: `api` may import `reporting`, the read side of `database` and `shared`, and never `web_automation` or `business_workflow`. No application module outside `src/api/` imports it; only its contract test does.
- **Strict typing.** `src.api` and `src.api.run_totals` are on the strict list (`bb8aca4`).

## F257 · VERIFIED · The numbers equal the console's RUN SUMMARY

**Evidence.** `r9_api_examples.py` on the 14 runs of this folder's first golden master (7 cases × 2 revisions, `r9a-pass-*`), the same 14 lines as on the eighth R8 iteration's runs:

```text
… clean     current   status=completed             completed=1 skipped=0 failed=0 | from console line
… permanent current   status=failed                completed=1 skipped=0 failed=0 | from account outcome (no console line)
… updates   current   status=completed_with_errors completed=5 skipped=1 failed=0 | from console line
… db_always current   status=failed                completed=1 skipped=0 failed=0 | from console line
golden runs checked: 14 | files unchanged: True (164 files)
```

The `permanent` runs stop before the console prints its summary; there the API equals the account outcome under the console's rule. No golden run has a failed customer or two skip kinds. So `r9_api_vs_cli.py` writes a synthetic run, calls the console's own `main._print_run_summary` on it, and compares:

```text
operator_01 CLI: ('3', '3', '3', 'completed_with_errors', '2') | API: ('3', '3', '3', 'completed_with_errors', '2') | equal: True
operator_02 CLI: ('4', '3', '1', 'unknown', 'unknown') | API: ('4', '3', '1', 'unknown', 'unknown') | equal: True
operator_03 CLI: ('0', '0', '0', 'unknown', 'unknown') | API: ('0', '0', '0', 'unknown', 'unknown') | equal: True | results_found: False
```

## F258 · VERIFIED · The response holds no customer number and the function writes nothing

**Evidence.** For each of the 14 runs, `r9_api_examples.py` collects every 16-digit number in the run's files and file names (1 to 8 per run). It then serializes the response and checks two things. The response has exactly the fields of the [F256](#f256--verified--the-function-and-its-response-model) table. It contains none of those numbers and no 16-digit number at all (`customer numbers in run: 8, in response: 0`). The SHA-256 of all 164 files of the 14 runs is the same before and after (`files unchanged: True`). The function has no logging call, so reading a run adds nothing to any log.

## F259 · VERIFIED · Adding the API changed no output and no test

**Evidence** (first stage, the API alone):

- **Golden master.** `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures`, `RAW PASS` for all 7 cases and the unchanged receipt and recovery lines.
- **Logs (R5 script).** `application.log` and console output are equal in all 7 cases, and all 1,549 JSON records are equal, with no allowed change needed.
- **Full suite.** `55 failed, 1397 passed` on `forge` and on the branch: `same failing tests: True`, `new failures: [] | now passing: [] | message changed: []`. In one of the 55, pytest lists the items of a set in another order.
- **Links.** `check_guide_links.ps1`: `code links checked: 146, symbol not on its line: 0`, including the new row for `src/api/`.

## F260 · VERIFIED · The contract test (Structure Q36)

[`tests/contract/test_api_run_totals.py`](../../tests/contract/test_api_run_totals.py) turns the two check scripts into 15 tests on synthetic run folders, with dummy operator labels and made-up 16-digit numbers. The tests cover:

- the console comparison through `main._print_run_summary`, including its `RUN SUMMARY` header;
- status and times;
- a running run;
- an unreadable `summary.json`;
- a missing run;
- 5 invalid ids;
- 3 unreadable or foreign `run_meta.json` files;
- the approved fields with no customer numbers;
- that no file changes.

**Evidence.** `suite.ps1` on `97bcc0c`: `44 passed` for the new file with `test_reporting_and_main.py`. Full suite: `55 failed, 1412 passed`, against `forge`: `tests: 1452 -> 1467 | failing: 55 -> 55`, `same failing tests: True | same messages: True`, and `API contract tests: 15 | failed: 0 | skipped: 0`.

The first version of one test failed (`aef7218`) because it did not expect the console's `RUN SUMMARY` header line; `97bcc0c` makes the test expect it. The API itself did not change.

## F261 · VERIFIED · The leftover debug print is removed

**Claim.** The owner asked to remove the remaining debug prints. The code has one: `_print_run_summary` in `main.py` printed `[DEBUG] key=… count=… type(count)=…` for every skip count. That line came in with `e0b0178`. `61a27ae` removes the three lines.

The search covered `src`, `main.py`, `user_sessions.py`, `nik_parser.py` and `scripts`, for `[DEBUG]`, `breakpoint()`, `pdb` and bare `print(`. Other prints were found and kept on purpose: the tools' own output in `recover_quota.py` and `scripts/db_management.py`, and a `log_print(..., level="DEBUG")` log call in `dashboard_page.py`. No test refers to the removed line.

**Evidence.** Second-stage golden master on `aef7218`: `PASS 7 pairs, 56 business file comparisons, both operator tables and diagnostic signatures` and `RAW PASS` for all 7 cases. The R5 log script:

```text
text logs equal: 7 | JSON records: 1549 | console logs equal: 5
CONSOLE updates line 462 | [DEBUG] key='skipped_need updated customer data' count=1 type(count)=<class 'int'> | <end>
Q25 source_module main (line only): 6 records
Q24 frame \main.py -> same file, other line: 1
```

- **`updates`.** The only case with a skipped customer printed one debug line before the change. With that line left out, its console output is equal (`debug lines in reference: 1 | in current: 0 | equal once removed: True`).
- **`permanent`.** Its console traceback differs only in the snapshot folder of each frame path and in the line of `main.py` (323 → 320), as Structure Q24 allows.
- **The 6 Q25 records.** These log calls in `main.py` sit three lines higher.
- **Links.** The same shift moved `main()` from line 290 to 287; `bdc3275` retargets the three guide links (`check_guide_links.ps1`: `code links checked: 146, symbol not on its line: 0`).

## Rollback

- **The API:** revert `97bcc0c` and `aef7218` (the test), `3a7e46c` (guide), `bb8aca4` (strict list) and `6327470` (the package), which deletes `src/api/`. Nothing else uses the package.
- **The debug print:** revert `bdc3275` (links) and `61a27ae`, independently of the API.

## Open items

- **One definition of the totals.** The console (`main.py`) and the API now both apply the counting rule; F257 and the contract test show they agree. Recommendation: when the CLI is next changed, let `_print_run_summary` use `read_run_totals`. The command line may import every service.
- **Usage guide.** Written on branch `docs/usage-guide-after-r9`, stacked on this branch: [How to use TaskBot](../guides/how-to-use-taskbot.md).
- **R10** (remove the old import paths) waits for the owner and for seven normal daily runs on the restructured code (Structure Q15).

Python 3.14.2, PostgreSQL 18.4, Ruff 0.17.6, mypy 2.4.1, markdownlint-cli2 0.24.2.
