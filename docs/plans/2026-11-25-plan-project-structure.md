# Project structure plan · One folder per service, named for its job

- **Goal.** Make the project readable at a glance: one top-level folder per service, each named for its job. The services are web page automation, business workflow, puzzle solving, database, reporting and a future API. Behavior stays the same in every phase.
- **Why.** Today the folder names do not say what lives inside. `src/web/` holds the reporter and rate limiting, and the puzzle code is spread over three folders. Imports cross between layers in both directions ([F132](#f132--verified--folder-names-do-not-say-what-lives-inside)–[F134](#f134--verified--imports-cross-the-layers-in-both-directions)).
- **How.** Eleven small phases, R0 to R10. Each phase moves one service, keeps the old import path working, and passes the agreed checks and the golden master. Splitting big files and removing old paths are separate, later phases.
- **Status.** R0–R8 are approved and merged into `forge`, with strict typing for all of `web_automation` except the precheck observer (Structure Q31). R9 merged into `forge` (`1bd9fb6`), followed by its usage guide (`0781fbd`). Owner review is pending. R10 removed the old import paths on 2026-12-08 ([R10 activity doc](../activities/2026-12-08-structure-r10-cleanup.md)). [DEC-069](2026-11-23-decisions.md) approved the test mapping. The local cleanup of all 15 obsolete directories finished on 2026-12-12. The split of `process_single_nik` was approved by the owner on 2026-11-29. It merged into `forge` on 2026-11-27 (`dd05657`). Use focused existing tests and the golden master. Keep Ruff and mypy. [R9 evidence](../activities/2026-11-27-structure-r9-read-only-api.md) · [Follow-up plan](2026-11-27-plan-split-process-single-nik.md) · [Split evidence](../activities/2026-11-27-split-process-single-nik.md) · [Owner decisions](2026-11-26-plan-owner-questions-and-answers.md)
- **Related.** [Database plan](2026-11-25-plan-database-customer-selection.md) · [Modernization plan](2026-11-23-plan-modernization.md) · [Agent rules](../../AGENTS.md)

## Waiting on the owner

### Not finished

- **R0 · Agree on names and the map:** approved by the owner on 2026-11-26. [R0 activity doc](../activities/2026-11-26-structure-r0-glossary-and-code-map.md#f163--verified--the-owner-approved-phase-r0)
- **R1 · Add the safety rails:** approved by the owner on 2026-11-26 and merged into `forge`. [R1 activity doc](../activities/2026-11-26-structure-r1-safety-rails.md)
- **R2 · Move the shared helpers:** approved by the owner on 2026-11-26 (Structure Q21) and merged into `forge`. [R2 activity doc](../activities/2026-11-26-structure-r2-shared-helpers.md)
- **R3 · Make the puzzle service one folder:** approved by the owner on 2026-11-26 (Structure Q22) and merged into `forge`. [R3 activity doc](../activities/2026-11-26-structure-r3-puzzle-solving.md)
- **R4 · Make the database service independent:** done on 2026-11-26 on branch `structure/r4-database-service`, approved by the owner (Structure Q26) and merged into `forge`. [R4 activity doc](../activities/2026-11-26-structure-r4-database-service.md)
- **R5 · Make the report service one folder:** done on 2026-11-26 on branch `structure/r5-reporting-service`, stacked on R4. The owner approved R5 (Q28) after the [post-commit crash comparison](../activities/2026-11-26-owner-decisions-and-r5-crash-check.md#f204--verified--recovery-after-a-committed-sale-matches-on-r4-and-r5) passed on both revisions. Merged into `forge` with R4. [R5 activity doc](../activities/2026-11-26-structure-r5-reporting-service.md)
- **R6 · Make the web page automation one folder:** approved by the owner on 2026-11-26 and merged into `forge`. [R6 activity doc](../activities/2026-11-26-structure-r6-web-automation.md)
- **Strict typing for the rest of `web_automation`:** approved by the owner on 2026-11-27 with R7 and merged into `forge`. The precheck observer stays off the strict list until the test plan (Structure Q31). [Activity doc](../activities/2026-11-26-web-automation-strict-annotations.md)
- **R7 · Make the business workflow one folder:** approved by the owner on 2026-11-27 and merged into `forge`. [R7 activity doc](../activities/2026-11-27-structure-r7-business-workflow.md)
- **R8 · Split the largest modules:** all eight iterations (the dashboard page twice, the prechecks service, the reporter, the operator store, the puzzle solver, the interaction diagnostics and the transaction processor) approved on 2026-11-27 and merged into `forge`. [First](../activities/2026-11-27-structure-r8-split-dashboard-page.md) · [Second](../activities/2026-11-27-structure-r8-dashboard-by-job.md) · [Third](../activities/2026-11-27-structure-r8-split-prechecks.md) · [Fourth](../activities/2026-11-27-structure-r8-split-reporter.md) · [Fifth](../activities/2026-11-27-structure-r8-split-operator-store.md) · [Sixth](../activities/2026-11-27-structure-r8-split-puzzle-solver.md) · [Seventh](../activities/2026-11-27-structure-r8-split-interaction-diagnostics.md) · [Eighth](../activities/2026-11-27-structure-r8-split-transaction-processor.md)
- **R8 follow-up.** The split of `process_single_nik` was approved by the owner on 2026-11-29. It merged into `forge` on 2026-11-27 (`dd05657`). [Follow-up plan](2026-11-27-plan-split-process-single-nik.md) · [Split evidence](../activities/2026-11-27-split-process-single-nik.md)
- **R9 · Prepare the read-only API boundary:** merged into `forge` on 2026-11-27 (`1bd9fb6`) with its contract test (Structure Q36) and the removed debug print. The usage guide also merged into `forge` (`0781fbd`). Owner review is pending. The owner requested R10 on 2026-12-08 (DEC-069). [Usage guide](../guides/how-to-use-taskbot.md) · [R9 activity doc](../activities/2026-11-27-structure-r9-read-only-api.md)
- **R10 · Local cleanup completed on 2026-12-12.** All 15 obsolete directories under `src/` were removed after checking their contents (11 empty leaves and 4 empty parents). Zero targets remained. No files were deleted and `reports/` was untouched. [Verification](../activities/2026-12-12-audit-status-plan.md#cleanup-lokal-r10)
- **R10 · Remove old import paths:** done on 2026-12-08 on branch `refido/structure-r10-cleanup`, at the owner's request, which stands as the Q15 confirmation; Q5 found no caller outside the repository. Every old import path, the old quota recovery command and the unused code found are removed. The owner approved the test mapping in DEC-069. Merge `7ff7a25` brought R10 into `forge`. [R10 activity doc](../activities/2026-12-08-structure-r10-cleanup.md)
- **R11–R16 · Not built.** Proposed on 2026-12-17 and reviewed again on 2026-12-22. The review changes their scope and order. A recheck on 2026-12-24 reduces R14a to the deduplication step. Structure Q38 waits for the owner. [Revised R11–R16](#r11r16--revised-after-the-december-22-review)
- The earlier S1–S6 phases are replaced by R0–R10 ([mapping](#how-the-earlier-s1s6-phases-map-to-the-new-phases)).
- The Q13 test exception is in `AGENTS.md` and `CLAUDE.md` (`bfb6b9e`).

### Questions

Every question for this plan, with its suggested and owner answers, is in [Owner questions and answers](2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions). Structure Q1–Q36 have recorded answers. Structure Q38 replaces Q37 and is open. Q32 accepts test failures caused only by moved patch targets. Q31 keeps the precheck observer unchanged until the test plan. Q29 puts the shared result types in `src/shared/`; Q30 renames `Helpers` to `PuzzleImageCapture`. Q23 keeps browser-facing slider actions in `puzzle_solving`. Q28 records final acceptance of the reporting move. Q14 supersedes the earlier tool choice in Q8.

### Confirmations

Open and confirmed decisions are in [Owner questions and answers · Confirmations](2026-11-26-plan-owner-questions-and-answers.md#confirmations). The owner confirmed separate move and split phases and one branch, document and approval per phase.

## Questions and answers

Moved on 2026-11-26 to [Owner questions and answers](2026-11-26-plan-owner-questions-and-answers.md#project-structure-plan-questions), word for word. A question number in this plan, such as Q9, is the same number in that file.

## Proposed target layout

A path below becomes real only in its approved phase. The old path keeps working until Phase R10 ([F137](#f137--verified--old-import-paths-already-have-a-safety-test)).

```text
main.py                          Command-line entry point. Stays at the root, gets thinner.
src/
├── command_line/                Read settings, build the run, start it, print the run summary
├── business_workflow/           BUSINESS WORKFLOW SERVICE: what happens to each customer, and why
│   ├── operator_run/            Run one operator account from login to the last customer
│   ├── customer_transaction/    Prechecks, sale, outcome and skip decisions for one customer
│   ├── session_recovery/        Recover an expired shop session
│   ├── pacing/                  Skip and customer-update rate limits
│   └── service_interfaces.py    What the workflow needs from the other services (typing Protocols)
├── web_automation/              WEB PAGE AUTOMATION SERVICE: shop pages, dialogs and capture
│   ├── browser_session/         Start and stop Playwright, detect the login page
│   ├── pages/                   One module per shop page: login, dashboard, sales, sales check, customer update, consent
│   ├── dialogs/                 One module per pop-up: customer type, warnings, update required/confirm/success
│   ├── puzzle_capture/          Read the puzzle images and the slider from the page
│   └── page_observation/        Precheck observer and interaction diagnostics
├── puzzle_solving/              PUZZLE SOLVING SERVICE: image matching and browser-facing slider actions
│   ├── puzzle_solving_service.py  The one entry the business workflow calls
│   ├── image_matching/          Find where the piece fits (OpenCV/NumPy)
│   └── slider_movement/         Turn the match into a drag and check success
├── database/                    DATABASE SERVICE: PostgreSQL reads and writes
│   ├── operator_quota_store/    Operator tables, quota rules, monthly reset
│   └── quota_delivery/          Report-to-database sync, quota journal, receipts, recovery
├── reporting/                   REPORT SERVICE: what is written about a run
│   ├── transaction_report_coordinator.py  Today's reporter: stage, write files, queue database sync
│   ├── report_files/            CSV/JSONL writing and reading
│   └── run_summaries/           Analytics, classification, console summary, run metadata
├── api/                         API SERVICE (prepared, not served): read-only operations and response models
├── session_export/              The user-session export tool
└── shared/                      Settings, logging, privacy masking, path helpers, run context, customer number parser
```

### Which service may import which

The arrow means “may import”. Every service may import `shared`. No other import is allowed. Review imports against this table during each move (Q14).

| Service | May import | Must never import |
| --- | --- | --- |
| `command_line` | every service | — |
| `business_workflow` | `web_automation`, `puzzle_solving`, `database`, `reporting` (later only through `service_interfaces.py`) | `api`, `command_line` |
| `web_automation` | — | every other service. Today page objects import workflow models ([F134](#f134--verified--imports-cross-the-layers-in-both-directions)). Those models move to a neutral place first. |
| `puzzle_solving` | — | `web_automation` (its slider code interacts with the page directly, per Q23) |
| `database` | — | `reporting`. Today the database sync imports the reporter ([F134](#f134--verified--imports-cross-the-layers-in-both-directions)). |
| `reporting` | — | `database`, `web_automation` |
| `api` | `controllers` (never `controllers.run_execution`), `shared`; R9's `run_totals.py` reads report files | `web_automation`, `business_workflow`, `database` directly. An HTTP request never starts a sale (API Q1, [operator API plan](2026-11-28-plan-operator-api.md#layers-model-controller-api)). |
| `controllers` | `database`, `reporting`, `shared` | `api`, `web_automation`, `business_workflow`. The worker (`api_worker.py`, the `command_line` row) imports the sale code. |
| `session_export` | `web_automation` (it uses the login and dashboard pages; Q16) | `business_workflow`, `database`, `reporting`, `api` |

**Status 2026-12-22.** The code has 12 import lines that this table forbids. They came with later approved features, and the reason for the rule still holds: importing `src.api.http` loads no sale code, browser, OpenCV or `rekap_recovery`. Read the table with these exceptions until a phase changes them. [Import check](../activities/2026-12-22-plan-audit.md#aturan-import)

| Exception | Lines | Where | Why it is accepted |
| --- | --- | --- | --- |
| `api` → `database` | 8 | `db2_preview_routes.py`, `models.py`, `routes.py`, `run_diagnosis.py`, `run_evidence.py`, `run_summary.py` | Page limits, shared types, and read-only lookups of runs and settings |
| `api` → `reporting` | 1 | `run_summary.py` | Uses the shared classification of skip reasons |
| `controllers` → `business_workflow` | 3 | `rekap_recovery.py` | Settlement engine. The worker and the owner's command load it, the API does not |

### Where today’s modules go

| Today | Target service | Note |
| --- | --- | --- |
| `src/config.py`, `src/infrastructure/config/`, `src/logging_utils.py`, `src/privacy.py`, `src/path_utils.py`, `src/application/dto/run_context.py` and `nik_parser.py` (Q17) | `shared` | Moved first, because everything imports them. Done in R2 ([R2 doc](../activities/2026-11-26-structure-r2-shared-helpers.md)). |
| `src/infrastructure/browser/`, `src/web/pages/` (old paths), `src/web/session_state.py`, `src/infrastructure/interaction_diagnostics.py` | `web_automation` | `src/web/pages/` already re-exports the page objects. |
| `src/web/helpers.py` (`Helpers`) | `web_automation/puzzle_capture` | It saves puzzle images from the page. The class name `Helpers` gets an expressive name, such as `PuzzleImageCapture`. |
| `src/application/services/puzzle_service.py`, `src/vision/`, `src/pipelines/` | `puzzle_solving` | Three folders become one ([F133](#f133--verified--the-puzzle-code-lives-in-three-folders)). Done in R3 ([R3 doc](../activities/2026-11-26-structure-r3-puzzle-solving.md)). |
| `src/infrastructure/database/`, `scripts/db_management.py` (command stays) | `database` | The folder already reads clearly. The sync’s reporter import is removed first. Done in R4 ([R4 doc](../activities/2026-11-26-structure-r4-database-service.md)). |
| `src/web/reporter.py`, `src/infrastructure/reporting/` | `reporting` | Keep the order: stage → CSV → JSONL → queue database ([F124](#f124--verified--the-order-of-saving-a-result-matters)). Done in R5 ([R5 doc](../activities/2026-11-26-structure-r5-reporting-service.md)). |
| `src/orchestration/`, `src/application/services/` (rest), `src/application/use_cases/process_account.py`, `src/application/models/`, `src/web/rate_limiter.py` | `business_workflow` | Moved last, because it imports everything else. Done in R7 ([R7 doc](../activities/2026-11-27-structure-r7-business-workflow.md)); the models went to `shared` in R6 (Q29). |
| `src/application/use_cases/export_session.py`, `src/infrastructure/sessions/`, `user_sessions.py` (command stays) | `session_export` | A separate tool with its own command. |
| — | `api` | New, in Phase R9. |

## R11–R16 · Revised after the December 22 review

**Recheck 2026-12-24**, on `f69da58`. Still a proposal, and Structure Q38 has no owner answer.

| Phase | What changed since December 22 | Order now |
| --- | --- | --- |
| **R12** with **R11** | Nothing. `src/session_export` does not exist, and `inspect_env.py` still has no caller. The session export (P10) was built on the old paths, so "before P10" no longer applies | First, as one small package |
| **R13** | Its condition is met: the packages that change `api_worker.py` are merged. `_run_accounts` still imports `main` | Second |
| **R14a** | Mostly done by other work. Recovery is in `RecoveryLane`, and the maintenance jobs share one turn with a handler for each kind. Only deduplication is still inside `supervise()`, so a module for the whole turn would hide little | Only move deduplication, when that code is changed anyway |
| **R14b, R15, R16** | Nothing | Still dropped |

The table below is the review of December 22.

The [root review of 2026-12-17](../handoff/2026-12-17-handoff.md#6-review-root-rekomendasi-dan-usulan) proposed R11 to R16. This section is the result of a second review with the `codebase-design` vocabulary: a module is worth moving or adding when its interface becomes smaller or its callers gain leverage. Nothing here is approved, and no other plan has to wait for it: the packages that would profit can use the modules as they are. The last column is the cheapest order, not a condition. [Full review](../activities/2026-12-22-plan-audit.md#4-review-r11-sampai-r16-codebase-design) · [Structure Q38](2026-11-26-plan-owner-questions-and-answers.md#structure-q38--revised-scope-of-r11-to-r16)

| Phase | Scope now | Done when | Best moment |
| --- | --- | --- | --- |
| **R14a · Supervisor turn module** (new) | Take the loop body of `api_worker.supervise()` into one module that runs one turn over an ordered list of jobs. Recovery and deduplication are its first two adapters. No behavior change | The order, stop checks, messages and per-job failure rule are the same. New tests drive the module with fake jobs, and the three existing supervisor tests pass unchanged. Harness worker cases and the golden master pass | Before recovery stage 1a and before the shared job table (I1) |
| **R12 · Session export** | Move `export_session.py`, `export_service.py` and `xhr_tracker.py` to `src/session_export`. `user_sessions.py` keeps its command. Remove the empty `src/application` and `src/infrastructure` | No old import path is left. Each moved patch target still intercepts, proven by one mutation per target | Before parity P10 |
| **R11 · Root files** | Delete `inspect_env.py`. It opens the real `.env`, has no caller, and deleting it moves no complexity elsewhere. Agents never run it. The other root files stay | No reference is left in code or docs | With R12 |
| **R13 · Run composition module** | One module that prepares and runs the accounts of one run. `main.main()` and the worker's `_run_accounts` both call it. A file move to `src/command_line` alone would leave the interface as wide as it is | The worker no longer imports `main`. The golden master and every remapped patch pass | After the packages that change `api_worker.py` |
| **R14b · Launcher** | Dropped. `taskbot_serve.py` is already deep: standard library only, copied alone by its tests and found at the root by the GUI | — | — |
| **R15 · Region mapping file** | Dropped. One reader, and three harness copy lists that would have to change | — | — |
| **R16 · Console entry points** | Dropped unless [Packaging Q1](2026-11-26-plan-owner-questions-and-answers.md#packaging-q1--which-packaging-path) chooses a path that needs them. The recommended package starts scripts by absolute path | — | — |

**Limits for R13.** The external golden master copies `main.py`, `nik_region_mapping.json` and `src`. Many tests patch names on `main`, and two replace `sys.modules["main"]`. Map each of them before moving code.

## F123 · VERIFIED · The CLI already connects the pieces

In `_build_account_runner`, the CLI passes `browser_session_factory=BrowserSession`, `transaction_processor_factory=TransactionProcessor` and `report_syncer=DatabaseReportSyncer()`. The account runner receives these objects, and `run_account` passes that runner to `process_account`. This gives us a place to change an implementation without giving each caller its own setup code. [CLI wiring](../../main.py#L101) · [CLI delegation](../../main.py#L123) · [Runner](../../src/business_workflow/operator_run/account_runner.py#L41)

| If you want to know… | Open this first | What the source shows |
| --- | --- | --- |
| Where does the app find and use a page? | [Browser session](../../src/web_automation/browser_session/playwright_session.py#L32) and [dashboard page](../../src/web_automation/pages/dashboard_page.py#L70) | The browser has its own session class. The old web dashboard module already re-exports the page class. Old import (`src/web/pages/dashboard.py:1`) |
| Who gets processed, skipped or stopped? | [Customer loop](../../src/business_workflow/customer_transaction/transaction_processor.py#L188) and [precheck decisions](../../src/business_workflow/customer_transaction/transaction_prechecks.py#L182) | The loop takes the configured customers in order. A stock exception breaks the loop. Prechecks distinguish ready, expired session and refusal. |
| What does the puzzle stage return? What makes a sale count? | [Puzzle result](../../src/puzzle_solving/puzzle_solving_service.py#L20) and [sale outcome](../../src/shared/transaction_outcome.py#L23) | The puzzle result carries a solved flag and attempt counts. The sale check separately requires `self.status == "completed" and bool(self.evidence.strip())`. Someone changing reporting needs the second rule. |
| Where do quota and recovery live? | [Operator store](../../src/database/operator_quota_store/report_payload_records.py#L132), [DB sync](../../src/database/quota_delivery/report_syncer.py#L59) and [quota journal](../../src/database/quota_delivery/quota_journal.py#L75) | The store constructs a quota delta, the syncer manages report-row delivery, and the journal has a destination/operator context. The operator SQL already has its own module. [Quota arithmetic](../../src/database/operator_quota_store/_operator_sql.py#L143) |
| Who saves the customer result? | [Reporter](../../src/reporting/transaction_report_coordinator.py#L716) and [file writer](../../src/reporting/report_files/file_writer.py#L66) | The reporter stages quota delivery, calls the file writer and queues the DB sync. The writer appends CSV and then JSONL. Moving the reporter changes several callers even though its folder says “web”. |

Rechecked at `741166c`: the cited lines are unchanged, and no file under `src/` or `main.py` changed since `db5e95a` (see [How to check](#how-to-check)).

## F124 · VERIFIED · The order of saving a result matters

In the reporter, `self.file_writer.append_row(row)` precedes `self._queue_row_for_batch_sync(row)`. A named contract test covers persistence, sync and summary order. A separate test covers an unconfirmed sale and prevents retrying it. These are starting checks for any move near those boundaries. [Write and queue](../../src/reporting/transaction_report_coordinator.py#L716) · [Persistence contract](../../tests/contract/test_reporting_and_main.py#L65) · [Unconfirmed-sale contract](../../tests/contract/test_transaction_processor.py#L855)

## F132 · VERIFIED · Folder names do not say what lives inside

`src/web/` holds the 1,483-line reporter, the rate limiter, the login-page check and a puzzle-image class named `Helpers`. The pages in `src/web/pages/` are 3-line re-exports of `src/infrastructure/browser/page_objects/`. The customer loop lives in `src/orchestration/`, but the precheck and puzzle steps it calls live in `src/application/services/`. A reader looking for “the web part” or “the business part” has to open several folders.

```text
$ wc -l src/web/*.py src/web/pages/dashboard.py
   185 src/web/helpers.py        216 src/web/rate_limiter.py
  1483 src/web/reporter.py        35 src/web/session_state.py
     3 src/web/pages/dashboard.py
```

Old dashboard import (`src/web/pages/dashboard.py:1`) · `Helpers` class (`src/web/helpers.py:36`)

The biggest modules are the candidates for the later split phase (R8). Line counts are from `wc -l` at `741166c`: `dashboard_page.py` 2,154 · `reporter.py` 1,483 · `operator_store.py` 1,297 · `transaction_prechecks.py` 1,162 · `puzzle_solver.py` 897 · `interaction_diagnostics.py` 875 · `transaction_processor.py` 850.

## F133 · VERIFIED · The puzzle code lives in three folders

The puzzle step has its entry in `src/application/services/puzzle_service.py`, the image matching in `src/vision/` (`puzzle_solver.py` plus `src/vision/puzzle/`) and the slider drag in `src/pipelines/slider/`. The customer loop imports both the slider function and the solver class directly:

```python
# src/orchestration/transaction_processor.py:L31-L33
from src.pipelines.solve_slider import solve_slider_with_puzzle
from src.privacy import artifact_nik
from src.vision.puzzle_solver import PuzzleSolver
```

[Imports](../../src/business_workflow/customer_transaction/transaction_processor.py#L30) · [Slider calls the solver](../../src/puzzle_solving/slider_movement/solver.py#L130)

## F134 · VERIFIED · Imports cross the layers in both directions

The `infrastructure` folder should not depend on `application` or `web`, but it does:

```text
src/infrastructure/browser/page_objects/base_page.py:6:from src.web.session_state import SessionExpiredError, is_login_page
src/infrastructure/browser/page_objects/cek_penjualan_page.py:6:from src.application.models.transaction_outcome import TransactionOutcome
src/infrastructure/browser/page_objects/customer_update_page.py:7:from src.application.models.customer_workflow import (
src/infrastructure/database/report_syncer.py:17:from src.web.reporter import TransactionReporter
```

`src/application/__init__.py` loads its services lazily to avoid an import cycle with the page objects. Its comment says: “Importing an application model must not eagerly import services that depend on the page object currently importing that model.” Lazy exports (`src/application/__init__.py:3`, removed in R10) · Database sync imports the reporter (`src/infrastructure/database/report_syncer.py:17`)

This is why the phases move the shared outcome models to a neutral place *before* they move the services that use them. Import order has side effects here (agent rules §2), so a cycle is a stop condition.

## F135 · VERIFIED · Tests swap out names on the module that uses them

Tests replace functions with `monkeypatch.setattr(<module>, "<name>", …)`. No test uses a dotted string path. Counts, from the command in [How to check](#how-to-check):

```text
     31 monkeypatch.setattr(taskbot_main
     19 monkeypatch.setattr(transaction_processor
     19 monkeypatch.setattr(reporter
     10 monkeypatch.setattr(export
      8 monkeypatch.setattr(reporting
      6 monkeypatch.setattr(operator_store
```

If `transaction_processor.py` moves and the old path only re-exports it, `monkeypatch.setattr(old_module, …)` changes the old module, which the moved code no longer reads. The test then runs the real function instead of the stand-in. Depending on the test, it fails or, worse, passes without testing what it claims. Every move must therefore audit these swaps (question Q3).

## F136 · VERIFIED · JSON logs record the Python module name

The two JSON log sinks use `serialize=True` ([sinks](../../src/shared/logging_utils.py#L199)). Loguru 0.7.3 then writes the full record, including the module name, file, function and line. Command run in an isolated process with dotenv loading disabled:

```powershell
$env:PYTHON_DOTENV_DISABLED=1; uv run --locked python -c "import io, json; from loguru import logger; logger.remove(); b=io.StringIO(); logger.add(b, serialize=True, format='{message}'); logger.info('x'); r=json.loads(b.getvalue())['record']; print(sorted(r))"
```

```text
['elapsed', 'exception', 'extra', 'file', 'function', 'level', 'line', 'message', 'module', 'name', 'process', 'thread', 'time']
```

The text log format has no module field: `"{extra[timestamp_iso]} | {level:<8} | {extra[event]} | " …` ([format](../../src/shared/logging_utils.py#L167)). Moving a module therefore changes `application.jsonl` and `database/database_events.jsonl`, but not `application.log` (question Q4).

## F137 · VERIFIED · Old import paths already have a safety test

Earlier moves left re-export modules behind: `src/web/pages/*`, `src/orchestration/browser_session.py` and `src/pipelines/solve_slider.py`. A contract test runs in a fresh Python process and checks that each old name *is* the same object as the new one:

```python
# tests/contract/test_import_initialization.py:L105-L107
legacy = getattr(importlib.import_module("src.web.pages." + filename), name)
assert legacy is getattr(pages, name) is getattr(legacy_pages, name) is getattr(browser, name)
```

Every phase below extends this pattern. A new test is added for each old path, and the existing test stays as it is. Contract test (`tests/contract/test_import_initialization.py:91`, retired in R10; see the [R10 Test mapping](../activities/2026-12-08-structure-r10-cleanup.md#test-mapping))

## F138 · CONTRADICTED · The earlier “How to check” commands do not run

The previous revision of this plan used `uv run --locked rg …`. On this machine `rg` is not a program that `uv run` can start:

```text
$ uv run --locked rg --version
error: Failed to spawn: `rg`
  Caused by: program not found
```

The [How to check](#how-to-check) section now uses PowerShell `Select-String`, which ships with Windows.

## F139 · CONTRADICTED · The mypy strict list the rules describe does not exist

The agent rules (§5) say that the strict list is the `[[tool.mypy.overrides]]` block with the strict flags. `pyproject.toml` has one override, which only covers `psycopg2`:

```toml
# pyproject.toml:L31-L33
[[tool.mypy.overrides]]
module = ["psycopg2", "psycopg2.*"]
follow_untyped_imports = true
```

`Select-String -Path pyproject.toml -Pattern 'strict|disallow'` finds no match. New modules created by a move therefore have no strict list to join yet (question Q9).

## Phases, proof and rollback

Every phase follows the [per-move checklist](#per-move-checklist), runs on its own branch and ends with its own activity doc. A phase moves code. It never changes what the code does.

| Phase | Work and documentation | Done when | How to undo |
| --- | --- | --- | --- |
| **R0 · Agree on names and the map** | Answer Q1–Q4. Write a glossary of domain terms (customer number, `KUOTA`, page titles) in `shared/`’s README, plus a one-page “where to look” guide for *today’s* layout. Documentation only. | A new reader can find a button, a skip decision, a confirmed result, a database write and the final report file using only the guide. Every link opens the named symbol. | Edit the docs. |
| **R1 · Add the safety rails** | Review allowed imports and list existing violations (Q14). Keep Ruff and mypy. Create the empty mypy strict list (Q9). Apply the test rule from Q13 to the agent rules. Record the golden master at the starting revision. No file moves. | The agreed gate passes. Phase review records any forbidden imports. Golden master recorded twice, with the two runs identical. | Revert the test and the `pyproject.toml` commit. |
| **R2 · Move the shared helpers** | Move settings, logging, privacy and path helpers to `shared/`. Leave a re-export at each old path. | Gate and golden master pass. Old and new paths return the same object (new contract test). `application.log` is byte-identical. | Revert the move commit. |
| **R3 · Make the puzzle service one folder** | Move `vision/`, `pipelines/slider/` and `puzzle_service.py` into `puzzle_solving/`. Keep the current OpenCV code, flags and NumPy types exactly as they are. The workflow keeps calling the same functions. | Gate and golden master pass. Puzzle tests pass with the same results. Saved puzzle diagnostics have the same names and bytes. | Revert the move commit. |
| **R4 · Make the database service independent** | Move `infrastructure/database/` to `database/`. First remove the sync’s import of the reporter by passing the needed function in. That is a design change, so it gets its own commit and proof. | The database sync imports nothing from reporting. Database rows, receipts and recovery records match the golden master after success, failure and restart. | Revert each commit separately. |
| **R5 · Make the report service one folder** | Move `web/reporter.py` and `infrastructure/reporting/` to `reporting/`. Keep the order stage → CSV → JSONL → queue database ([F124](#f124--verified--the-order-of-saving-a-result-matters)). | Report bytes, database rows and receipts match. Interrupting between the two files, between files and database, and after a commit gives the same state as before. | Revert the move commit. |
| **R6 · Make the web page automation one folder** | Move the outcome models that page objects import to a neutral place (`src/shared/`, Structure Q29). Then move the browser session, pages, dialogs, puzzle capture and diagnostics to `web_automation/`. Keep slider interaction and success detection in `puzzle_solving/` (Q23). | `web_automation` imports no other service. Page and precheck tests pass. In the local dummy shop, the ready, skip and stop outcomes match the golden master. No new click, wait or retry. | Revert the move commits. Old paths keep working. |
| **R7 · Make the business workflow one folder** | Move the customer loop, prechecks, account runner, session recovery and rate limiting to `business_workflow/`. Add `service_interfaces.py` with typing Protocols that describe what the workflow uses from the other services. They are descriptions only, and no call changes. | Golden master covers ordinary sale, optional onboarding, skip, stock stop and unknown confirmation. The ordered outcomes, attempts and quota changes match. An uncertain result never causes a second sale attempt. | Revert the move commit. Never replay a sale to test rollback. |
| **R8 · Split the largest modules** | One module per iteration, starting with `dashboard_page.py` (F132). Split by job (for example one module per dashboard area), with no logic change. | Same as the phase that moved the module. Each new module has a docstring and joins the strict list. | Revert that one split. |
| **R9 · Prepare the read-only API boundary** | After Q7: one operation, “read a finished run’s totals”, as a plain Python function in `api/` with a typed response model. It reuses the existing report readers. No server and no new dependency. Document the fields, missing-run and partial-run behavior and the privacy rule. | Dummy examples match existing summary counts, handle missing and partial runs, and show only approved fields. CLI output and golden files are unchanged. | Delete `api/`. Nothing else uses it. |
| **R10 · Remove old import paths** | Only after Q5 and Q11: remove the re-export modules whose callers are all updated. One path per commit. | No caller left in the repo or in the list from Q5. Gate and golden master pass. | Restore the re-export module. |

**R0 result (2026-11-26).** The glossary and the guide live in `docs/guides/`, not in `shared/`’s README, because `src/shared/` is created only in R2 (owner choice). R2 adds `src/shared/README.md` with a link to the glossary. [R0 activity doc](../activities/2026-11-26-structure-r0-glossary-and-code-map.md)

**After this plan.** Serving the API over HTTP, a GUI and any command that starts or recovers a sale are separate features. Each needs its own plan, with access control, duplicate-request handling and dummy-shop safety tests.

### How the earlier S1–S6 phases map to the new phases

| Earlier phase | Now |
| --- | --- |
| S1 · Draw the map | R0 |
| S2 · Make the browser boundary clear | R6 |
| S3 · Name the sales and puzzle boundaries | R3 and R7 |
| S4 · Put the reporter where readers expect it | R5 |
| S5 · Prepare a read-only API boundary | R9 |
| S6 · Future API and GUI | After this plan |

### Per-move checklist

1. Before the move, run the gate and the golden master on the starting revision. If anything fails, stop and report it (agent rules §3).
2. Move with `git mv` in a commit that changes nothing else, so `git log --follow` keeps the history.
3. Leave a re-export module at the old path. Its docstring names the new path and Phase R10.
4. Update the imports in `src/` and in entry points. Update test imports only under the rule agreed in Q3.
5. List every `monkeypatch.setattr` on the moved module and confirm that each one now targets the module the code reads ([F135](#f135--verified--tests-swap-out-names-on-the-module-that-uses-them)).
6. Add a contract test that checks old path `is` new path ([F137](#f137--verified--old-import-paths-already-have-a-safety-test)).
7. Give every module a docstring that says what it is for and who calls it. Add new modules to the strict list.
8. Run the gate in order, then the golden master. Business reports and `application.log` must be byte-identical. JSON log changes are limited to what Q4 allows.
9. Write the phase doc: moved paths, test import changes, checks, golden-master result, remaining callers and rollback.

### Risks

| Risk | Evidence | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- | --- |
| A test silently stops replacing a function after a move. | F135 | High | High | Checklist step 5, and the rule from Q3. |
| An import cycle or a changed import order changes startup behavior. | F134 | Medium | High | Move neutral models first (R6), and add the fresh-process import test. Stop on any cycle. |
| JSON log records change module names. | F136 | Certain | Low | Owner rule from Q4. Byte-compare the text log. |
| An outside script or scheduled task uses an old path. | Q5 open | Unknown | Medium | Keep re-exports until R10. |
| A move and a logic change get mixed in one commit, so the golden master cannot show which one broke. | Agent rules §7 | Medium | High | One concern per commit. Splits happen only in R8. |
| A new layer of interfaces makes the code harder to read, not easier. | — | Medium | Medium | Protocols only in R7, only for calls that exist today, each with a docstring. |
| The API grows into a way to start sales without safety tests. | Q7 | Low | High | API stays read-only in this plan, and the allowed-imports table forbids `api` → `web_automation`. |

## How to check

Revision `741166c`, Python 3.14.2, loguru 0.7.3, Windows PowerShell 5.1. From the project root:

```powershell
git rev-parse --short HEAD
git log --oneline db5e95a..HEAD -- src main.py | Measure-Object -Line | Select-Object -ExpandProperty Lines
Select-String -Path main.py -Pattern 'browser_session_factory=BrowserSession|transaction_processor_factory=TransactionProcessor|report_syncer=DatabaseReportSyncer' | ForEach-Object { "$($_.LineNumber): $($_.Line.Trim())" }
Select-String -Path src/web/reporter.py -Pattern 'self.file_writer.append_row\(row\)|self._queue_row_for_batch_sync\(row\)' | ForEach-Object { "$($_.LineNumber): $($_.Line.Trim())" }
Get-ChildItem src/infrastructure -Recurse -Filter *.py | Select-String -Pattern '^from src\.(application|web)' | ForEach-Object { "$($_.Filename):$($_.LineNumber)" }
Get-ChildItem tests -Recurse -Filter *.py | Select-String -Pattern 'monkeypatch\.setattr\(\s*[a-z_]+' -AllMatches | ForEach-Object { $_.Matches.Value } | Group-Object | Sort-Object Count -Descending | Select-Object -First 6 | ForEach-Object { "$($_.Count) $($_.Name)" }
"strict matches: " + (Select-String -Path pyproject.toml -Pattern 'strict|disallow' | Measure-Object).Count
```

Output of the run for this plan:

```text
741166c
0
115: browser_session_factory=BrowserSession,
116: transaction_processor_factory=TransactionProcessor,
117: report_syncer=DatabaseReportSyncer(),
1139: self.file_writer.append_row(row)
1150: self._queue_row_for_batch_sync(row)
base_page.py:6
cek_penjualan_page.py:6
customer_update_page.py:7
report_syncer.py:17
31 monkeypatch.setattr(taskbot_main
19 monkeypatch.setattr(reporter
19 monkeypatch.setattr(transaction_processor
10 monkeypatch.setattr(export
8 monkeypatch.setattr(reporting
6 monkeypatch.setattr(target
strict matches: 0
```

The `0` on the second line means no file under `src/` or `main.py` changed since `db5e95a`, so the line links in F123–F124 still hold. Line counts in F132 and the imports in F133 came from `wc -l` and `grep` in Git Bash at the same revision. The gate and the golden master were **NOT RUN**: this task changes Markdown only, and no code moved.

## Open items

- Q13–Q14 gate Phase R1. Q15 gates Phase R10. Phase R0 has no open question.
- `ruff format --check .` already fails on two Python blocks in older Markdown docs, so gate step 1 fails for every commit until Modernization Q11 is answered ([F160](../activities/2026-11-26-structure-r0-glossary-and-code-map.md#f160--verified--ruff-format-already-fails-on-two-python-blocks-in-older-docs)). Resolved in R1 ([F164](../activities/2026-11-26-structure-r1-safety-rails.md#f164--verified--ruff-no-longer-checks-the-docs-folder)).
- Q16–Q18 came out of R1. All three were answered on 2026-11-26 and applied in R2.
- **UNVERIFIED:** whether any tool outside this checkout imports TaskBot modules (Q5). This can be checked by asking the owner and searching any scheduled tasks on the operator machine.
- Record the import-boundary review in R1 (Q14). Done: five forbidden import lines ([F167](../activities/2026-11-26-structure-r1-safety-rails.md#f167--verified--five-import-lines-cross-a-forbidden-boundary-today)).
