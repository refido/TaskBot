# Parity P3 · Desktop settings-history limit

Branch `refido/parity-p3-settings`, based on local `forge` at `df3ebcb`.
Scope: package P3 of the
[parity plan](../plans/2026-12-06-plan-cli-api-gui-parity.md#p3--desktop-settings-controls-g04),
**history limit only** (G04 part). The database queue switch waits for DB6
and Parity Q7 and was not built. Parity Q6 has no recorded owner answer; the
coordinator authorized wave 1 on 2026-12-05 under the owner's parity
instruction, so the change is additive and can be dropped as one unit.

## Progress

- Done: tests first (red), implementation in owned files (green), seven
  mutations (all killed), trial of the registration request (green, then
  reverted), GUI checks, Python checks, full suite compared with `forge`.
- Left for the integrator: apply the [registration request](#registration-request)
  at merge, then run `cargo test --locked` in `gui/`.
- Review RP3 follow-up done: M8 is killed by a new assertion, and F564 is recorded as pre-existing.
- Nothing is pending on this branch.

## F561 — VERIFIED — The desktop can choose the settings-history limit

`GET /v1/settings/history` accepts `limit` from 1 to 1000 and defaults to 50
(`src/api/http/routes.py`, `Limit` and `settings_history`; projection line
`GET /v1/settings/history parameter query limit` in
`gui/contract-projection.txt`). Before this change the GUI never sent
`limit`, so it always showed at most 50 changes.

- `gui/src/edit.rs`: `HISTORY_LIMITS` (10, 25, 50, 100, 250, 500, 1000) and
  `HistoryLimit`, which can only hold one of those values, so the GUI can
  never send a value the route rejects. `Editor::history_limit` is `None`
  until the owner chooses. `Editor` is reset on lock, so the choice is
  remembered for the unlocked session only (the brief's "remembered per
  session").
- `gui/src/write_transport.rs`: `settings_history(api, token, limit)`. With
  `None` it calls the existing `Api::settings_history` unchanged, so the
  request has no query string and is byte-identical to today's. With a
  choice it sends exactly `limit=<rows>` with the bearer token.
- `gui/src/controller/write.rs`: `EditIntent::HistoryLimit(Option<HistoryLimit>)`.
  Ignored while locked or when the value is unchanged. On a change it stores
  the value and, on the Settings page with no form open, starts a new read
  session at once (`query_changed(false, …)`: drops an in-flight read with
  the old limit and keeps the shown data until the new read arrives).
- `gui/src/edit_view.rs`: `history_limit(ui, model, shown, intents)`, a
  combo box labelled "Settings history rows" with "Server default (50)" and
  `<n> changes` choices. When the number of rows shown reaches the limit it
  adds "The newest `<n>` changes are shown. Older changes may exist."

The selector is an action that does nothing unless the owner uses it; no
switch was added (plan rule 5). No API route, field, OpenAPI document,
golden master or Python file changed.

## F562 — VERIFIED — The settings read path is outside P3's owned files

The history request is made in `read_transport.rs` (P2's file) from
`Query::Settings` (`read.rs`), chosen in `controller/browse.rs`, and the
Settings page is drawn by `read_view.rs` (P2's file). P3's owned files
cannot reach it, so the wiring is a registration request.

Carrying the limit in `Poll` (`controller.rs`) was rejected: `Poll` is
built by struct literal in existing tests (`read_tests.rs` `poll()` and the
`rejected` poll, `fixture.rs` tests, `view.rs` tests), so a new field would
force edits to existing tests. The request instead adds a
`Query::SettingsWithHistory(HistoryLimit)` variant that is chosen only after
the owner picks a limit. With no choice the controller still issues
`Query::Settings`, so `controller.rs`'s
`Query::Settings` assertion and every existing read test stay valid.

Until registration, `edit_view::history_limit` and
`write_transport::settings_history` are unreachable in the non-test build.
They carry `#[cfg_attr(not(test), expect(dead_code, …))]`; after
registration that expectation becomes unfulfilled and Clippy with
`-D warnings` fails, so the integrator must remove both attributes (the
request does this).

## F563 — VERIFIED — The GUI fixture ignores the history limit

`fixture.rs` `settings_history` ignores its query and returns one row in
`Scenario::ReadOnly` and none otherwise. Fixture-based tests therefore
cannot observe the limit. The new transport test and the integrator's
end-to-end test use a loopback recording server on a random port (never
8765) that records the exact path and query. No fixture change is needed.

## F564 — VERIFIED — A backend monitor test fails intermittently on forge too

`backend_tests::monitor_requires_confirmation_for_running_and_queued_work`
spawns a process and waits for its status with a 5 s deadline in `until()`
(`gui/src/backend_tests.rs:185`). It failed once in a full
`cargo test --locked` run on this branch while the Python suite was running
in parallel, then passed alone and in later full runs. Review RP3 confirmed
that the failure is pre-existing: on `forge` `df3ebcb` the same test failed
in 3 of 11 runs, about as often as on the branch. The panic is
`launcher did not respond as expected: Running(true), Some((Close, Unknown))`.
This branch does not touch `backend*.rs`. It is a timing flake, not a
regression.

## F565 — VERIFIED — The queue switch remains blocked on Parity Q7

The brief's queue-switch card (two confirmations, list of queued database
runs, `If-Match` and 412 reapply) was not built. Its readiness also depends
on the open plan item whether `RunOut` shows the run source well enough to
list the runs a switch-off would cancel (parity plan section 5). The read
view still shows "Database queue (read-only)".

## Tests first

New tests, appended to `gui/src/write_tests.rs`:

| Test | Asserts |
| --- | --- |
| `history_limit_choices_stay_within_the_route_range` | Every choice is in 1–1000, strictly increasing, includes 1000; 0, 7, 49, 1001, 5000 and `u16::MAX` are refused |
| `history_transport_sends_only_the_chosen_limit` | No choice sends no query string; 250 and 1000 send exactly `limit=250` and `limit=1000`; bearer token on each |
| `history_limit_is_kept_until_lock_and_rereads_settings` | Same value does not reload; a new value is stored, keeps shown data and issues a Settings read at once; with the Settings form open a new value is stored without a reload and the form stays; survives form open, dismiss and navigation; lock forgets it; locked intent ignored |
| `history_limit_selector_is_labelled_and_reports_the_choice` | Combo box named "Settings history rows" with value "Server default (50)"; options include "1000 changes"; picking "250 changes" emits exactly one intent; the "older changes" hint shows at 50 of 50 and not at 3 of 100 |

Red run (before implementation): `cargo test --locked history_` failed to
compile with 19 errors (`HistoryLimit`, `HISTORY_LIMITS`,
`write_transport::settings_history`, `EditIntent::HistoryLimit`,
`Editor::history_limit`, `edit_view::history_limit` missing). Green after
implementation: 4 passed.

## Mutation results

Each mutation was applied to one line, `cargo test --locked history_` run,
then the file restored with `git checkout`.

| Mutation | Killed by |
| --- | --- |
| M1 `HistoryLimit::new` accepts any value ≥ 1 | `history_limit_choices_stay_within_the_route_range` |
| M2 No choice sends `limit=50` | `history_transport_sends_only_the_chosen_limit` |
| M3 A choice is dropped from the query | `history_transport_sends_only_the_chosen_limit` |
| M4 A new limit does not start a new read | `history_limit_is_kept_until_lock_and_rereads_settings` |
| M5 The intent is accepted while locked | `history_limit_is_kept_until_lock_and_rereads_settings` |
| M6 The selector never emits the intent | `history_limit_selector_is_labelled_and_reports_the_choice` |
| M7 Hint threshold `>=` changed to `>` | `history_limit_selector_is_labelled_and_reports_the_choice` |
| M8 Reload guard drops `form.is_none()` (added after review RP3) | `history_limit_is_kept_until_lock_and_rereads_settings`: `advance(...).is_none()` fails at `write_tests.rs:772` |

The brief's two listed mutations (switch inside the normal save, skipped
second confirmation) belong to the queue switch, which was not built.

## Security checks

- Only the existing bearer-protected route is called; the token goes in the
  `Authorization` header only, never in the URL (transport test asserts the
  exact query).
- The query is built from `HistoryLimit`, which holds only fixed values, so
  no user text reaches the URL.
- No customer numbers, credentials, report or receipt IDs are read,
  displayed or logged. Test servers bind 127.0.0.1 on a random port via
  `fixture::bind`, which never returns 8765. The real shop is not contacted.

## Registration request

Apply after P2 merges (P2 owns `read_view.rs` and `read_transport.rs` in
wave 1). The request is the exact diff below plus one appended test. It was
trial-applied on this branch at `747f643` and checked (see
[Verification](#verification)), then reverted; nothing below is committed.

| Shared or non-owned file | Change |
| --- | --- |
| `gui/src/read.rs` | Add `Query::SettingsWithHistory(crate::edit::HistoryLimit)` after `Settings` |
| `gui/src/controller/browse.rs` | `Page::Settings` maps `editor.history_limit` to that variant, else `Query::Settings` |
| `gui/src/read_transport.rs` | Settings arm reads history through `write_transport::settings_history` with the variant's limit |
| `gui/src/read_view.rs` | Draw `edit_view::history_limit` after `show_settings` |
| `gui/src/edit_view.rs`, `gui/src/write_transport.rs` (P3 owned) | Remove the two `expect(dead_code)` attributes |
| `gui/src/write_tests.rs` (P3 owned) | Append `chosen_history_limit_reaches_the_settings_read` |

No change is needed to `controller.rs`, `wire.rs`, `fixture.rs`,
`drift.rs`, `gui/contract-projection.txt`, `docs/api/openapi.json` or any
Python file. `pyproject.toml` needs nothing (no new Python module).
`gui/README.md` may mention: "Settings → Settings history rows chooses how
many changes to load (server default 50, up to 1000) for the unlocked
session."

If P2 changes the Settings arm of `read_transport.rs` first, keep P2's
version and replace only `api.settings_history(token)` with
`crate::write_transport::settings_history(api, token, limit)`, where
`limit` comes from `Query::SettingsWithHistory`.

```diff
diff --git a/gui/src/controller/browse.rs b/gui/src/controller/browse.rs
index 9fecffc..22b304d 100644
--- a/gui/src/controller/browse.rs
+++ b/gui/src/controller/browse.rs
@@ -144,7 +144,11 @@ impl Controller {
             Page::CustomerSearch => Query::Search(Box::new(self.search_pending.clone()?)),
             Page::Deduplication => Query::Dedupe(Box::new(self.dedupe_query()?)),
             Page::Recovery => Query::Recovery(self.recovery_query()),
-            Page::Settings => Query::Settings,
+            Page::Settings => self
+                .model
+                .editor
+                .history_limit
+                .map_or(Query::Settings, Query::SettingsWithHistory),
             Page::Operators => browse
                 .operator
                 .clone()
diff --git a/gui/src/edit_view.rs b/gui/src/edit_view.rs
index bb5db4b..db2940d 100644
--- a/gui/src/edit_view.rs
+++ b/gui/src/edit_view.rs
@@ -14,13 +14,6 @@ pub fn action(ui: &mut Ui, enabled: bool, label: &str, intent: Edit, intents: &m
 
 /// Settings-history row selector. `shown` is the number of history rows on screen;
 /// when it reaches the limit, older changes may exist beyond it.
-#[cfg_attr(
-    not(test),
-    expect(
-        dead_code,
-        reason = "P3 history limit: the integrator wires this into read_view.rs and read_transport.rs"
-    )
-)]
 pub fn history_limit(ui: &mut Ui, model: &Model, shown: usize, intents: &mut Vec<Intent>) {
     let current = model.editor.history_limit;
     let mut chosen = current;
diff --git a/gui/src/read.rs b/gui/src/read.rs
index 63d37cf..1f26e6d 100644
--- a/gui/src/read.rs
+++ b/gui/src/read.rs
@@ -52,6 +52,8 @@ pub enum Query {
     Recovery(crate::recovery::Query),
     Intake(Option<String>),
     Settings,
+    /// Settings with a history limit chosen in the GUI (P3). `Settings` keeps the API default.
+    SettingsWithHistory(crate::edit::HistoryLimit),
     Operators,
     Operator(String),
     Batches {
diff --git a/gui/src/read_transport.rs b/gui/src/read_transport.rs
index 5cc16cf..5c6f65c 100644
--- a/gui/src/read_transport.rs
+++ b/gui/src/read_transport.rs
@@ -27,10 +27,16 @@ pub async fn read(api: &Api, poll: &Poll) -> Result<Data, Problem> {
         Query::Recovery(query) => Data::Recovery(Box::new(
             crate::recovery_transport::read(api, token, *query).await?,
         )),
-        Query::Settings => {
-            let (settings, history) =
-                tokio::try_join!(api.settings(token), api.settings_history(token))
-                    .map_err(problem)?;
+        Query::Settings | Query::SettingsWithHistory(_) => {
+            let limit = match &poll.query {
+                Query::SettingsWithHistory(limit) => Some(*limit),
+                _ => None,
+            };
+            let (settings, history) = tokio::try_join!(
+                api.settings(token),
+                crate::write_transport::settings_history(api, token, limit)
+            )
+            .map_err(problem)?;
             let (settings, etag) = settings;
             Data::Settings(settings_view(settings, etag, history))
         }
diff --git a/gui/src/read_view.rs b/gui/src/read_view.rs
index 185ea31..ef3bd62 100644
--- a/gui/src/read_view.rs
+++ b/gui/src/read_view.rs
@@ -37,6 +37,7 @@ pub fn show(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<I
                     intents,
                 );
                 show_settings(ui, settings);
+                crate::edit_view::history_limit(ui, model, settings.history.len(), intents);
             } else {
                 waiting(ui, model);
             }
diff --git a/gui/src/write_transport.rs b/gui/src/write_transport.rs
index 1eec39a..cebdbd7 100644
--- a/gui/src/write_transport.rs
+++ b/gui/src/write_transport.rs
@@ -10,13 +10,6 @@ use crate::{
 
 /// Read settings history with the limit chosen in Settings. Without a choice the
 /// request is unchanged from before the selector existed (no query string).
-#[cfg_attr(
-    not(test),
-    expect(
-        dead_code,
-        reason = "P3 history limit: the integrator wires this into read_view.rs and read_transport.rs"
-    )
-)]
 pub async fn settings_history(
     api: &Api,
     token: &str,
```

Test to append to `gui/src/write_tests.rs` (red before the diff: 2 compile
errors, `Query::SettingsWithHistory` missing; green after):

```rust
#[tokio::test]
async fn chosen_history_limit_reaches_the_settings_read() {
    use crate::{controller::Poll, edit::HistoryLimit, model::wib, read::Query};
    use axum::{extract::OriginalUri, routing::get};
    use std::sync::{Arc, Mutex};

    let mut flow = Flow::fixture(Scenario::ReadOnly).await;
    flow.send(Intent::Navigate(Page::Settings));
    let first = flow.controller.advance(&flow.clock(), true).unwrap();
    assert_eq!(first.query, Query::Settings);
    let result = transport::request(&flow.api, &first).await;
    flow.controller.complete(
        crate::controller::Completion {
            session: first.session,
            generation: first.generation,
            day: first.day,
            result,
        },
        &flow.clock(),
    );
    let chosen = HistoryLimit::new(500).unwrap();
    flow.edit(EditIntent::HistoryLimit(Some(chosen)));
    let poll = flow.controller.advance(&flow.clock(), true).unwrap();
    assert_eq!(poll.query, Query::SettingsWithHistory(chosen));

    let seen: Arc<Mutex<Vec<String>>> = Arc::default();
    let (a, b) = (Arc::clone(&seen), Arc::clone(&seen));
    let router = axum::Router::new()
        .route(
            "/v1/settings",
            get(move |OriginalUri(uri): OriginalUri| async move {
                a.lock().unwrap().push(uri.to_string());
                (
                    [("etag", "\"1\"")],
                    axum::Json(serde_json::json!({
                        "url_application": "http://127.0.0.1:9100",
                        "headless": true,
                        "mask_nik": true,
                        "max_concurrent_accounts": null,
                        "customer_update_min_interval_seconds": 0.0,
                        "customer_update_jitter_seconds": 0.0,
                        "max_batch_size": 100,
                        "batch_retention_days": 7,
                        "max_attempts": 3,
                        "database_queue_enabled": false,
                        "version": 1,
                        "updated_at": "2026-12-05T00:00:00Z"
                    })),
                )
            }),
        )
        .route(
            "/v1/settings/history",
            get(move |OriginalUri(uri): OriginalUri| async move {
                b.lock().unwrap().push(uri.to_string());
                axum::Json(Vec::<wire::SettingsChange>::new())
            }),
        );
    let listener = fixture::bind(0).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    tokio::spawn(async move { axum::serve(listener, router).await.unwrap() });
    let api = Api::new(&format!("http://127.0.0.1:{port}")).unwrap();
    let poll_for = |query| Poll {
        query,
        summary: Default::default(),
        finished_totals: Default::default(),
        generation: 1,
        session: 1,
        token: Arc::new(Zeroizing::new(fixture::TOKEN.into())),
        day: wib(Utc::now()).date_naive(),
    };
    for query in [Query::Settings, Query::SettingsWithHistory(chosen)] {
        let data = crate::read_transport::read(&api, &poll_for(query)).await;
        assert!(matches!(data, Ok(Data::Settings(_))));
    }
    let mut seen = seen.lock().unwrap().clone();
    seen.sort();
    assert_eq!(
        seen,
        [
            "/v1/settings",
            "/v1/settings",
            "/v1/settings/history",
            "/v1/settings/history?limit=500",
        ]
    );
}
```

## Verification

Environment: `PYTHON_DOTENV_DISABLED=1`, scratch `LOCALAPPDATA` and
`--basetemp`, `PLAYWRIGHT_BROWSERS_PATH` set, `uv sync --locked`. No
PostgreSQL test was needed or run.

GUI, in `gui/`, on the branch head:

| Command | Result |
| --- | --- |
| `cargo fmt --check` | Exit 0 |
| `cargo clippy --all-targets --locked -- -D warnings` | Exit 0, no warnings |
| `cargo clippy --all-targets --locked --features fixture -- -D warnings` | Exit 0, no warnings |
| `cargo test --locked` (baseline `df3ebcb`) | 118 passed, 0 failed, 5 ignored (an earlier run under load: 117 passed, 1 failed; see F564) |
| `cargo test --locked` (branch) | 122 passed, 0 failed, 5 ignored in 3 of 4 full runs; the other run failed only F564's test |
| `cargo test --locked history_` | 4 passed |
| `cargo test --locked` with the registration request trial-applied | 123 passed, 0 failed, 5 ignored; both Clippy runs and `cargo fmt --check` exit 0 |

`drift.rs` was not changed; its tests pass in every run above.

Python, at the repository root (no Python file changed on this branch):

| Command | Result |
| --- | --- |
| `uv run --locked ruff format --check .` | 379 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | No issues in 373 source files |
| Full suite at `forge` `df3ebcb` | 1953 passed, 108 skipped (20 min 56 s) |
| Full suite at `358154a` (this branch) | 1953 passed, 108 skipped (15 min 39 s) |
| `python -m scripts.compare_junit <forge> <candidate>` | 2061 tests each; 0 new failures, 0 vanished, 0 added, 0 new skips, 0 changed status |
| `npm exec --offline -- markdownlint-cli2` on this note and the findings index | 0 issues |

The 108 skips are the same test IDs before and after (mostly opt-in
PostgreSQL contract tests).

### Review RP3 follow-up checks

After adding the M8 assertion, in `gui/`: `cargo fmt --check` exit 0; both
Clippy runs exit 0 with no warnings; `cargo test --locked` 122 passed,
0 failed, 5 ignored in 2 of 2 runs. With M8 applied,
`cargo test --locked history_limit_is_kept` failed at `write_tests.rs:772`
(`advance(...).is_none()`); restored, it passed. Markdownlint on this note
and the findings index: 0 issues.
