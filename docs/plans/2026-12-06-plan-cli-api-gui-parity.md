# CLI, API and desktop GUI parity

**Status 2026-12-24, P11.** The Rekap capture with the customer search is built in the API, the worker and
the GUI, off by default ([activity note](../activities/2026-12-24-rekap-capture.md), DEC-104). That was the
last package that this plan had approved. The [P11 brief](#p11--rekap-capture-trigger-g16) names what was
built differently. Open are owner decisions only: P4 phase B and P8.

**Status 2026-12-23, P10.** The session export is built in the API, the worker and the GUI, off by
default ([activity note](../activities/2026-12-23-session-export.md), DEC-103). It purges every five
minutes instead of hourly, and its shared part (`shop_login_jobs.py`) is ready for P11. What remains is
P11.

**Status 2026-12-23, `sync-report`.** The command follows the same evidence as **Re-sync report**
([activity note](../activities/2026-12-23-sync-report-command.md), DEC-102). What remains is P10, then
P11.

**Status 2026-12-23, I2.** The shared owner confirmation is built: the passphrase check, the
challenges, the lock and the audit (migration 012), and the GUI dialog, all off without a verifier
([activity note](../activities/2026-12-23-owner-action.md), DEC-100). No action uses it yet. What
remains is P10, then P11.

**Status 2026-12-23, P6.** I1 and P6 are built: the shared maintenance queue (migration 011), and
table initialization and report re-sync in the API, worker and GUI, off by default
([activity note](../activities/2026-12-23-database-maintenance.md), DEC-099).

**Status 2026-12-23.** P4 phase A is built: each run records the Rekap check settings it had, and
the API, the terminal client and the GUI show them read-only
([activity note](../activities/2026-12-23-rekap-run-policy.md), DEC-098). Phase B stays a later
choice of the owner and is not built. What remains is I1, then P6, and I1 with I2, then P10,
then P11.

**Status 2026-12-22.** The [cross-plan audit](../activities/2026-12-22-plan-audit.md) found
that step I1, the shared job table, was never built
([F810](../activities/2026-12-22-plan-audit.md#f810--verified--the-shared-job-table-the-parity-plan-builds-on-does-not-exist)).
The required order is therefore I1, then P6, and I1 with I2, then P10, then P11. P4 phase A
depends on none of these and can go at any time. All of these packages have owner approval.
The P11 brief now includes the search that DEC-065 requires. The proposed restructuring steps
[R12 and R14a](2026-11-25-plan-project-structure.md#r11r16--revised-after-the-december-22-review)
would make I1 and P10 smaller, but they are not approved and nothing here waits for them.

**Status 2026-12-21.** The owner reports the recovery actions (P5) activated.
P4, P6, I2, P10 and P11 are approved and not built. The default order is P6, P4,
then I2 with P10 and P11. An answer to
[Parity Q22](2026-11-26-plan-owner-questions-and-answers.md#parity-q22--order-of-the-remaining-parity-packages)
may only change that order.

**Status 2026-12-19.** Partly built. Waves
[1](../activities/2026-12-06-parity-integration-wave1.md),
[1b](../activities/2026-12-07-parity-integration-wave1b.md) and
[1c](../activities/2026-12-08-parity-integration-wave1c.md) are merged: the terminal
API client, API docs and settings history in the GUI, the database queue
switch, guided setup, the DB2 preview, standalone run history and logging
levels. [Recovery actions](../activities/2026-12-19-recovery-actions.md) are available
behind a switch. Database init and report
re-sync (P6), Rekap shadow controls (P4), the owner passphrase (I2), session
export (P10) and Rekap capture (P11) remain open.

**Status 2026-12-06 (history).** Advisory plan (task W5), before any approval or
implementation. Base: Forge `f21e6ce`. W1–W4 were read from their branches
without changing them.

**Update 2026-12-06 (task D2, advisory).** DEC-061 widened the scope: the
DB2 customer-selection preview (Parity Q1), session export (Q2), starting a
Rekap capture (Q3) and standalone `main.py` run history (Q5) must also be
available in the API and GUI. Section 2 adds four packages for them (P9–P12)
and one shared step (I2, owner-action confirmation) that P10 and P11 need.
P11 replaces the capture half of P8, and P12 replaces P1 phase B. Section 3
places them and section 4 adds Parity Q14–Q21. Evidence and findings
F604–F608: [D2 activity note](../activities/2026-12-06-parity-q1-q5-design.md).

The owner's December 5 request: every CLI feature in the API and every API
feature in the GUI, so each feature works from all three. The inventory found
**16 gap groups** (G01–G16) and proposes **eight work packages** (P1–P8) plus
a serialized **integrator** role for shared files. The first version kept two
functions CLI-only (DB2 customer-selection preview and session export) and
left the Rekap capture trigger (G16) as an owner question. DEC-061 made all
three gaps (G16–G18), now covered by P9–P11.

At the base the API has 36 schema operations on 30 paths, plus two docs
endpoints when docs are enabled. The GUI uses all 36 schema operations. What
is missing is mostly on the CLI side (no first-party terminal client for the
API, G01) and in the API for four maintenance commands (recovery drain,
confirmed and no-sale, database init and report re-sync, G09–G13).

**How to hand a package to a worker.** Give the worker the
[rules for every package](#rules-for-every-package), the
[reserved files](#files-reserved-for-w1w4) table and one package section.
Each package section names its gaps, owner gate, owned files, contract, GUI,
tests, mutations, security checks, dependencies and done criteria. A package
whose owner gate is unanswered must not start.

Sections: [1. Parity matrix](#1-parity-matrix) ·
[2. Work packages](#2-work-packages) ·
[3. Parallel schedule and merge order](#3-parallel-schedule-and-merge-order) ·
[4. Owner questions](#4-owner-questions) ·
[5. What remains UNVERIFIED](#5-what-remains-unverified)

## Scope and governance

- [Operator API plan, CLI functions and their API](2026-11-28-plan-operator-api.md#cli-functions-and-their-api)
  already maps the recovery commands, `db_management.py init` and
  `sync-report` to proposed routes and keeps the DB2 preview and session export
  CLI-only. The live routes, not that table, define current coverage.
- [GUI plan](2026-11-29-plan-gui.md#screens-and-design-system) governs screens,
  confirmations, masking and additive contract changes. It keeps the database
  queue switch out of normal editing until DB6 approval. The desktop app is
  Rust eframe/egui with a handwritten reqwest client and a schema drift
  projection (DEC-040–DEC-044).
- [Owner questions and answers](2026-11-26-plan-owner-questions-and-answers.md):
  Database Q13, Operator API Q1–Q21, GUI Q1–Q5.
  [Decisions](2026-11-23-decisions.md): DEC-045–DEC-060, including recovery
  evidence (DEC-045/046/049), owner-run capture (DEC-051/059) and the Rekap
  phases (DEC-055/060).
- Parallel Rekap work: W1 owns the read-only stock and shadow pilot evidence
  in `src/business_workflow/operator_run/rekap_*`. W2 owns deferred quota
  events in `src/database/quota_delivery/`. W3 owns the shadow results block
  in the run summary, API, GUI, OpenAPI and contract projection. W4 plans
  Phase 2 settlement and Phase 3 continuation, with its own packages
  (called W4-P1 to W4-P6 below). **W3 merges before any parity package
  starts.** This plan does not authorize Phase 2 or 3 work or any pilot.
  [Rekap handoff](../handoff/2026-12-05-handoff-rekap.md) ·
  [Reconciliation design](2026-12-05-plan-rekap-reconciliation.md) ·
  [Shadow evidence](../activities/2026-12-05-rekap-shadow.md) ·
  [Capture return-home evidence](../activities/2026-12-05-capture-return-home.md)

## 1. Parity matrix

### Gap register

"Yes" means present at the base. "Partial" means a narrower input, a fixed
value or a read-only view. The package column points to
[section 2](#2-work-packages); the gate column to
[section 4](#4-owner-questions).

| Gap | Feature | CLI | API | GUI | Package | Owner gate | New contract? |
| --- | --- | --- | --- | --- | --- | --- | --- |
| G01 | Terminal access to the managed API: settings, operators, credentials, batches, runs, customer views, deduplication, recovery review | No | Yes | Yes | P1 | Parity Q4 | No |
| G02 | Standalone `main.py` run history visible in the API and GUI | Yes (files) | No | No | P12 (was P1 phase B) | DEC-061, Parity Q20 | Yes, new read routes |
| G03 | API documentation and schema from the desktop | `export_openapi.py` | Yes (`/v1/docs`, `/v1/openapi.json`) | No | P2 | Parity Q6 | No |
| G04 | Database queue switch and history limit in the desktop | `.env` | Yes (`PATCH /v1/settings`, `limit`) | Partial (read-only switch, fixed limit) | P3 | Parity Q7 (switch only) | No |
| G05 | Rekap shadow on or off | `TASKBOT_REKAP_SHADOW` | Shown per run since 2026-12-23, not chosen | Shown per run | P4 | Parity Q8 | Yes |
| G06 | Rekap read bounds (seven `TASKBOT_REKAP_*` values) | `.env` | Shown per run since 2026-12-23 | Shown per run | P4 | Parity Q8 | Yes (read-only) |
| G07 | Logging levels and rotation | `.env` | Yes, levels (`GET /v1/diagnostics/logging`, behind a switch) | Yes, levels | P4 | Parity Q10 | Yes (read-only) |
| G08 | Browser interaction debug and pause | `.env` | No (worker refuses pause) | No | none | Parity Q10 | Keep local |
| G09 | Deliver known recovery outcomes (`drain`) | Yes | Optional | Optional | P5 | Parity Q9 | Yes |
| G10 | Confirm one sale with receipt time (`confirmed`) | Yes | Optional | Optional | P5 | Parity Q9 | Yes |
| G11 | Record no sale (`no-sale`) | Yes | Optional | Optional | P5 | Parity Q9 | Yes |
| G12 | Database initialization (`db_management.py init`) | Yes | No | No | P6 | Parity Q11 | Yes |
| G13 | Report re-sync (`db_management.py sync-report`) | Yes | No | No | P6 | Parity Q11 | Yes |
| G14 | Import a `.env` into settings, operators and batches | Yes | Partial (separate writes) | Partial (separate screens) | P7 | Parity Q12 | Only if atomic import is approved |
| G15 | Backend lifecycle and worker heartbeat | Yes (local launchers) | Partial (health only) | Partial (local backend controls) | P8 | Parity Q10 | Only if approved |
| G16 | Rekap capture (`scripts/rekap_capture.py`) | Owner only | No | No | P11 (was P8), I2 | DEC-061, Parity Q14, Q18 | Yes, behind `TASKBOT_API_REKAP_CAPTURE=0` |
| G17 | DB2 customer-selection preview: outside area, paging past 100 rows, day and manual comparisons | Yes (private CLI) | Partial (inside-area queue preview, 100 rows) | Partial (Queue Preview) | P9 | DEC-061, Parity Q15–Q16 | Yes, behind `TASKBOT_API_DB2_PREVIEW=0` |
| G18 | Session export (`user_sessions.py`) | Yes | No | No | P10, I2 | DEC-061, Parity Q14, Q17 | Yes, behind `TASKBOT_API_SESSION_EXPORT=0` |

Not gaps: local developer and bootstrap tools (test harnesses,
`compare_junit`, `export_openapi`, `credential_cipher` key generation),
approved as local-only in Parity Q13. The DB2 preview and session export were
listed here as CLI-only until DEC-061 made them G17 and G18.

### Operator feature matrix

**CLI** means a TaskBot terminal command or the configuration and output that
command handles. Generic HTTP calls from a shell work for every API operation,
but first-party terminal equivalents are tracked once, under G01.

| Feature | CLI | API | GUI | Gap, governing scope and approval |
| --- | --- | --- | --- | --- |
| Start runs with ordered manual inputs | `main.py`, no flags. Runs configured account slots with `NIK` or `NIK_n` | Batch-backed single operator or run-all with inline per-operator input | Batches and Runs, including inline lists, explicit/all selection and reviewed submit | API Q1/Q5 and DEC-052. API batch classification, retry and retention can differ from standalone lists. Any business-rule alignment needs separate approval |
| Database-selected run | `main.py`, `USE_DATABASE_CUSTOMERS`, `DB_PREVIEW_FIRST_PROCESSING_DAY` | Single/bulk run, area, first day, item cap, outside counts and closure. The DB switch governs database selection | Reviewed Runs form supports those inputs and reports skips | API Q13/Q14, DB6 and DEC-052. Queue switch write in the GUI is G04 |
| Run filters, queued cancel, same-key replay | Partial: console execution and stop, no API queue client | List/filter, status, headers, replay and queued-only cancel | Runs with refresh, review, same-request replay and queued-only cancel | G01. CLI stop of an executing process is not queue cancellation. API Q1/Q2, DEC-052/054 |
| Report summary, counts and item outcomes | Console, `run_meta.json`, per-operator report files | Managed runs: detail, totals, items, two summary reads | Dashboard and Runs details, grouped summary, selected report rows | G02 (P12) for standalone folders, counts only. W3 owns the new shadow results block. API Q6/Q19 |
| Customer batch lifecycle | Partial: comma-separated env list and local import | Create, list, read, item filters and delete | Batches with paste, draft preview, review, replay, counts, paging and delete | G01. API Q4/Q5/Q10 |
| Runtime settings, history and operator credentials | Local env values and importer, no managed history | Settings GET/PATCH/history, operator CRUD and write-only credentials | Settings edits and history, Operators create/edit/remove and credential update | G01, G04, G14. API Q3/Q11/Q13. Settings conflicts use `ETag`/`If-Match` |
| Queue preview, daily list and customer search/counts | DB2 is a separate private tool. No API-backed commands | Queue preview, daily updates, search and grouped status counts | Queue Preview, Daily List and Customer Search | G01. Database Q13 and API Q15. No extension of disclosure |
| Recovery evidence and reveal | `recover_quota <operator> list` | Read-only inventory, detail and single-event reveal | Recovery review, reveal/hide, refresh and evidence prompts | G01. DEC-046 reveal exception. Incomplete evidence is its own state |
| Deliver known recovery outcomes | `recover_quota <operator> drain` | Worker job | Deliver recorded outcomes | G09. API plan A6, DEC-045 |
| Confirm one sale and deliver | `recover_quota <operator> confirmed <event_id> <receipt_time>` with a prompt | Worker job | Record verified sale | G10. DEC-045/049. Strict receipt window and explicit confirmation |
| Record no sale and deliver | `recover_quota <operator> no-sale <event_id>` (the invocation is the approval) | Worker job | Record no sale | G11. DEC-045/049/054. Refuse undated or competing evidence |
| Resolve a deferred event (W2) | Library function `resolve_deferred_event` only, no subcommand on W2's branch | Absent | Absent | Not a parity gap yet. W4-P3 plans the reconcile-only command. Re-inventory after W2 and W4 land |
| Database initialization | `db_management.py [init]` can create the DB and legacy operator tables | Absent | Absent | G12. API plan A6, DEC-045 |
| Re-sync report | `db_management.py sync-report <report_path> [--table …]` accepts CSV, JSONL and snapshot JSON | Absent | Absent | G13. The API proposal covers managed runs only. Files and forced tables need an owner boundary decision |
| Environment migration | `import_env_settings.py [env_file]` or `--env-file`, optional `--include-customer-lists` | Equivalent individual writes, no import transaction | Settings, Operators and Batches as separate steps | G14. API Q3/Q5/Q11 |
| Deduplication review and jobs | Local maintenance SQL only. No managed job commands | Preview, prepare, confirm, status and queued cancel | Deduplicate with review, confirmation, job monitoring and refusals | G01. DEC-047/050 |
| Backend launch, stop and health | `api_server.py [--stop-file PATH]`, `api_worker.py [--stop-file PATH]`, internal worker `--execute [--stop-file PATH] RUN_ID…`, `taskbot_serve.py [--gui-control PATH]` | Health and observed queue state | Local Backend controls with active/unknown shutdown confirmation | G15. API Q2/Q20 and GUI plan safety states. Keep process control paths and `--execute` internal |
| Schema and documentation | `scripts/export_openapi.py` regenerates the contract | `GET /v1/docs`, `GET /v1/openapi.json` when docs are enabled | Help opens local guides only | G03. API Q7 |
| DB2 customer-selection preview | Private CLI (host, port, database, user, operator, area, first day, comparison and outside inputs) | Inside-area queue preview only | Queue Preview only | G17 (P9). DEC-061 supersedes Database Q13 for the API and GUI |
| Export session | `user_sessions.py`, no flags, configured accounts | Absent | Absent | G18 (P10, I2). DEC-061. Cookies and storage never leave the machine's private folder |
| Rekap capture | Owner only: `--operator`, optional `--date YYYY-MM-DD`, `--search` (hidden prompt) | Absent | Absent | G16 (P11, I2). DEC-051/059/061. A GUI start is an owner action; agents never start one |
| End-of-run shadow | `TASKBOT_REKAP_SHADOW`, private `rekap-shadow.json` | Worker inherits the env. After W3, aggregate results appear in the run summary | After W3, the results block in Runs | G05–G06. DEC-055/060, W1/W3/W4. No raw artifact download |
| Logging and browser diagnostics | Process environment | Worker uses bootstrap values and refuses interactive pause | Bounded local backend output tail, no editing | G07–G08 |

### Command details and local tools

- `main.py` has no argv parser. It loads accounts and pacing, runs the shared
  workflow, synchronizes report rows and prints a console summary. The worker
  builds a child environment from bootstrap plus queued run settings and uses
  the same runner.
- `python -m src.database.quota_delivery.recover_quota` (its legacy shim was
  removed in Structure R10) takes an operator and one of `list`, `drain`,
  `confirmed <event_id> <receipt_time>` or `no-sale <event_id>`. `confirmed`
  prompts for approval; `no-sale` treats the invocation as approval. Both
  settlement commands also drain. Public functions are `open_recovery_journal`,
  `list_recovery_entries`, `drain_recovery`, `confirm_recovery` (with an
  `approve` callback), `dismiss_no_sale` and `require_open_event`. W2's
  branch adds `resolve_deferred_event`.
- `python -m src.database.customer_selection_preview` requires `--host`,
  `--port`, `--database`, `--user`, `--operator`. Optional: `--area
  inside|outside`, `--first-processing-day`, mutually exclusive
  `--compare-day` and `--compare-manual`. Outside mode requires
  `--confirmed-monthly-sales INSIDE OUTSIDE` and `--outside-state
  open|closed`. The operator API's queue preview is a separate bounded view.
- Root `nik_parser.py` is an import alias for `src/shared/nik_parser.py`, not
  a CLI. Batch validation already reports invalid input.
- `scripts/db_management.py` runs `init` when no subcommand is given.
  `--table` accepts the two legacy operator tables.
  `scripts/import_env_settings.py` defaults to the project dotenv and rejects
  conflicting positional and named paths.
- `python -m src.shared.credential_cipher` prints a new bootstrap key. Keep
  key generation and passfile setup local.
- `scripts/compare_junit.py BEFORE AFTER` and `scripts/export_openapi.py` are
  repository verification. `scripts/rekap_capture_browser.py` and
  `scripts/rekap_capture_privacy.py` are support modules.
- Developer entry points under `tests/harness/` (`pilot.py`,
  `recovery_runner.py`, `worker_runner.py`, `api_runner.py`,
  `replay_external.py`, `review_audit.py`, `api_http.py`, `entry.py`,
  `test_loopback.py`), the GUI rehearsal runners, fixture binaries, packaging,
  bench and smoke scripts are verification tools with no operator surface.

### Environment and settings matrix

Names are configuration keys only. Precedence is governed by the
[API variable split](2026-11-28-plan-operator-api.md#why-only-six-variables-were-api-facing-and-what-changes-now),
[`.env.example`](../../.env.example), [`api_worker.py`](../../api_worker.py),
[`main.py`](../../main.py) and [`src/shared/settings.py`](../../src/shared/settings.py).

| CLI/process keys | API equivalent | GUI equivalent and decision |
| --- | --- | --- |
| `URL_APPLICATION`, `HEADLESS`, `MASK`, `MAX_CONCURRENT_ACCOUNTS`, `CUSTOMER_UPDATE_MIN_INTERVAL_SECONDS`, `CUSTOMER_UPDATE_JITTER_SECONDS` | `SettingsOut`/`SettingsPatch`; null removes the concurrency cap | Settings preview/save, history and conflict reapply. API Q3/Q6 |
| `OPERATOR_n_ID`, `OPERATOR_ID`, `NAME_OPERATORS_n`, `EMAIL_n`/`EMAIL`, `PIN_n`/`PIN`, `NIK_n`/`NIK` | Registry, write-only credentials, typed batch and inline input | Operators, credential form, Batches and Runs. API Q3/Q5/Q11 |
| `USE_DATABASE_CUSTOMERS`, `DB_PREVIEW_FIRST_PROCESSING_DAY` | `database_queue_enabled` in `SettingsPatch`; first-day input on runs and preview | Switch shown read-only (G04). First day in Runs and Queue Preview. API Q13/Q15 |
| `TASKBOT_REKAP_SHADOW` | None; the worker child may inherit it | G05 |
| `TASKBOT_REKAP_SECONDS`, `_REQUESTS`, `_INTERVAL_MS`, `_REREADS`, `_REREAD_SECONDS`, `_SKEW`, `_WINDOW_SECONDS` | None. Defaults 120/40/500/2/30/5/300, ranges 1–120/3–100/500–5000/0–2/1–120/0–60/1–900 | G06. Operational limits belong to W1 |
| `TASKBOT_QUOTA_DEFERRED_EVENTS` (W2 branch, default 0) | None | None. Follows W2/W4 rollout, not parity |
| `LOG_LEVEL`, `LOG_FILE_LEVEL`, `LOG_ROTATION`, `LOG_RETENTION`, `LOG_COMPRESSION` | None | Local backend tail only (G07) |
| `TASKBOT_INTERACTION_DEBUG`, `TASKBOT_INTERACTION_PAUSE`, Playwright `DEBUG`/`PWDEBUG` | Worker bootstraps debug and refuses pause. Capture clears Playwright debug variables | G08. No unattended pause or raw debug data |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_MAINTENANCE_NAME`, `DB_PREVIEW_USER`, `DB_API_USER`, `PGPASSFILE`, recovery `PGOPTIONS` | Provisioned roles; health shows availability only | Provision locally. API Q11, DEC-045, Database Q10 |
| `TASKBOT_API_HOST`, `TASKBOT_API_PORT`, `TASKBOT_API_TOKEN`, `TASKBOT_API_DOCS`, `TASKBOT_SECRET_KEY`, `TASKBOT_WORKER_POLL_SECONDS` | Bootstrap only, no readback or edit route | Origin and token are client-local. API Q2/Q7/Q11 |
| `LOCALAPPDATA`, `XDG_STATE_HOME`, `PYTHON_DOTENV_DISABLED`, `TASKBOT_GUI_API_ORIGIN` | Local state and launch controls | Local only |

`max_batch_size`, `batch_retention_days` and `max_attempts` are managed
settings with GUI fields and no standalone CLI equivalent. The example account
slots are `OPERATOR_1_ID`, `OPERATOR_2_ID`, `NAME_OPERATORS_1`,
`NAME_OPERATORS_2`, `EMAIL_1`, `EMAIL_2`, `PIN_1`, `PIN_2`, `NIK_1` and
`NIK_2`. The registry and per-operator requests replace slot bindings for
managed runs.

### API operations and desktop use

From [`routes.py`](../../src/api/http/routes.py),
[`recovery_routes.py`](../../src/api/http/recovery_routes.py) and the
regenerated [OpenAPI snapshot](../api/openapi.json). `!` marks a required
parameter. Errors use `ErrorResponse`. Every data operation except health
requires bearer auth. W3 adds a shadow block to `RunSummaryOut` without
adding operations.

| Operation | Request | Success | Errors | Desktop use |
| --- | --- | --- | --- | --- |
| GET `/v1/health` | — | 200 `Health` | 503 | Unlock, Dashboard, backend readiness |
| GET `/v1/settings` | — | 200 `SettingsOut` | 401/422/503 | Settings, unlock and review context |
| PATCH `/v1/settings` | `If-Match!` + `SettingsPatch` | 200 `SettingsOut` | 401/422/503/412 | Settings save and conflict handling |
| GET `/v1/settings/history` | `limit` (default 50) | 200 `list[SettingsChange]` | 401/422/503 | Settings history, server default limit |
| GET `/v1/operators` | — | 200 `list[OperatorOut]` | 401/422/503 | Dashboard, Operators, pickers |
| POST `/v1/operators` | `OperatorCreate` | 201 `OperatorOut` | 401/422/503/409 | Operators, create |
| GET `/v1/operators/{operator_id}` | `operator_id!` | 200 `OperatorOut` | 401/422/503/404 | Operators, select and edit |
| PATCH `/v1/operators/{operator_id}` | `operator_id!` + `OperatorPatch` | 200 `OperatorOut` | 401/422/503/404/409 | Operators, save |
| DELETE `/v1/operators/{operator_id}` | `operator_id!` | 200 `OperatorDeleted` | 401/422/503/404 | Operators, confirm removal |
| PUT `/v1/operators/{operator_id}/credentials` | `operator_id!` + `CredentialsIn` | 204 | 401/422/503/404 | Operators, set credentials |
| GET `/v1/operators/{operator_id}/queue-preview` | `operator_id!`, `limit`, `first_processing_day` | 200 `QueuePreviewOut` | 401/422/503/404 | Queue Preview, first-day toggle, limit 100 |
| GET `/v1/operators/{operator_id}/daily` | `operator_id!`, `day`, `limit`, `offset` | 200 `DailyCustomerListOut` | 401/422/503/404 | Daily List, WIB day and paging |
| POST `/v1/customers/search` | `CustomerSearchIn` | 200 `CustomerSearchOut` | 401/422/503/404 | Customer Search |
| GET `/v1/customers/status-counts` | — | 200 `CustomerStatusCountsOut` | 401/503 | Customer Search, status counts |
| GET `/v1/deduplication/preview` | `limit`, `offset`, `snapshot_id` | 200 `DedupePreviewOut` | 401/422/503/409 | Deduplicate, preview and paging |
| POST `/v1/deduplication/plans` | `Idempotency-Key!` + `DedupePlanIn` | 201/200 `DedupePlanOut` | 401/422/503/409 | Deduplicate, prepare |
| POST `/v1/deduplication/plans/{plan_id}/confirm` | `plan_id!`, `Idempotency-Key!` + `DedupeConfirmIn` | 202/200 `DedupeJobOut` | 401/422/503/404/409 | Deduplicate, confirm |
| GET `/v1/deduplication/jobs/{job_id}` | `job_id!` | 200 `DedupeJobOut` | 401/422/503/404 | Deduplicate, poll |
| POST `/v1/deduplication/jobs/{job_id}/cancel` | `job_id!` | 200 `DedupeJobOut` | 401/422/503/404/409 | Deduplicate, cancel queued job |
| POST `/v1/operators/{operator_id}/batches` | `operator_id!`, `Idempotency-Key!` + `BatchCreate` | 201/200 `BatchOut` | 401/422/503/404/409 | Batches, reviewed paste and replay |
| GET `/v1/batches` | `operator_id`, `status`, `limit`, `offset` | 200 `list[BatchOut]` | 401/422/503 | Dashboard, Batches, run setup |
| GET `/v1/batches/{batch_id}` | `batch_id!` | 200 `BatchOut` | 401/422/503/404 | Batches detail |
| DELETE `/v1/batches/{batch_id}` | `batch_id!` | 204 | 401/422/503/404/409 | Batches, confirm deletion |
| GET `/v1/batches/{batch_id}/items` | `batch_id!`, `state`, `skip_reason`, `limit`, `offset` | 200 `list[BatchItemOut]` | 401/422/503/404 | Batches detail with filters |
| POST `/v1/operators/{operator_id}/runs` | `operator_id!`, `Idempotency-Key!` + `RunCreate` | 202/200 `RunOut` | 401/422/503/404/409 | Runs, one operator |
| POST `/v1/runs` | `Idempotency-Key!` + `RunAllCreate` | 202/200 `RunAllOut` | 401/422/503/409 | Runs, all or selected operators |
| GET `/v1/runs` | `operator_id`, `status`, `limit`, `offset` | 200 `list[RunOut]` | 401/422/503 | Dashboard and Runs |
| GET `/v1/runs/{run_id}` | `run_id!` | 200 `RunOut` | 401/422/503/404 | Runs detail |
| GET `/v1/runs/{run_id}/items` | `run_id!` | 200 `list[RunItemOut]` | 401/422/503/404/409 | Runs, load masked rows |
| GET `/v1/runs/{run_id}/totals` | `run_id!` | 200 `RunTotalsOut` | 401/422/503/404/409 | Dashboard today and Runs totals |
| GET `/v1/runs/{run_id}/summary` | `run_id!`, `If-None-Match` | 200 `RunSummaryOut`, 304 | 401/422/503/404/409 | Runs summary, conditional polling |
| GET `/v1/runs/{run_id}/summary/customers` | `run_id!`, `group!`, `limit`, `offset`, `If-None-Match` | 200 `SummaryCustomersOut`, 304 | 401/422/503/404/409 | Runs summary group |
| POST `/v1/runs/{run_id}/cancel` | `run_id!` | 200 `RunOut` | 401/422/503/404/409 | Runs, queued-only cancel |
| GET `/v1/recovery/events` | — | 200 `RecoveryInventory` | 401/422/503 | Recovery inventory |
| GET `/v1/recovery/events/{event_id}` | `event_id!` | 200 `RecoveryDetail` | 401/422/503/404/409 | Recovery, review event |
| GET `/v1/recovery/events/{event_id}/customer-number` | `event_id!` | 200 `CustomerNumber` | 401/422/503/404/409/429 | Recovery, rate-limited reveal |
| GET `/v1/docs` | — | 200 Swagger HTML | 404 when disabled | None (G03) |
| GET `/v1/openapi.json` | — | 200 OpenAPI JSON | 404 when disabled | None (G03) |

Settings routes return a quoted `ETag`; PATCH needs `If-Match`. Batch and
single-run creation return `Location`. Summary reads support conditional
`ETag`. Recovery responses set `Cache-Control: no-store`. Reveal throttles
with `Retry-After`. OpenAPI omits some runtime headers and middleware
responses (such as body-limit errors), so HTTP tests must assert them from
the source.

### Desktop-only actions

From [`gui/src`](../../gui/src), the [GUI README](../../gui/README.md) and
the [contract projection](../../gui/contract-projection.txt):

- Unlock and change origin, remember/use/forget token, lock, theme,
  navigation, refresh, polling, backoff and hidden-window pause. A protected
  read validates a token before it is remembered.
- Dashboard: health, operator and latest-run links, open-batch count and WIB
  finished-run totals. No exact-day summary or worker heartbeat operation.
- Runs: filters, paging, report availability, conditional summary, group
  selection, on-demand rows and temporary authorized reveal. Live submit
  reviews destination, mode, operators, outside inputs, cap, batch state and
  recovery evidence, refreshes them before submitting, offers same-key replay
  or reconciliation after an ambiguous reply, and confirms cancel separately.
- Settings: history, version, preview, compare and reapply on a stale write.
  `SettingsDraft` in `gui/src/edit.rs` has no `database_queue_enabled` field,
  so the switch is display-only.
- Queue Preview, Daily List and Customer Search: operator selection, refresh,
  mask and reveal, fixed preview cap, date paging, presets, pasted numbers,
  sort, grouped counts and a settings check before raw reveal.
- Recovery: inventory, event detail, explicit reveal/hide with limited
  lifetime, cleared on navigation. Deduplicate: access check, paging, per-pair
  approval, allocation review, CLI-stopped attestation, separate-key confirm,
  job recovery, refresh and queued cancel.
- Help (in `gui/src/read_view.rs`) opens the GUI guide, API guide and desktop
  plan from a checkout. Backend controls (`gui/src/backend.rs`,
  `backend_view.rs`) choose a checkout, start the paired launcher, show
  bounded output and confirm stop or close. `--gui-control` and the
  stop/finished files belong to this launcher protocol.

## 2. Work packages

### Rules for every package

Copy this section into every worker brief.

1. Read `AGENTS.md` first. Work only in your own worktree and branch. Commit
   at each milestone; never merge, rebase or push `forge`, `development` or
   `main`. The coordinator merges.
2. Edit only your **owned files**. Do not edit a file in
   [Files reserved for W1–W4](#files-reserved-for-w1w4) or
   [Shared files](#shared-files-and-the-integrator). If you need a change
   there, send the integrator (through the coordinator) the exact diff and the
   test that needs it.
3. Do not change or delete an existing test. Add new tests in new files, or
   append new test functions to an owned test file. If an existing assertion
   must change, stop and send the coordinator the before/after mapping.
4. Test first: write the failing test, record the red run, then implement.
   For each guard listed under **Mutations**, invert or remove it once, show a
   test failing, then restore it. Record both in your activity note.
5. New behavior defaults off. A new CLI command is off by being opt-in. A new
   API route or field is off unless its capability switch (named in the
   package) is set; with every switch off the OpenAPI snapshot, the golden
   master and existing responses stay byte-identical. The owner approved one
   limited exception on 2026-12-23: the OpenAPI schema of the optional
   `rekap_policy` block of P4 (DEC-098). The rule holds for everything else.
6. Contract changes are additive only: new routes, new optional request
   fields, new response fields. Never rename, remove or change the type or
   status code of an existing field or route without owner approval.
7. Security on every new route or command: bearer auth (except health), no
   token, password, PIN, cookie, receipt ID, report ID or full customer
   number in responses, errors, logs, argv or stdout. Customer numbers are
   masked by default per API Q6; reveal uses only the existing approved
   reveal routes. Loopback origins only. Never contact the real shop.
8. Environment for every Python command (PowerShell):

   ```powershell
   $env:PYTHON_DOTENV_DISABLED = '1'
   $env:LOCALAPPDATA = '<scratch folder>'
   $env:PLAYWRIGHT_BROWSERS_PATH = 'C:\Users\user\AppData\Local\ms-playwright'
   uv sync --locked
   ```

   Never use API port 8765. Never open `.env`, `.env.local`, `backup/`,
   `reports/` or the quota-recovery folder. The PostgreSQL test cluster is
   used only by the worker the coordinator names.
9. Verification before `worker_done`, with results in your activity note
   `docs/activities/YYYY-MM-DD-<topic>.md`:

   ```powershell
   uv run --locked python -m pytest <your test files> --basetemp <scratch>
   uv run --locked ruff format --check .
   uv run --locked ruff check .
   uv run --locked mypy .
   uv run --locked python -m pytest --basetemp <scratch> --junitxml <candidate.xml>
   uv run --locked python -m scripts.compare_junit <forge-baseline.xml> <candidate.xml>
   npm exec --offline -- markdownlint-cli2 <changed .md files>
   ```

   Use `python -m pytest`, not the `pytest` console script, so the project
   root is importable. For GUI changes run in `gui/`: `cargo fmt --check`,
   `cargo clippy --all-targets --locked -- -D warnings`,
   `cargo clippy --all-targets --locked --features fixture -- -D warnings`
   and `cargo test --locked`.
10. New Python modules must pass the mypy strict settings. Ask the integrator
    to add them to the strict list in `pyproject.toml`; do not edit it.

### Files reserved for W1–W4

Parity packages never edit these. W1–W3 are on their branches now; the W4
rows apply only if the owner starts Phase 2/3 implementation from the
settlement plan `docs/plans/2026-12-06-plan-rekap-settlement-continuation.md`
on branch `refido/rekap-w4-plan`.

| Files | Owner | Parity impact |
| --- | --- | --- |
| `src/business_workflow/operator_run/rekap_*.py`, `account_runner.py`, `tests/harness/rekap_fixture.py`, `tests/harness/worker_shop.py`, `tests/integration/test_rekap_shadow.py` | W1, then W4-P1/P4/P6 | P4 reads the shadow config only through a new module |
| `src/database/quota_delivery/quota_journal.py`, `recover_quota.py`, `report_syncer.py`, `src/controllers/run_execution.py` | W2, then W4-P1/P3/P5 | P5 and P6 call public functions only; any extraction is requested from the W4 owner |
| `src/api/run_summary.py`, `src/api/rekap_shadow_summary.py`, `src/reporting/transaction_report_coordinator.py`, `gui/src/run_summary.rs`, `gui/src/read_view.rs` (summary part) | W3, then W4-P5 | Read-only for parity after W3 merges |
| `api_worker.py`, `src/database/app_store/batch_store.py`, run schema migrations | W4-P5 | The integrator serializes parity worker dispatch with W4-P5 |
| `src/web_automation/pages/sales_check_page.py`, `src/business_workflow/customer_transaction/transaction_processor.py` | W4-P2/P6 | None |

### Shared files and the integrator

One integrator (a single worker per merge batch, or the coordinator) owns the
files that every package would otherwise touch. Packages develop their routers,
controllers, GUI modules and tests in new files, test them directly (Python:
build a FastAPI app or call the controller in the test; Rust: unit tests in
the new module), and hand the integrator a small registration request.

| Shared file | Who edits it | Serialization |
| --- | --- | --- |
| `src/api/http/app.py` (router registration) | Integrator | One registration per merge, in merge order |
| `src/api/http/routes.py`, `src/api/http/models.py` | Integrator; packages use new modules instead | New models live in the package's router module unless shared |
| `api_worker.py` (job dispatch) | Integrator, after W4-P5 if that runs | One maintenance-job seam (step I1) for P5 and P6 |
| `db_query/migrations/` numbering | Integrator assigns the next number (007 onward) | W4 and parity share one sequence |
| `scripts/export_openapi.py`, `docs/api/openapi.json`, `tests/contract/test_api_openapi.py` | Integrator | Regenerate after each merged contract change |
| `gui/contract-projection.txt`, `gui/src/drift.rs` | Integrator | Regenerate with `cargo test --locked regenerate_api_contract_projection -- --ignored`; a change to `drift.rs` test logic needs owner approval |
| `gui/src/lib.rs`, `app.rs`, `model.rs`, `view.rs`, `controller.rs`, `controller/browse.rs`, `wire.rs`, `transport.rs`, `fixture.rs` | Integrator (P2 may edit `fixture.rs` in wave 1, see P2) | Module registration, navigation and shared wire types |
| `pyproject.toml` (mypy strict list), `.env.example`, `docs/guides/operator-api-guide.md`, `gui/README.md` | Integrator | Batched per merge |

**Step I1, maintenance-job seam.** Before P5 or P6 is wired, the integrator
adds a generic `taskbot_app.maintenance_job` table (kind, operator, scoped
idempotency key, request hash, state, allow-listed result code and counts,
timestamps) with an undo migration, a claim-and-run hook in `api_worker.py`
that dispatches by kind to a package-supplied handler, and tests for claim,
replay, cancel-while-queued and crash recovery. The deduplication job pattern
in `src/controllers/dedupe_execution.py` is the model. This step needs the
coordinator's PostgreSQL slot and owner approval with Parity Q9 or Q11.

**I1 additions for P10 and P11 (DEC-061).** The same table also carries the
job kinds `session_export` and `rekap_capture`, so no second migration is
needed for them: an `expires_at` column (a queued job not claimed in time
becomes `expired`), `max_attempts` fixed at 1 for these kinds, an
allow-listed audit field (client label, confirmation method, the Windows
account of the API process), and a partial unique index that allows one
shop-login job (`session_export` or `rekap_capture`) in `queued` or
`running` at a time. The claim hook starts these two kinds in a child
process with a 10-minute timeout, marks a job left `running` by a dead
worker `interrupted`, and never re-queues them. When a package switch is 0
the worker refuses its queued jobs with `capability_disabled`. (Not to be
confused with the wave-1 integration task, which was also called "I1".)

**Status 2026-12-22, I1.** Not built. Deduplication (`dedupe_job`, migration
006), recovery actions (`recovery_job`, 008) and manual correction
(`recovery_correction`, 009) each got their own table and claim code. Leave
those three as they are: moving them changes tables that hold live records and
gives their callers nothing. I1 serves only the new kinds: `database_init`,
`report_sync`, `session_export` and `rekap_capture`. The migration number is the next free
one at merge time, because several plans need one
([F811](../activities/2026-12-22-plan-audit.md#f811--verified--several-plans-need-the-next-migration-number)).
Until R14a is approved, I1 hooks into `supervise()` directly, as deduplication does today.

**Status 2026-12-23, I1.** Built with P6 as migration 011, `maintenance_jobs.py` and one hook in
`supervise()`. The table already has the rules for `session_export` and `rekap_capture`: the audit
fields, no second attempt, and one open shop-login job at a time. P10 and P11 still have to add
their handlers with the child process, the 10-minute timeout, and a refusal with their own switches
off. Until then the worker leaves these kinds alone.
([activity note](../activities/2026-12-23-database-maintenance.md))

### P1 · Terminal API client (G01, G02)

- **Goal.** One terminal command covers every existing operator operation
  through the current API, so the CLI matches the API and GUI. No route or
  contract change.
- **Owner gate.** Parity Q4 for phase A. Phase B (G02) moved to P12.
- **Owned files (new).** `src/api/terminal_client.py` (HTTP transport and
  request building), `src/api/terminal_commands.py` (command table and
  output), `scripts/taskbot_api.py` (argparse entry, run as
  `uv run --locked python -m scripts.taskbot_api`),
  `tests/unit/test_terminal_client.py`,
  `tests/contract/test_terminal_client_http.py`,
  `docs/guides/taskbot-api-cli.md`.
- **Commands.** `health`; `settings get|set|history`; `operators
  list|get|create|edit|remove|set-credentials`; `batches
  create|list|get|items|delete`; `runs start|start-all|list|get|items|totals|summary|group|cancel`;
  `customers preview|daily|search|counts`; `dedupe
  preview|prepare|confirm|job|cancel`; `recovery list|show|reveal`. Each maps
  to one row of the [API table](#api-operations-and-desktop-use) with the
  same filters and paging. The guide lists the mapping.
- **Behavior.** Use the standard library (`urllib.request`), no new
  dependency. Origin from `--origin`, default
  `http://127.0.0.1:<TASKBOT_API_PORT>`; refuse anything except literal
  loopback and never follow redirects. Token from `TASKBOT_API_TOKEN` or a
  hidden prompt, never an argument. Credentials only from a hidden prompt.
  Customer numbers for `batches create` and inline run input only from a file
  or stdin, never argv. Writes show a review and need `--yes` or an
  interactive confirmation. `settings set` reads the current `ETag`, shows
  the change and sends `If-Match`; on 412 it prints the server state and
  stops. Idempotent writes generate one key, print it, and `--replay-key KEY`
  resends only when the body hash matches a local record that holds the key
  and a SHA-256 of the body (no body text) under
  `%LOCALAPPDATA%\TaskBot\api-client`. Output is masked JSON or a table.
  `recovery reveal` uses the existing rate-limited route and prints nothing
  else. Exit codes: 0 success, 2 usage, 3 refused (4xx), 4 unavailable (5xx
  or no connection), 5 ambiguous write (sent, no reply; prints the replay
  key).
- **Tests first.** Unit tests with a fake transport per command group.
  HTTP tests start `create_app` with mocked controllers on an ephemeral
  loopback port, following `tests/contract/test_api_http.py` (import its
  helpers; do not edit it). Cases: bearer header sent, token absent from
  argv, stdout and logs, redirect refused, non-loopback origin refused, 412
  flow, 304 summary reuse, replay with the same body accepted, replay with a
  different body refused locally, masked output by default, exit codes.
- **Mutations.** Accept a non-loopback origin; follow redirects; skip the
  body-hash check on replay; print the token in a debug line.
- **Phase B (G02).** Superseded by [P12](#p12--standalone-run-history-g02);
  P1 does not build it. The original sketch was: a read-only index of standalone run
  folders from one configured root, with new files
  `src/api/standalone_runs.py`, `src/api/http/standalone_run_routes.py`,
  `tests/contract/test_api_standalone_runs.py` and GUI
  `gui/src/standalone*.rs`. Synthetic folders only; agents never open
  `reports/`. Proposed `GET /v1/standalone-runs` and
  `GET /v1/standalone-runs/{id}/summary` behind `TASKBOT_API_STANDALONE_RUNS=0`,
  returning masked summaries with source labels. Test traversal, reparse
  points, corrupt metadata and full-number removal.
- **Dependencies.** W3 merged. Runs in parallel with every other package.
- **Done when.** Every operation except the two docs endpoints has a command
  and a test, the guide is written and the checks pass.

### P2 · Desktop API docs action (G03)

- **Goal.** Help offers "API documentation" that opens the running backend's
  Swagger page, and "API schema" that opens `/v1/openapi.json`. No contract
  change.
- **Owner gate.** Parity Q6.
- **Owned files.** `gui/src/read_view.rs` (Help section only, after W3
  merges), `gui/src/read_transport.rs` (a docs availability probe),
  `gui/src/read_tests.rs` (append tests), and `gui/src/fixture.rs` for the
  docs routes during wave 1 only.
- **Behavior.** Probe `GET /v1/docs` without the bearer token. 200 enables
  the actions; 404 shows "API docs are turned off (`TASKBOT_API_DOCS`)";
  no reply shows "backend unavailable". Open the URL with the same mechanism
  Help already uses for guides. Never put the token or any query string in the
  opened URL. Only loopback origins.
- **Tests first.** Fixture scenarios for docs on, off and backend down;
  assert the opened URL is exactly `<origin>/v1/docs` or
  `<origin>/v1/openapi.json`.
- **Mutations.** Append the token to the URL; enable the button on 404.
- **Dependencies.** W3 merged. Parallel with P1, P3, P7. If `drift.rs`
  rejects a GUI path that is not in the schema, ask the integrator; changing
  that test needs owner approval.

### P3 · Desktop settings controls (G04)

- **Goal.** The GUI can set the settings-history limit and, once approved,
  turn the database queue on or off. Both use existing API fields.
- **Owner gate.** History limit: Parity Q6. Queue switch: Parity Q7 (DB6
  readiness); until answered, build only the history limit.
- **Owned files.** `gui/src/edit.rs`, `gui/src/edit_view.rs`,
  `gui/src/write_transport.rs`, `gui/src/controller/write.rs`,
  `gui/src/controller/write_policy.rs`, `gui/src/fixture/writes.rs`,
  `gui/src/write_tests.rs` (append tests). `wire.rs` already has
  `database_queue_enabled` in `SettingsPatch`.
- **Behavior.** History limit: a bounded selector within the route's
  `limit` range, remembered per session. Queue switch: a separate card, not
  part of the normal save. Turning it off shows that queued database runs
  will be cancelled with `database_queue_disabled` (Operator API Q13) and
  lists them from `GET /v1/runs?status=queued` when the run record shows the
  source. Needs a second confirmation. Turning it on states that database runs
  can then be queued. Uses `If-Match` and the existing 412 reapply flow.
- **Tests first.** Fixture tests: history limit sent and bounded; switch off
  needs two confirmations and sends only `database_queue_enabled`; 412
  shows the server state; switch hidden when the build flag or gate is off.
- **Mutations.** Send the switch inside the normal settings save; skip the
  second confirmation.
- **Dependencies.** W3 merged. Parallel with P1, P2, P7. P7 also touches
  Settings screens: P7 must not edit these files.

### P4 · Rekap shadow policy and diagnostics view (G05–G07)

- **Goal.** Let API and GUI users see, and if approved choose, whether a run
  uses the Rekap shadow comparison, and see the effective read bounds and
  logging levels.
- **Owner gate.** Parity Q8 for G05–G06 and Parity Q10 for G07. Not before
  the W1 pilot evidence (owner pilot 2026-12-08) is reviewed.
- **Recommended shape (for the owner to approve).** Phase A, read-only: the
  worker records the shadow switch and the seven bounds it actually applied
  in each run's summary metadata; the API returns them as an optional
  `rekap_policy` object in `RunSummaryOut`; Runs shows it next to W3's
  results block. Phase B, control: an optional `rekap_shadow: bool | null` on
  `RunCreate` and `RunAllCreate` (null keeps the deployment default), stored
  on the run and passed to the worker child. Bounds stay deployment-owned.
  Logging: an optional read-only `diagnostics` object (levels only, no file
  names) on `GET /v1/health` or a new authenticated route.
- **Owned files.** New `src/api/rekap_policy.py`,
  `tests/contract/test_rekap_policy.py`, GUI `gui/src/rekap_policy.rs` and
  `gui/src/rekap_policy_tests.rs`. Every other touched file (`api_worker.py`,
  `run_execution.py`, `run_summary.py`, run schema, `models.py`) is reserved
  to W1–W4 or the integrator, so P4 phase B runs inside W4-P5's slot or
  after it, through the integrator.
- **Tests first.** All switches off: summary and OpenAPI unchanged. Phase A:
  policy reflects the child environment the worker built, not the API
  process environment. Phase B: null keeps the deployment default, an
  explicit value reaches the child, values outside the bounds are refused,
  and the field cannot enable Phase 2 or 3.
- **Mutations.** Read the API process environment instead of the run's; let
  the run field override a bound.
- **Security.** No file paths, log contents, URLs, headers or browser state.
- **Dependencies.** W1 evidence, W3 merged, W4 boundary, integrator.
- **Status 2026-12-23.** Phase A is built
  ([activity note](../activities/2026-12-23-rekap-run-policy.md), DEC-098, F825). It differs from
  the shape above in four ways. The record is a file of its own in the operator's report folder,
  because it must exist before the first summary. The module is `src/shared/rekap_policy.py`,
  because the sale workflow writes it and may not import the API. With every switch off nothing is
  recorded, and the display says "not recorded", never "off". The summary of such a run is
  unchanged, but the OpenAPI documents gain the optional block. That breaks the line "summary and
  OpenAPI unchanged" above, and the owner approved it on 2026-12-23 as a limited exception
  ([proof and reason](../activities/2026-12-23-rekap-run-policy.md#the-openapi-exception)).
  The logging view (G07) was built earlier (DEC-063, DEC-064). Phase B is not built.
- **Status 2026-12-22 (history).** The evidence gate is met: pilot 6 compared all 200
  confirmed sales (F770). Phase A is ready to build. Nothing in `src/` or
  `gui/src/` records the applied policy yet. Phase B stays a later choice.

### P5 · Recovery actions (G09–G11)

- **Implementation, 2026-12-19.** [Activation and routes](../guides/operator-api-guide.md#enable-recovery-actions).
  The job ID is the request UUID. The drain route uses the selected event
  under the recovery prefix and delivers known outcomes for its operator.
  Each request binds the displayed operator and event state. The worker
  refuses stale jobs. Uncertain outcomes require inspection and never replay
  automatically. G11 updates quota recovery and the applicable hold. MC1 to
  MC6 cover further report correction. The original proposal follows.
- **Goal.** API and GUI equivalents of `recover_quota drain`, `confirmed`
  and `no-sale`, executed by the worker under the journal lease.
- **Owner gate.** Parity Q9. W2 merged and accepted.
- **Owned files (new).** `src/controllers/recovery_actions.py` (job
  handlers that call `drain_recovery`, `confirm_recovery` with a server-side
  approval callback, and `dismiss_no_sale`),
  `src/api/http/recovery_action_routes.py`,
  `tests/contract/test_api_recovery_actions.py`,
  `tests/unit/test_recovery_actions.py`. GUI: `gui/src/recovery.rs`,
  `recovery_transport.rs`, `recovery_view.rs`, `recovery_tests.rs`,
  `gui/src/controller/recovery.rs`, `gui/src/fixture/recovery.rs`.
- **Do not edit.** `recover_quota.py`, `quota_journal.py`,
  `report_syncer.py` (W2/W4). If a function must be split from its CLI
  printing, ask the coordinator to schedule it with W4-P3.
- **Contract (proposed, behind `TASKBOT_API_RECOVERY_ACTIONS=0`).**
  `POST /v1/operators/{operator_id}/quota-recovery/drain`,
  `POST /v1/recovery/events/{event_id}/confirmed` with
  `{receipt_time, expected_state}`,
  `POST /v1/recovery/events/{event_id}/no-sale` with
  `{expected_state, decision: "no_sale"}`, all with `Idempotency-Key!`;
  `GET /v1/recovery/jobs/{job_id}`. 202 on acceptance, 200 on exact replay
  or job read, 409 on stale state, a busy lease or a replay with a different
  body, 404 when the switch is off. Job result: state, allow-listed code and
  counts only.
- **GUI.** In Recovery: "Deliver known outcomes" per operator; on one
  event, separate "Confirm sale" (receipt time input, shows the attempt
  window) and "Record no sale" actions, each with a review and a second
  confirmation; job status with reconcile-before-resubmit after an uncertain
  reply. Existing reveal rules unchanged.
- **Tests first.** Receipt time before the attempt, in the future, without
  offset; event not open; wrong operator; lease held by a run (stays queued
  or 409); partial drain failure; replay same and different body; switch off
  gives 404 and an unchanged OpenAPI; GUI review dismissal and polling.
- **Mutations.** Drop the receipt-window check; skip the lease check; accept
  a replay with a different body.
- **Security.** Never return a receipt ID, journal payload, customer number
  or path. Writer role only. `Cache-Control: no-store`.
- **Dependencies.** W2, integrator step I1, Parity Q9. Parallel with P6
  (different files). Settlement automation stays with W4.

### P6 · Database maintenance (G12–G13)

- **Goal.** API and GUI equivalents of `db_management.py init` and
  `sync-report` for managed runs.
- **Owner gate.** Parity Q11.
- **Owned files (new).** `src/controllers/database_maintenance.py`,
  `src/api/http/database_maintenance_routes.py`,
  `tests/contract/test_api_database_maintenance.py`,
  `tests/unit/test_database_maintenance.py`, GUI
  `gui/src/maintenance.rs`, `maintenance_transport.rs`,
  `maintenance_view.rs`, `maintenance_tests.rs`,
  `gui/src/fixture/maintenance.rs`.
- **Do not edit.** `scripts/db_management.py` (reference only),
  `report_syncer.py`. This held for P6. The owner's answer to Database Q29 changed the command
  afterwards.
- **Contract (proposed, behind `TASKBOT_API_DB_MAINTENANCE=0`).**
  `POST /v1/database/init` (create missing approved tables in the
  provisioned database; never create the database) and
  `POST /v1/runs/{run_id}/sync-report` (re-sync that run's own report to its
  recorded table), both with `Idempotency-Key!` and the I1 job read. No
  path, upload or table override.
- **GUI.** Settings → Administration: "Initialize tables" with a review.
  Runs detail: "Re-sync report" with provenance, review and job status.
- **Tests first.** Auth; writer only; init repeated is a no-op; foreign or
  missing run; active run on the operator (409); duplicate request; path or
  table fields refused by the strict model; switch off gives 404.
- **Mutations.** Accept a table override; skip the active-run check.
- **Security.** No connection strings, report rows or paths in responses or
  logs. PostgreSQL checks only on the coordinator's allow-listed test
  database, in the assigned slot.
- **Dependencies.** Integrator step I1, Parity Q11. Parallel with P5.
- **Status 2026-12-22.** Approved, not built. It comes right after I1 and is
  its first user.
- **Status 2026-12-23.** Built behind `TASKBOT_API_DB_MAINTENANCE=0` (DEC-099). It also needs
  migration 010, because an added sale has no receipt and only the monthly history remembers it.
  The GUI files are in `gui/src/features/maintenance/`, and the file checks of the report are tested
  together with the database instead of in a separate unit file.
  [Activity note](../activities/2026-12-23-database-maintenance.md)
- **Status 2026-12-23, the command.** `sync-report` now follows the same evidence as the API and the
  GUI (Database Q29, DEC-102), so G13 has one set of rules. Files and `--table` stay with the command.
  [Activity note](../activities/2026-12-23-sync-report-command.md)

### P7 · Guided setup (G14)

- **Goal.** A first-run checklist in the GUI that walks through the existing
  Settings, Operators, credentials and Batches screens, so a new owner can do
  in the GUI what `import_env_settings.py` does. The `.env` import itself
  stays CLI-only.
- **Owner gate.** Parity Q12. The atomic import endpoint is not built unless
  approved.
- **Owned files (new).** `gui/src/setup.rs`, `gui/src/setup_view.rs`,
  `gui/src/setup_tests.rs`, and a section in a new
  `docs/guides/gui-first-run.md`. The integrator registers the module and
  the navigation entry.
- **Behavior.** Reads settings, operators and batches; shows which steps are
  done; each step opens the existing screen. No new API call.
- **Tests first.** Fixture states empty, partly configured and complete.
- **Mutations.** Mark the credentials step done when only the operator exists.
- **Security.** Never shows a credential or customer number.
- **Dependencies.** W3 merged. Parallel with P1, P2, P3.

### P8 · Deferred: backend lifecycle (G15)

No implementation until the owner answers Parity Q10. Recommended answer:
keep it local. The capture trigger (G16) that this package also held moved to
[P11](#p11--rekap-capture-trigger-g16) after DEC-061. If the owner approves
G15 later: an authenticated worker heartbeat (last poll time, no paths) in a
new route, after its source is proved. Process start and stop stay with the
desktop launcher (`taskbot_serve.py`, `gui/src/backend*.rs`).

**Status 2026-12-22.** Parity Q10 is answered, but its item (f), "keep the worker
heartbeat", can be read as "build it" or as "leave it as a separate topic".
[GUI Q8](2026-11-26-plan-owner-questions-and-answers.md#gui-q8--arti-persetujuan-heartbeat)
asks which. If it is built, it extends the existing worker state.

### Packages for DEC-061 (I2, P9–P12)

DEC-061 (2026-12-06) requires the DB2 preview, session export, the Rekap
capture start and standalone run history in the API and GUI. The briefs
below keep that intent and the safety rules that made the first version
recommend CLI-only. Findings F604–F608 in the
[D2 activity note](../activities/2026-12-06-parity-q1-q5-design.md) give the
source evidence. Three facts shape every brief:

- **One bearer token, no roles, no person (F604).** `require_token` in
  `src/api/http/auth.py` compares one `TASKBOT_API_TOKEN`. There is no reader
  or writer token, and the token does not say who sent a request. Any local
  process that holds it, including an agent or a script, can call every
  route. A "writer token" cannot gate anything until one exists, and a stored
  secret (file, Windows Credential Manager) is readable by every process of
  the same Windows user. P10 and P11 therefore need a factor that only the
  owner holds: step I2.
- **Two of the four features sign in to the shop (F605).** Session export and
  Rekap capture each start a fresh browser login with the operator's
  credentials. The shop allows one session per account (DEC-056), so either
  one would sign out a running TaskBot run or the owner's manual selling on
  that account. Both must take the operator's quota journal lease and refuse
  while a run for that operator is active.
- **The API process never imports `business_workflow` or `web_automation`
  (API Q1/Q2).** Browser work runs in the worker, through the I1
  maintenance-job seam, in a child process like `api_worker.py --execute`.

Every switch below is a bootstrap environment value read once at start-up,
not a runtime setting, so no API call can turn it on. With every switch at 0
the routers are not registered: OpenAPI, the golden master and existing
responses stay byte-identical, and the new routes answer 404.

### I2 · Owner-action confirmation (shared by P10 and P11)

**Built on 2026-12-23** ([activity note](../activities/2026-12-23-owner-action.md), DEC-100). Where the
code differs from the text below, the code and the note win:

- The rules are in `src/controllers/owner_action.py` and the verifier in
  `src/shared/owner_passphrase.py`, because the controllers of P10 and P11 call them. The GUI part is
  the folder `gui/src/features/owner_action/`.
- The lockout is not also kept in memory. The audit table alone decides, for every API process.
- The client labels are `gui`, `api` and `cli`, as in the job table of migration 011.
- There are two more outcomes: `challenge_unknown` and `challenge_mismatch`.
- A capture needs a day and an export refuses one (`422 invalid_day`).
- P10 and P11 queue their job with `OwnerActions.submit`. `maintenance_jobs.submit` refuses their two
  kinds without it. The shared part makes the job for the confirmed operator and day, and the worker
  reads them with `Target.of(job)`, never from its own clock.
- A second route closes a challenge after a lost answer and returns the job, if there is one. The GUI
  never sends an action twice, and so not a searched customer number either.

- **Goal.** A confirmation that only the owner can give, for actions that
  sign in to the shop. It makes an unintended start by an agent, a script or
  a replayed request fail closed.
- **Owner gate.** DEC-061 and Parity Q14 (the passphrase, its storage and the
  lockout).
- **Owned files (new).** `src/api/owner_action.py` (verifier, challenges,
  lockout, audit writes), `src/api/owner_action_setup.py` (local command that
  prints a verifier), `src/api/http/owner_action_routes.py`,
  `tests/unit/test_owner_action.py`,
  `tests/contract/test_api_owner_action.py`, GUI `gui/src/owner_action.rs`
  (passphrase dialog and challenge flow) and `gui/src/owner_action_tests.rs`.
  The integrator assigns the migration number for
  `db_query/migrations/<n>-owner-action.sql` and its undo file, written by
  this step.
- **Mechanism.**
  1. The owner runs `uv run --locked python -m src.api.owner_action_setup`
     once. It asks twice for a passphrase of at least 12 characters with a
     hidden prompt and prints one line,
     `TASKBOT_OWNER_ACTION_VERIFIER=scrypt$<n>$<r>$<p>$<salt>$<hash>`
     (standard-library `hashlib.scrypt`, n = 2^15, r = 8, p = 1, 16-byte
     salt). The owner pastes it into `.env`. The passphrase itself is never
     stored: not in `.env`, the database, the GUI's credential store or a log.
     Empty verifier: owner actions are unavailable (404), whatever their
     package switch says.
  2. `POST /v1/owner-actions/challenges` with `{action, operator_id, day}`
     returns 201 `{challenge_id, confirmation_text, expires_at}`. The text
     names the action, the operator label and the day, for example
     `capture operator_01 2026-12-06`. A challenge lives 120 seconds, is
     bound to the SHA-256 of its action, operator and day, and is used at
     most once. At most one open challenge per action.
  3. The action route (P10, P11) takes `challenge_id`, the typed
     `confirmation_text` and `owner_passphrase` in the JSON body (never the
     URL or a header that access logs print). The server checks, in this
     order: lockout, challenge exists, unexpired, unused and bound to the
     same request, text equal, passphrase verifies with
     `hmac.compare_digest` on the scrypt output. Any failure consumes the
     challenge.
  4. Five failed passphrases within 15 minutes lock owner actions for 15
     minutes (429 with `Retry-After`). The lockout is kept in the API
     process and also written to the audit table, so a restart does not
     reset it.
- **Audit.** New table `taskbot_app.owner_action_attempt`: time, action,
  operator, outcome (`accepted`, `wrong_passphrase`, `wrong_text`,
  `challenge_expired`, `challenge_reused`, `locked`), a client label taken
  from a `X-TaskBot-Client` header and capped to an allow-list (`gui`,
  `terminal`, `other`), and the Windows account the API process runs as.
  Never the passphrase, its hash, the token or the confirmation text.
  Retention 90 days. Because the bearer token does not identify a person,
  the audit records "confirmed with the owner passphrase", not a name.
- **Why not a GUI-only token.** A secret that the GUI can read without the
  owner (a file, Credential Manager) can be read by any process of the same
  Windows user, including an agent on this machine. The passphrase is the
  only factor that is not on disk. The GUI may not remember it.
- **Tests first.** Verifier parse and refusal of weak or malformed values;
  setup command with synthetic hidden input prints a verifier that verifies
  and never prints the passphrase; challenge expiry, reuse, binding mismatch
  (other operator, other day, other action); wrong text; wrong passphrase;
  lockout and its survival across an app restart; passphrase and token absent
  from responses, validation errors, `caplog` and the audit rows (planted
  sentinel values); empty verifier gives 404.
- **Mutations.** Accept an expired challenge; do not consume a challenge
  after a failure; skip the binding check; compare the passphrase output
  with `==` on text from the request instead of the scrypt digest; turn the
  lockout off.
- **Security.** All routes need the bearer token; `Cache-Control: no-store`;
  the challenge route never reveals whether the verifier is set beyond the
  404 of the switch. Tests use a synthetic verifier in a scratch
  environment; agents never set a verifier in the owner's `.env`.
- **Dependencies.** Integrator step I1 is not required for I2 itself, but the
  migration shares the numbering. PostgreSQL slot for the migration
  rehearsal (apply, check, undo, check).

### P9 · DB2 customer-selection preview (G17)

- **Goal.** API and GUI equivalents of
  `python -m src.database.customer_selection_preview`: both areas, the
  first-processing-day priority, the outside-area gate inputs, all rows with
  paging, and the day and manual comparisons. Read-only.
- **Owner gate.** DEC-061 (supersedes Database Q13 for the API and GUI).
  Parity Q15 (full numbers) and Q16 (day-comparison state) before the
  comparison routes; the list routes can start on DEC-061.
- **What already exists (F607).** `GET /v1/operators/{id}/queue-preview`
  already returns the inside-area DB2 order with names and numbers under
  `mask_nik`, capped at 100 rows, through the separate `DB_PREVIEW_USER`
  login. P9 adds what the CLI has and that route lacks; it does not change
  that route.
- **Owned files (new).** `src/database/db2_preview_views.py` (area and
  offset reads that reuse `preview_statement`, `preview_snapshot` and
  `OutsideSales` from `customer_selection_preview.py` unchanged),
  `src/controllers/db2_preview.py` (operator slot, masking, comparisons),
  `src/api/http/db2_preview_routes.py` (router and its models),
  `tests/unit/test_db2_preview.py`, `tests/contract/test_api_db2_preview.py`,
  `tests/integration/test_db2_preview_parity.py` (PostgreSQL slot only).
  GUI: `gui/src/db2_preview.rs`, `db2_preview_transport.rs`,
  `db2_preview_view.rs`, `db2_preview_tests.rs`,
  `gui/src/controller/db2_preview.rs`, `gui/src/fixture/db2_preview.rs`.
- **Do not edit.** `customer_selection_preview.py`,
  `operator_customer_views.py`, `customer_views.py` and the queue-preview
  route. If a helper must be shared, ask the integrator.
- **Contract (behind `TASKBOT_API_DB2_PREVIEW=0`).** All routes bearer-only,
  `Cache-Control: no-store`, errors from `CUSTOMER_VIEW_ERRORS`.
  - `GET /v1/operators/{operator_id}/db2-preview` with `area`
    (`inside`|`outside`, default `inside`), `first_processing_day` (default
    false), for `outside` only and then required: `inside_sales`,
    `outside_sales` (0–100,000) and `outside_state` (`open`|`closed`),
    `limit` (1–200, default 100), `offset` (0–100,000). 200
    `Db2PreviewOut`: `business_day`, `area`, `first_processing_day`,
    `eligible_count`, `review_count`, `total_count`, `outside_gate` (the
    CLI's gate text or null), `outside_target_reached` (bool, outside only),
    `limit`, `offset`, `order_token` (an HMAC of the ordered list under a key
    that lives only in the API process, so the GUI can see that the list
    changed between pages without learning anything) and `rows` (position or
    null, masked number, name, reason, the existing customer state fields).
    Outside inputs on an inside request, or missing on an outside request,
    give 422, as the CLI's argument errors do.
  - `POST /v1/operators/{operator_id}/db2-preview/manual-comparison` with
    `{area, first_processing_day, outside inputs, customer_numbers}`, where
    `customer_numbers` is one comma-separated string of at most 50,000
    entries (the batch format of API Q5). 200 with counts only, the CLI's
    lines as fields: manual entries, duplicates, eligible preview, compared
    prefix, shared, manual only, preview only, manual-only reasons with
    counts, `relative_order` (`matches`|`differs`), `exact_match`. The list
    is POSTed so it never appears in a URL or an access log; it is never
    stored, logged or echoed, and an invalid entry gives 422 without the
    value.
  - `POST /v1/operators/{operator_id}/db2-preview/day-comparisons` opens a
    comparison: reads the opening snapshot and returns 201
    `{comparison_id, business_day, eligible_count, expires_at}`.
    `POST /v1/db2-preview/day-comparisons/{comparison_id}/close` with the
    closing outside inputs (outside area) reads the closing snapshot and
    returns the CLI's aggregates: eligible before and after, added, removed,
    removal reasons with counts, retained with a changed reason,
    `relative_order` (`unchanged`|`changed`). `DELETE` on the comparison
    discards it. A closing read on a different WIB day gives 409
    `wib_day_changed` and discards it, as the CLI does.
- **Day-comparison state.** The opening snapshot is the only state P9 keeps.
  It lives in API process memory, never on disk or in the database: per
  customer an HMAC-SHA-256 under a random per-comparison key, plus position
  and reason. One open comparison per operator (409 `comparison_open`); it
  expires at the end of the WIB day or after 12 hours, whichever is first;
  an API restart discards it (the GUI says "start again"), as closing the
  terminal ends the CLI comparison.
- **Full numbers (decision).** Rows follow `mask_nik` exactly like the
  existing queue preview, daily list and search (API Q6 and the owner's
  answer "similar to the report folder"). Masking is on by default. Full
  numbers appear only when the owner has turned `mask_nik` off through
  Settings, which is an explicit, `If-Match`-checked and recorded change in
  the settings history. P9 adds no second reveal path: there is no writer
  token to gate it (F604), and a preview-only reveal would disclose more
  than the approved screens. If the owner wants a per-row reveal while
  masking is on, Parity Q15 offers one behind the I2 passphrase. The
  comparison routes never return a number in either mode, as the CLI prints
  counts only.
- **Never logged or cached.** `Cache-Control: no-store`; no row, number or
  name in a log line (an `info` line may carry operator label and counts);
  the uvicorn access log sees only query parameters without numbers; the
  GUI keeps rows in memory, masks them on screen by default even when the
  server sends full numbers (the existing Queue Preview reveal pattern with
  its settings check), and clears them on Lock, navigation and operator
  change. Manual lists are cleared from the GUI text field after sending.
- **Preview never changes the queue.** Every read goes through
  `preview_snapshot`, which opens a `REPEATABLE READ, READ ONLY` transaction
  as `DB_PREVIEW_USER` and refuses unless that role can only `SELECT` both
  operator tables. The app database is read only for the operator slot and
  `mask_nik`. No batch, run, setting or operator row is written.
- **Paging and limits.** At most 200 rows per page, offset up to 100,000;
  each page is a fresh snapshot, and `order_token` and the counts show when
  the list moved between pages. The DB2 statement still classifies the whole
  table per request, like the CLI; a statement timeout of 10 seconds bounds
  it (the `statement_timeout_ms` argument that recovery already uses).
- **GUI.** Queue Preview gains a "DB2 preview" mode (the integrator adds the
  tab): area, first day and outside inputs, paging with a "list changed"
  notice, the outside gate and 30 % warning, a "Compare with my list" panel
  (paste, send, show counts, clear the field) and a "Compare today" panel
  (open, a reminder to run the final sync, close with the closing outside
  inputs, show aggregates, discard).
- **Tests first.** Unit: area and outside gate parity with `OutsideSales`
  (gate text, capacity, 30 % warning), outside inputs required and refused
  as in `_parse_arguments`, masking under `mask_nik` on and off, manual
  comparison counts equal the CLI's `_compare_manual` for the same synthetic
  rows, day comparison counts equal `_compare_day`, WIB day change, one open
  comparison per operator, expiry, restart loses state. Contract: switch off
  gives 404 and an unchanged OpenAPI snapshot; bearer required; `no-store`
  on every route; a planted synthetic number in the manual list is absent
  from responses, errors and `caplog`; 422 errors carry no value.
  Integration (coordinator's PostgreSQL slot, synthetic rows only): API rows
  equal `capture_preview` rows for both areas; a checksum of both operator
  tables and of `taskbot_app` is unchanged after every route.
- **Mutations.** Return the raw number while `mask_nik` is on; keep the
  manual list in a module variable or log it; let the outside inputs default
  instead of being required; let `close` succeed on another WIB day; read
  through the writer login instead of `DB_PREVIEW_USER`.
- **Security.** No full number in comparisons, ever; no customer data in
  logs; the routes reuse the preview login's privilege check and are
  unavailable (503 `preview_unavailable`) without it.
- **Dependencies.** None beyond the switch. Parallel with every package;
  PostgreSQL slot only for the integration test.

### P10 · Session export (G18)

- **Goal.** Start `user_sessions.py`'s export for one registered operator
  from the API and GUI. The worker writes the artifacts to one fixed private
  folder on this machine; the API returns only a name and counts.
- **Owner gate.** DEC-061, Parity Q14 (I2), Q17 (folder, retention,
  download) and Q19 (manual selling warning).
- **Owned files (new).** `src/controllers/session_export_job.py` (job
  request, handler, retention purge), `src/api/http/session_export_routes.py`,
  `tests/unit/test_session_export_job.py`,
  `tests/contract/test_api_session_export.py`,
  `tests/integration/test_session_export_job.py` (loopback dummy shop only).
  GUI: `gui/src/session_export.rs`, `session_export_transport.rs`,
  `session_export_view.rs`, `session_export_tests.rs`,
  `gui/src/controller/session_export.rs`,
  `gui/src/fixture/session_export.rs`.
- **Do not edit.** `user_sessions.py`, `export_session.py` and
  `export_service.py`: the handler calls `export_account_session(config,
  output_dir)` unchanged, so the CLI keeps its behavior and its tests.
  Status 2026-12-22: the handler uses the modules where they are today. If
  [R12](2026-11-25-plan-project-structure.md#r11r16--revised-after-the-december-22-review)
  is approved first, it uses `src/session_export` instead.
- **Contract (behind `TASKBOT_API_SESSION_EXPORT=0` and an I2 verifier).**
  - `POST /v1/operators/{operator_id}/session-exports` with
    `Idempotency-Key!` and `{challenge_id, confirmation_text,
    owner_passphrase}` (I2 action `session_export`). 202 `SessionExportJobOut`;
    200 on exact replay (the same job, never a second export); 409 on a
    replay with a different body, an active run for the operator, or another
    shop-login job queued or running; 403 on a failed I2 check; 429 when
    locked.
  - `GET /v1/session-exports/jobs/{job_id}`: `state` (`queued`, `running`,
    `succeeded`, `failed`, `refused`, `expired`, `interrupted`), an
    allow-listed `result_code`, and on success `export_name`.
  - `GET /v1/session-exports`: the retained exports with `export_name`,
    `operator_id`, `created_at`, `expires_at`, `files` (the fixed file
    names) and counts (`cookie_count`, `xhr_count`, `local_storage_items`,
    `session_storage_items`, `storage_origins`).
  - `DELETE /v1/session-exports/{export_name}`: 204, deletes the folder
    early. Bearer only, because deleting reduces exposure.
- **Never in an HTTP body.** Cookie names or values, storage keys or values,
  XHR URLs, headers or bodies, the profile, absolute paths, the shop URL or
  page title. The response models have no free-form field. The GUI offers
  "Open folder" only when its backend is the local launcher on this machine,
  and otherwise shows the name and the fixed location.
- **Where and how long.**
  `%LOCALAPPDATA%\TaskBot\session-exports\<operator>\<WIB timestamp>`, created with the journal's private-directory
  routine (`0o700` on POSIX; on Windows the per-user profile ACL that
  `%LOCALAPPDATA%` inherits), never under the repository or `reports/`.
  Retention: one export per operator (a new successful export deletes the
  older one) and 24 hours at most; the worker purges at start, before each
  export and hourly. Deletion is best effort on SSDs; the guide says so.
- **No export while a run uses that session.** The handler first opens the
  operator's `QuotaJournal` (the exclusive lease that already keeps the
  worker and `main.py` off one operator, API Q9), then checks
  `run_store.active_operator_ids` and refuses with `operator_busy` if a
  run is active. Lease first, then the database check: a run claimed after
  the lease is taken is skipped by `claim_runs` and stays queued. The lease
  is held until the browser closes. Only one shop-login job (P10 or P11)
  runs at a time across all operators (a partial unique index from I1).
- **Execution.** I1 job kind `session_export`. The worker starts a child
  process (as `--execute` does), builds the operator's `Config` from the
  registry and decrypted credentials through the same public path the run
  environment uses, applies the runtime `headless` setting, and calls
  `export_account_session`. Max one attempt: a crash or a 10-minute timeout
  ends as `failed` or `interrupted` and is never retried. A queued job not
  claimed within 5 minutes becomes `expired`, so a worker restart never
  starts a forgotten export later.
- **Audit.** The I1 job row (kind, operator, requested time, client label,
  "confirmed with owner passphrase", result code) and the I2 attempt row.
- **GUI.** A new "Shop tools" page (the integrator adds the navigation
  entry) with "Export session": operator picker, a review that says the
  export signs in to the shop and signs out any other session on that
  account, lists queued or running runs for the operator from
  `GET /v1/runs`, and shows where the files go and when they are deleted;
  then the I2 dialog (typed text and passphrase); then job status, the
  retained exports and "Delete now".
- **Tests first.** Unit with a fake exporter that writes synthetic files
  containing planted sentinel cookie and storage values: no sentinel in any
  response, job row, audit row or `caplog`; lease held gives
  `operator_busy`; active run gives 409; second shop-login job gives 409;
  replay same body returns the same job and the exporter runs once; replay
  different body gives 409; retention keeps one per operator and purges
  after 24 hours; queued expiry; crash gives `interrupted` with no rerun;
  switch off or empty verifier gives 404 and an unchanged OpenAPI. One
  integration case runs the real `export_account_session` against the
  loopback dummy shop (import an existing dummy-shop fixture, do not edit
  it) and proves it writes only under the scratch `LOCALAPPDATA`. No test
  runs the real exporter against a dummy shop today
  (`tests/contract/test_user_sessions.py` uses fakes, F608).
- **Mutations.** Add a cookie value to the result counts; skip the lease;
  check the database before taking the lease; skip the I2 check; skip the
  retention purge; retry a failed job.
- **Security.** Real-shop exports are owner actions; agents and tests never
  run one against the real shop. Writer database role only in the worker.
  `Cache-Control: no-store`.
- **Dependencies.** I1 (job seam with the two new kinds and the single
  shop-login index), I2, PostgreSQL slot. Parallel with P11 except for
  their I1 registrations.

### P11 · Rekap capture trigger (G16)

Replaces the capture half of P8. P8 keeps only G15.

- **Built on 2026-12-24** ([activity note](../activities/2026-12-24-rekap-capture.md)). Different from this
  brief: `day` is required; the result codes are `capture_failed`, `browser_missing` and `took_too_long`
  instead of `browser_error` and `timeout`; a queued run is a warning and only a running one refuses, as in
  P10; the GUI files are in `gui/src/features/rekap_capture/`; and there are two edits outside the list, an
  option `private_input` of `PlaywrightSession` and its use in `scripts/rekap_capture.py`. The private
  channel is a named pipe of the worker.
- **Goal.** The owner can start one `scripts/rekap_capture.py` capture for
  one operator and day from the GUI (and the API it uses), with the CLI's
  read-only guards and sanitized output. Agents still never start one
  (DEC-051, DEC-061).
- **Owner gate.** DEC-061, Parity Q14 (I2), Q18 (search mode, day range,
  what the API returns) and Q19 (manual selling warning).
- **Owned files (new).** `src/controllers/rekap_capture_job.py`,
  `src/api/http/rekap_capture_routes.py`,
  `tests/unit/test_rekap_capture_job.py`,
  `tests/contract/test_api_rekap_capture.py`,
  `tests/integration/test_rekap_capture_job.py` (loopback merchant from
  `tests/integration/test_rekap_capture.py`, imported, not edited). GUI:
  `gui/src/capture.rs`, `capture_transport.rs`, `capture_view.rs`,
  `capture_tests.rs`, `gui/src/controller/capture.rs`,
  `gui/src/fixture/capture.rs`.
- **Allowed edit.** In `scripts/rekap_capture.py`, move the URL and account
  check out of `main()` into a public `shop_target_allowed(url)` without
  changing behavior, so the job uses the same rule. Every existing capture
  test must pass unchanged. No other edit to `scripts/rekap_capture*.py`.
- **Contract (behind `TASKBOT_API_REKAP_CAPTURE=0` and an I2 verifier).**
  - `POST /v1/operators/{operator_id}/rekap-captures` with
    `Idempotency-Key!` and `{day, search, challenge_id, confirmation_text,
    owner_passphrase}` (I2 action `rekap_capture`, bound to operator and
    day). `day` is a WIB date from 31 days ago to today, or null for the
    CLI's default. `search` is an optional customer number (Parity Q18,
    DEC-065). Status codes as in P10.
  - **Rules for `search`** (updated 2026-12-22; the first version of this
    brief left it out). The number is sent once and kept only in the memory of
    the worker process. It is never in the job table, the stored request hash,
    a log, a file, a response or a validation error. The job row stores only
    that a search was requested. Results show counts and masked numbers.
  - **Open design point, settle it before building.** The API and the worker
    are separate processes, so the number needs a private channel between
    them. A database row, a file, an environment variable or a command-line
    argument breaks the rule. Compare a Windows named pipe limited to the same
    user with a one-time read over loopback. If the number is lost, for
    example because the API restarts first, the job ends as `search_lost` and
    never runs without the search.
  - `GET /v1/rekap-captures/jobs/{job_id}`: state, allow-listed
    `result_code` (`completed`, `incomplete`, `leak_refused`,
    `operator_busy`, `target_refused`, `browser_error`, `timeout`,
    `interrupted`, `expired`), and the CLI's summary counts (`pages`,
    `requests`, `blocked_non_get`, `incomplete`, `stopped_reason`,
    `click_failure_detail`), plus `capture_name` (the timestamp folder name)
    when published. On a leak refusal only the hit counts per category,
    never the CLI's `leak_match` detail lines.
  - No route returns `capture.json` or its path. The owner opens the folder
    locally and reviews it before sharing, as DEC-051 requires.
- **Guards (the CLI's, unchanged).** The job calls `capture_operator` and
  `Capture.publish`: service workers blocked, downloads refused, login origin
  check, GET-only after login (`enable_read_only`), the navigation allow-list,
  and the leak scan that publishes nothing on a hit. Two guards live in
  `main()`, not in `capture_operator`, so the job repeats them: the child
  process removes `DEBUG`, `DEBUG_FILE` and `PWDEBUG` before the browser
  starts, and `shop_target_allowed` refuses a non-HTTPS URL, user info, a
  fragment or a query. Output goes under
  `%LOCALAPPDATA%\TaskBot\rekap-capture`, as from the CLI.
- **One capture at a time, never while TaskBot runs that operator.** The I1
  partial unique index allows one shop-login job (P10 or P11) queued or
  running at a time. The handler takes the operator's journal lease first and
  then refuses if a run is active, as in P10. The review in the GUI also
  warns that the capture signs out a manual selling session on the account.
- **No retry, no schedule, no automation.** One attempt; crash or 10-minute
  timeout ends the job and never re-queues it; a queued job expires after
  5 minutes; an exact replay returns the same job and never starts a second
  capture; no route accepts a time, a repeat or a list of operators. Nothing
  else in TaskBot creates this job kind.
- **How an agent or script cannot start it unintentionally.** In order:
  the bootstrap switch defaults to 0 and lives in `.env`, which agents never
  read or edit, and no API call can set it; the I2 verifier is empty by
  default; the passphrase exists only in the owner's head; each challenge is
  single-use, 120 seconds, bound to operator and day; the typed confirmation
  text must match; the P1 terminal client gets no capture command
  (Parity Q21); tests use a fake capture runner or the loopback merchant
  with a synthetic verifier in a scratch environment. A process that holds
  both the token and the passphrase is, by definition, acting for the owner.
- **Audit.** The I1 job row: operator, day, requested and finished time,
  client label, "confirmed with owner passphrase", result code and counts.
  The I2 attempt row for every try, accepted or not.
- **GUI.** On "Shop tools": "Start Rekap capture" with operator and day; a
  review that names DEC-051 (read-only report pages, owner reviews output),
  shows active or queued runs for the operator and blocks while one exists;
  the I2 dialog; job status with the counts; "Open folder" only for a local
  backend. No retry button: a new capture needs a new review and passphrase.
- **Tests first.** Fake runner: lease held, active run, second job, replay,
  expiry, crash without rerun, timeout, leak refusal publishes nothing and
  returns counts only, target refusal for each URL shape that `main()`
  refuses, switch off and empty verifier give 404 and an unchanged OpenAPI,
  no planted sentinel (customer number, email, PIN, cookie) in responses,
  rows, files, process arguments or `caplog`, also for the `search` value and
  its hash; a lost `search` value ends the job. Loopback merchant: the job publishes the same
  `capture.json` shape as `capture_operator` does in the existing test, under
  the scratch `LOCALAPPDATA` only, and the network log shows GET-only after
  login.
- **Mutations.** Skip the lease; let a failed job re-queue; let an expired
  queued job run; skip the I2 check; publish despite leak hits; accept an
  HTTP shop URL.
- **Security.** Real-shop captures run only when the owner starts them;
  agents never do, and verification uses the loopback merchant. Responses
  carry no path, URL, receipt ID, report ID or customer data.
- **Dependencies.** I1, I2, PostgreSQL slot. Not during a supervised W1/W4
  pilot on the same operator.
- **Also useful for settlement.** A capture with search is one way to get the
  missing evidence for a detail with more than one page
  ([Rekap pilot Q11](2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q11--bukti-detail-rekap-lebih-dari-satu-halaman)).

### P12 · Standalone run history (G02)

Replaces P1 phase B.

- **Goal.** Runs started with `main.py` appear in the API and GUI as a
  read-only, counts-only history from one configured reports folder.
- **Owner gate.** DEC-061 and Parity Q20 (window, labeling, no deletion).
- **What already exists (F606).** `read_run_totals` in
  `src/api/run_totals.py` already reads a run folder's `run_meta.json` and
  per-operator `summary.json` and returns counts, statuses, times and
  operator labels only. Managed runs write `run_meta.json` into the same
  `reports_root` as `main.py` (`api_worker.py` calls `_write_run_meta`), so a
  folder is "standalone" only by not being linked to a managed run's
  `report_run_id`.
- **Owned files (new).** `src/api/standalone_runs.py` (bounded scan and
  linkage), `src/api/http/standalone_run_routes.py`,
  `tests/unit/test_standalone_runs.py`,
  `tests/contract/test_api_standalone_runs.py`. GUI:
  `gui/src/standalone_runs.rs`, `standalone_runs_transport.rs`,
  `standalone_runs_view.rs`, `standalone_runs_tests.rs`,
  `gui/src/controller/standalone_runs.rs`,
  `gui/src/fixture/standalone_runs.rs`.
- **Contract (behind `TASKBOT_API_STANDALONE_RUNS=0`).**
  - `GET /v1/standalone-runs` with `days` (1–92, default 7), `status`,
    `limit` (1–100, default 50), `offset`. 200 `{window_days,
    folders_examined, truncated, total, rows}`; each row: `report_run_id`,
    `started_at`, `ended_at`, `status`, `finished`, operator labels and the
    `completed`, `skipped`, `failed` sums.
  - `GET /v1/standalone-runs/{report_run_id}`: the `RunTotalsOut` shape from
    `read_run_totals`. 404 for a folder linked to a managed run (those keep
    their own routes) or outside the window.
- **Root.** The API's `ControllerContext.reports_root` only (the repository's
  `reports/`, where `main.py` of the same checkout writes). No request
  parameter, setting or environment value can point it elsewhere. A
  `main.py` run from another checkout is not shown; the guide says so.
- **Bounded scan.** Only `<root>/YYYY/MM/DD/<YYYYMMDD_HHMMSS_xxxx>` names
  that match the existing patterns and fall in the window; at most 1,000
  run folders examined per request (`truncated=true` beyond); no symbolic
  link, junction or other reparse point is followed (`os.lstat`,
  `FILE_ATTRIBUTE_REPARSE_POINT`); every resolved path must stay under the
  resolved root; `run_meta.json` above 256 KiB or unreadable is listed as
  `unreadable` with no counts. Linkage is one query on `report_run_id` for
  the examined names.
- **Masked summaries, no raw rows.** Counts, statuses, times and operator
  labels only, through `read_run_totals`. Labels that do not match
  `OPERATOR_ID_PATTERN` are shown as `operator_<n>`. Never `items.jsonl`,
  CSV rows, `summary.json` lists, `status_reason` text, names, numbers or
  paths. `Cache-Control: no-store`.
- **Retention.** TaskBot deletes no report folder: they are the owner's
  files (Structure Q6, Operator API Q19). The API shows at most the last 92
  days (about the 90-day batch retention, with room for month boundaries).
- **GUI.** Runs gains a "Started outside the API" list (the integrator adds
  the tab) with window, status filter, paging and a details pane with the
  per-operator counts. No report rows, no reveal.
- **Tests first.** Synthetic folders in `tmp_path` only (agents never open
  `reports/`): window bounds, the 1,000-folder cap, junction and symlink
  refusal (Windows junction created with `mklink /J` in the scratch folder
  when available, else skipped with a reason), traversal names, oversized
  and corrupt `run_meta.json`, linked folders excluded, a planted synthetic
  number and email in `summary.json` absent from responses, switch off gives
  404 and an unchanged OpenAPI.
- **Mutations.** Follow a junction; drop the window bound; include linked
  folders; pass `status_reason` through.
- **Security.** Read-only; no write anywhere; bearer only.
- **Dependencies.** None beyond the switch. Parallel with every package.

## 3. Parallel schedule and merge order

| Wave | Runs at the same time, each in its own worktree | Starts when | Merge order |
| --- | --- | --- | --- |
| 0 | Coordinator merges W3 (and W1, W2 when accepted), regenerates OpenAPI and the projection, records the baseline commit and test IDs | Now | W3 first |
| 1 | P1 phase A, P2, P3 (history limit), P7. Merged into `forge` on 2026-12-06 | W3 merged and Parity Q4/Q6/Q12 answered | P1, then P2, then P3, then P7; the integrator registers GUI modules after each |
| 1b | P9 (lists first, comparisons after Parity Q15–Q16), P12 | DEC-061; P12 also Parity Q20. Can start now, beside waves 2–3 | P12, then P9 |
| 2 | Integrator step I1; then P5 and P6 in parallel | W2 merged, Parity Q9/Q11 answered, PostgreSQL slot assigned | I1, then P5, then P6, one contract regeneration each |
| 2b | Step I2, beside I1 | DEC-061 and Parity Q14; PostgreSQL slot for its migration rehearsal | I1 and I2 in either order, one migration number each |
| 3 | P3 queue switch, P4 phase A | Parity Q7 (DB6) and Q8 answered, W1 pilot evidence reviewed | P3 switch, then P4 phase A |
| 4 | P4 phase B | Parity Q8 answered; P4 B serialized with W4-P5 | After W4-P5 if it runs |
| 5 | P10 and P11 in parallel | I1 (with its DEC-061 additions) and I2 merged; Parity Q17 and Q19 (P10), Q18 and Q19 (P11) answered | P10, then P11; the integrator registers both job kinds and the "Shop tools" page |
| — | P8 (G15 only) | Only if the owner approves Parity Q10 | Last, separate go/no-go |

Wave 1 packages touch disjoint files: P1 is Python only, P2 owns
`read_*` and `fixture.rs`, P3 owns `edit*`, `write*` and
`fixture/writes.rs`, P7 owns new `setup*` files. Their only shared edits are
registrations, which the integrator does at merge.

P9–P12 and I2 also own only new files (`db2_preview*`, `session_export*`,
`rekap_capture_job*` and `capture*`, `standalone_run*`, `owner_action*`),
plus P11's one allowed extraction in `scripts/rekap_capture.py`. P10 and P11
share the I2 GUI dialog and the I1 job table, so they merge one after the
other. P9 and P12 touch no job, migration or worker code and can merge
whenever their checks pass. Real-shop runs of P10 or P11 happen only when
the owner starts them after the merge; verification uses the loopback dummy
shop and merchant.

At each merge the integrator runs the package's focused tests, regenerates
`docs/api/openapi.json` and `gui/contract-projection.txt` if the contract
changed, runs the full default suite against the previous merge by test ID
with `python -m scripts.compare_junit`, Ruff, mypy and the GUI checks, and the
all-off golden master. Rollback: turn the package's switch off; queued jobs
stay readable and finish or are cancelled under the existing recovery rules;
the CLI paths remain.

## 4. Owner questions

Proposed IDs for the coordinator to register in the owner Q&A file.

### Parity Q1 · DB2 customer-selection preview stays CLI-only

**Q:** Keep the DB2 preview (including its comparison and outside modes)
CLI-only under Database Q13?

**S:** Yes. It shows real customers. The API's queue preview already gives
the approved, masked view.

**A:** Decided 2026-12-06 (DEC-061): available in the API and GUI. Designed as P9.

### Parity Q2 · Session export stays CLI-only

**Q:** Keep `user_sessions.py` session export CLI-only?

**S:** Yes. Cookies and browser storage are credentials and stay out of any
API.

**A:** Decided 2026-12-06 (DEC-061): available in the API and GUI. Designed as P10 and I2.

### Parity Q3 · Rekap capture from the GUI or API

**Q:** Should the GUI or API be able to start a Rekap capture (G16)?

**S:** No for now. Keep the owner-run CLI (DEC-051/059). If wanted later, only
a local GUI button that is an explicit owner action with the same read-only
guards, no HTTP route, no retry and no unattended run.

**A:** Decided 2026-12-06 (DEC-061): available in the API and GUI. Designed as P11 and I2.

### Parity Q4 · Terminal client for the API

**Q:** Add a first-party terminal command (`python -m scripts.taskbot_api`)
that covers every existing API operation (G01)?

**S:** Yes. It uses only existing routes, keeps the token and customer
numbers out of command arguments, and leaves `main.py` unchanged.

**A:**

### Parity Q5 · Standalone run history in the API and GUI

**Q:** Should runs started with `main.py` (not through the API) appear in the
API and GUI (G02)?

**S:** Not yet. Keep them local. If wanted, a read-only index of one
configured folder with masked summaries and a retention rule, as a separate
approval.

**A:** Decided 2026-12-06 (DEC-061): available in the API and GUI. Designed as P12.

### Parity Q6 · API docs and settings-history limit in the GUI

**Q:** May the GUI open the backend's API docs and schema (when docs are
enabled) and let the owner choose how much settings history to load (G03,
G04)?

**S:** Yes. Both use existing endpoints and no new data.

**A:**

### Parity Q7 · Database queue switch in the GUI

**Q:** May the GUI turn the database queue on and off (G04)? Turning it off
cancels queued database runs (Operator API Q13).

**S:** Only after DB6 is approved. Then as a separate card with two
confirmations that lists the runs it will cancel.

**A:**

### Parity Q8 · Rekap shadow control and bounds

**Q:** Should the API or GUI show or choose the Rekap shadow switch and its
seven read bounds (G05–G06)?

**S:** After the Monday pilot and W3: first show what each run actually used
(read-only). Later, if wanted, a per-run on/off choice. Keep the bounds
deployment-owned. Never let this field enable Phase 2 or 3.

**A:**

### Parity Q9 · Recovery actions in the API and GUI

**Q:** Approve API and GUI actions for drain, confirmed sale and no sale
(G09–G11), run by the worker under the journal lease, with the contract in P5?

**S:** Yes, after W2 is accepted. Settle one event at a time with a review
and a second confirmation; keep an undated or uncertain event open. Keep the
CLI unchanged.

**A:**

### Parity Q10 · Diagnostics, logging and backend lifecycle

**Q:** Which logging, browser diagnostics and process controls belong in the
API or GUI (G07, G08, G15)?

**S:** Show logging levels read-only if useful. Keep interaction debug and
pause, log storage, server bind, bootstrap secrets and process start/stop
local. A worker heartbeat needs its own approval.

**A:**

### Parity Q11 · Database initialization and report re-sync

**Q:** Approve `POST /v1/database/init` and
`POST /v1/runs/{run_id}/sync-report` (G12–G13) as in P6?

**S:** Yes, limited to creating missing approved tables in the existing
database and re-syncing a managed run's own report. Keep database creation,
file uploads and table overrides CLI-only.

**A:**

### Parity Q12 · Guided setup

**Q:** Should the GUI have a guided first-run setup (G14)?

**S:** Yes, as a checklist over the existing screens. Keep the `.env` import
CLI-only. An atomic import endpoint needs separate approval.

**A:**

### Parity Q13 · Local developer tools

**Q:** Keep test harnesses, `compare_junit`, `export_openapi`, native shell
actions and bootstrap key generation as local tools only?

**S:** Yes. They have no operator use and some handle secrets.

**A:**

### Parity Q14 · Owner passphrase for actions that sign in to the shop

**Q:** Session export (P10) and a Rekap capture start (P11) sign in to the
shop and sign out any other session on that account. The API has one bearer
token that does not identify a person (F604), so any local program that holds
it could start them. May TaskBot add an owner passphrase (step I2)? You set
it once with a local command; `.env` keeps only a scrypt verifier; the GUI
asks for it every time and never remembers it; each request also needs a
single-use, two-minute confirmation that you type (for example
`capture operator_01 2026-12-06`); five wrong tries lock these actions for
15 minutes; every try is recorded without the passphrase.

**S:** Yes. It is the only factor an agent or script on this machine cannot
read from disk. Without a verifier both actions stay off.

**A:**

### Parity Q15 · Full customer numbers in the DB2 preview

**Q:** The DB2 preview in the API and GUI (P9) shows the same rows as the
CLI. Should full numbers follow the `mask_nik` setting, as the existing Queue
Preview, Daily List and Customer Search do, or should the preview always
mask and offer a per-row reveal behind the owner passphrase?

**S:** Follow `mask_nik`, with masking on by default and the GUI masking on
screen until you reveal. Comparisons return counts only in both cases. A
second reveal path would show more than the approved screens.

**A:**

### Parity Q16 · Where the daily comparison keeps its opening list

**Q:** The CLI's "compare today" keeps the opening queue in the terminal's
memory until the closing capture. Over HTTP the API must keep it between two
requests. May the API keep it in its own memory only (keyed fingerprints,
positions and reasons; no file or database), one per operator, expiring at
the end of the WIB day or after 12 hours, and lost if the API restarts?

**S:** Yes. It matches the CLI, where closing the terminal ends the
comparison, and stores no customer list.

**A:**

### Parity Q17 · Session export folder, retention and download

**Q:** Where do API session exports go, how long are they kept, and may the
API return the files?

**S:** `%LOCALAPPDATA%\TaskBot\session-exports`, only the latest export per
operator, deleted after 24 hours or when you press "Delete now". The API
returns the folder name, file names and counts only, never the files or
their contents; the GUI opens the folder on this machine. The CLI keeps its
own folder and behavior.

**A:**

### Parity Q18 · Rekap capture from the GUI: search, day range and output

**Q:** For a capture started from the GUI (P11): may the first version leave
out the CLI's hidden customer search, allow days from 31 days ago to today,
and return only the counts and stop reason while `capture.json` stays in the
local folder for you to review?

**S:** Yes. The search would need the API to hold a customer number between
the request and the worker; add it later only with its own approval. You
review the file before sharing, as DEC-051 requires.

**A:**

### Parity Q19 · Shop-login actions and manual selling

**Q:** A session export or capture signs out a manual selling session on
the same account (DEC-056). TaskBot can refuse while TaskBot runs that
operator, but it cannot see your manual selling. Is a warning in the review
enough?

**S:** Yes, the review states it and you confirm with the typed text.

**A:**

### Parity Q20 · Standalone run history window and labels

**Q:** For runs started with `main.py` (P12): show the last 7 days by
default and at most 92 days, from the repository's `reports/` folder only,
with counts and statuses only; label as "started outside the API" every
folder not linked to an API run; and never delete report folders?

**S:** Yes. Report folders stay your files (Structure Q6, Operator API Q19);
the window only limits what the API reads.

**A:**

### Parity Q21 · Terminal client commands for the new features

**Q:** Should the terminal API client (P1) also get commands for the new
features?

**S:** Yes for the read-only DB2 preview and standalone history. No for
session export and capture: their CLI originals remain, and the passphrase
belongs to the GUI flow.

**A:**

## 5. What remains UNVERIFIED

- The merged behavior and final contract of W1–W3, and whether W4's
  packages will be implemented. File reservations above come from the
  branches at the time of writing (W1 `ef19177`, W2 `89ac3fe`, W3 `22b64cf`,
  W4 plan `6be996d`).
- Whether `gui/src/drift.rs` accepts a GUI request to `/v1/docs`, which is
  outside the schema (P2).
- Whether `RunOut` exposes the run source well enough for P3 to list the
  queued database runs a switch-off would cancel.
- Whether the API process can know the worker's effective Rekap policy
  without new run metadata (P4 assumes it cannot). Answered on 2026-12-23: it cannot, so the run
  records it (F825).
- That `drain_recovery`, `confirm_recovery` and `dismiss_no_sale` can run
  inside the worker without CLI-only side effects (printing, prompts) after
  W2 merges.
- Lease contention, maintenance writes and migrations on PostgreSQL, the
  all-off golden master and the Windows desktop interaction for any package.
  This plan was checked against source, the regenerated OpenAPI and offline
  checks only.
- Owner approval for every new route, field and exception above.
- For P9–P12 and I2 (D2 design, source reading only): that the
  registry-to-`Config` path the worker uses for runs can build a
  credentials-only `Config` for one operator without customer numbers; that
  `export_account_session` and `capture_operator` behave the same in a
  worker child process as from a terminal; that holding the `QuotaJournal`
  lease from a maintenance job does not interfere with W2's deferred-event
  handling; whether run rows are ever deleted (if so, a managed run's folder
  would show up in P12 as standalone); whether the Windows per-user
  `%LOCALAPPDATA%` ACL is enough protection for session exports on the
  owner's machine; and the DB2 statement's run time on the real table size
  under the proposed 10-second timeout.

Evidence and check results: [W5 activity note](../activities/2026-12-06-cli-api-gui-parity.md).
