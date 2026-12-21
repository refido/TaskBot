# Parity P7 · Guided setup (G14)

**Branch** `refido/parity-p7-setup`, from `forge` at `df3ebcb`. Package
[P7](../plans/2026-12-06-plan-cli-api-gui-parity.md#p7--guided-setup-g14)
of the CLI, API and GUI parity plan. Worker: Claude Sonnet 5.5, task
`task_8d8c62888a92`.

**Gate.** Parity Q12 has no owner answer in the Q&A file at this base. The
coordinator authorized wave 1 on 2026-12-05 under the owner's December 5
parity instruction, additive and easy to drop. The atomic `.env` import
endpoint is **not** built.

## Progress

- [x] Read `AGENTS.md`, the whole parity plan and the P7 brief.
- [x] Coordinator approved a test-only `#[cfg(test)]` registration in
  `gui/src/lib.rs` as its own commit (`545121f`).
- [x] Failing tests and stubs (`f7603e6`); red run recorded below.
- [x] Checklist logic, transport and view (`46f533d`); dead-code fix found by
  applying the registration in a scratch worktree (`dc84475`).
- [x] Mutations, GUI checks, Ruff, mypy, markdownlint.
- [x] Guide `docs/guides/gui-first-run.md`, findings F566–F570.
- [x] Full Python suite against a `forge` baseline.
- [x] Review RP7: registration request puts `Setup` last in `Page::ALL`,
  F569 rerun with the whole GUI suite, failed first read shown (`7d391ee`),
  batches limitation kept and documented.

Nothing is left on this branch. The integrator applies the
[registration request](#registration-request).

## What was built

| File | Role |
| --- | --- |
| `gui/src/setup.rs` | `Facts` (counts and booleans only), the four `Step`s, `Status` (Done, To do, Optional), `checklist()` and `shop_url_set()` |
| `gui/src/setup_transport.rs` | `read(api, token)`: `GET /v1/settings`, `GET /v1/operators`, `GET /v1/batches?limit=1`, reduced to `Facts` |
| `gui/src/setup_view.rs` | `show(ui, Option<&Facts>, failed, &mut Vec<Intent>)` where `failed` is `model.problem.is_some()`: progress, next step, one card per step, each with a button that emits `Intent::Navigate` to the existing screen |
| `gui/src/setup_tests.rs` | 19 tests: pure rules, transport over the fixture API and a request recorder, and egui_kittest view tests |
| `gui/src/lib.rs` | Test-only registration (four `#[cfg(test)]` lines), approved by the coordinator |
| `docs/guides/gui-first-run.md` | The guided setup section for owners |

Steps and their rules:

| Step | Done when | Opens |
| --- | --- | --- |
| Settings | Shop address is `http(s)` with a host that is not `.example` (migration 004 inserts `https://your-app.example`) | Settings |
| Operators | At least one active operator | Operators |
| Credentials | At least one active operator and every active operator has `has_credentials` | Operators |
| Batches | At least one batch exists; **Optional** when `database_queue_enabled` is on | Batches |

The page has no write and no new API call. It shows how many steps are done,
names the next one and, when ready, offers **Open Runs**. It names
`scripts/import_env_settings.py` as the CLI-only way to copy a `.env`.

## Findings

### F566 · VERIFIED · The setup checklist uses only three existing reads

`setup_transport::read` issues exactly `GET /v1/settings`,
`GET /v1/operators` and `GET /v1/batches?limit=1`, each with the bearer
token, and nothing else. The test
`reads_only_the_three_existing_routes_with_the_bearer_token` serves an axum
recorder and asserts the sorted method, URI and bearer list. No route,
model, OpenAPI or contract-projection change is needed; the existing drift
test passes with the registration applied (F569).

### F567 · VERIFIED · The credentials step needs a login on every active operator

An operator that exists without a saved login leaves the credentials step
**To do**, which is the brief's mutation. Inactive operators are counted
separately and complete neither operator step. Tests:
`an_operator_without_a_login_keeps_the_credentials_step_open`,
`credentials_step_counts_every_active_operator`,
`inactive_operators_do_not_complete_the_operator_steps`, and the fixture
flows `fixture_walks_from_partly_configured_to_complete` and
`populated_fixture_ignores_the_inactive_operator_without_a_login` (the
populated fixture's inactive operator 7 has no login and must not count).

### F568 · VERIFIED · The migration placeholder keeps the settings step open

Migration `004-taskbot-app.sql` seeds `https://your-app.example`. Any
`.example` host (RFC 2606 reserved), a non-http scheme, an unparsable value
or an empty host is not a shop address. `placeholder_and_unusable_shop_addresses_do_not_count_as_set`
and `empty_fixture_reads_as_a_fresh_deployment` (which patches the fixture
back to the placeholder) cover it. `Facts` never holds the address; the
populated test asserts the fixture URL is absent from its debug output.

### F569 · VERIFIED · The registration request compiles and works end to end

**Corrected after review RP7.** The first version of the request put `Setup`
after `Dashboard` in `Page::ALL`. I had run only `cargo test --locked setup_`
(18 passed) on it, which missed that the existing test
`view::tests::keyboard_tabs_through_nav_in_display_order` tabs through the
navigation in `Page::ALL` order and expects Dashboard then Operators. The
reviewer's full run of that version gave 135 passed, 1 failed. The request now
puts `Setup` **last** in the enum and in `Page::ALL`, so no existing test
changes.

The corrected [registration request](#registration-request) was applied, not
committed, in a scratch detached worktree at `7d391ee` with the optional
end-to-end test appended. Results there: `cargo fmt --check` clean, both
clippy configurations clean with `-D warnings`, and the whole
`cargo test --locked` gave **138 passed, 0 failed, 5 ignored** on three runs
(118 on forge + 19 P7 tests + the end-to-end test). The first run, straight
after the build, had one failure in the launcher test of F570 (137 passed);
the three reruns passed. The end-to-end test unlocks, navigates to Setup,
gets `Query::Setup`, stores the fixture reply as `Data::Setup`, renders
"1 of 4 steps done." and **Open Operators** navigates. An earlier application
showed two dead-code warnings in the shipped build (`PLACEHOLDER_SHOP`,
`Checklist::ready`); `dc84475` fixed them on the branch.

### F570 · PARTIAL · Backend launcher tests fail under CPU load

While the full Python suite ran in the background, `cargo test --locked`
failed twice in unrelated launcher tests:
`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`
(`launcher did not respond as expected: Running(true), Some((Close, Unknown))`)
and, on the first loaded run, two failures (133 passed). The same suite
passed 135 of 135 before the load and again afterwards (see
[GUI checks](#gui-checks)). No P7 file is involved. The cause (a fixed
launcher wait under load) is not diagnosed; recorded so the integrator does
not mistake it for a P7 regression. The reviewer could not reproduce it under
synthetic CPU load (3 of 3 runs passed on forge and on the branch). It failed
once more on 2026-12-05 in the scratch registration run of F569, on the first
run straight after a build, and passed on the three reruns.

## Red run

After commit `f7603e6` (stubs with `unimplemented!()`):

```text
cargo test --locked setup_
test result: FAILED. 1 passed; 16 failed; 0 ignored; 0 measured; 123 filtered out
```

The one pass is `each_step_opens_an_existing_screen`, because `Step::page`
was written with the types.

Review RP7 nit 2, before `7d391ee` (the view took `failed` but ignored it):

```text
cargo test --locked setup_
test setup_tests::view_reports_a_failed_first_read_instead_of_waiting ... FAILED
test result: FAILED. 18 passed; 1 failed; 0 ignored; 0 measured; 123 filtered out
```

After the fix: 19 passed. Ignoring `failed` is the mutation this test kills.

## Mutations

Each was applied to the working tree, run with `cargo test --locked setup_`,
and restored (`17 passed` afterwards).

| Mutation | Killed by |
| --- | --- |
| Credentials step **Done** whenever an operator is active (brief's mutation: done when only the operator exists) | 4 failed: `an_operator_without_a_login_keeps_the_credentials_step_open`, `credentials_step_counts_every_active_operator`, `view_shows_partial_progress_and_completion`, `fixture_walks_from_partly_configured_to_complete` |
| Transport reports `active_without_credentials: 0` | 2 failed: `reads_only_the_three_existing_routes_with_the_bearer_token`, `fixture_walks_from_partly_configured_to_complete` |
| Transport counts inactive operators as active | 1 failed: `populated_fixture_ignores_the_inactive_operator_without_a_login` |
| Placeholder check removed (any host counts) | 2 failed: `placeholder_and_unusable_shop_addresses_do_not_count_as_set`, `empty_fixture_reads_as_a_fresh_deployment` |

## Security checks

- No credential, PIN, customer number or shop address reaches `Facts` or the
  page; only counts, booleans and the settings version (F566, F568).
- The synthetic batch in the fixture test is `0000000000000001`; the login is
  `setup@fixture.invalid` with PIN `000000`, sent only to the loopback fixture.
- The page only navigates; writes stay on the existing screens with their
  reviews. No new route, so no auth surface is added.
- No `.env`, `reports/`, real shop or PostgreSQL cluster was used. No
  database-backed test is needed for P7.

## GUI checks

On the branch at `dc84475`, in `gui/`:

| Command | Result |
| --- | --- |
| `cargo fmt --check` | clean |
| `cargo clippy --all-targets --locked -- -D warnings` | clean |
| `cargo clippy --all-targets --locked --features fixture -- -D warnings` | clean |
| `cargo test --locked` (forge `df3ebcb`, detached scratch worktree) | 118 passed, 0 failed, 5 ignored |
| `cargo test --locked` (branch at `dc84475`, unloaded) | 135 passed, 0 failed, 5 ignored |
| `cargo fmt --check`, both clippy configurations (branch at `7d391ee`) | clean |
| `cargo test --locked` (branch at `7d391ee`) | 137 passed, 0 failed, 5 ignored |

The 19 P7 tests account for the difference from forge. `drift.rs` was not changed.

## Python checks

No Python file changed. Environment: `PYTHON_DOTENV_DISABLED=1`, scratch
`LOCALAPPDATA` and `--basetemp`, `PLAYWRIGHT_BROWSERS_PATH` set,
`uv sync --locked`.

| Command | Result |
| --- | --- |
| `uv run --locked ruff format --check .` | 379 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | Success: no issues found in 373 source files |
| `npm exec --offline -- markdownlint-cli2 <changed .md files>` | 0 issues (guide, activity note, findings index) |
| Full suite, forge `df3ebcb` baseline | 1953 passed, 108 skipped (16 min 25 s) |
| Full suite, branch | 1953 passed, 108 skipped (11 min 32 s) |
| `python -m scripts.compare_junit base.xml cand.xml` | 0 new failures, 0 vanished, 0 added, 0 new skips, 0 changed status or message; the 108 skips are the same PostgreSQL opt-in tests in both |

## Registration request

For the integrator. Verified in a scratch worktree (F569). Apply in this
order; every line is additive except the `lib.rs` replacement.

1. `gui/src/lib.rs`: replace the test-only lines with the shipped
   registration (keep `setup_tests` test-only).

   ```rust
   mod setup;
   #[cfg(test)]
   mod setup_tests;
   mod setup_transport;
   mod setup_view;
   ```

2. `gui/src/model.rs`: add `Setup` **last**, after `Help`, in `enum Page`
   and in `Page::ALL` (size 11 → 12), and add its `label()` arm. Do not put it
   after `Dashboard`: `view::tests::keyboard_tabs_through_nav_in_display_order`
   expects the existing navigation order.

   ```rust
   Self::Setup => "Setup",
   ```

3. `gui/src/read.rs`: `Query::Setup` after `Intake(Option<String>)`, and
   `Data::Setup(crate::setup::Facts)` after `Intake(Intake)`.
4. `gui/src/read_transport.rs`, in `read()` before `Query::Settings`:

   ```rust
   Query::Setup => Data::Setup(crate::setup_transport::read(api, token).await?),
   ```

5. `gui/src/controller/browse.rs`, in `query()` before `Page::Settings`:

   ```rust
   Page::Setup => Query::Setup,
   ```

6. `gui/src/view.rs`, in the central-panel `match model.page` after
   `Page::Deduplication`:

   ```rust
   Page::Setup => {
       let facts = match &model.read {
           Some(crate::read::Data::Setup(facts)) => Some(facts),
           _ => None,
       };
       crate::setup_view::show(ui, facts, model.problem.is_some(), &mut intents);
   }
   ```

7. `gui/src/read_view.rs`: add `| Page::Setup` to both `unreachable!()` arms
   (the heading match and the body match).
8. Optional end-to-end test, append to `gui/src/setup_tests.rs` once the
   registration exists (it passed in the scratch worktree):

   ```rust
   #[tokio::test]
   async fn registered_setup_page_polls_existing_routes_and_navigates() {
       use crate::controller::{Clock, Completion, Controller};
       use std::time::Duration;
       let clock = Clock { elapsed: Duration::ZERO, utc: now() };
       let api = fixture_api(Scenario::Empty).await;
       let mut controller = Controller::default();
       controller.drafts.token.push_str(fixture::TOKEN);
       controller.dispatch(Intent::Unlock, &clock);
       controller.dispatch(Intent::Navigate(Page::Setup), &clock);
       let poll = controller.advance(&clock, true).unwrap();
       assert!(poll.query == crate::read::Query::Setup);
       let result = crate::transport::request(&api, &poll).await;
       controller.complete(
           Completion { session: poll.session, generation: poll.generation, day: poll.day, result },
           &clock,
       );
       let Some(crate::read::Data::Setup(facts)) = &controller.model.read else {
           panic!("the Setup page did not store its facts");
       };
       assert_eq!(facts.active_operators, 0);
       let mut harness = Harness::builder()
           .with_size(egui::vec2(1250., 1600.))
           .build_state(
               move |ctx, controller: &mut Controller| {
                   for intent in crate::view::render(ctx, &controller.model, &mut controller.drafts, None) {
                       controller.dispatch(intent, &clock);
                   }
               },
               controller,
           );
       harness.get_by_label("1 of 4 steps done.");
       harness.get_by_label("Open Operators").click();
       harness.run();
       assert!(harness.state().model.page == Page::Operators);
   }
   ```

   Run `cargo fmt` after pasting.

No change is needed to `routes.py`, `models.py`, `app.py`, `api_worker.py`,
migrations, `docs/api/openapi.json`, `gui/contract-projection.txt`,
`gui/src/drift.rs`, `pyproject.toml`, `.env.example` or the operator API
guide. Optional for the integrator: link `docs/guides/gui-first-run.md` from
`gui/README.md` and the GUI user guide.

## Limitations and open points

- Parity Q12 still has no recorded owner answer; the coordinator authorized
  the work. The `.env` import stays CLI-only and no import endpoint exists.
- The checklist refreshes on the normal 10-second poll of the Setup page; it
  reads the batch list with `limit=1` and no status filter, so it knows "a
  batch has been added", not "an open batch for each operator". A deployment
  whose only batches are finished or expired shows the batch step as done.
  Kept as is after review RP7.
- After a successful read, a later failed poll keeps the last checklist, with
  the shell's stale banner, like every other read page. A failed **first**
  read shows "No data available" (`7d391ee`).
- "Settings done" means a real shop address. Other settings keep their
  defaults; the step text asks the owner to review them.
- Windows desktop interaction was checked only through egui_kittest, not by
  hand.
- Running two worktrees with one shared `CARGO_TARGET_DIR` reused a stale
  test binary (123 tests instead of 140) until `lib.rs` was touched. The
  forge baseline count above came from the forge sources; later runs used
  separate target folders.
