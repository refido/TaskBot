# W5 CLI, API and GUI parity inventory evidence

## Progress

- Codex inventoried the Forge base `f21e6ce9c9323e10d4950396fc7e74363b3003b9`
  on `refido/rekap-w5-parity` and committed the first plan (`cd78552`).
  It stopped at its usage limit with plan edits and this note uncommitted and
  the candidate test run unfinished.
- **Claude Opus 5.5 took over from Codex on 2026-12-05** in the same
  worktree and branch. It kept Codex's verified inventory, added a gap
  register, the W1–W4 file reservations from the branches and a shared-file
  integrator role, and rewrote the packages as self-contained briefs for
  Claude Sonnet 5.5 workers. The [parity plan](../plans/2026-12-06-plan-cli-api-gui-parity.md)
  now has 16 gap groups (G01–G16), eight packages (P1–P8) plus integrator
  step I1, a wave schedule and 13 owner questions (Parity Q1–Q13).
- The DB2 CLI preview and session export stay CLI-only (Parity Q1–Q2). Rekap
  capture remains owner-run; any trigger is Parity Q3.
- Documentation only. No code, test or contract changed. No finding number
  was assigned for W5.

## Inventory evidence

- **VERIFIED (Codex).** Graph entry-point and route discovery, then a tracked
  Python entry-point search and direct source reads.
  `uv run --locked python scripts/export_openapi.py` wrote 30 paths and
  `git diff --exit-code -- docs/api/openapi.json` passed. The export holds 36
  method/path pairs; the app adds Swagger HTML and OpenAPI JSON when docs are
  enabled. All 46 example environment keys are accounted for. The GUI drift
  declaration covers all 36 schema operations.
- **VERIFIED (Claude).** Rechecked on the base:
  - `docs/api/openapi.json` parses to 30 paths and 36 operations.
  - Entry points with `__main__` or argparse: `api_server.py`, `api_worker.py`,
    `main.py`, `taskbot_serve.py`, `user_sessions.py`,
    `scripts/compare_junit.py`, `db_management.py`, `export_openapi.py`,
    `import_env_settings.py`, `rekap_capture.py`,
    `src/database/customer_selection_preview.py`, both `recover_quota.py`
    modules and `src/shared/credential_cipher.py`. `nik_parser.py` has none.
  - `recover_quota` subcommands are `list`, `drain`, `confirmed`, `no-sale`;
    public functions include `drain_recovery`, `confirm_recovery` and
    `dismiss_no_sale`.
  - `SettingsPatch` has `database_queue_enabled`, and the GUI's wire type has
    it, but `SettingsDraft` in `gui/src/edit.rs` does not, so the switch is
    display-only (G04). The GUI plan keeps it out of normal editing until DB6.
  - Help lives in `gui/src/read_view.rs`; the GUI has no request to
    `/v1/docs` or `/v1/openapi.json` (G03).
- **VERIFIED (Claude), parallel branches** at the time of writing, by
  `git diff --stat f21e6ce...<branch>`:
  - W1 `ef19177`: `rekap_reader.py`, `rekap_run.py`, `account_runner.py`,
    `tests/harness/rekap_fixture.py`, `worker_shop.py`,
    `tests/integration/test_rekap_shadow.py`, `docs/guides/how-to-use-taskbot.md`.
  - W2 `89ac3fe`: `quota_journal.py`, `recover_quota.py` (adds
    `resolve_deferred_event`, no new subcommand), `report_syncer.py`,
    `run_execution.py`, `pyproject.toml`, `.env.example` (adds
    `TASKBOT_QUOTA_DEFERRED_EVENTS=0`), the findings index and new tests.
  - W3 `22b64cf`: OpenAPI snapshot, contract projection, `drift.rs`,
    `fixture.rs`, `read_tests.rs`, `read_view.rs`, `run_summary.rs`,
    `models.py`, `routes.py`, `run_summary.py`, new
    `rekap_shadow_summary.py`, `transaction_report_coordinator.py`,
    `pyproject.toml` and harness files. No new operation.
  - W4 plan `6be996d`: its packages would own `recover_quota.py`,
    `quota_journal.py`, `report_syncer.py`, `api_worker.py`,
    `run_execution.py`, `batch_store.py`, `run_summary.py`, the OpenAPI
    snapshot and the projection. The parity plan reserves these.

## Checks

Python commands used `PYTHON_DOTENV_DISABLED=1`,
`UV_PROJECT_ENVIRONMENT=.venv/parity-env`, scratch `LOCALAPPDATA` and
pytest `--basetemp` folders under `.venv`, and
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`. No
PostgreSQL opt-in variable was set. No PostgreSQL cluster and no shop were
used.

Codex observed:

- `uv sync --locked` passed with `UV_PROJECT_ENVIRONMENT=.venv/parity-env`
  after the default environment lacked a Python executable.
- `uv run --locked python -m pytest tests/contract/test_api_openapi.py --basetemp .venv/parity-focus-tmp`
  passed all five tests.
- `uv run --locked mypy .` passed with 366 source files.
- Baseline suite on the identical tracked tree,
  `uv run --locked python -m pytest --basetemp .venv/parity-baseline-tmp --junitxml .venv/parity-baseline.xml`:
  2,047 tests, 2 failures, 108 skipped, 0 errors. The failures were
  `tests.contract.test_api_http::test_dedupe_preview_masks_customer_number_and_uses_no_customer_url`
  (`RuntimeError: Uvicorn did not start`) and
  `tests.integration.test_rekap_capture::test_capture_leaves_default_range[None]`
  (`KeyError: 'summary_range_matches_list'`).
- The `pytest` console script gave 67 collection errors because the project
  root was not importable; `python -m pytest` is used instead.
- Codex's candidate run stopped at 98 % when its session ended and wrote no
  XML.

Claude observed on the final revision:

- `uv run --locked ruff format --check .`: 372 files already formatted.
- `uv run --locked ruff check .`: all checks passed.
- `npm exec --offline -- markdownlint-cli2 docs/plans/2026-12-06-plan-cli-api-gui-parity.md docs/activities/2026-12-06-cli-api-gui-parity.md`:
  0 issues in 2 files. Every relative link in the plan resolves.
- `uv run --locked mypy .`: no issues in 366 source files.
- Candidate suite comparison: see the next section.

### Default suite comparison

```powershell
uv run --locked python -m pytest -q -p no:cacheprovider --basetemp .venv/parity-candidate2-tmp --junitxml .venv/parity-candidate2.xml
uv run --locked python -m scripts.compare_junit .venv/parity-baseline.xml .venv/parity-candidate2.xml
```

Result (Claude): the candidate had 2,047 tests, 1,939 passed, 0 failed,
108 skipped, in 12 min 38 s. `compare_junit` reported no new failures, no
vanished or added tests and no new skips. It exited 1 because two tests
changed status: the two baseline failures above passed in the candidate.
The tracked Python source and tests are identical between the runs (this
branch changes only Markdown), so both are intermittent failures in the
baseline run: an Uvicorn start timeout and a Rekap capture fixture result.
The 108 skips are the PostgreSQL opt-in tests, which were left off.

## Mutations

None. This task changed no behavior. Each package in the plan lists the
mutations its implementer must run.

## Scope still open

The golden master, PostgreSQL checks, Windows desktop interaction, the owner
pilot, W1–W4 merged behavior and every owner approval remain **UNVERIFIED**.
See section 5 of the plan.
