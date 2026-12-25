# TaskBot wiki

The long-form reference for TaskBot. Start with the [README](README.md) for install and first use. GitHub's wiki is enabled for this repository, but this file remains the maintained wiki.

- [Documentation map](#documentation-map)
- [Features](#features)
- [Customer workflow overview](#customer-workflow-overview) and the [workflow catalogue](#complete-workflow-catalogue)
- [Customer data derived from the customer number](#customer-data-derived-from-the-customer-number)
- [Configuration](#configuration): [browser and privacy](#browser-and-privacy-modes), [logging](#logging), [PostgreSQL](#postgresql)
- [Reports](#reports) and [account and run status](#account-and-run-status)
- [Architecture](#architecture) and [tests](#tests)
- [Data safety](#data-safety)

## Documentation map

Every Markdown document in the repository, grouped by what you want to do.

### Use TaskBot

| Document | Read it for |
| --- | --- |
| [How to use TaskBot](docs/guides/how-to-use-taskbot.md) | Daily CLI use, Rekap capture and shadow check, quota journal, customer statuses and the read-only API in 5W1H. |
| [Operator API guide](docs/guides/operator-api-guide.md) | One-time API setup, starting the API and worker, safe checks, the first run, run diagnosis, worker status and daily evidence. |
| [Operator API usage](docs/guides/operator-api-usage-5w1h.md) | A short who/what/where/when/why/how of the operator API. |
| [Terminal API client](docs/guides/taskbot-api-cli.md) | Every `scripts.taskbot_api` command, its API operation and exit codes. |
| [Desktop user guide](docs/guides/gui-user-guide.md) | Every GUI page: connect, backend, dashboard, operators, batches, runs, search, recovery, deduplication. |
| [GUI first run](docs/guides/gui-first-run.md) | The **Setup** checklist for a new installation. |
| [DB2 and DB6 operator guide](docs/guides/db2-db6-operator-guide.md) | Preparing manual lists and comparing the database queue with a run. |
| [Glossary](docs/guides/glossary.md) | Shop, database and TaskBot terms. |
| [API reference (OpenAPI)](docs/api/openapi.json) | The machine-readable API contract; [all switches on](docs/api/openapi-all-switches.json). A running backend also serves it at `/v1/docs`. |

### Build and change TaskBot

| Document | Read it for |
| --- | --- |
| [Where to look in today's code](docs/guides/where-to-look.md) | Which folder and module owns each job. |
| [GUI developer README](gui/README.md) | Building, testing, fixtures, packaging and rehearsing the Rust desktop client. |
| [Portable GUI README](gui/package/PORTABLE-README.md) | The README shipped inside the portable ZIP. |
| [Backend package instructions](scripts/backend_package/INSTRUCTIONS.md) · [how it was tested](docs/activities/2026-12-25-packaged-backend-pilot.md) | Installing, updating and going back with the offline pilot package of the backend. |
| [Memory, run times, start times and Narrator](docs/activities/2026-12-25-deployment-measurements.md) | What the backend and the GUI need on this PC, and how to measure it again. |
| [Database SQL](db_query/README.md) | Each migration, query and maintenance script, and what may be published. |
| [Product](PRODUCT.md) and [design system](DESIGN.md) | Who the GUI is for and its visual rules. |
| [AGENTS.md](AGENTS.md) | Rules for automated contributors (safety, Git, verification). |
| [Agent housekeeping](docs/guides/agent-housekeeping.md) | Cleaning tool caches and build output, and keeping private files out of checkpoints. |
| [Issue tracker](docs/agents/issue-tracker.md), [triage labels](docs/agents/triage-labels.md), [domain docs](docs/agents/domain.md) | How issues, labels and the domain vocabulary are kept. |

### Plans, decisions and history

| Document | Read it for |
| --- | --- |
| [Decisions](docs/plans/2026-11-23-decisions.md) | Numbered, append-only DEC-nnn decisions. |
| [Findings](docs/plans/2026-11-23-findings.md) | The F-number index of findings. |
| [Owner questions and answers](docs/plans/2026-11-26-plan-owner-questions-and-answers.md) | Every question a plan waits on, and its answer. |
| [Accepted risks](docs/plans/2026-12-12-accepted-risks.md) | Risks accepted on purpose. |
| [Modernization plan](docs/plans/2026-11-23-plan-modernization.md) | The phased rewrite and its acceptance gates. |
| [Project structure](docs/plans/2026-11-25-plan-project-structure.md) · [single-customer step split](docs/plans/2026-11-27-plan-split-process-single-nik.md) | Folder layout and the transaction-step split. |
| [Database customer selection](docs/plans/2026-11-25-plan-database-customer-selection.md) · [status mapping](docs/plans/2026-12-16-plan-status-mapping.md) | Who goes next in the queue, and how shop answers become statuses. |
| [Operator API](docs/plans/2026-11-28-plan-operator-api.md) · [packaged backend](docs/plans/2026-12-05-plan-packaged-backend.md) · [lifecycle](docs/plans/2026-12-12-plan-lifecycle.md) | The API, its packaging and process lifecycle. |
| [GUI](docs/plans/2026-11-29-plan-gui.md) · [live monitor](docs/plans/2026-12-12-plan-gui-live-monitor.md) · [usability](docs/plans/2026-12-13-plan-gui-usability.md) · [mascot palette](docs/plans/2026-12-17-plan-gui-mascot-palette.md) · [CLI, API and GUI parity](docs/plans/2026-12-06-plan-cli-api-gui-parity.md) | The desktop client and feature parity. |
| [Rekap reconciliation](docs/plans/2026-12-05-plan-rekap-reconciliation.md) · [settlement and continuation](docs/plans/2026-12-06-plan-rekap-settlement-continuation.md) · [manual correction and logging](docs/plans/2026-12-06-plan-manual-correction-and-logging.md) | Checking sales against the shop's Rekap Penjualan. |
| [Playwright test migration](docs/plans/2026-11-29-plan-playwright-test-migration.md) | Moving browser tests to the T0–T3 layers. |
| [Activities](docs/activities/) | Dated records (`YYYY-MM-DD-<topic>.md`) of commands, results and evidence for each change. |
| [Handoffs](docs/handoff/) | Dated end-of-session summaries; the latest is [2026-12-16](docs/handoff/2026-12-16-handoff.md). |

## Features

- Multi-account and multi-customer execution with one isolated browser per account.
- Login, session probes, automatic re-login, and bounded session recovery.
- `Catat Penjualan` navigation and robust zero-stock confirmation: three checks, with a dashboard refresh before the final check. Confirmed empty stock stops only the affected account.
- State-driven customer prechecks that use bounded known-UI-state waits after customer number submission and every action instead of assuming a fixed sequence or depending on `networkidle`.
- Customer-type selection preferring `Rumah Tangga`, then `Usaha Mikro`, then the first usable semantic radio option.
- Customer number autocomplete dismissal before `LANJUTKAN PENJUALAN`, preventing a suggestion portal for the same customer from covering the normal button without force-clicking through real dialogs.
- Distinct Usaha Mikro NIB reminder handling, identified by its NIB-specific message and continued once without treating it as an incomplete customer-data update.
- Optional `Pernyataan Persetujuan` handling with one `SELANJUTNYA` click.
- Automatic customer-data updates from the canonical local customer number parser.
- One application-wide, thread-safe customer-update pacer. Opening the form,
  submitting it, confirming it, and restarting the same customer cannot burst across
  concurrently running operators; this channel is independent of skip pressure.
- Restart for the same customer after update success. It consumes no general-error retry, session retry, or skip-rate quota and creates no extra terminal row.
- Infinite-update protection: one automatic update and one recheck per customer.
- Existing terminal handling for under-17 customers, unregistered customers, invalid registered customer numbers, base restrictions, unusual cross-base transactions, and the per-customer daily registration-request limit. That blocker requires the exact title `Tidak Dapat Melanjutkan Pendaftaran Pelanggan` together with its retry-next-day message; it is closed once with `Tutup`, recorded as `skipped_registration_request_limited`, and never retried that day.
- Transaction blocker handling before and after `CEK PESANAN`: the exact monthly unreasonable-purchase warning is recorded as maximum quota, while zero sellable stock stops the affected account.
- Puzzle solving with bounded attempts, challenge-refresh detection, retry telemetry, and debug image artifacts.
- Bounded general-error retries, per-customer session recovery, analytics, operator summaries, and optional PostgreSQL synchronization.
- One shared run ID and report root per application execution, with stable safe
  operator IDs such as `operator_01` across logs, reports, DB telemetry, and artifacts.
- Immediate local terminal-row durability and a one-row PostgreSQL commit attempt
  for every terminal customer number before processing advances.
- Configurable customer number masking. Authentication credentials, cookies in logs, and
  registered runtime secrets are always redacted.

## Customer workflow overview

After TaskBot submits a customer number, the precheck service resolves one of these typed states: session expired, under 17, customer type, NIB reminder, consent, update required, update form, update confirmation, update success, transaction ready, not registered, registration request limited, invalid registered customer number, customer number mismatch, cannot transact, fraud, cannot transact at this base, unusual transaction and unknown. [State list](src/shared/customer_workflow.py#L22)

When states briefly overlap, the resolver prioritizes session expiry, existing blockers, update success, confirmation, update form, update required, consent, the NIB reminder, customer type, and finally transaction readiness. After a one-shot action it excludes the previous state while waiting, so a stale consent, NIB reminder, or customer-type marker cannot hide the newly rendered state. Session expiry returns to the existing bounded session-recovery path.

The four results are `CONTINUE`, `SKIP`, `SKIP_REQUIRES_RECOVERY` and `RESTART_AFTER_UPDATE`. An update can take this path.

```text
customer number
-> optional customer type
-> optional consent
-> update required
-> update form
-> confirmation
-> update success
-> dashboard
-> same customer
-> normal transaction
```

All of these paths are valid before the normal transaction and puzzle stages:

```text
customer number -> transaction -> puzzle
customer number -> customer type -> transaction -> puzzle
customer number -> consent -> transaction -> puzzle
customer number -> customer type -> consent -> transaction -> puzzle
customer number -> customer type -> consent -> update -> same customer -> transaction -> puzzle
customer number -> consent -> update -> same customer -> transaction -> puzzle
```

Mutation buttons are single-shot, and the precheck service—not the individual action component—resolves what appears after consent, NIB continuation, update submission, or confirmation. TaskBot never silently falls back to `NANTI SAJA, LANJUT PENJUALAN` after an update failure. Missing form, confirmation, success, dashboard return, or a repeated update request becomes a terminal error for that customer number.

Known unhappy paths use semantic text or roles rather than generated Mantine/CSS hashes: under-17, unregistered customer, invalid registered customer number, base restriction, unusual cross-base transaction, the distinct Usaha Mikro NIB reminder, the exact daily registration-request limit, monthly purchase limit, zero stock, and the exact failed-puzzle title. The daily-limit state has terminal priority even when it overlaps an update form, confirmation, or success screen; it maps to database status `429` with zero quota delta. A blocker that disappears between detection and handling is resolved again; it cannot silently skip a customer number without a terminal report.

<!-- markdownlint-disable-next-line MD033 -- stable link target; differs from the heading slug -->
<a id="complete-workflow-catalogue"></a>

## Workflow catalogue

The six sequences above are examples. The tables below also cover NIB reminders, immediate updates, stops and recovery. The independent outcome check decides whether a sale counts. [Local branch checks](docs/activities/2026-11-24-phase-5-reader-guide.md#branch-checks)

TaskBot treats the customer pages as a state machine, not as one fixed page
sequence. Its precheck result is one of:

- `CONTINUE`: enter the transaction and puzzle stages.
- `SKIP`: finish the current customer after recording a business skip.
- `SKIP_REQUIRES_RECOVERY`: the skip is already recorded. Recover the session before moving on. [Processor decision](src/business_workflow/customer_transaction/transaction_processor.py#L286)
- `RESTART_AFTER_UPDATE`: return to the dashboard and submit the same customer number once
  more. This is not a technical retry and creates no extra terminal row.

### Happy flows

All rows below end in exactly one `completed` terminal row after the puzzle is
solved and the dashboard is restored.

| Flow after customer number check | TaskBot action |
| --- | --- |
| `transaction -> puzzle` | Continue directly to `CEK PESANAN`, sale submission, and puzzle. |
| `choose type -> transaction -> puzzle` | Prefer `Rumah Tangga`, then `Usaha Mikro`, then the first usable radio; click `LANJUTKAN` once. |
| `consent -> transaction -> puzzle` | Click consent `SELANJUTNYA` once, then resolve the current state again. |
| `choose type -> consent -> transaction -> puzzle` | Perform both optional one-shot actions, then transact. |
| `NIB reminder -> transaction -> puzzle` | For the Usaha Mikro NIB-specific message, click `NANTI SAJA, LANJUT PENJUALAN/TRANSAKSI` once. This is not the customer-data-update modal. |
| `choose type and/or consent -> NIB reminder -> transaction -> puzzle` | Handle every visible optional state once, in the order presented by the application. |
| `update data -> same customer -> transaction -> puzzle` | Open, populate, submit, confirm, return home, then restart the same customer once. |
| `choose type -> update data -> same customer -> transaction -> puzzle` | Select the customer type before running the update chain. |
| `consent -> update data -> same customer -> transaction -> puzzle` | Continue consent before running the update chain. |
| `choose type -> consent -> update data -> same customer -> transaction -> puzzle` | Run the complete onboarding and update chain, then transact for the same customer. |

The application may insert consent or the NIB reminder between other optional
states. TaskBot re-evaluates the live page after every click, so those variants
use the same state handlers rather than separate hard-coded flows.

The automatic update chain is strictly gated:

```text
update required
-> update form
-> confirmation
-> update success
-> dashboard
-> paced restart for the same customer
-> transaction
```

The [customer number parser](src/shared/nik_parser.py) must successfully prepare the city/regency and birth-date data
before the form is mutated. Opening the form, submitting it, confirming it, and
restarting the same customer use the shared update pacer. Submit must lead to the
confirmation state, confirmation must lead to success, and each mutation button
is clicked at most once.

Before `LANJUTKAN PENJUALAN`, TaskBot presses `Escape` on the customer number combobox to
dismiss its autocomplete portal. It then uses a normal Playwright click; it does
not force-click through a genuine blocker dialog.

### Unhappy business flows

These are expected application decisions. They do not use the general-error
retry path. Unless stated otherwise, TaskBot closes the visible dialog when
needed, resets the customer entry, records one skip, applies the post-skip
cooldown, and proceeds to the next customer number.

| Trigger or exact application state | Handling | Terminal status / effect |
| --- | --- | --- |
| Under-17 notice (summary, [exact text](src/web_automation/pages/dashboard_texts.py#L34)) | Clear/reset the customer number entry. | Under-17 skip ([status](src/shared/status_rules.py#L78)) |
| Customer is not registered | Click the modal close action once and reset. | `skipped_not_registered` |
| Title `Tidak Dapat Melanjutkan Pendaftaran Pelanggan` **and** a message that this customer made too many registration requests today (summary, [exact text](src/web_automation/pages/dashboard_texts.py#L49)) | Click the visible modal-scoped `Tutup` once. It is terminal whether it appears immediately after customer number submission or during an update action. End processing for this queue entry. | `skipped_registration_request_limited`; DB status `429`, quota delta `0` |
| Invalid registered customer number notice (summary, [exact text](src/web_automation/pages/dashboard_texts.py#L37)) | Click `Tutup` once and reset. | Invalid registered customer number skip ([status](src/reporting/run_summaries/classification.py#L59)) |
| `Pelanggan Tidak Dapat Transaksi di Pangkalan Ini` | Click `Tutup` once and reset. | `skipped_Customers Cannot Transact at This Base` |
| Customer number is flagged for an unusual transaction at another base, unusual distance, and close time | Click `Tutup` once and reset. | Unusual transaction at another base skip ([status](src/reporting/run_summaries/classification.py#L73)) |
| `Tidak dapat transaksi karena telah melebihi batas kewajaran pembelian LPG 3 kg bulan ini.` before or after `CEK PESANAN` | Preserve the exact warning in the reason and try `GANTI PELANGGAN`. | `skipped_max_kuota` |
| Sellable stock becomes empty on the transaction page | Record the stage and exact alert text. | `skipped_out_of_stock`; stop only the affected account |
| Stock appears empty while opening `Catat Penjualan` | Confirm it up to three times, refreshing the dashboard before the final check. | If still empty: `skipped_out_of_stock`; stop only the affected account |
| Puzzle solve fails and the exact `Cocokan Gambar untuk Proses Keamanan Penjualan` modal requests another challenge | Refresh and retry, up to five total puzzle attempts. | If exhausted: `failed_puzzle_solve`, then recover the dashboard/session |
| Slider reports failure but the exact failed-puzzle modal is absent | Do not blindly move or retry the slider against an unknown page. | `failed_puzzle_solve` after the current attempt |

Three other warning paths affect what happens next.

- **Customer number mismatch.** If the warning allows the workflow to continue, TaskBot checks the next screen. If it cannot continue, it records a customer number mismatch skip ([status](src/shared/status_rules.py#L74)) and requests recovery. [Mismatch handler](src/business_workflow/customer_transaction/precheck_modal_handlers.py#L85)
- **Cannot transact** and **fraud warning** each produce a terminal skip and request recovery. The recorded statuses are `skipped_cannot_transact` and `skipped_fraud`. [Cannot transact handler](src/business_workflow/customer_transaction/precheck_modal_handlers.py#L110) · [Fraud handler](src/business_workflow/customer_transaction/precheck_modal_handlers.py#L132)

The daily registration-limit locator requires the exact title and message on the
same visible Mantine modal. It intentionally supports the live dialog even when
an ancestor is marked `aria-hidden="true"`; generated CSS classes and absolute
XPath indexes are not used.

The NIB reminder is a happy, continuable flow. It is kept separate from
`Data Pelanggan belum lengkap`; the automatic update workflow never silently
falls back to the NIB reminder's `NANTI SAJA` action.

### Update failure flows

Customer-update failures are terminal for the current customer number because replaying a
mutation can duplicate a registration request.

| Failure | Behavior |
| --- | --- |
| Known customer number parsing or mapping failure before the form is filled | Record a parsing-failure skip ([status](src/shared/status_rules.py#L72)) with the reason and try to restore the dashboard. An unexpected preparation error follows the update-error path. [Skip handler](src/business_workflow/customer_transaction/transaction_prechecks.py#L628) · [Report assertions](tests/contract/test_transaction_processor.py#L326) |
| Update form does not appear after `Update Data Pelanggan` | Write one `error` row; do not reopen it through a general retry. |
| Confirmation does not appear after submit | Keep the submit one-shot; write one `error` row and recover. |
| Confirmation is visible without a submission owned by this workflow | Refuse to confirm it and write one `error` row. |
| Success does not appear after confirmation, or success appears without an owned confirmation | Do not continue to a transaction; write one `error` row. |
| Dashboard cannot be restored after success | Write one `error` row and recover. |
| The same customer asks for `UPDATE_REQUIRED` or `UPDATE_FORM` again after its one allowed successful update/restart | Raise the update-loop guard and write one `error` row; never perform a second update. |
| Registration-request-limit modal interrupts an update click or its transition wait | The blocker overrides the update error: click `Tutup` once and record `skipped_registration_request_limited`. |

### Recoverable anomaly flows

Technical retries are appended to `retries.jsonl`; they never add a second
terminal transaction row.

| Anomaly | Recovery and bound |
| --- | --- |
| Session expires before customer number work, during a precheck action, or during an update action | Give session expiry highest priority, recover/login, and retry the same customer once. If it expires again, write one terminal `error` row. |
| Transient Playwright, browser, network, unknown-state, or other general error | Recover the session/dashboard and retry the same customer up to two times. On exhaustion, write one terminal `error` row. |
| Old consent, customer-type, NIB, form, or confirmation DOM remains visible during a transition | Poll for a different known state within the bounded transition timeout; do not click the old action again. |
| A business blocker disappears between detection and its exact read | Resolve the current state again. Do not silently skip the customer number without a terminal report. |
| Customer number autocomplete covers `LANJUTKAN PENJUALAN` | Dismiss it with `Escape`, retain the customer number value, and click normally. This prevention does not consume a retry. |
| Registration-limit modal appears between state resolution and an action click | Re-probe the blocker from the action error, close it once, and terminate as a business skip instead of retrying the customer number. |
| Customer-update actions from multiple operator threads would overlap | The application-wide lock reserves paced action slots. Update pacing does not add, clear, or consume skip-pressure entries. |
| Eight terminal skips occur within 48 seconds | The independent skip-pressure limiter waits at least the remaining 48-second window, plus up to five seconds of jitter, then starts a fresh skip window. |
| PostgreSQL commit fails for a terminal customer number | The local CSV/JSONL row is already flushed and fsynced. Keep the DB row pending, retry it during final flush, and mark the account unsuccessful if persistence still fails. |
| DB sync is disabled | Keep all local terminal and workflow reports; emit a DB-sync-skipped event. |
| One operator/browser/account fails | Finish and report that account independently; other operator threads continue. |

### Flow invariants

- Each processed customer number has at most one terminal row: `completed`, `skipped_*`,
  `failed_puzzle_solve`, or `error`.
- Consent, update milestones, restart for the same customer, and technical retries are events,
  not additional transaction rows.
- The update restart for the same customer consumes no general retry, session retry, or skip-rate
  quota. It is paced by the separate update limiter.
- A business skip never enters the puzzle or general-retry path.
- A successful transaction calls `record_success()`; customer update success
  alone is not a completed sale and does not clear skip pressure.
- The resolver uses semantic text, roles, and visible scoped DOM. It does not
  depend on generated Mantine hashes or absolute XPath indexes.

## Customer data derived from the customer number

The [customer number parser](src/shared/nik_parser.py) is the single decoder. It reads the [region mapping file](nik_region_mapping.json) from the project root and validates province, regency/city, district, encoded birth date, and gender.

The current update rule is isolated in [one adapter function](src/shared/customer_workflow.py#L76):

```text
customer number    -> customer number field
kota_kabupaten     -> city / birth-place field
birth_date.day     -> Tgl
birth_date.month   -> Indonesian Bln name
birth_date.year    -> Thn
```

Page objects receive validated `CustomerUpdateData` and never parse customer numbers.

## Configuration

TaskBot uses the single-account customer number list (`NIK`) when no numbered account is populated. For both formats, it splits the list at commas, trims spaces, drops empty entries and keeps duplicates in order. [Account selection](src/shared/settings.py#L89) · [List parser](src/shared/settings.py#L199)

```env
URL_APPLICATION=<shop-url>
HEADLESS=True
MASK=0
TASKBOT_INTERACTION_DEBUG=0
TASKBOT_INTERACTION_PAUSE=0
USE_DATABASE_CUSTOMERS=FALSE

EMAIL_1=<operator-1-login-email>
PIN_1=<operator-1-pin>
NIK_1=<customer-number>,<customer-number>
OPERATOR_1_ID=operator_01

EMAIL_2=<operator-2-login-email>
PIN_2=<operator-2-pin>
NIK_2=<customer-number>
OPERATOR_2_ID=operator_02

CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS=1.0
CUSTOMER_UPDATE_JITTER_SECONDS=0.25
# Optional: uncomment to cap active accounts (example, not a universal recommendation).
# MAX_CONCURRENT_ACCOUNTS=2
```

`EMAIL`, `PIN`, `NIK`, and `OPERATOR_ID` remain available for one backward-compatible account. Numbered accounts are sorted numerically and run concurrently. If an explicit `OPERATOR_n_ID` is omitted, the intrinsic numeric suffix becomes `operator_01`, `operator_02`, and so on. IDs must be unique and cannot be an email, PIN, customer number, or path-like value.

Configuration is read from the project-root `.env`. Customer number lists stay in Python memory; access the full strings through `load_environment()` in `src.shared.environment`, or use the parsed lists in `Config`. Other small settings remain available through `os.getenv`, with existing process variables taking precedence. Values exceeding 32,767 UTF-16 code units are never exported to the process environment.

`USE_DATABASE_CUSTOMERS=TRUE` (or `True` or `1`) runs the normal transaction workflow with the eligible Lowokwaru queue from the existing operator tables. `FALSE`, `False`, `0`, or an unset flag runs the configured customer number lists. Database mode uses the existing `DB_*` destination and a separate SELECT-only `DB_PREVIEW_USER`. Provide that user's password through PostgreSQL's passfile. Set `DB_PREVIEW_FIRST_PROCESSING_DAY=TRUE` only when the run is the first processing day in the WIB month. [Pilot setup and acceptance](docs/activities/2026-11-28-database-customer-source-test-mode.md)

The update interval and jitter are non-negative seconds. They pace only customer-update mutations and the restart for the same customer. The existing skipped-customer circuit breaker remains separate.

`MAX_CONCURRENT_ACCOUNTS` optionally caps active account runners per invocation,
including their browser/session lifecycle. Set a positive decimal integer; zero, negative values,
fractions, and malformed values are rejected before account processing. Missing
or blank means no additional cap: the default remains one worker per configured
account to preserve deployment throughput. This default does **not** provide a
fixed operational bound independent of the number of accounts.

With an explicit limit, effective workers are `min(account_count, limit)`.
Every account is submitted once; queued accounts start as workers become available.
Zero accounts create no executor at the use-case level (the CLI still rejects
missing account configuration). One account still runs directly on the caller's
thread. Multiple-account results remain in observed completion order, not input
order; a worker exception is logged and omitted from the result list as before.
The shared customer-update rate limiter and run-status aggregation are unchanged.

For production, set an explicit limit and tune it using representative runs:
measure peak memory, CPU, browser stability, site throttling, and completed-account
throughput. Start with a low trial limit and raise it only when measurements justify
it. There is no benchmark-backed universal limit or RAM/CPU requirement here.
Programmatic callers can pass `process_accounts(..., max_concurrent_accounts=limit)`;
omitting that keyword preserves the previous concurrency capacity.

### Browser and privacy modes

`HEADLESS=True` or `1` hides the browser; `False` or `0` shows it.

Interaction diagnostics are controlled from `.env`:

- `TASKBOT_INTERACTION_DEBUG=1` enables traces, screenshots, DOM/state logs,
  and network timing; `0` disables them.
- `TASKBOT_INTERACTION_PAUSE=1` opens Playwright Inspector at diagnostic
  checkpoints; `0` disables pauses. Pauses require both
  `TASKBOT_INTERACTION_DEBUG=1` and `HEADLESS=0`.

Both settings default to disabled. `main.py` loads `.env` before the browser
session starts, so no PowerShell environment-variable setup is needed.

`MASK` accepts case-insensitive values:

- Masked: `1`, `true`, `on`, `yes`.
- Unmasked: `0`, `false`, `off`, `no`.

If absent, `MASK` defaults to enabled. `1234567890123456` becomes `123456****123456` in logs, report files, summaries, workflow events, and puzzle artifact names. `MASK=0` permits valid customer numbers in full for development. Masking covers these outputs only: `.env`, the operator tables and the quota journal always hold full numbers.

Email, PIN, passwords, tokens, cookies in logs, and registered runtime secrets remain redacted regardless of `MASK`. `operator_id` is non-secret and always visible. Report directories use that stable ID directly and never use raw, masked, or hashed email identity.

### Logging

```env
LOG_LEVEL=INFO
LOG_FILE_LEVEL=DEBUG
LOG_ROTATION=25 MB
LOG_RETENTION=30 days
LOG_COMPRESSION=gz
```

One `run_id` is created before account fan-out. Logs and all operator reports use the same root:

```text
reports/<yyyy>/<mm>/<dd>/<run_id>/application.log
reports/<yyyy>/<mm>/<dd>/<run_id>/application.jsonl
reports/<yyyy>/<mm>/<dd>/<run_id>/database/database_events.jsonl
```

The default directory is anchored to the project root even when TaskBot is launched from another working directory. Browser automation and customer/transaction events go to `application.log` and `application.jsonl`; `database_events.jsonl` intentionally contains only database activity and can remain empty when DB sync is disabled. Every structured event carries `run_id`; operator-scoped work also carries `operator_id`. Console output is immediate, queued file records are drained at shutdown, and `.env` logging settings are loaded before logging is configured.

Business milestones use INFO, locator diagnostics DEBUG, recoverable conditions WARNING, and terminal update failures ERROR. Structured `transaction.stage.*` events trace customer number submission, customer-state resolution, order check, sale submission, puzzle outcome, and completion. The exact monthly-limit warning is preserved in the terminal skip reason.

### PostgreSQL

Schema migrations, runtime SQL, synthetic examples and maintenance scripts are documented in the [database SQL README](db_query/README.md).

A confirmed sale adds one to the quota calculation. A skip adds zero. The stored count also depends on the prior row, the month and whether the sale receipt has already been applied. [Report-to-DB mapping](src/database/operator_quota_store/report_payload_records.py#L132) · [Quota SQL](src/database/operator_quota_store/_operator_sql.py#L96)

```env
DB_HOST=localhost
DB_PORT=5432
DB_NAME=taskbot
DB_USER=taskbot
DB_PASSWORD=<database-password>
NAME_OPERATORS_1=First Operator
NAME_OPERATORS_2=Second Operator
OPERATOR_1_ID=operator_01
OPERATOR_2_ID=operator_02
```

```powershell
uv run --locked python -m scripts.db_management init
uv run --locked python -m scripts.db_management sync-report <path-to-items.jsonl>
```

File-based manual sync needs an unmasked report produced with `MASK=0`; a masked customer number cannot be reconstructed. A sale that the database may already know is held, and no missing sale is added without migration 010 or without the report's `summary.json`. [What the command prints](docs/guides/how-to-use-taskbot.md#synchronize-a-report-from-the-terminal) Use `--table OPERATOR_1` (or the matching numbered table) when an imported legacy report has no resolvable operator. Only configured numbered targets are required, so a one-account setup does not need `NAME_OPERATORS_2`; arbitrary numeric suffixes such as operator 3 are supported.

With database sync enabled, a successful terminal-file write queues the row for a one-row database transaction. A failed file write can prevent that delivery. A skipped or unresolved DB row is treated as a sync failure rather than acknowledged. The pending row remains available for final retry and the account is marked unsuccessful if persistence still fails. Consent, update, restart, workflow, and retry events never enter the transaction table.

The quota journal can keep a confirmed sale pending across a process exit. On Windows its default root is `%LOCALAPPDATA%\TaskBot\quota-recovery`. A repeated delivery of the same receipt should leave the quota unchanged. [Journal location](src/database/quota_delivery/quota_journal.py#L16) · [Recovery procedure](docs/activities/2026-11-23-quota-crash-recovery.md)

## Reports

```text
reports/<yyyy>/<mm>/<dd>/<run_id>/
  run_meta.json
  application.log
  application.jsonl
  database/
    database_events.jsonl
  operators/
    operator_01/
      items.csv
      items.jsonl
      workflow_events.jsonl
      retries.jsonl
      summary.json
      analytics.json
      items_snapshot.json
    operator_02/
      ...
  artifacts/
    screenshots/<operator_id>/
    traces/<operator_id>/
```

- `items.csv` and `items.jsonl`: append-only terminal outcomes. Each terminal append requires a flush and disk sync. CSV is written first, so a persistent JSONL failure can leave a CSV-only row. Workflow and retry JSONL events attempt disk sync and tolerate a sync error. [Row writer](src/reporting/report_files/file_writer.py#L66) · [Event writer](src/reporting/transaction_report_coordinator.py#L1014)
- `workflow_events.jsonl`: immediately appended business milestones such as consent, update, confirmation, success, restart, and failure.
- `retries.jsonl`: immediately appended technical retry history; retries never create terminal rows.
- `items_snapshot.json`: terminal rows, mappings, retries, puzzle statistics, analytics, and compact `workflow_summary`.
- `analytics.json`: status, performance, puzzle, skip, and error aggregates with `run_id` and `operator_id`.
- `summary.json`: compact current-run operator totals and file paths; detailed retry history stays in JSONL.
- Top-level `run_meta.json`: credential-free execution status and operator aggregation.

The separate `user_sessions.py` export uses `artifacts/sessions` under its run when a run context is available. Its fallback is a timestamped folder under `reports/sessions`. [Export destination](src/application/use_cases/export_session.py#L65) · [Export files](src/infrastructure/sessions/export_service.py#L431)

### Account and run status

`AccountRunner.run()`, `process_account()`, and `main.run_account()` still return
`(operator_id, bool)`; `process_accounts()` still returns a list of those tuples.
The boolean now means **clean success**, including terminal transaction outcomes.
A `False` value alone cannot distinguish business outcomes from operational failures.
`AccountRunner.outcome` provides that distinction; main passes an optional, isolated
outcome dict to each account and records the details in `run_meta.json.account_outcomes`.
There is no change to the thread pool or its exception handling.

- `execution_status`: `completed` when account processing and browser lifecycle return
  normally, otherwise `failed`.
- `transaction_status`: `completed` only when every requested customer number has a completed
  terminal result; otherwise `completed_with_errors`. It is derived once from
  `reporter.rows`, never from summary/analytics or by rereading terminal files.
- `persistence_status`: `successful` when finalization returns normally, otherwise
  `failed`. This covers final report writing, required DB sync, syncer close, and
  summary printing under the existing AccountRunner finalization contract. It is an
  operational result, not a stronger durability guarantee. Disabled DB sync is OK.
- Account/run `status`: `failed` takes precedence over `completed_with_errors`, which
  takes precedence over `completed` (the existing name for clean success). A missing
  worker result is `failed`. Secondary finalization errors keep the stage 3A exception
  precedence and logging behavior.

Terminal row vocabulary is unchanged: `completed`, `error`, `failed_puzzle_solve`, and
`skipped_*` (including quota, out-of-stock, registration, customer number validation, and customer
restrictions). Skips make the aggregate non-clean, but are **not** counted as transaction
errors: `transaction_error_count` includes only `error` and `failed_puzzle_solve`.
Out-of-stock records `skipped_out_of_stock` and stops the existing processor loop;
later customer numbers have no terminal row. The requested, processed and remaining customer
counts in `run_meta.json` expose this partial processing without creating synthetic rows.
These coverage counts use distinct customer numbers, consistent with the confirmed-customer guard.
Workflow/retry events do not count as terminal outcomes.

Zero rows with zero requested customer numbers is a completed no-work account. Zero rows with
requested customer numbers is `completed_with_errors`. Legacy injected reporters that expose no
typed terminal rows retain operational-only evaluation with `transaction_status: null`.
CSV, JSONL, operator summary, and database row formats are unchanged. Run metadata gains
the `account_outcomes` field; its terminal counts also populate the existing operator
summary display independently of missing/stale summary files.

CLI exit behavior is deliberately unchanged: a normally returning `main()` exits 0,
including `completed_with_errors` and handled failures now labelled `failed`; uncaught
exceptions remain non-zero. In particular, a single-account escaping exception is
still propagated, while crashed workers in a multi-account run remain omitted from
the returned list. Schedulers should inspect `run_meta.json.status` today. A future,
explicitly coordinated CLI change could use 0 for `completed`, 1 for `failed`, and 2
for `completed_with_errors`; that exit-code mapping is **not implemented** here.

The full workflow chronology is not duplicated into summaries. Its compact summary includes event count, consent/update customer number counts, successes, restarts, failures, and repeated requests. `RetryEvent` remains technical retry telemetry; `WorkflowEvent` is business progression. A successful consent/update/restart/transaction path still produces exactly one terminal `completed` row.

Puzzle images and customer-update failure screenshots are stored under the shared run and stable operator ID. Customer numbers follow `MASK`; masked Windows filenames use `xxxx` as the filesystem-safe replacement for the four hidden digits. Slider `meta.json` includes the run ID, operator ID, and rendered customer number.

## Architecture

```text
main.py -> shared RunContext + CustomerUpdateRateLimiter
        -> AccountRunner -> BrowserSession -> TransactionProcessor
                                      |-> TransactionPrechecksService
                                      |   |-> consent/update page objects
                                      |   `-> customer number parser + data adapter
                                      |-> Penjualan / CekPenjualan
                                      |-> PuzzleService
                                      `-> SessionRecoveryService
         `-> TransactionReporter -> terminal files + one-row DB callback
                                |-> workflow_events.jsonl
                                `-> retries.jsonl
```

Focused page objects live in `src/web_automation/pages/` and `src/web_automation/dialogs/`. The precheck service owns orchestration; the dashboard object does not own the whole update workflow.

New to the code? Start with [Where to look in today’s code](docs/guides/where-to-look.md). How to use the restructured system and its read-only API is in [How to use TaskBot](docs/guides/how-to-use-taskbot.md). The guide also covers the [Rekap shadow pilot](docs/guides/how-to-use-taskbot.md#run-the-rekap-shadow-check). Shop and database terms are explained in the [glossary](docs/guides/glossary.md).

Each account owns its reporter, limiter, browser, processor, and persistent DB connection. One account failure does not stop other account threads.

## Tests

Tests cover direct transaction, customer type, consent, automatic update mapping, restart for the same customer, customer number autocomplete dismissal, bounded repeated updates, shared update pacing, the daily registration-request terminal modal at update boundaries, retry isolation, masking, credential redaction, shared run/operator identity, workflow telemetry, one-row reporting, stock/quota blockers, puzzle artifacts, session recovery, multi-account execution, and DB synchronization for each terminal customer. [Development checks](README.md#development)

## Data safety

TaskBot handles customer numbers, operator logins and sales. None of them belong in Git.

- Real configuration lives in `.env` (and `.env.*` variants), which Git ignores. Only [`.env.example`](.env.example) is published, with placeholder values.
- Reports, logs, screenshots, traces and session exports are written under `reports/`, which Git ignores. The quota journal lives outside the repository in `%LOCALAPPDATA%\TaskBot\quota-recovery`.
- Every file under `db_query/` is ignored unless its exact path is allow-listed in `.gitignore` after review. Raw `*.sql` files anywhere, dumps, backups, CSV and Excel exports, browser state, passfiles and keys are ignored everywhere. [What may be published](db_query/README.md#is-a-query-safe-to-publish)
- Tests, fixtures and examples use synthetic customer numbers such as `1234567890123456`. Configuration examples use `<placeholders>`; replace them before use.
