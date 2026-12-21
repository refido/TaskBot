# Parity integration wave 1b: P12 and LG1

**Task.** I1b of the CLI/API/GUI parity plan
([plan](../plans/2026-12-06-plan-cli-api-gui-parity.md), section "Shared
files and the integrator"). Merge the reviewed packages P12 (standalone run
history, [note](2026-12-06-parity-p12-standalone-runs.md)) and LG1 (logging
levels view, [note](2026-12-06-logging-levels-view.md)), put both optional
API features behind one switch shape in `create_app`, publish an
all-switches OpenAPI document for the GUI projection, and apply the rest of
both registration requests.

**Branch.** `refido/parity-wave1b-integration`, from local `forge` at
`d7e4117`. Nothing was merged into `forge`, `development` or `main`, and
nothing was pushed. Findings F660–F664.

## Progress

- [x] Step 1: `--no-ff` merges of P12 (`7824723`) and LG1 (`02bccfc`), findings
  index resolved, GUI and focused Python tests run
- [x] Step 2: one switch shape for `create_app` (`033984b`)
- [x] Step 3: OpenAPI policy, all-off and all-switches documents (`c9b0452`)
- [x] Step 4: P12 registration (`274a30e`, `26a81ff`, `3c9fe02`), then LG1
  registration (`282393a`, `4b3b57d`)
- [x] Contract for P9 and owner check list
- [x] Final verification and full-suite comparison (see Final verification)

## Step 1: merges

Each merge conflicted only in `docs/plans/2026-11-23-findings.md`. I kept
every row in F-number order and raised the "findings are defined" count by
the rows each merge added: P12 adds F626–F630, F641 and F642 (313 → 320), and
LG1 adds F637–F640 and F644 (320 → 325). `git diff d7e4117 --stat --
docs/plans/2026-11-23-findings.md` after both merges shows 13 insertions and
1 deletion (the count line).

| Check (after both merges, before any registration) | Result |
| --- | --- |
| `cargo test --locked` in `gui/`, run 1 | 188 passed, **1 failed** (`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`, `backend_tests.rs:185`, F564), 5 ignored |
| The failing test alone | 1 passed |
| `cargo test --locked`, run 2 | 189 passed, 0 failed, 5 ignored |
| Focused Python: the three P12 test files and the two LG1 test files | 155 passed, 4 skipped (the symlink variants, as in the P12 note) |

The GUI ran with its own `CARGO_TARGET_DIR` (`gui/target` of this worktree).
Python ran with `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA` and
`--basetemp`, and `PLAYWRIGHT_BROWSERS_PATH` set.

## Commits

| Commit | Content |
| --- | --- |
| `2b1423f` | Merge `refido/parity-p12-runs` (`7824723`) |
| `28b39e6` | Merge `refido/parity-lg1-logging` (`02bccfc`) |
| `033984b` | Step 2: one switch shape for `create_app`, `src/api/http/switches.py`, `tests/contract/test_api_switches.py` |
| `c9b0452` | Step 3: `docs/api/openapi-all-switches.json`, exporter, OpenAPI tests, `drift.rs`, projection |
| `274a30e` | P12: `.env.example`, strict list, four guides |
| `26a81ff` | P12: `__all__` in `src/api/standalone_runs.py` for the strict list (F661) |
| `3c9fe02` | P12: GUI registration patch |
| `282393a` | LG1: `.env.example`, strict list, three guides |
| `4b3b57d` | LG1: GUI registration patch (`--3way`, conflicts in `app.rs` and `controller.rs`, both sides kept) |

## Step 2: one switch shape

`create_app(context_factory, *, token, docs_enabled=True, environ:
Mapping[str, str] | None = None)`. `None` installs no optional feature. With
a mapping, `install_optional_features` (new `src/api/http/switches.py`) calls
each feature's own install function, in this order:

| Switch | Install function | Routes |
| --- | --- | --- |
| `TASKBOT_API_STANDALONE_RUNS` | `standalone_run_routes.install_standalone_runs(app, environ)` | `GET /v1/standalone-runs`, `GET /v1/standalone-runs/{report_run_id}` |
| `TASKBOT_API_DIAGNOSTICS` | `diagnostics_routes.install_diagnostics(app, environ)` | `GET /v1/diagnostics/logging` |

Each function reads only its own switch. Blank, `0`, `1`, `TRUE` and `FALSE`
(any case, surrounding spaces ignored) are accepted. Anything else raises
`ValueError` naming the variable, without echoing the value. `api_server.py`
passes `environ=source`, the mapping `ApiSettings.from_env` read.
`OPTIONAL_FEATURES` in `switches.py` is the only list of switches.
`all_switches_on()` derives the all-on mapping from it.

Adaptations of the requests:

- **P12.** No `ApiSettings.standalone_runs` field and no `standalone_runs:
  bool` parameter. `install_standalone_runs` wraps P12's
  `install(app, enabled=switch_enabled(environ))`, so P12's validation
  (`switch_enabled`) and every P12 test stay as they were. P12 had no
  settings-level test, so no test was moved.
- **LG1.** `register_diagnostics(app, environ)` treats an invalid value as
  off, and its approved test `test_only_one_turns_the_switch_on` asserts that
  for `no` and `2`. `install_diagnostics` checks the switch first, then
  calls `register_diagnostics`, so the server refuses an invalid value as
  the decision requires, and LG1's tests are unchanged (F660).

Tests (`tests/contract/test_api_switches.py`, 22 cases): red first
(`ImportError: cannot import name 'install_diagnostics'`), then green. They
cover the single switch list, `None`, `{}` and all-`0` (no switched route, and
the same OpenAPI document as `create_app` without `environ`), each switch
alone adding exactly its routes, all on, invalid values for both switches,
on and off values for both install functions, each function reading only its
own switch, and `api_server.main` passing its `source` mapping.

Mutations (one at a time, file restored afterwards):

| Mutation | Result |
| --- | --- |
| A: `create_app` ignores `environ` | killed, 9 failed (`test_each_switch_adds_exactly_its_own_routes`, ...) |
| B: `install_diagnostics` skips `check_switch` | killed, 3 failed (`test_an_invalid_switch_value_stops_the_app_naming_the_variable[*-TASKBOT_API_DIAGNOSTICS]`) |
| C: `api_server.py` drops `environ=source` | killed, 1 failed (`test_api_server_passes_the_mapping_it_read_its_settings_from`) |
| D: `environ=None` means every switch on | killed, 6 failed (`test_no_mapping_or_every_switch_off_installs_no_optional_route[None]`, ...) |
| E: `install_standalone_runs` ignores its switch | killed, 11 failed |

## Step 3: OpenAPI policy

- `docs/api/openapi.json` is unchanged: `git diff d7e4117 --quiet --
  docs/api/openapi.json` exits 0 after the exporter rewrote it.
- `docs/api/openapi-all-switches.json` is new: 33 paths against 30. It adds
  the three switched operations and five schemas (`StandaloneRunOut`,
  `StandaloneRunListOut`, `LoggingLevels`, `RunLogLevels`, `LevelView`).
  `RunTotalsOut` is reused.
- `scripts/export_openapi.py` writes both files, the second with
  `all_switches_on()`.
- `tests/contract/test_api_openapi.py`: the five existing tests are
  unchanged (only the module docstring changed). Five new tests:
  - the all-switches document is current;
  - the all-off document has no switched route, and the switched set is
    exactly the three operations;
  - the all-switches document only adds to the all-off one (every all-off
    operation and schema is equal, and so is `info`);
  - its security and error shape are checked;
  - its examples are synthetic.

  Red first: two failed with `FileNotFoundError` before the export.
- `gui/src/drift.rs`: the three `openapi.json` reads now read
  `openapi-all-switches.json`, and `OPERATIONS` lists the three switched
  operations. There is also one comment, and no other logic change. Before
  regeneration, `api_contract_drift` failed and listed only `+` lines. After
  `cargo test --locked regenerate_api_contract_projection -- --ignored`,
  `gui/contract-projection.txt` has 52 lines added and 0 removed.

Mutations:

| Mutation | Result |
| --- | --- |
| F: the switch list loses `TASKBOT_API_DIAGNOSTICS` | killed: `test_committed_all_switches_document_is_current` |
| G: the all-off app also installs the standalone routes | killed: `test_committed_document_is_current` |
| H: `drift.rs` `OPERATIONS` loses `/v1/diagnostics/logging` | killed: `drift::api_contract_drift` |

## Step 4: registrations

| Step | Applied how | fmt | clippy | `cargo test --locked` |
| --- | --- | --- | --- | --- |
| P12 config and guides | By hand: `.env.example` line and comment, two strict modules, the operator API guide section, two rows and a sentence in the terminal client guide, a GUI guide subsection under **Runs and reports**, and a `gui/README.md` paragraph | — | — | — |
| P12 GUI | `git apply --ignore-whitespace`, clean | ok | default `--all-targets`, `--lib` and `--features fixture` clean; `--all-targets --features fixture` **failed** on LG1's unregistered fixture code (F662) | 215 passed, 0 failed, 5 ignored |
| LG1 config and guides | By hand: `.env.example` line, two strict modules, the operator API guide section, a Settings paragraph in the GUI guide, and a `gui/README.md` paragraph with the fixture scenario names | — | — | — |
| LG1 GUI | `git apply --3way --ignore-whitespace`: `app.rs` (4 blocks) and `controller.rs` (1 block) conflicted, both sides kept, P12 first; the rest clean | ok | all four configurations clean | 218 passed, 0 failed, 5 ignored |

`mypy .` after the P12 strict-list commit reported one error (F661), which
`26a81ff` fixes. After that and after the LG1 commit, `mypy .` reports no
issues in 395 files.

## Findings

### F660 · VERIFIED · LG1's switch treated an invalid value as off

`diagnostics_enabled` accepts `1` and `TRUE` and treats every other value as
off, and LG1's approved test asserts that `no` and `2` give 404. The
coordinator's switch shape requires an invalid value to stop the API with
`ValueError` naming the variable. `install_diagnostics` adds that check in
front of `register_diagnostics`. Server start with `TASKBOT_API_DIAGNOSTICS=yes`
now fails instead of silently leaving the route off. `register_diagnostics`
used alone, and its tests, are unchanged. Evidence:
`test_an_invalid_switch_value_stops_the_app_naming_the_variable`, mutation B.

### F661 · VERIFIED · The strict list turned off a re-export a P12 test relies on

With `src.api.standalone_runs` on the strict list (`implicit_reexport =
false`), `mypy .` reported `tests/unit/test_standalone_runs.py:604: Module
"src.api.standalone_runs" does not explicitly export attribute
"read_run_totals"`. The test replaces that attribute to plant a label swap.
P12's `mypy --strict` run on the module alone did not show this, because the
error is in the test. A `read_run_totals as read_run_totals` import is
refused by Ruff (PLC0414). The module now lists its public names in
`__all__`, the project's convention, and no test changed.

### F662 · VERIFIED · LG1's fixture code fails one clippy configuration until its registration

`Kind::parse` in `gui/src/fixture/diagnostics.rs` is
`#[cfg(feature = "fixture")]` and has no caller while
`diagnostics_tests.rs` includes the module by `#[path]`. So
`cargo clippy --all-targets --locked --features fixture -- -D warnings`
fails with `associated function parse is never used` after the LG1 merge
and before LG1's GUI patch. It was observed with P12's patch applied, which
touches no diagnostics file. The function came in `72e7f23`, after LG1's own
clippy runs without the patch. LG1's patch adds the caller in `fixture.rs`.
After `4b3b57d` all four clippy configurations are clean. No code was changed
for this.

### F663 · VERIFIED · With every switch off the OpenAPI document is byte-identical to forge

`docs/api/openapi.json` has no diff against `d7e4117`, and
`test_committed_document_is_current` passes. The switched routes live only
in `docs/api/openapi-all-switches.json`, and the GUI projection is built from
that document (step 3).

### F664 · UNVERIFIED · The all-off golden master was not run

Every case of `tests/harness/run.ps1` reads the PostgreSQL cluster key
(`%LOCALAPPDATA%\TaskBot\phase1-pg18\admin.dpapi`) and passes
`PILOT_DB_PASSWORD`, so the golden master needs the PostgreSQL cluster, which
this task must not use. Byte-identical golden-master output with every switch
off is therefore not shown here. What supports it: no change to `main.py`,
the worker or the run path. `create_app` without `environ`, and with every
switch `0`, gives the same OpenAPI document as before. The full default suite
is compared by test ID below. The golden master needs a run by the worker
that holds the PostgreSQL slot.

## Contract for P9

P9 (DB2 customer-selection preview, switch `TASKBOT_API_DB2_PREVIEW`, router
`src/api/http/db2_preview_routes.py`) joins on this shape:

1. **Install function in the package's router module.**
   `install_db2_preview(app: FastAPI, environ: Mapping[str, str]) -> bool`
   reads only `TASKBOT_API_DB2_PREVIEW` from `environ`. It accepts blank,
   `0`, `1`, `TRUE` or `FALSE` (any case, spaces stripped) and raises
   `ValueError` naming the variable, never the value, for anything else. It
   calls `app.include_router(router)` only when the switch is on and returns
   whether it did. Keep anything the handlers need from `environ` as a
   minimal read-only snapshot in `app.state`, never the whole mapping (as
   `register_diagnostics` does).
2. **One line for the integrator.** Append
   `("TASKBOT_API_DB2_PREVIEW", install_db2_preview)` to `OPTIONAL_FEATURES`
   in `src/api/http/switches.py`. Do not touch `create_app`, `api_server.py`
   or `ApiSettings`. Do not add a `bool` parameter or a settings field.
3. **OpenAPI.** `docs/api/openapi.json` must not change. The integrator
   reruns `scripts/export_openapi.py`, which adds P9's routes to
   `docs/api/openapi-all-switches.json` only. Then the integrator extends the
   switched set in `test_all_off_document_has_no_switched_routes` and
   `SWITCHED_ROUTES` in `tests/contract/test_api_switches.py`, adds P9's
   operations to `OPERATIONS` in `gui/src/drift.rs` and regenerates
   `gui/contract-projection.txt`. These are integrator edits, listed in
   P9's registration request.
4. **Package tests** build `create_app(..., environ=...)` or call
   `install_db2_preview` directly. Show that the switch off gives 404 and
   the same OpenAPI document, the switch on adds exactly P9's operations,
   and an invalid value raises `ValueError` naming the variable.
5. **GUI.** As with P12 and LG1, the GUI learns that a switched route exists
   from a one-time probe on its own thread per unlock, where 404 means off.
   Any other failure is a failed check, not "off".

## Manual check list for the owner

Build the GUI with `--features fixture`, or run it against a loopback backend
started with the switches below set in `.env`. Restart the backend after
changing a switch; an invalid value stops it at start with the variable's
name.

1. **Runs → Started outside the API** (`TASKBOT_API_STANDALONE_RUNS=1`). The
   tab appears only after the backend answers that it has the route. With
   the switch `0` it does not appear. Choose a window (1–92 days) and a
   status, page, and open a run. The details show per-operator counts only:
   no customer numbers, no report rows and no delete action.
2. **Settings → Diagnostics card** (`TASKBOT_API_DIAGNOSTICS=1`). The card
   below the settings shows run log levels (console, files), API server and
   launcher output, each with its origin: default, set in the configuration,
   or fixed. Set `LOG_LEVEL` to something that is not a level, restart the
   backend, and the card says it is not a valid level without showing the
   value. With the switch `0` the card is hidden. In the fixture, use the
   `diagnostics_default`, `_configured`, `_unrecognized`, `_hidden` and
   `_broken` scenarios.
3. **Switches.** Both default to `0` in `.env.example`. With both `0`,
   Swagger at `/v1/docs` shows neither route, matching
   `docs/api/openapi.json`. With both `1` it matches
   `docs/api/openapi-all-switches.json`.

## Final verification

At `951ec67` (the code is the same at the final commit, which changes only
this note).

| Command | Result |
| --- | --- |
| `cargo fmt --check` | ok |
| `cargo clippy --locked <cfg> -- -D warnings`, for default, `--features fixture`, `--lib`, `--all-targets` and `--all-targets --features fixture` | clean in all five |
| `cargo test --locked`, run 1 | 218 passed, 0 failed, 5 ignored |
| `cargo test --locked`, run 2 | 218 passed, 0 failed, 5 ignored |
| `uv run --locked ruff format --check .` | 403 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | no issues in 395 source files |
| `npm exec --offline -- markdownlint-cli2` on the eight changed Markdown files | 0 issues |
| Full default suite, `forge` `d7e4117` (detached scratch worktree) | 2181 passed, 109 skipped, 0 failed (2290) |
| Full default suite, this branch | 2363 passed, 113 skipped, 0 failed (2476) |
| `python -m scripts.compare_junit base.xml cand.xml` | 0 new failures, 0 vanished, 0 changed status, 0 now passing, 186 added, 4 new skips |

Both suites ran as
`uv run --locked python -m pytest -q -p no:cacheprovider --basetemp <scratch>
--junitxml <file>`, with `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`
and `PLAYWRIGHT_BROWSERS_PATH` set. The 186 added tests are all in seven
files: `test_api_diagnostics` (22), `test_api_openapi` (5, the new
all-switches tests), `test_api_standalone_runs` (23), `test_api_switches`
(22), `test_logging_levels` (32), `test_standalone_runs` (70) and
`test_standalone_runs_cli` (12). The 4 new skips are P12's symlink variants
(this account cannot create symlinks). The PostgreSQL tests are in the
skipped set of both runs.

Known flakes: F564 failed once, in the first GUI run after the merges (see
step 1), and passed alone and in every later run. F644's event loop did not
show: LG1's tests run their ASGI helper on their own thread, and every
diagnostics test passed in the full suite.

Not run: the golden master, because it needs PostgreSQL (F664). The GUI was
not checked on screen; the owner check list above covers that.

## Limitations and open points

- F664: the all-off golden master still needs a run by the worker that holds
  the PostgreSQL slot.
- F660 changes LG1's start-up behavior for an invalid
  `TASKBOT_API_DIAGNOSTICS` (refused, no longer silently off), as the
  coordinator's switch shape requires. `register_diagnostics` alone is
  unchanged.
- The follow-ups P12 proposed (F641, F642) are still open; this task did not
  change the run path or the totals route.
- `gui/src/fixture.rs` still serves `docs/api/openapi.json` (the all-off
  document) as the fixture's API schema. Only `drift.rs` was asked to switch.
