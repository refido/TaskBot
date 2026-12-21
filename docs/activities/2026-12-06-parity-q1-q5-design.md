# Parity Q1, Q2, Q3 and Q5: API and GUI package design (task D2)

**Task.** D2, advisory. Design API and GUI packages for the four features
that DEC-061 moved out of CLI-only: the DB2 customer-selection preview (Q1),
session export (Q2), starting a Rekap capture (Q3) and standalone `main.py`
run history (Q5). Documentation only; no code, test, contract or shared file
changed.

**Branch** `refido/parity-d2-design`, from `forge` at `4e87a42`.
**Agent** Claude Opus 5.5 (Agent D, advisor). **Findings** F604–F608.

## Progress

- Done: read `AGENTS.md`, the [parity plan](../plans/2026-12-06-plan-cli-api-gui-parity.md),
  DEC-061 and the parity answers, and the source of each feature (listed
  under [Sources read](#sources-read)).
- Done: plan update with step I2 and packages P9–P12, the P8 and P1 phase B
  hand-overs, I1 additions, gap rows G16–G18, the wave table and Parity
  Q14–Q21. Findings indexed. Checks in [Checks](#checks).
- Left for the coordinator: register Parity Q14–Q21 in the owner Q&A file
  (text below and in the plan's section 4). This documentation change needs
  no integrator registration.

## Sources read

All on `4e87a42`, read directly:

- API auth and bootstrap: `src/api/http/auth.py` (`require_token`),
  `src/api/http/config.py` (`ApiSettings`, loopback host, token length),
  `src/api/http/app.py` (`create_app`, `BodyLimitMiddleware`, router
  registration), `src/api/http/errors.py` (`MAX_BODY_BYTES` = 1 MiB),
  `src/api/http/recovery_routes.py` (`RevealLimiter`).
- Queue preview: `src/api/http/routes.py` (`operator_queue_preview`),
  `src/api/http/models.py` (`QueuePreviewOut`, `CustomerStateOut`),
  `src/controllers/customer_views.py`, `src/database/operator_customer_views.py`
  (`PreviewDatabase.for_api`, `read_queue`, `QUEUE_LIMIT`).
- DB2 CLI: `src/database/customer_selection_preview.py` (privilege check,
  `OutsideSales`, `preview_statement`, `preview_snapshot`, `_compare_day`,
  `_compare_manual`, `main`).
- Session export: `user_sessions.py`, `src/application/use_cases/export_session.py`,
  `src/infrastructure/sessions/export_service.py`.
- Capture: `scripts/rekap_capture.py`, `scripts/rekap_capture_browser.py`
  (`Capture.publish`, `summary`), `tests/integration/test_rekap_capture.py`.
- Standalone runs: `main.py` (`_write_run_meta`), `src/shared/run_context.py`,
  `src/api/run_totals.py`, `src/api/run_summary.py`, `api_worker.py`,
  `src/controllers/context.py`, `src/controllers/run_execution.py`
  (`journal_lease_free`, `claim_runs`, `run_environment`),
  `src/database/quota_delivery/quota_journal.py` (`QuotaJournal` lease).
- Privacy: `src/shared/privacy.py`. GUI token storage: `gui/src/storage.rs`.

## Design summary

The full briefs are in the plan's section 2. In short:

- **I2, owner-action confirmation.** An owner passphrase stored only as a
  scrypt verifier in `.env`, a single-use 120-second challenge bound to
  action, operator and day, a typed confirmation text, a lockout after five
  failures, and an audit table without secrets. Needed because the API has
  one token and no identity (F604).
- **P9, DB2 preview (G17).** Both areas, outside gate inputs, paging up to
  200 rows per page, manual comparison by POST with counts only, and a day
  comparison whose opening snapshot is kept as keyed fingerprints in API
  memory only. Rows follow `mask_nik` like the existing queue preview
  (F607); no second reveal path. Every read uses the existing read-only
  preview login.
- **P10, session export (G18).** A worker job (I1 kind `session_export`)
  that calls `export_account_session` unchanged, writes to
  `%LOCALAPPDATA%\TaskBot\session-exports`, keeps one export per operator
  for at most 24 hours, and returns a name and counts only. It takes the
  operator's quota journal lease before checking for an active run (F605).
- **P11, Rekap capture (G16).** A worker job (I1 kind `rekap_capture`) that
  calls `capture_operator` and `Capture.publish` with the CLI's guards; one
  shop-login job at a time; one attempt, no re-queue, queued expiry; I2 and
  a bootstrap switch so an agent or script cannot start it unintentionally.
  No search in the first version; `capture.json` stays local.
- **P12, standalone run history (G02).** A bounded, read-only scan of
  `reports_root` that lists folders not linked to a managed run and returns
  `read_run_totals` counts only (F606). No deletion.

Switches, all bootstrap values defaulting to 0 or empty:
`TASKBOT_API_DB2_PREVIEW`, `TASKBOT_API_SESSION_EXPORT`,
`TASKBOT_API_REKAP_CAPTURE`, `TASKBOT_API_STANDALONE_RUNS` and
`TASKBOT_OWNER_ACTION_VERIFIER`.

## Findings

### F604 · VERIFIED · The API has one bearer token with no role and no identity

`require_token` (`src/api/http/auth.py:19`) compares the request's bearer
value with the single `app.state.api_token` from `TASKBOT_API_TOKEN`
(`src/api/http/config.py`). There is no second token, scope or role, and
nothing records who sent a request. The GUI keeps the token in Windows
Credential Manager (`gui/src/storage.rs`), which any process of the same
Windows user can read. Consequences for the design: a "writer token" does
not exist and cannot gate a reveal or an owner action; "who started it" can
only be recorded as "a holder of the token" unless a separate owner factor
is added. Step I2 adds that factor (Parity Q14). P5's "writer role only"
refers to the worker's database role, not to an API token.

### F605 · VERIFIED · Session export and capture each sign in to the shop

`export_account_session` opens `config.url_application` and calls
`Login(page).login(...)` with the operator's email and PIN
(`src/infrastructure/sessions/export_service.py:468-471`).
`capture_operator` does the same (`scripts/rekap_capture.py:45-50`).
DEC-056 records the owner's report that a shop account allows one session
and a second login forces the first out. So either action, started while
TaskBot or the owner works on the same account, ends that session. The
existing guard against two TaskBot processes on one operator is the quota
journal's exclusive lease (`QuotaJournal.__init__`, `BEGIN EXCLUSIVE` on
`owner.sqlite3`), which `claim_runs` already respects through
`journal_lease_free` (`src/controllers/run_execution.py:53`). P10 and P11
take that lease first and then refuse an active run; they cannot detect the
owner's manual selling (Parity Q19).

### F606 · VERIFIED · Managed runs write `run_meta.json` into the same reports root as `main.py`

`api_worker.py:265` and `:337` call `main._write_run_meta`, and the API reads
reports from `ControllerContext.reports_root` (`src/controllers/context.py:25`,
the repository's `reports/`), which is where `RunContext.from_settings`
places `main.py`'s runs by default. A run folder alone does not say whether
`main.py` or the worker wrote it. Only the link `run.report_run_id`
(`run_store`) tells them apart, so P12 labels every unlinked folder as
"started outside the API". The counts-only reader P12 needs already exists:
`read_run_totals` (`src/api/run_totals.py:86`) returns counts, statuses,
times and operator labels and never numbers, names, paths or error texts.
Whether run rows are ever deleted was not found in `run_store.py`;
**UNVERIFIED** for other modules.

### F607 · VERIFIED · The inside-area DB2 order is already in the API

Database Q13 (owner Q&A line 406) said the preview would never reach the
future API. Since then `GET /v1/operators/{operator_id}/queue-preview`
(`src/api/http/routes.py:319`) returns the DB2 inside-area order with names
and numbers displayed under `mask_nik`, capped at `QUEUE_LIMIT` = 100, read
through `preview_snapshot` with the separate `DB_PREVIEW_USER` login. So
DEC-061 adds the outside area, paging past 100 rows and the two comparisons;
the masking precedent for customer views (API Q6, `display_customer_number`)
already exists and P9 follows it.

### F608 · VERIFIED · The CLI originals read `.env` accounts and the session export has no retention

`export_configured_sessions` uses `config.account_configs()` from `.env`,
and `scripts/rekap_capture.py:96` uses `AppSettings.from_env()`. Neither
reads the operator registry, so the API jobs must build a one-operator
`Config` from the registry and decrypted credentials (the worker's
`run_environment` path is the model). The CLI writes session exports to
`reports/sessions/<timestamp>` relative to the working directory
(`export_session.py:28`), including a persistent browser profile and cookie,
storage and XHR files, and nothing deletes them. No test runs the real
exporter against a dummy shop: `tests/contract/test_user_sessions.py` uses
fakes, and only `tests/unit/test_remaining_owned_cleanup.py` names
`export_account_session`. The capture has a loopback merchant test
(`tests/integration/test_rekap_capture.py`) that calls `capture_operator`
directly, which bypasses the HTTPS check in `main()`; P11 therefore moves
that check into a function the job and `main()` share.

## Decisions taken in the design, with reasons

- **Full DB2 numbers follow `mask_nik`.** Same rule as every approved
  customer view; a reveal gated by a token is impossible (F604) and a
  passphrase reveal would disclose more than other screens. Alternative in
  Parity Q15.
- **Day comparison state in API memory only.** HTTP needs state between the
  opening and closing reads; memory with keyed fingerprints stores no list
  and dies with the process, like the CLI's terminal. Parity Q16.
- **Session files never in an HTTP body.** The API returns a folder name,
  fixed file names and counts. Retention 24 hours, one export per operator.
  Parity Q17.
- **Browser work in the worker, not the API.** The API must not import
  `web_automation` (API Q1/Q2). Both browser jobs use I1 with one attempt,
  queued expiry and a single shop-login slot.
- **Passphrase, not a GUI-only token.** Anything stored is readable by
  same-user processes (F604). The passphrase is never stored.
- **Capture search left out.** It would require the API to keep a customer
  number between the request and the worker. Parity Q18.
- **Standalone history never deletes.** Report folders stay the owner's
  files; retention is a read window. Parity Q20.

## New owner questions (for the coordinator to register)

Proposed as Parity Q14–Q21 in the "CLI, API and GUI parity questions"
section; the full text with suggestions is in the plan's
[section 4](../plans/2026-12-06-plan-cli-api-gui-parity.md#parity-q14--owner-passphrase-for-actions-that-sign-in-to-the-shop).

| ID | Question | Suggestion |
| --- | --- | --- |
| Parity Q14 | Owner passphrase (I2) for actions that sign in to the shop | Yes; verifier only in `.env`, asked every time, lockout, audit without secrets |
| Parity Q15 | Full numbers in the DB2 preview | Follow `mask_nik`; comparisons counts only |
| Parity Q16 | Day comparison state | API memory only, one per operator, ends at WIB day end or 12 hours |
| Parity Q17 | Session export folder, retention, download | `%LOCALAPPDATA%\TaskBot\session-exports`, latest per operator, 24 hours, no download |
| Parity Q18 | Capture from the GUI: search, day range, output | No search in v1; 31 days back to today; counts only, file stays local |
| Parity Q19 | Shop-login actions and manual selling | A review warning and the typed confirmation are enough |
| Parity Q20 | Standalone history window and labels | 7 days default, 92 max, `reports/` only, unlinked label, never delete |
| Parity Q21 | Terminal client commands for the new features | Yes for P9 and P12, no for P10 and P11 |

## Registration request

None for this task: it changed only the parity plan, this note and the
findings index, and no shared file. The integrator registrations that P9–P12
and I2 will need when they are implemented are listed in each brief; in
summary:

- `src/api/http/app.py`: include each new router only when its switch is
  on, for example

  ```python
  if parity_switches.db2_preview:
      app.include_router(db2_preview_router)
  if parity_switches.standalone_runs:
      app.include_router(standalone_run_router)
  if parity_switches.owner_actions_available:  # verifier set
      app.include_router(owner_action_router)
      if parity_switches.session_export:
          app.include_router(session_export_router)
      if parity_switches.rekap_capture:
          app.include_router(rekap_capture_router)
  ```

- `.env.example`: `TASKBOT_API_DB2_PREVIEW=0`, `TASKBOT_API_SESSION_EXPORT=0`,
  `TASKBOT_API_REKAP_CAPTURE=0`, `TASKBOT_API_STANDALONE_RUNS=0`,
  `TASKBOT_OWNER_ACTION_VERIFIER=` with one comment line each.
- `api_worker.py`: dispatch the I1 kinds `session_export` and
  `rekap_capture` to the package handlers in a child process.
- Migrations: the I1 additions (kinds, `expires_at`, single shop-login
  index) and I2's `owner_action_attempt` table, numbered by the integrator.
- GUI shell: Queue Preview "DB2 preview" tab, Runs "Started outside the
  API" tab, a "Shop tools" page for P10 and P11, module registration, wire
  types, the drift projection after each contract regeneration.
- `pyproject.toml`: each new Python module in the mypy strict list once it
  passes. `docs/guides/operator-api-guide.md` and `gui/README.md`: one
  section per package.

## Checks

Run in this worktree on the final revision.

| Check | Command | Result |
| --- | --- | --- |
| Markdown lint | `npm exec --offline -- markdownlint-cli2 docs/plans/2026-12-06-plan-cli-api-gui-parity.md docs/activities/2026-12-06-parity-q1-q5-design.md docs/plans/2026-11-23-findings.md` | `Summary: 0 issues in 0 files` (3 files linted) |
| Ruff format | `uv run --locked ruff format --check .` | `388 files already formatted` |
| Ruff lint | `uv run --locked ruff check .` | `All checks passed!` |
| mypy | `uv run --locked mypy .` | `Success: no issues found in 382 source files` (one existing `annotation-unchecked` note in `tests/contract/test_transaction_processor.py`) |

Not run, with reason: focused tests, the full default suite with
`compare_junit`, mutations and GUI checks. This task changed only Markdown;
there is no test, Python or Rust change for them to exercise, and a forge
baseline and a candidate run of the same code would compare equal by
construction. Each package brief lists the tests and mutations its
implementer must run.

## Limitations

- Source reading only. Nothing in the designs was executed; the
  **UNVERIFIED** items are listed at the end of the plan's section 5.
- The Windows ACL of `%LOCALAPPDATA%` was not inspected on the owner's
  machine; P10 relies on the per-user profile default.
- The DB2 statement's run time on real table sizes is unknown; P9 proposes a
  10-second statement timeout without a measurement.
