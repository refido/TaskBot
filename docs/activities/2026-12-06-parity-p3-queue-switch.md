# Parity P3b: desktop database queue switch (G04, Parity Q7)

Branch `refido/parity-p3b-queue`, base `forge` `4e87a42`. Scope: the queue
switch half of package P3 in the
[parity plan](../plans/2026-12-06-plan-cli-api-gui-parity.md). The owner
approved Parity Q7 on 2026-12-06 (DEC-061; DB6 on 2026-11-30). The history
limit is already on `forge`. No Python, backend or shared file changed. Only
the existing API is used: `database_queue_enabled` in `PATCH /v1/settings`
with `If-Match`, and `GET /v1/runs?status=queued`.

## Progress

- [x] Failing tests first (38 compile errors before the code existed).
- [x] State and gate in `gui/src/edit.rs`; intents and completion handling in
  `gui/src/controller/write.rs`; prepare and write transport in
  `gui/src/write_transport.rs`; card in `gui/src/edit_view.rs`; fixture
  cancels queued database runs on off in `gui/src/fixture/writes.rs`.
- [x] Ten new tests, five mutations killed, fmt, clippy (three modes) clean.
- [x] Review fixes (Agent C): incomplete-list wording, truncation and failed-read
  tests, explicit gate in three tests, stale review closed when the re-read
  fails.
- [ ] Integrator: apply the [Registration request](#registration-request).

## Behavior

- The card is separate from the Edit settings form. It cannot start while the
  form is open, and `settings_delta` has no switch field, so the normal save
  never carries it.
- **Gate.** `edit::QUEUE_SWITCH_BUILD` is `false`. The card is hidden and every
  switch intent is ignored while `Editor.queue_switch_gate` is off. Locking
  resets the gate to the build value.
- **Start** reads fresh `GET /v1/settings` (new `ETag`) and, when turning off,
  `GET /v1/runs?status=queued&limit=1000`. The API has no source filter, so
  batch runs are dropped in the client and only `database_queue` runs are
  listed (operator ID and run ID only).
- **On:** one confirmation; the card states that database runs can then be
  queued.
- **Off:** states that queued database runs are cancelled with
  `database_queue_disabled` (Operator API Q13), lists them, needs a second
  confirmation, then sends.
- **Write** sends exactly `{"database_queue_enabled": <bool>}` with `If-Match`
  set to the reviewed version.
- **412** reads the server state, shows its version and queue value, resets the
  confirmations and sends nothing. "Review again" restarts from a fresh read.
- A failed write also resets the confirmations. Dismiss, navigation and lock
  discard the review.

## Findings

### F609 · VERIFIED · The queue switch is separate from the normal settings save

The settings form and its patch never include `database_queue_enabled` (`normal_settings_save_never_carries_the_switch`, mutation M1).

### F610 · VERIFIED · Turning the queue off needs two confirmations

The first confirmation sends nothing and the second sends (`turning_off_lists_runs_needs_two_confirmations_and_cancels_them`, mutations M2 and M6).

### F611 · VERIFIED · Only queued database runs are listed before the queue is turned off

Queued batch runs are not listed (same test, mutation M3). The list is one page of at most 1000 runs. At the limit the card says "At least N".

### F612 · VERIFIED · A 412 on the queue switch shows the server state and never resends

The card shows the server version and queue value, resets the confirmations and blocks repeated confirmation until a fresh review (`stale_version_shows_server_state_and_needs_a_fresh_review`, mutation M4).

### F613 · VERIFIED · The queue switch gate defaults off and ignores its intents

`QUEUE_SWITCH_BUILD` is `false`, and the intents are ignored while the gate is off (`switch_is_unavailable_while_the_gate_is_off`, mutation M5).

## Tests and mutations

New tests are in `gui/src/write_tests.rs`, module `queue_switch` (15 tests).
Red run before implementation: `cargo test --locked --lib queue_switch` failed
with `could not compile taskbot-gui (lib test) due to 38 previous errors`.
Green after: `10 passed`, 15 after the review fixes.

| Mutation | Result |
| --- | --- |
| M1 add `patch.database_queue_enabled = Some(true)` to `settings_delta` | killed by `normal_settings_save_never_carries_the_switch` |
| M2 `required()` always 1 (skip second confirmation) | killed (3 tests) |
| M3 list every queued run, not only database runs | killed by the off test |
| M4 allow confirm while a 412 conflict is shown | killed by the 412 test (after strengthening it: the first version survived this mutation) |
| M5 ignore the gate in `QueueSwitchStart` | killed by `switch_is_unavailable_while_the_gate_is_off` |
| M6 first confirmation sends | killed (3 tests) |
| S1 truncation always false | killed by `a_full_page_marks_the_run_list_incomplete` |
| S2 failed queued-runs read treated as empty | killed by `a_failed_run_read_opens_no_review_and_never_claims_zero` |
| S3 keep the review open after a failed re-read | killed by `a_failed_reread_after_a_412_closes_the_stale_review` |
| S4 previous card wording (count 0 drops the incomplete notice) | killed by the two `an_incomplete_*` tests |

## Verification

All from `gui/` unless noted.

| Command | Result |
| --- | --- |
| `cargo fmt --check` | clean |
| `cargo clippy --locked --all-targets -- -D warnings` | clean |
| `cargo clippy --locked --all-targets --features fixture -- -D warnings` | clean |
| `cargo clippy --locked --lib -- -D warnings` | clean |
| `cargo test --locked` | 166 passed, 1 failed, 5 ignored: `backend::tests::monitor_requires_confirmation_for_running_and_queued_work` (see below) |
| `cargo test --locked monitor_requires_confirmation` (alone) | failed again |
| `uv run --locked ruff format --check .` | 388 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | Success: no issues in 382 source files |

**Launcher test (F564).** The test failed in the full run and again alone on
this branch (`Some((Close, Unknown))`) while other workers were building on the
same machine. It also failed alone on a clean `forge` `4e87a42` checkout under
the same load (`Some((Stop, Unknown))`). The reviewer then ran it alone on
clean `forge` without that load and it passed 3 of 3. So it is a load flake,
not a failure on `forge`, and no backend file is in this diff. I did not get a
passing run on this branch under load.

**Not run:** the full Python default suite and `compare_junit`. No Python or
backend file changed, and the suite needs the shared PostgreSQL cluster, which
this task does not own. Ruff and mypy are unchanged as above.

## Registration request

Both items are for the integrator. Nothing else outside the owned files is
needed.

1. `gui/src/read_view.rs`, `Page::Settings` arm, directly after the
   `history_limit` call:

   ```rust
   crate::edit_view::history_limit(ui, model, settings.history.len(), intents);
   crate::edit_view::queue_switch(ui, model, intents);
   ```

   Then remove the seven `#[allow(dead_code, reason = "...")]` attributes
   (the three `EditIntent::QueueSwitch*` variants, `QueueSwitchReview::runs`
   and `runs_truncated`, `edit_view::plural` and `edit_view::queue_switch`)
   that exist only because of the missing call.
2. **Enabling the gate** is an owner decision, not a mechanical merge step.
   Either set `QUEUE_SWITCH_BUILD` to `true` in `gui/src/edit.rs`, or make it
   `cfg!(feature = "queue-switch")` and add `queue-switch = []` under
   `[features]` in `gui/Cargo.toml`. It stays `false` until then.

## Limitations

- The queued-run list is one page of 1000. A full page shows "The list is
  incomplete" and "at least N" wording, also when it holds no database runs.
  A failed queued-runs read opens no review and shows the problem.
- The switch has no `gui/README.md` or guide text yet; those are shared files.
- Visual layout was checked only through the kittest label and click tests,
  not on a screen.
