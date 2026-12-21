# Parity P9 · DB2 customer-selection preview in the API and GUI (G17)

**Branch** `refido/parity-p9-db2`, from `forge` at `86eb545`. Package
[P9](../plans/2026-12-06-plan-cli-api-gui-parity.md#p9--db2-customer-selection-preview-g17)
of the CLI, API and GUI parity plan. Owner decisions: DEC-061 (available in the
API and GUI), Parity Q15 (rows follow `mask_nik`), Q16 (day-comparison state in
API memory only) and Q21 (terminal client commands), the last three recorded as
DEC-064. Worker: Claude Sonnet 5.5 (build and the fixes of review RP9).

## Progress

- [x] Read `AGENTS.md`, the parity plan and the P9 brief.
- [x] Database layer, controller and router, behind `TASKBOT_API_DB2_PREVIEW=0`
  (`c13f308`); 156 unit and contract tests.
- [x] Terminal client commands (`eab02be`), 8 tests.
- [x] GUI state machine, transport, view, loopback fixture and 31 tests
  (`b75cd77`, `9971cf2` test-only registration).
- [x] Mutations: Python M1–M12, GUI G1–G10 (below).
- [x] PostgreSQL parity test written (`e52fbc2`).
- [x] PostgreSQL parity run on the coordinator's slot. See
  [PostgreSQL run](#postgresql-run).
- [x] Review RP9 (Claude Opus 5.5, "changes required (small)") fixed. See
  [Review fixes](#review-fixes).
- [ ] Integrator applies the [registration request](#registration-request).

## What was built

| File | Role |
| --- | --- |
| `src/database/db2_preview_views.py` | `read_page` (whole classified list plus state fields of the page) and `read_snapshot`, both through `preview_snapshot` with a 10-second statement timeout. Reuses `preview_snapshot`, `read_preview` and `OutsideSales` unchanged |
| `src/controllers/db2_preview.py` | Outside-input rule, paging, `mask_nik`, the pure comparison functions, `Db2PreviewState` (order key and open day comparisons) |
| `src/api/http/db2_preview_routes.py` | Router, models, switch, `register_db2_preview`, a route class that scrubs validation errors |
| `src/api/terminal_commands.py` | Five `customers db2*` commands (one additive block) |
| `gui/src/db2_preview.rs` and children | `Screen` state machine, `transport`, `view`, `fixture`, tests |
| `gui/src/client.rs` | Two additive methods `timed` and `timed_json` (own timeout; a DB2 read can take seconds and the shared client times out at 4 s) |

Routes (all bearer-only, `Cache-Control: no-store`, errors from the existing
shape):

- `GET /v1/operators/{id}/db2-preview`
- `POST /v1/operators/{id}/db2-preview/manual-comparison`
- `POST /v1/operators/{id}/db2-preview/day-comparisons`
- `POST /v1/db2-preview/day-comparisons/{comparison_id}/close`
- `DELETE /v1/db2-preview/day-comparisons/{comparison_id}`

Choices the brief left open: an expired or lost comparison answers 404
`comparison_not_found`; a failed closing read (503) keeps the comparison open;
a refused closing input (422) keeps it open; the key of the 12-hour/WIB-day
expiry is the WIB day of the opening snapshot; the closing body is optional for
the inside area.

## Findings

### F631 · VERIFIED · Rows and counts follow the CLI for both areas

The use case reads the whole classified list with `read_preview` (the CLI's
reader) and slices it, so order, positions, reasons and names are the CLI's.
Gate text, capacity and the 30 % warning come from `OutsideSales`. Argument
rules equal `_parse_arguments`
(`test_resolve_matches_the_cli_argument_errors`). PostgreSQL parity with
`capture_preview` for both areas and a page boundary at 200:
[PostgreSQL run](#postgresql-run).

### F632 · VERIFIED · Comparison counts equal the CLI's functions

`compare_manual` and `compare_day` mirror `_compare_manual` and `_compare_day`.
Forty random manual scenarios and forty random day scenarios run the real CLI
functions (stdin and `getpass` replaced) and compare every printed count and
reason with the API fields.

### F633 · VERIFIED · The day comparison keeps only keyed fingerprints in process memory

The state holds HMAC-SHA-256 digests under a random per-comparison key with
position and reason, one comparison per operator, and expires at the end of the
WIB day or after 12 hours. A new `Db2PreviewState` (a restart) knows nothing.
Tests: `test_opening_state_holds_only_keyed_fingerprints`,
`test_expires_after_twelve_hours`, `test_expires_at_the_end_of_the_wib_day`,
`test_a_restart_loses_the_comparison`, `test_one_open_comparison_per_operator`,
`test_close_on_another_wib_day_conflicts_and_discards`.

### F634 · VERIFIED · Numbers follow `mask_nik`, and comparisons never carry one

`test_numbers_follow_mask_nik` covers both settings. The planted-number contract
test sends a synthetic number in the manual list, in a wrong type, as a JSON key
and in a broken body, and finds it in no response body, header or log record.
Validation errors give the entry position only.

### F635 · PARTIAL · Every read uses the preview login; the queue never changes

`test_reads_use_the_preview_login_with_a_timeout` shows the login and the
10-second timeout. The privilege refusal (a login that can write is refused) and the table
checksums, before and after every route, passed in the PostgreSQL test.
PARTIAL because the refusal and the checksums rest on one PostgreSQL run by this
worker: review RP9 did not repeat it, and it was not repeated after the review
fixes.

### F636 · VERIFIED · The GUI keeps rows and lists only as long as needed

Raw numbers are removed before the model when Settings masks them; reveal needs
the setting, is off while a page loads and clears on page, operator, Load and
Lock; the pasted list is cleared when sent; a reply after Lock or navigation is
ignored; the list-changed notice shows when the order token, total or eligible
count differ between pages.

## Review fixes

Review RP9 on `5a09f05`. Commits `c8e2e01` (Python) and `de1c106` (GUI).

| RP9 finding | Fix |
| --- | --- |
| 1 mypy fails with the strict list | `test_failed_close_read_keeps_the_comparison` no longer reads `db2_preview.read_snapshot`; it patches inside `monkeypatch.context()`. Importing the name from `db2_preview_views`, as suggested, gives the real reader instead of the fixture's fake, and the test then fails |
| 2 GUI registration is prose | [`2026-12-06-parity-p9-registration.patch`](2026-12-06-parity-p9-registration.patch) |
| 3 two GUI guards untested | `a_reorder_with_the_same_counts_shows_the_notice`, `a_reply_for_another_offset_is_refused` |
| 4 switch off not recognised | GUI and terminal name `TASKBOT_API_DB2_PREVIEW` (below) |
| 5 switch read inside `create_app` | `register_db2_preview(app, environ)` reads only the mapping; `None` is off (coordinator decision, same shape as I1b) |
| 6 timeout reported as a login problem | 503 `preview_timeout` with its own message, in the API and GUI |
| 7 reason-only change untested | `test_order_token_shows_a_change_of_reason_alone` |
| 8 F635 label and anchor | Note heading is PARTIAL, as the index; the anchor resolves |
| 9 lazy purge | Recorded in [Limitations](#limitations-and-open-questions) |
| 10 guide sentence | Comma list |

With the switch off:

- **Terminal.** Each `customers db2*` command prints the API's 404 and then that
  the preview is off and which variable turns it on. `operator_not_found` and
  `comparison_not_found` do not get that line.
- **GUI.** Once per unlock, on Queue preview only, the desktop asks
  `GET /v1/operators/probe/db2-preview?limit=0`. A route that exists refuses
  `limit=0` with 422 before reading anything; a route that is off answers 404.
  Off: no DB2 tab, one line on Queue preview names the switch, and no further
  request. A route that turns off later (404 `not_found` on any request) gives
  the same state. A failed check shows neither tab nor line.
- So with the registration applied and the switch off, Queue preview has **one
  new line and one new request per unlock**. This follows the task's "show a
  message naming the switch"; P12 shows nothing in the same state.

The DB2 preview is now a second tab of Queue preview (as P12 does on Runs), not a
new navigation entry, so `Page::ALL` and the keyboard order do not change.

Mutations for the fixes, all killed:

| Mutation | Killed by |
| --- | --- |
| R6 order token ignores reasons | `test_order_token_shows_a_change_of_reason_alone` |
| G-R2 list-changed ignores the token | `a_reorder_with_the_same_counts_shows_the_notice` |
| G-R1 reply for another offset accepted | `a_reply_for_another_offset_is_refused` |
| S1 `None` falls back to the process environment | `test_without_a_mapping_the_switch_is_off_and_the_process_is_not_read` |
| S2 invalid switch value read as off | `test_an_invalid_switch_value_stops_the_registration_and_names_it` |
| T1 timeout mapped to the login message | `test_a_cancelled_statement_is_a_timeout_and_not_a_login_problem` |
| C1 no switch line; C2 the line on any 404 | `test_a_closed_switch_names_the_switch`, `test_other_refusals_do_not_blame_the_switch` |
| G11–G13 route-off not recognised; requests continue | `with_the_switch_off_the_screen_names_it_and_stops_asking` |
| G14–G16 check repeats; no line; tab before the answer | `the_route_check_runs_once_and_decides_the_tab` |
| G17 timeout not recognised | `a_cancelled_read_says_it_timed_out` |

## Mutations

Python (`tests/unit/test_db2_preview.py` and the contract file):

| Mutation | Result |
| --- | --- |
| M1 raw number while `mask_nik` is on | killed by `test_numbers_follow_mask_nik` |
| M2 keep the manual list in a module variable | killed by `test_manual_use_case_never_stores_or_logs_the_list` |
| M2b log the manual list | killed by the same test |
| M3 outside inputs default instead of required | killed by `test_outside_area_requires_every_outside_input` |
| M3b outside inputs accepted inside | killed by `test_inside_area_refuses_outside_inputs` |
| M4 close succeeds on another WIB day | killed by `test_close_on_another_wib_day_conflicts_and_discards` |
| M5 read through another login | killed by `test_reads_use_the_preview_login_with_a_timeout` |
| M6 no one-open-per-operator in the state | survived at first (the use case checks first); killed after adding `test_the_state_itself_refuses_a_second_open_comparison` |
| M7, M7b no expiry; expiry ignores the WIB day end | killed by the two expiry tests |
| M8 constant order token | killed by `test_order_token_is_stable_per_list_and_shows_changes` |
| M9 switch defaults on | killed by `test_switch_defaults_off_and_rejects_unknown_values` |
| M10 no `no-store` guard | killed by the bearer and no-store route tests |
| M11 state keeps the raw number | killed by the CLI parity tests |
| M12 closing keeps the comparison | killed by `test_open_and_close_return_the_aggregates` |
| M13 terminal client: outside inputs not required | killed by two cases of `test_outside_inputs_are_required_outside_and_refused_inside` |

GUI (`cargo test --locked --lib db2_preview`):

| Mutation | Result |
| --- | --- |
| G1 reveal ignores the setting | killed by `masking_hides_numbers_and_offers_no_reveal` |
| G2 keep raw numbers when masked | killed by `raw_numbers_despite_the_mask_are_removed_before_the_model` |
| G3 pasted list kept after sending | killed by `the_list_is_sent_once_in_the_body_and_cleared` |
| G4 list-changed never set | killed by two tests |
| G5 outside inputs optional | killed by two tests |
| G6 paging uses the draft | killed by `paging_uses_the_applied_inputs_not_edited_drafts` |
| G7 late reply applied | killed by `a_response_that_arrives_after_lock_or_navigation_is_ignored` |
| G8 day change not mapped | killed by `a_day_change_or_a_restart_ends_the_comparison_with_a_start_again_state` |
| G9 page size 100 | killed by two tests |
| G10 reveal not reset when paging | survived (the reply also resets it); killed after adding `reveal_is_off_while_the_next_page_loads` |

## PostgreSQL run

The coordinator granted the disposable cluster once; it is released. The cluster
was stopped, so it was started detached and left through a crash recovery of
about 13 minutes without a restart. Result: the 3 parity tests passed (rows,
positions, reasons and names equal `capture_preview` for both areas and a page
boundary at 200; comparisons equal the CLI functions around a simulated final
sync; a login that can write is refused with `preview_unavailable`), plus the 10
existing customer-view tests. Both operator tables and every `taskbot_app` table
had unchanged checksums after each route. Disposable databases and roles were
dropped.

## Verification

### After the review fixes (`de1c106` code)

Same environment; PostgreSQL was not used. Baseline: `forge` `86eb545` in a
temporary detached worktree with the same virtual environment.

| Check | Result |
| --- | --- |
| Focused Python (three P9 files and `test_terminal_client.py`) | 320 passed |
| `ruff format --check .`, `ruff check .` | clean |
| `mypy .`, as committed and with the three strict-list entries added temporarily | no issues in 389 files, both |
| `markdownlint-cli2` on the note, CLI guide, findings index and `gui/README.md` | clean |
| GUI as committed: `cargo fmt --check`; clippy default, `--features fixture`, `--lib` with `-D warnings`; `cargo test --locked` | clean; 212 passed, 5 ignored |
| GUI with the registration patch applied by `git apply --ignore-whitespace`, then reverted: the same checks | clean; 215 passed, 5 ignored |
| `CARGO_TARGET_DIR` | `gui/target` of this worktree |
| Registration request on `3c9fe02` (throwaway copy): `mypy .`; OpenAPI, switch, P9 and HTTP tests; clippy; `cargo test --locked` | clean; 266 passed, 15 skipped; clean; 258 passed, 5 ignored |
| Full default suite, baseline | 2149 passed, 109 skipped |
| Full default suite, branch, run 1 | 2331 passed, 112 skipped, **1 failed** |
| Full default suite, branch, run 2 | 2331 passed, 112 skipped, **1 failed** (another test) |
| `scripts.compare_junit`, both runs | 186 added IDs (183 passed, 3 PostgreSQL skips), none vanished; the one failure is the only changed status |

The two failures are in `tests/integration/test_rekap_capture.py`, which this
branch does not change (nor `scripts/` or `tests/harness/`):

- run 1: `test_capture_fails_closed_when_private_value_reaches_output[opaque-test-id]`
  (the scan counted 0 private and raw values);
- run 2: `test_capture_stops_when_first_visible_customer_row_has_two_buttons[None-ambiguous-customer]`.

Each passed in the other full run and in repeated runs alone (the first five
times, the second three times). They look timing-dependent under full-suite
load; the cause was **not** investigated (**UNVERIFIED**), and the baseline was
run only once.

**Not verified after the fixes (no PostgreSQL):** the three tests of
`tests/integration/test_db2_preview_parity.py` (rows equal to `capture_preview`,
comparisons equal to the CLI, a writing login refused, unchanged checksums), and
that a real server statement timeout arrives as `preview_timeout` (the test
raises psycopg2's error class for SQLSTATE 57014).

### Build revision (`5a09f05`)

Run on `refido/parity-p9-db2` with `PYTHON_DOTENV_DISABLED=1`, a scratch
`LOCALAPPDATA` and `--basetemp`.

| Check | Result |
| --- | --- |
| Full default suite | 2317 passed, 112 skipped |
| `python -m scripts.compare_junit` against the forge baseline | no failures, no changed status; only added tests and 3 new skips (the PostgreSQL parity tests, which skip without `PILOT_DB_PASSWORD`) |
| `ruff format --check .`, `ruff check .`, `mypy .` | clean |
| `markdownlint-cli2` on the three docs | clean |
| GUI `cargo fmt --check`; clippy default, `--features fixture`, `--lib` with `-D warnings`; `cargo test --locked` | clean; 203 passed, the F564 launcher test did not flake |
| PostgreSQL parity run | passed, see [PostgreSQL run](#postgresql-run) |

Two test-only fixes came out of running beside `test_api_http.py`: the contract
helper runs each ASGI call in its own thread (a running uvicorn loop forbids
`asyncio.run`), and the log tests capture `uvicorn.error` directly because
uvicorn's logging setup stops it propagating to `caplog`.

## Registration request

For the integrator. Written for the switch shape of wave 1b (`create_app(...,
environ=)` and `src/api/http/switches.py`) and applied once, in a throwaway copy,
on `refido/parity-wave1b-integration` at `3c9fe02`, which was still in progress.

1. **`src/api/http/switches.py`** (`app.py` and `api_server.py` need no change
   beyond I1b's):

   ```python
   from src.api.http import db2_preview_routes, diagnostics_routes

   OPTIONAL_FEATURES = (
       ...,
       (db2_preview_routes.SWITCH, db2_preview_routes.register_db2_preview),
   )
   ```

   `register_db2_preview(app, environ)` reads and validates only
   `TASKBOT_API_DB2_PREVIEW` from the mapping; an unknown value raises
   `ValueError` naming it; `None` leaves the feature off. It never reads the
   process environment or `.env`. If I1b's shape is not merged first, give
   `create_app` the signature `create_app(context_factory, *, token,
   docs_enabled=True, environ: Mapping[str, str] | None = None)`, call
   `register_db2_preview(app, environ)` after
   `app.include_router(recovery_router)`, and pass `environ=source` in
   `api_server.py`.
2. **`pyproject.toml`**, mypy strict list: add `src.api.http.db2_preview_routes`,
   `src.controllers.db2_preview` and `src.database.db2_preview_views`.
3. **`.env.example`**: `TASKBOT_API_DB2_PREVIEW=0` with a comment that `1`
   adds the DB2 preview routes (read-only, through the preview login).
4. **Documents.** Run `uv run --locked python scripts/export_openapi.py`.
   `openapi.json` (all off) does not change;
   `openapi-all-switches.json` gains the five routes.
5. **`gui/src/drift.rs`**, add to `OPERATIONS`, then run `cargo fmt` (it rewraps
   three of these lines):

   ```rust
   ("/v1/operators/{operator_id}/db2-preview", "get"),
   ("/v1/operators/{operator_id}/db2-preview/manual-comparison", "post"),
   ("/v1/operators/{operator_id}/db2-preview/day-comparisons", "post"),
   ("/v1/db2-preview/day-comparisons/{comparison_id}/close", "post"),
   ("/v1/db2-preview/day-comparisons/{comparison_id}", "delete"),
   ```

   Then regenerate `gui/contract-projection.txt` with
   `cargo test --locked regenerate_api_contract_projection -- --ignored`
   (116 added lines).
6. **Two I1b tests pin the switch list** and must grow with it. These change
   existing tests, so the coordinator decides:
   - `tests/contract/test_api_switches.py`: add
     `DB2 = "TASKBOT_API_DB2_PREVIEW"`; add to `SWITCHED_ROUTES` the entry `DB2`
     with the five operations of item 5; in
     `test_the_switch_list_is_defined_once_with_both_features`, before
     `(STANDALONE, DIAGNOSTICS)` and `{STANDALONE: "1", DIAGNOSTICS: "1"}`, after
     `(STANDALONE, DIAGNOSTICS, DB2)` and the same mapping plus `DB2: "1"`.
   - `tests/contract/test_api_openapi.py`,
     `test_all_off_document_has_no_switched_routes`: add the five operations to
     the `switched` set and `or "db2-preview" in path` to the all-off check.
7. **GUI shell**: `git apply --3way --ignore-whitespace
   docs/activities/2026-12-06-parity-p9-registration.patch`. It replaces the
   test-only registration of `9971cf2` (do not drop that commit; the patch edits
   it). On this branch it applies cleanly. On `3c9fe02` it conflicts with P12 in
   `app.rs` and `controller.rs`, four places each: **keep both sides**; in the
   last `app.rs` place also close `poll_standalone_probe` (two braces) before
   `poll_db2`. The patch also holds the `gui/README.md` paragraph.
8. **`docs/guides/operator-api-guide.md`**: a "DB2 preview" section naming the
   switch, the five routes, the rule that rows follow `mask_nik`, that
   comparisons return counts only, `preview_timeout`, and that the day comparison
   lives in API memory (one per operator, ends at the end of the WIB day or after
   12 hours or at an API restart).
9. **Terminal client guide**: rows are in `docs/guides/taskbot-api-cli.md` (this
   branch).

## Limitations and open questions

- The screen is not reachable in the shipped app until the integrator applies the
  patch.
- Expiry of a day comparison is lazy: an expired one, with its keyed fingerprints
  and key, stays in memory until the next open or close call (`has_open`, `open`,
  `get`) or an API restart. It can no longer be used.
- A request can take up to 5 s to connect plus two 10 s statements, longer than
  the desktop's 15 s timeout; the desktop then reports a timeout of its own.
  Layout was checked only through label and click tests, not on a screen.
- Each page request classifies the whole table, like the CLI; the 10-second
  statement timeout bounds it. Real-table timing was not measured.
- The day-comparison state is per API process. Several API worker processes would
  not share it; the API runs one process today.
- The pasted list is in request memory while it is sent (the JSON buffer cannot be
  zeroized); this is the same limit as customer search.
