# Parity P12 · Standalone run history (G02)

Branch `refido/parity-p12-runs`, based on local `forge` at `86eb545`. Plan: [P12](../plans/2026-12-06-plan-cli-api-gui-parity.md#p12--standalone-run-history-g02). Owner gate: DEC-061 (Parity Q5), DEC-064 (Parity Q20 and Q21).

## Progress

- [x] Python tests first (red: `ImportError: cannot import name 'standalone_runs' from 'src.api'`, 2 collection errors), then `src/api/standalone_runs.py` and `src/api/http/standalone_run_routes.py`.
- [x] Terminal client group `standalone-runs list|get` (Parity Q21), tests in `tests/unit/test_standalone_runs_cli.py`.
- [x] GUI modules, fixture routes and 24 tests in `gui/src/standalone_runs_tests.rs`.
- [x] Mutations: 8 Python and 6 more from the review fixes, 6 + 8 GUI.
- [x] Review fixes S1–S4 and nits (see [Review fixes](#review-fixes)).
- [x] Ruff, mypy (also `--strict` on the two new modules), Rust fmt and clippy, Markdown lint.
- [x] Full Python suite against a `forge` baseline (see Evidence).
- [ ] Integrator: apply the [Registration request](#registration-request).

## What was built

| File | Role |
| --- | --- |
| `src/api/standalone_runs.py` | Bounded scan, link refusal, allow-listed totals through `read_run_totals`, linkage query, list and detail use cases, start-up switch parser |
| `src/api/http/standalone_run_routes.py` | `GET /v1/standalone-runs` and `GET /v1/standalone-runs/{report_run_id}`, `install(app, enabled=)` |
| `src/api/terminal_commands.py` | `standalone-runs list [--days --status --limit --offset]` and `get REPORT_RUN_ID` (one addition at the end of the parser) |
| `gui/src/standalone_runs*.rs`, `controller/standalone_runs.rs`, `fixture/standalone_runs.rs` | "Started outside the API" tab of Runs: window and status filters, paging, details pane |
| `tests/harness/standalone_runs_fixture.py` | Synthetic folders, junction helper, fake database seam |

Behavior as the brief states: switch `TASKBOT_API_STANDALONE_RUNS` (default 0), window 1–92 days (default 7, today included), at most 1,000 folders per request, no link or junction followed, counts and statuses only, folders linked to an API run excluded by one read-only query on `taskbot_app.run.report_run_id`, nothing written or deleted, `Cache-Control: no-store`, bearer auth.

Choices the brief left open:

- The window is `days` calendar days including today, by the folder's date. Detail reads reach 92 days back whatever the list window.
- `run_meta.json` over 64 KiB, more than 64 operator labels, duplicate labels, a summary over 8 MiB, a missing or corrupt file, a link (symlink, junction or any reparse point), or a non-path-safe operator label gives status `unreadable` with null counts in the list and 409 `report_unreadable` in the detail.
- Status values and operator statuses pass an allow-list (anything else becomes `unknown` or null); times must parse as ISO; counts are clamped to 0..10^9; operator labels that are not operator IDs show as `(hidden label <n>)`, which no real label can equal: it is never shaped like an operator ID, so a real label with that text is itself replaced by a stand-in. (The path-safe label rule would allow spaces and parentheses; it is not the reason.)
- Past 1,000 folders in a single day folder the newest-first order inside that day is not guaranteed (`truncated` is true).

## Findings

### F626 · VERIFIED · Standalone folders are read only from the API's own reports root, inside a bounded window

`scan_folders` visits only `YYYY/MM/DD/<run name>` for the requested days, refuses links at every level, and stops at 1,000 folders (`test_window_counts_today_and_the_days_before_it`, `test_default_cap_is_one_thousand_folders`, `test_a_linked_*`, `test_no_request_value_can_move_the_root`). Mutations M1, M2, M5.

### F627 · VERIFIED · Folders linked to an API run are excluded with one read-only query

`test_linked_folders_are_excluded_and_never_read`, `test_one_readonly_query_covers_only_the_examined_names`; mutation M3. A database outage gives 503, never an unlabelled list.

### F628 · VERIFIED · Responses carry counts, statuses, times and operator labels only

Planted numbers, emails, `status_reason`, `nik_lists` and the scratch path never appear (`test_planted_values_paths_and_reasons_never_appear`, `test_free_text_status_becomes_unknown`); mutation M4.

### F629 · VERIFIED · With the switch off the routes do not exist and OpenAPI is unchanged

`test_switch_off_registers_nothing_and_leaves_openapi_unchanged`, `test_switch_on_adds_exactly_the_two_read_routes`.

### F630 · VERIFIED · `read_run_totals` trusts operator labels from `run_meta.json`, so the standalone reader guards in front of it

`read_run_totals` joins each label from `run_meta.json` into `operators/<label>/summary.json` with no guard, for every run it reads from disk, API-started or not. A `main.py` folder's file is untrusted, so a label such as `..\..\x`, an absolute path or a UNC path would make it open another `summary.json` outside the folder. `read_folder` refuses such labels, duplicates, more than 64 labels and files over 64 KiB before the call (`test_traversal_labels_are_not_followed`, `test_a_folder_with_too_many_labels_is_unreadable_and_not_read`, `test_duplicate_labels_are_unreadable`; mutations M6, P1, P2) and compares the labels the call used with the ones it checked (`test_labels_swapped_between_the_checks_and_the_read_are_refused`, mutation P3). `read_run_totals` itself is unchanged. An earlier version of this note said that for a managed run the label is the API's own; that was wrong, see F642.

### F641 · VERIFIED · A managed run whose best-effort link failed and whose worker died shows as started outside the API for 92 days

The `run_meta.json` written by the API worker (`cli._write_run_meta`) holds the operator labels, dates and status only. It carries no managed-run identifier (the run UUID appears only in logs), so the standalone reader cannot tell such a folder from a `main.py` one, and the label stays as approved. Two causes: (a) transient, between the first `run_meta.json` write and the successful link to `taskbot_app.run.report_run_id`, a managed run shows as a standalone `running` folder; (b) permanent, when the link thread fails (100 ms lock and 250 ms statement timeouts, the failure is only logged) and the worker then dies before `finish_run`, because `recover_interrupted_runs` does not set `report_run_id`. A real fix needs an API marker in `run_meta.json` or linking in recovery; both touch the run path and are outside P12. Not changed here.

### F642 · VERIFIED · `GET /v1/runs/{run_id}/totals` joins unguarded labels from `run_meta.json` (exists on forge)

On forge `86eb545`, the non-live branch of the totals route (`routes.py:856`) calls `read_run_totals`, which joins every label from the on-disk `run_meta.json` into `operators/<label>/summary.json`. An absolute or UNC label opens another `summary.json` (an outbound SMB connection or a hang). Foreign counts are not returned, because the route keeps only the run's own `operator_id` entry (`routes.py:884`). The precondition is write access to the run's `reports/` folder. The live branch and `run_summary._summary_path` are safe. Proposed follow-up task: move the label guard and containment into the non-live path of `read_run_totals`. The same guard also closes the second-read race of the standalone reader: a swapped label is opened by `read_run_totals` before the recheck refuses the result. This task does not change that route.

## Review fixes

| Item | Change |
| --- | --- |
| S1 | The tab is hidden until a one-time check finds the route. The check is one `GET /v1/standalone-runs?days=1&limit=1` on its own thread (`Probe` in `standalone_runs_transport.rs`, started from `app.rs`) so the Runs poll sequence is unchanged. A 404 means off; any other failure, a thread that panicked, or a closed channel is a failed check and is not taken as off. A failed check hides the tab until the next lock and unlock, which asks again; there is no retry in between (`a_failed_check_is_not_repeated_and_does_not_mean_off`, `a_probe_thread_that_died_counts_as_a_failed_check`). The answer is remembered until lock; a new unlock asks again, an answer from an older unlock is ignored. A 404 while the tab is open closes it, shows a notice, and stops asking. The earlier sentence "it is absent while the backend answers 404" was wrong: the first version showed the tab and polled every 30 s. |
| S2 | `run_meta.json` is checked once per folder and then read a second time inside `read_run_totals`; limit 64 KiB and 64 labels, duplicates refused, all as `unreadable`. The first read checks size, labels and duplicates; `read_run_totals` then opens the file again inside its own code, which this task may not change. The labels it used are compared with the checked ones only after it returns, so a local writer who swaps labels between the two reads makes the result refused but cannot stop `read_run_totals` from opening the swapped paths first (F642's UNC case). A guard inside `read_run_totals` closes this. |
| S3 | The API worker's `run_meta.json` has no managed-run identifier, so the label stays as approved; recorded as F641. |
| S4 | F630 corrected; F642 added (pre-existing on forge, route not changed). |
| Nit | `standalone-runs list/get` print that the route is off (naming `TASKBOT_API_STANDALONE_RUNS`) on the missing-route 404; the detail route's own `run_not_found` prints normally. |
| Nit | The always-skipped junction-for-file test is replaced by `test_a_file_that_is_a_reparse_point_is_unreadable` for `run_meta.json` and `summary.json`; it runs here by faking the reparse attribute on `lstat`. |
| Nit | The stand-in label is `(hidden label <n>)`, which cannot equal a real label. |

Python mutations (one at a time, files restored and diffed): P1 no label count limit, P2 allow duplicate labels, P3 no label recheck after the read, P4 stand-in label can collide with a real one, P5 file link not refused, P6 terminal prints a bare 404: each killed by its own test.

GUI mutations: G7 tab always visible, G8 404 on the list treated as an ordinary problem, G9 check never marked as asked, G10 the tab opens although the route is off, G11 leaving Runs forgets the answer, G12 any failed check means off, G13 an answer from an older unlock accepted, G14 check sent inside the Runs poll: each killed (G7 5 tests, G8, G9, G10, G12, G13 one each, G11 4, G14 22 existing tests).

## Evidence

Environment: `PYTHON_DOTENV_DISABLED=1`, scratch `LOCALAPPDATA` and `--basetemp`, `PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`. No database, port 8765, shop or `reports/` folder was used.

**Focused Python.** the three standalone test files → 101 passed, 4 skipped. The 4 skips are the symlink variants (the account cannot create symlinks); the junction variants (`mklink /J`) and the reparse-attribute test ran and passed.

**Python mutations** (applied one at a time, both Python test files run, file restored):

| Mutation | Result |
| --- | --- |
| M1 never treat a path as a link (follow junctions) | killed by `test_a_linked_day_folder_is_not_followed[junction]` |
| M2 drop the window bound | killed by `test_window_counts_today_and_the_days_before_it` |
| M3 include linked folders | killed by `test_linked_folders_are_excluded_and_never_read` |
| M4 no status allow-list (free text passes through) | killed by `test_free_text_status_becomes_unknown` |
| M5 no folder cap | killed by `test_cap_stops_the_scan_and_marks_it_truncated` |
| M6 no operator-label guard | killed by `test_traversal_labels_are_not_followed[..]` |
| M7 no `run_meta.json` size cap | killed by `test_oversized_meta_is_unreadable_without_counts` |
| M8 skip the resolved-path containment check | **survived**: the per-level `lstat` link refusal already makes it unreachable, so it is defense in depth. Kept as the brief requires it |

The brief's "pass `status_reason` through" has no direct mutation point because `RunTotals` has no such field; the planted `status_reason` test would fail for any code path that added it.

**GUI** (in `gui/`, with the registration patch applied temporarily and reverted before the commit): `cargo fmt --check` clean; `cargo clippy --all-targets --locked -- -D warnings`, with `--features fixture`, and `--lib` all clean; `cargo test --locked` → 196 passed, 0 failed, 5 ignored. Mutations G1 accept any window, G2 skip the reply window check, G3 keep stale replies, G4 show raw operator labels, G5 accept any folder name, G6 open an unlisted run: each killed by one test (`intents_outside_their_screen_or_range_are_ignored`, `replies_that_do_not_fit_the_request_are_rejected`, `a_reply_for_an_older_query_is_dropped`, `hostile_labels_and_numbers_are_hidden_on_screen`, and the first and second again for G5 and G6).

**Static checks.** `ruff format --check .` and `ruff check .` clean; `mypy .` no issues; `mypy --strict` on the two new modules reports nothing in them.

**Full suite.** `python -m pytest --junitxml` on forge `86eb545` (detached scratch worktree): 2149 passed, 109 skipped, 0 failed. Candidate (after the review fixes): 2250 passed, 113 skipped, 0 failed. `python -m scripts.compare_junit baseline.xml candidate.xml`: new failures 0, vanished 0, added 105 (all in the three new test files), changed status 0, new skips 4 (the symlink variants, skipped with a reason). Known flake F564 (backend launcher test) did not occur in either run, so there is no rerun to record; `tests/unit/test_backend_launcher.py` passed in both.

**Re-review nits (after `30c06b2`).** With the registration patch applied temporarily and reverted afterwards, and a `CARGO_TARGET_DIR` of its own: `cargo fmt --check` clean; `cargo test --locked` → 198 passed, 0 failed, 5 ignored; `cargo clippy --all-targets --locked -- -D warnings`, with `--features fixture`, and `--lib` all exit 0. `python -m pytest` on the three standalone test files, with its own `--basetemp` (the shared pytest temp folder denied access), → 101 passed, 4 skipped. The full Python suite was not rerun, as no Python file changed.

## Registration request

For the integrator. Nothing else outside the owned files is needed. The GUI part is the patch [`2026-12-06-parity-p12-registration.patch`](2026-12-06-parity-p12-registration.patch) (`git apply --ignore-whitespace`, 73 added lines in nine shell files, now including `app.rs`; `cargo test --locked` was green with it applied).

Python:

1. `src/api/http/config.py`: add `standalone_runs: bool` to `ApiSettings` and, in `from_env`, `standalone_runs = switch_enabled(source)` with `from src.api.standalone_runs import switch_enabled`. An invalid value raises `ValueError` naming `TASKBOT_API_STANDALONE_RUNS`.
2. `src/api/http/app.py`: add a `standalone_runs: bool = False` parameter to `create_app` and, after `app.include_router(recovery_router)`:

   ```python
   from src.api.http.standalone_run_routes import install as install_standalone_runs
   install_standalone_runs(app, enabled=standalone_runs)
   ```

   and pass `settings.standalone_runs` from the server entry point (`api_server.py`).
3. `pyproject.toml`: add `src.api.standalone_runs` and `src.api.http.standalone_run_routes` to the mypy strict list (both pass `--strict`).
4. `.env.example`: `TASKBOT_API_STANDALONE_RUNS=0` with the comment "1 lists runs started with main.py from this checkout (read-only)".
5. OpenAPI and `gui/contract-projection.txt`: regenerate with the switch on (adds the two read routes, the `StandaloneRunOut` and `StandaloneRunListOut` schemas; `RunTotalsOut` is reused). With the switch off nothing changes.
6. `docs/guides/operator-api-guide.md`: say that the list covers only this checkout's `reports/`, shows the last 7 days by default and at most 92, at most 1,000 folders, counts only, labels folders "started outside the API", and that TaskBot never deletes them.
7. `docs/guides/taskbot-api-cli.md` (P1 guide): add `standalone-runs list` and `standalone-runs get`.
8. `docs/guides/gui-user-guide.md`, under "Runs and reports": add "**Started outside the API** appears on Runs only after the backend has answered that it has this history. If that check fails, the tab stays hidden until you lock and unlock again."

GUI (patch): the route check in `app.rs` (`standalone_probe` field, `poll_standalone_probe`, called after `poll_api_docs`); navigation calls `standalone_runs.leave()`; module declarations in `lib.rs`; `Model.standalone_runs`; `Query::StandaloneRuns` and `Data::StandaloneRuns` in `read.rs`; the read arm in `read_transport.rs`; `Intent::StandaloneRuns`, reset on navigate and lock, completion and failure arms, the loading flag and the 30-second interval in `controller.rs`; the query arm in `controller/browse.rs`; the tabs and screen in `read_view.rs` (`runs`); the module and two routes in `fixture.rs` (`pub(crate) mod standalone_runs`). The tab is rendered by `standalone_runs_view::tabs`; `gui/README.md` needs a line for the tab, including that the tab appears only after the backend has answered that it has the route, and that a failed check (backend not reachable yet, a 401, a crashed check) keeps the tab hidden until the next lock and unlock. The Tab-order test in `view.rs` is unaffected because no `Page` variant is added.

## Limitations

- Symlink variants of the link tests were skipped here (no privilege); junctions and the reparse attribute were tested.
- `read_run_totals` still reads `run_meta.json` once more itself; the labels are compared afterwards, so a swap in between has its result refused, but the swapped paths have already been opened and the second read is not removed (that function is not changed here; see F642).
- The route-check thread glue in `app.rs` has no unit test (the controller and transport halves do); the screen was not checked visually.
- Nothing was run against a real `reports/` folder or a real database: linkage is tested through a fake database seam, so the SQL (`report_run_id = ANY(%s::text[])`) was not executed on PostgreSQL. The PostgreSQL cluster was not used.
- Visual layout was checked only through label and click tests, not on screen.
- A scan with a status filter reads every unlinked folder in the window (up to 1,000); without a filter only the requested page is read.
- Merge conflicts are likely in `src/api/terminal_commands.py` (P9 also appends commands) and in the shared files above.

## Open questions

None for the owner. Follow-up tasks proposed: F642 (guard the existing totals route) and F641 (mark managed runs in `run_meta.json` or link them in recovery).
