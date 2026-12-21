# Parity integration wave 1c: P9 (DB2 preview)

**Task.** I1c of the CLI/API/GUI parity plan
([plan](../plans/2026-12-06-plan-cli-api-gui-parity.md), section "Shared
files and the integrator"). Merge the reviewed package P9 (DB2
customer-selection preview, [note](2026-12-06-parity-p9-db2-preview.md)),
register `TASKBOT_API_DB2_PREVIEW` in the switch shape of wave 1b
([contract](2026-12-07-parity-integration-wave1b.md#contract-for-p9)), and
apply the rest of P9's registration request.

**Branch.** `refido/parity-wave1c-integration`, from local `forge` at
`c9d08a1`. Nothing was merged into `forge`, `development` or `main`, and
nothing was pushed. The PostgreSQL cluster was not used. Findings F665–F669.

## Progress

- [x] Step 1: `--no-ff` merge of P9 (`a5dac83`), findings index resolved, GUI
  and focused Python tests run
- [x] Step 2: switch registration, grown switch-list tests, OpenAPI documents,
  `drift.rs` and projection
- [x] Step 3a: `.env.example`, strict list and guides
- [x] Step 3b: GUI registration patch, fmt, clippy (five configurations), tests
- [x] Findings F665–F669 indexed (`caae83d`, count 336 → 341)
- [x] Final verification and full-suite comparison
- [x] Review RI1c fixes: F667 resolved in the GUI (`c50565f`), MG2 and MG7
  killed (same commit), F666 normalization (`1fe623c`), F669 decision recorded
- [x] RI1c verification (see [Review RI1c fixes](#review-ri1c-fixes))

## Commits

| Commit | Content |
| --- | --- |
| `11ebbe0` | Merge `refido/parity-p9-db2` (`a5dac83`) |
| `4c08908` | Step 2: `switches.py`, switch-list and OpenAPI tests, `openapi-all-switches.json`, `drift.rs`, projection |
| `a274963` | Step 3: `.env.example`, strict list, operator API guide, GUI user guide |
| `6ce3709` | Step 3: GUI registration patch (`--3way`) |
| `fff886f`, `caae83d` | This note; findings index rows F665–F669 |
| `578e0e1` | Final verification of the integration |
| `c50565f` | RI1c: Lock discards open DB2 day comparisons (F667), tests for MG2 and MG7 |
| `1fe623c` | RI1c: LF normalization of six GUI files (F666), whitespace only |

## Step 1: merge

The merge conflicted only in `docs/plans/2026-11-23-findings.md`. I kept
every row in F-number order (F631–F636 go between F630 and F637) and raised
the "findings are defined" count by the six rows added (330 → 336). P9 had
not raised the count itself (304 on its branch and on its base).
`src/api/terminal_commands.py`, `docs/guides/taskbot-api-cli.md` and
`gui/src/lib.rs` merged without conflict. Both P12's `standalone-runs`
commands and P9's five `customers db2*` commands are present.

| Check (after the merge, before any registration) | Result |
| --- | --- |
| `cargo test --locked` in `gui/` | 257 passed, **1 failed** (`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`, `backend_tests.rs:185`, F564), 5 ignored |
| Focused Python: the four P9 test files, `test_terminal_client.py`, `test_api_switches.py`, `test_api_openapi.py`, `test_api_http.py` | 403 passed, 18 skipped |

The GUI ran with its own `CARGO_TARGET_DIR` (`gui/target` of this worktree).
Python ran with `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA` and
`--basetemp`, and `PLAYWRIGHT_BROWSERS_PATH` set. Three of the 18 skips are
P9's PostgreSQL parity tests, which skip without `PILOT_DB_PASSWORD`.

## Step 2: switch registration

`src/api/http/switches.py` imports `db2_preview_routes` and appends
`(db2_preview_routes.SWITCH, db2_preview_routes.register_db2_preview)` to
`OPTIONAL_FEATURES`. `create_app`, `api_server.py` and `ApiSettings` are
unchanged.

P9's function is named `register_db2_preview`, not `install_db2_preview` as
the wave 1b contract said, and it also accepts `None` (off). It reads only
`TASKBOT_API_DB2_PREVIEW`, raises `ValueError` naming the variable for an
invalid value, and fits the `Installer` type (`Callable[[FastAPI,
Mapping[str, str]], bool]`), so it is registered under its own name;
renaming it would change P9's test import targets. Besides the router it
installs a path middleware for `no-store` and puts a fresh `Db2PreviewState`
(not the environment mapping) in `app.state.db2_preview`, only when the
switch is on.

The task asked to grow the I1b tests that pin the switch list. Every change
adds the DB2 switch; no assertion was removed or weakened:

| Test | Before | After |
| --- | --- | --- |
| `SWITCHED_ROUTES` (`test_api_switches.py`) | standalone, diagnostics | plus `DB2` with its five operations |
| `test_the_switch_list_is_defined_once_with_both_features` | `(STANDALONE, DIAGNOSTICS)`, both `"1"` | `(STANDALONE, DIAGNOSTICS, DB2)`, all three `"1"` |
| `test_no_mapping_or_every_switch_off_installs_no_optional_route[environ2]` | both switches `"0"` | all three `"0"` |
| `test_each_switch_adds_exactly_its_own_routes` | two parameters | plus `[TASKBOT_API_DB2_PREVIEW]` |
| `test_install_functions_accept_the_on_values`, `..._leave_the_app_alone_for_the_off_values` | two install functions | plus `register_db2_preview` |
| `test_install_functions_read_only_their_own_switch` | three asserts | plus four (DB2 ignores the other two, the other two ignore DB2, DB2 ignores an invalid diagnostics value) |
| `test_an_invalid_db2_switch_value_stops_the_app_naming_the_variable[yes, 2, on]` | — | new (F665) |
| `test_all_off_document_has_no_switched_routes` (`test_api_openapi.py`) | three switched operations; path prefixes for standalone and diagnostics | plus the five DB2 operations; `or "db2-preview" in path` |

Red first: with the grown tests and no registration, 7 failed (the list test,
the DB2 route test, the all-on test, three DB2 invalid-value cases, the
all-off document test). After the registration only the two all-switches
document tests failed. They passed after
`uv run --locked python scripts/export_openapi.py`.

- `docs/api/openapi.json` is byte-identical to `c9d08a1`: `git show
  HEAD:docs/api/openapi.json | cmp - docs/api/openapi.json` and `git diff
  --quiet c9d08a1 -- docs/api/openapi.json` both succeed after the export
  rewrote it.
- `docs/api/openapi-all-switches.json`: 38 paths against 33. A JSON
  comparison with the `c9d08a1` file finds no changed path, schema or other
  top-level key. It adds five operations and the schemas `Area`,
  `Db2DayComparisonCloseIn`, `Db2DayComparisonIn`,
  `Db2DayComparisonOpenedOut`, `Db2DayComparisonOut`,
  `Db2ManualComparisonIn`, `Db2ManualComparisonOut`, `Db2PreviewOut`,
  `OutsideState` and `ReasonCountOut`.
- `gui/src/drift.rs`: the five operations added to `OPERATIONS`, then
  `cargo fmt`. `drift::api_contract_drift` failed with only `+` lines, then
  `cargo test --locked regenerate_api_contract_projection -- --ignored`
  added 116 lines and removed none from `gui/contract-projection.txt`, as P9
  predicted.

Mutations (one at a time, file restored afterwards; switch and OpenAPI test
files):

| Mutation | Result |
| --- | --- |
| MA: the DB2 entry dropped from `OPTIONAL_FEATURES` | killed, 7 failed (`test_the_switch_list_is_defined_once_with_both_features`, `test_each_switch_adds_exactly_its_own_routes[TASKBOT_API_DB2_PREVIEW]`, `test_committed_all_switches_document_is_current`, ...) |
| MB: the DB2 installer ignores its switch (always `"1"`) | killed, 7 failed (`test_no_mapping_or_every_switch_off_installs_no_optional_route[environ1]`, `[environ2]`, ...) |
| MC: the DB2 installer listed under the diagnostics switch name | killed, 3 failed (`test_the_switch_list_is_defined_once_with_both_features`, `test_every_switch_on_adds_every_switched_route`, `test_committed_all_switches_document_is_current`) |
| MD: `drift.rs` loses `DELETE /v1/db2-preview/day-comparisons/{comparison_id}` | killed: `drift::api_contract_drift` |

## Step 3: rest of the registration request

| Part | Applied how | Checks |
| --- | --- | --- |
| `.env.example` | `TASKBOT_API_DB2_PREVIEW=0` after the diagnostics switch, with the comment the request gives | — |
| mypy strict list | `src.api.http.db2_preview_routes`, `src.controllers.db2_preview`, `src.database.db2_preview_views`, each in its alphabetical place | `mypy .`: no issues in 402 files |
| Operator API guide | New section **DB2 preview** after **Logging levels**: switch, five routes, `mask_nik`, counts only, the day comparison in API memory (one per operator; end of WIB day, 12 hours or restart), `preview_timeout` | markdownlint clean |
| GUI user guide | A **DB2 preview** paragraph under **Queue preview and Daily list** (not in the request; added for the same reason I1b added one for P12 and LG1) | markdownlint clean |
| Terminal client guide | Came with the merge | — |
| GUI patch | `git apply --3way --ignore-whitespace`. `app.rs` (4 blocks) and `controller.rs` (4 blocks) conflicted; both sides kept, P12 and LG1 first, so `poll_standalone_probe`, `poll_diagnostics`, the standalone leave and the diagnostics lock reset all stay. With `--3way` each conflict held whole functions, so the extra braces P9's note mentions were not needed. The rest applied cleanly, including the `gui/README.md` paragraph | see below |

The added and removed lines of the GUI commit equal the patch's lines
(225 added, 11 removed, compared after stripping whitespace). Line endings:
see F666.

After the GUI commit:

| Check | Result |
| --- | --- |
| `cargo fmt --check` | ok |
| `cargo clippy --locked <cfg> -- -D warnings` for default, `--features fixture`, `--lib`, `--all-targets`, `--all-targets --features fixture` | clean in all five |
| `cargo test --locked` | 260 passed, **1 failed** (F564 again), 5 ignored. It ran while the `forge` baseline suite was loading the machine |
| The F564 test alone, three times (baseline suite still running) | passed, passed, **failed** |

Mutations of the shell wiring (`controller.rs`, `cargo test --locked --lib`):

| Mutation | Result |
| --- | --- |
| GM1: Lock does not call `self.drafts.db2.lock()` | killed: `controller::db2_shell::tests::a_request_is_handed_out_once_and_navigation_and_lock_drop_it` |
| GM2: navigation does not call `self.drafts.db2.leave()` | killed by the same test |

In both mutation runs F564 passed (260 passed, 1 failed: the killing test).

## Findings

### F665 · VERIFIED · The I1b invalid-value test cannot take the DB2 switch unchanged

`test_an_invalid_switch_value_stops_the_app_naming_the_variable` asserts that
the value (`yes`, `2`, `on`) is not in the error message. The DB2 message is
`TASKBOT_API_DB2_PREVIEW must be 1, 0, TRUE or FALSE.`, and the variable
name itself contains `2`, so adding DB2 to that parametrization fails for
`2` although nothing is echoed. Changing that assertion would change an
existing test, so the existing test is unchanged and a new test
`test_an_invalid_db2_switch_value_stops_the_app_naming_the_variable` checks
the same three values with the variable name removed from the message
first. Evidence: the red run (`AssertionError: assert '2' not in
'TASKBOT_API...UE or FALSE.'`), then 26 passed.

### F666 · VERIFIED · Applying a checked-out patch file puts CRLF lines into the index

`core.autocrlf` is `true`, so
`docs/activities/2026-12-06-parity-p9-registration.patch` is checked out
with CRLF. `git apply --3way` writes the patched blobs to the index without
the add-time conversion: `gui/src/controller/db2_shell.rs` was staged as
CRLF and `README.md`, `fixture.rs`, `model.rs` and `view.rs` as mixed. I
converted the patched files to LF before staging. The GUI commit has LF
lines only (`git ls-files --eol`).

The same thing happened in I1b's LG1 GUI commit `4b3b57d`. On `c9d08a1`,
these GUI files hold CRLF lines that `28b39e6` (after the LG1 merge, before
its patch) did not have: `controller/diagnostics.rs` (27),
`diagnostics_tests.rs` (99), `fixture/diagnostics.rs` (2), `read_view.rs`
(1), `fixture.rs` (16) and `model.rs` (1). This task did not normalize them,
because that would be a whitespace-only change outside P9. In `fixture.rs`
and `model.rs` those lines are kept byte for byte (staged with
`core.autocrlf=false`), so the GUI commit changes only P9's lines. `cargo
fmt --check` and clippy accept the mixed files. Suggested follow-up: one
separate normalization commit, and a future integrator applies a patch from
`git show <branch>:<patch> > <scratch file>` (LF) or normalizes before
staging.

**Resolved in `1fe623c` (review RI1c).** `git add --renormalize` on the six
files above. The commit changes 146 lines (27 + 99 + 2 + 1 + 16 + 1), `git
show --ignore-all-space 1fe623c` prints nothing, and `git ls-files --eol --
gui` lists no file other than `i/lf` or `i/none`.

### F667 · VERIFIED · Lock left an open day comparison on the API; Lock now discards it

**Problem (found at `578e0e1`).** `Screen::lock` reset the DB2 tab to its
default and dropped the open comparison's ID, while the API keeps the
comparison (`Db2PreviewState`, one per operator) until the end of the WIB
day, 12 hours or an API restart. Opening a new one for the same operator
then answered `409 comparison_open`, and the desktop had no way to discard
it. Review RI1c found a second path: a Lock while an open request is in
flight. The API opens the comparison, but the reply is dropped (session
check in `db2_reply`, ticket check in `Screen::complete`), so the desktop
never learns the ID.

**Fix (`c50565f`, GUI only, as RI1c recommends).** Parity Q16 ends a
comparison when the terminal closes; in the desktop, Lock is that moment.

- `Screen::lock` returns the open `(operator, ID)` pairs instead of
  dropping them.
- `Controller::lock` keeps a clone of the token from before
  `self.token = None` and queues one `Kind::Discard` per pair
  (`db2_lock`, `gui/src/controller/db2_shell.rs`).
- `db2_reply_from(session, token, reply)` queues a discard for a successful
  open whose session is stale, and otherwise calls the unchanged
  `db2_reply`.
- `App::poll_db2` keeps every in-flight DB2 task with the token it was sent
  with (before, a superseded task was dropped unanswered), and sends each
  queued discard as a fire-and-forget `DELETE
  /v1/db2-preview/day-comparisons/{id}`. Its answer is ignored; a 404 means
  it already ended. Without a valid origin the queued discards and their
  tokens are dropped.
- Navigation keeps open comparisons, as designed. No API, OpenAPI, drift or
  projection change; no API same-owner replacement.

Tests (`gui/src/controller/db2_shell.rs`), red first: with no-op stubs for
`db2_take_discards` and `db2_reply_from`,
`lock_discards_the_open_day_comparison_with_the_token_from_before_lock` and
`an_open_that_answers_after_lock_is_discarded` failed on their assertions;
`navigation_keeps_open_day_comparisons_and_discards_nothing` and
`a_current_open_is_kept_and_a_stale_failure_discards_nothing` passed, as they
pin what must not change. After the fix all pass.

| Mutation | Killed by |
| --- | --- |
| MF1: Lock queues no discard | `lock_discards_the_open_day_comparison_with_the_token_from_before_lock` |
| MF2: an open answering after Lock is dropped, not discarded | `an_open_that_answers_after_lock_is_discarded` |
| MF3: `Screen::lock` returns no IDs (`.take(0)`) | `lock_discards_the_open_day_comparison_with_the_token_from_before_lock` |
| MF4: the token is read after it is cleared (`None`) | `lock_discards_the_open_day_comparison_with_the_token_from_before_lock` |

Mutations ran with `cargo test --locked --lib -- --skip backend::`, so the
F564 flake cannot count as a kill.

**Residual.**

- A desktop crash or kill, or an API that cannot be reached at Lock, still
  leaves the comparison until it expires or the API restarts. The GUI user
  guide says so.
- Not covered by this fix (found while making it, **VERIFIED** by code
  reading only): navigation away while an open request is in flight. `leave`
  raises the screen's ticket, so `Screen::complete` drops the reply although
  the session is current, and the desktop again never learns the ID. Lock
  discards only what is in `days`. A follow-up could record a late
  successful open in `days` (IDs survive navigation) instead of dropping it.

### F668 · UNVERIFIED · The all-off golden master was not run

As F664: every golden-master case needs the PostgreSQL cluster, which this
task must not use. What supports it: no change to `main.py`, the worker or
the run path; `create_app` without `environ` and with every switch `0` gives
the same operations and OpenAPI document as before
(`test_no_mapping_or_every_switch_off_installs_no_optional_route`);
`docs/api/openapi.json` is byte-identical; and the full default suite is
compared by test ID below.

### F669 · VERIFIED · With the backend switch off, the desktop shows one new line and sends one probe per unlock

With the GUI registration applied and `TASKBOT_API_DB2_PREVIEW=0` on the
backend, the desktop asks `GET /v1/operators/probe/db2-preview?limit=0` once
per unlock when Queue preview opens, gets 404, and shows one line on Queue
preview: "DB2 preview is off on the backend. Set TASKBOT_API_DB2_PREVIEW=1
there and restart it." This is the fix P9 chose for review RP9 finding 4
(P9 note, "Review fixes"). It is a desktop-visible difference with every
switch off. P12 also probes once per unlock but shows nothing. I did not
change it. The owner decides whether the line stays. Evidence:
`with_the_switch_off_the_screen_names_it_and_stops_asking` and
`the_route_check_runs_once_and_decides_the_tab` pass in every GUI run above.

**Coordinator decision (review RI1c).** Keep the switch-off line and the
probe. This is consistent with the FP9 brief (the coordinator's fix brief
for review RP9, which asked the clients to name the switch; it is not a file
in this repository). The cost is one 404 access-log line per unlock while
Queue preview is open.

## Manual check list for the owner

Build the GUI with `--features fixture` (the fixture always serves the DB2
routes, masked), or run it against a loopback backend with the switch set in
`.env`. Restart the backend after changing the switch. An invalid value
stops it at start with the variable's name.

1. **Queue preview → DB2 preview** (`TASKBOT_API_DB2_PREVIEW=1`). The tab
   appears only after the backend answers that it has the route. Load the
   inside area, page (200 rows a page), then the outside area: it asks for
   both monthly sales and the outside state, and refuses to load without
   them. With masking on, numbers stay masked and there is no reveal.
2. **Compare with my list.** Paste a short synthetic list and send it. The
   paste field is cleared and only counts come back.
3. **Open today's comparison**, then **Close comparison** after the final
   sync: counts of added, removed and changed only. Restart the backend and
   an open comparison is gone. Open one, Lock, unlock and open again: it
   opens, because Lock discarded the first one on the backend (F667).
4. **Switch off** (`TASKBOT_API_DB2_PREVIEW=0`). No DB2 tab, and one line on
   Queue preview names the switch (F669). Swagger at `/v1/docs` shows no
   `db2-preview` route, matching `docs/api/openapi.json`; with the switch
   `1` it matches `docs/api/openapi-all-switches.json`.
5. **Terminal client.** `customers db2 OPERATOR` with the switch off prints
   the 404 and then the line naming the switch.

## PostgreSQL checks that stay unverified

- P9's `tests/integration/test_db2_preview_parity.py` (3 tests): rows,
  positions, reasons and names equal `capture_preview` for both areas and a
  page boundary at 200; comparisons equal the CLI functions around a final
  sync; a login that can write is refused with `preview_unavailable`; table
  checksums unchanged after every route. They ran once on P9's slot before
  review RP9 (F635 PARTIAL), not after the review fixes and not here.
- A real server statement timeout arriving as `503 preview_timeout` (the
  unit test raises psycopg2's class for SQLSTATE 57014).
- The all-off golden master (F668, and F664 from wave 1b).

## Final verification

At `caae83d`. The code is the same as at `6ce3709`; later commits change only
this note and the findings index.

| Command | Result |
| --- | --- |
| `cargo fmt --check` | ok |
| `cargo clippy --locked <cfg> -- -D warnings`, for default, `--features fixture`, `--lib`, `--all-targets` and `--all-targets --features fixture` | clean in all five |
| `cargo test --locked`, run 1 | 261 passed, 0 failed, 5 ignored |
| `cargo test --locked`, run 2 | 261 passed, 0 failed, 5 ignored |
| F564 test alone, three times | passed three times |
| `uv run --locked ruff format --check .` | 410 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | no issues in 402 source files |
| `npm exec --offline -- markdownlint-cli2` on the seven changed Markdown files | 0 issues |
| Full default suite, `forge` `c9d08a1` (detached scratch worktree) | 2363 passed, 113 skipped, 0 failed (2476) |
| Full default suite, this branch at `6ce3709` | 2549 passed, 116 skipped, **1 failed** (2666) |
| `python -m scripts.compare_junit base.xml cand.xml` | 1 new failure, 0 vanished, 0 now passing, 190 added, 3 new skips |

Both suites ran as
`uv run --locked python -m pytest -q -p no:cacheprovider --basetemp <scratch>
--junitxml <file>`, with `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`
and `PLAYWRIGHT_BROWSERS_PATH` set. The 190 added tests are in five files:
`test_db2_preview` (129), `test_api_db2_preview` (35),
`test_terminal_db2_preview` (19), `test_api_switches` (4: the DB2 route
parameter and the three DB2 invalid-value cases) and
`test_db2_preview_parity` (3). The 3 new skips are those PostgreSQL parity
tests. The PostgreSQL tests are in the skipped set of both runs.

The one failure is the known flake in `tests/integration/test_rekap_capture.py`:
`test_capture_stops_before_search_on_blocked_list_or_unknown_route[blocked-list]`
with `AssertionError: assert 'login' == 'transaction_detail'` (the capture
stopped at another stage). This branch does not change that file, `scripts/`
or the capture code. Alone it passed three times out of three. It is a
different test from the two P9 saw, which fits the "different test each run"
pattern; the cause was not investigated (**UNVERIFIED**).

Known flakes: F564 failed in the post-merge GUI run, in the first run after
the GUI patch and once in three runs alone, all while the baseline suite was
loading the machine. It passed in both mutation runs, both final runs and
three times alone on a quiet machine. This branch does not change
`backend.rs` or `backend_tests.rs`.

Not run: the golden master and the PostgreSQL checks listed above. The GUI
was not checked on screen.

## Review RI1c fixes

Review RI1c (Agent C) approved `578e0e1` with should-fix items. Fixes:

1. **F667, GUI only** (`c50565f`): see [F667](#f667--verified--lock-left-an-open-day-comparison-on-the-api-lock-now-discards-it).
2. **The two surviving shell mutations**, killed by new tests in
   `gui/src/controller/db2_shell.rs` (the existing test
   `a_request_is_handed_out_once_and_navigation_and_lock_drop_it` is
   unchanged):

   | Mutation | Killed by |
   | --- | --- |
   | MG2: Lock keeps the pending DB2 request (now in `db2_lock`) | `lock_drops_a_pending_request_so_the_next_unlock_sends_nothing` |
   | MG7: hiding the window keeps revealed numbers (`advance`) | `hiding_the_window_turns_the_reveal_off` |

   Both tests pass on the code before the fix (they pin guards that already
   exist); each mutation makes its test fail.
3. **F666** (`1fe623c`): whitespace-only normalization; see F666.
4. **F669**: kept; the coordinator's decision is recorded under F669.

The review's MG3 (a reply from an earlier unlock applied) stays equivalent:
`Screen::complete` also drops it by ticket.

Verification at `1fe623c` (later commits change only this note and the
findings index). Python did not change since `578e0e1` (`git diff --stat
578e0e1 HEAD -- '*.py' pyproject.toml` is empty), so the full suite was not
rerun.

| Command | Result |
| --- | --- |
| `cargo fmt --check` | ok |
| `cargo clippy --locked <cfg> -- -D warnings`, default, `--features fixture`, `--lib`, `--all-targets`, `--all-targets --features fixture` | clean in all five |
| `cargo test --locked`, run 1 | 266 passed, **1 failed** (F564), 5 ignored |
| `cargo test --locked`, run 2 | 266 passed, **1 failed** (F564), 5 ignored |
| `cargo test --locked --lib -- --skip backend::` (each mutation run, unmutated tests) | 263 passed, apart from the one test each mutation fails |
| F564 alone, three times right after | failed three times |
| F564 alone, then five rounds interleaved with `578e0e1` (scratch worktree, own target dir) | this branch 1 pass then 3 of 5 passed; `578e0e1` 2 of 5 passed |
| `uv run --locked ruff format --check .` | 410 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | no issues in 402 source files |
| Focused Python (the four P9 files, `test_terminal_client`, `test_api_switches`, `test_api_openapi`, `test_api_http`) | 407 passed, 18 skipped |
| `npm exec --offline -- markdownlint-cli2` on this note, the GUI user guide and the findings index | 0 issues |

F564 (`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`,
a 5-second wait in `backend_tests.rs:178`) failed often in this round. The
interleaved runs show the same rate on `578e0e1`, which has none of these
changes, and the test's duration (6.6–11.5 s) tracks machine load. This
branch does not change `backend.rs` or `backend_tests.rs`. It is the known
flake, not a regression; a clean full GUI run was not obtained in this round.

## Limitations and open points

- F667: resolved for Lock. Navigation away during an in-flight open still
  loses that comparison's ID (residual above).
- F669: kept by coordinator decision.
- F666: resolved by `1fe623c`. A `.gitattributes` rule (`gui/** text
  eol=lf`) would prevent a repeat; it is a policy change for the owner.
- F668 and F664: the all-off golden master still needs a run by the worker
  that holds the PostgreSQL slot.
- P9's own open points stay open (lazy expiry of a day comparison, the
  desktop's 15-second timeout against a slow read, one API process). See the
  [P9 note](2026-12-06-parity-p9-db2-preview.md#limitations-and-open-questions).
- The GUI was not checked on screen; the owner check list covers that.
