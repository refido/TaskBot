# Parity P2 · Desktop API docs action

Package P2 (gap G03) from the
[parity plan](../plans/2026-12-06-plan-cli-api-gui-parity.md#p2--desktop-api-docs-action-g03).
Branch `refido/parity-p2-docs`, based on local `forge` at `df3ebcb`.
Worker: Claude Sonnet 5.5. Findings F556–F560.

## Progress

- [x] Gate check. Parity Q6 has no recorded answer at `df3ebcb`. The
  coordinator authorized P2 on 2026-12-05 under the owner's parity request,
  keeping the work additive and easy to drop. The formal Q6 answer is still
  pending.
- [x] Baselines on `df3ebcb`: Python full suite and `cargo test --locked`.
- [x] Tests first (red), then the implementation (green), commit `ed4a9b0`.
- [x] Mutations M1–M5.
- [x] Python checks, Markdown lint and the full-suite comparison.
- [x] Review RP2 fixes (2026-12-05): redirect test, mutations RD and RE,
  404 wording. Commits `4b5fed1`, `e47a1a0`. See
  [Review RP2 follow-up](#review-rp2-follow-up).
- [ ] Integrator: apply the [registration request](#registration-request).
  The Help card does not appear in the running GUI until then.

## What changed

All changes are in files P2 owns (`gui/src/read_view.rs`,
`gui/src/read_transport.rs`, `gui/src/read_tests.rs`, `gui/src/fixture.rs`).
No Python, contract, OpenAPI, projection, dependency or lockfile change.

- `read_transport::docs` (new inline module):
  - `docs_url(origin, page)` returns exactly `<origin>/v1/docs` or
    `<origin>/v1/openapi.json`. It accepts only what `client::Origin::parse`
    accepts: a literal `127.0.0.1`, `[::1]` or `localhost` origin over HTTP or
    HTTPS, with no path, query, fragment or user info. Anything else gives
    `None`.
  - `probe_docs(origin)` sends one `GET /v1/docs` with no bearer token and no
    query. It uses no proxy, no redirects, no retries, a 2 s connect timeout
    and a 4 s total timeout, and `localhost` resolves only to the loopback
    addresses, as in `client::Api`. A 200 means `Available`, a 404 means
    `Disabled`, and anything else, including no reply, means `Unavailable`.
    The response body is never read.
  - `DocsProbe` runs one probe on its own thread with a current-thread Tokio
    runtime. It works before the token is entered, because the docs need no
    token. `poll()` returns the result once it has arrived.
- `read_view::api_docs(ui, origin, docs) -> bool` is the Help card. It shows
  the **API documentation** and **API schema** buttons with their URLs. The
  buttons are enabled only when the probe saw a 200 and the origin is a valid
  loopback origin. A click opens the URL with `egui::Context::open_url`, which
  hands it to the system browser through the `webbrowser` crate. That crate
  is already in the lockfile through `egui-winit`'s `links` feature.
  Notices:
  - checking: "Checking whether the backend serves API docs…"
  - 404: "API docs were not found. TASKBOT_API_DOCS=0 on the backend is one possible cause." (any loopback server answering 404 gets this text,
    so it names the switch only as one possible cause)
  - down: "Backend unavailable. Start the backend, then check again."
  - bad origin: "Set a loopback backend origin to use the API docs."

  It returns `true` when **Check again** is clicked.
- Fixture: the routes `/v1/docs` (a small HTML page) and `/v1/openapi.json`
  (the tracked `docs/api/openapi.json`) skip the token and the database
  checks, like the backend. The new `Scenario::DocsOff` (`docs_off` for the
  fixture binary) answers 404 for both. The fixture is stricter than the
  backend: it refuses a docs request that carries an `Authorization` header
  or a query (400 `docs_request_not_clean`). A leak therefore shows up as
  "not available" in the probe tests.
- Until the integrator wires the card, both new items carry
  `#[cfg_attr(not(test), expect(dead_code, reason = "…"))]`. Wiring makes
  the expectation unfulfilled, and the compiler then asks for the attribute
  to be removed.

## Why not the existing Help mechanism

The plan says to open the URL "with the same mechanism Help already uses for
guides". That mechanism is the `Docs` trait (`controller/browse.rs`)
implemented by `NativeDocs` (`app.rs`). It resolves a `docs/` file in a
checkout and starts `notepad.exe` on it (`xdg-open` off Windows). It cannot
open a URL, and it allow-lists three file paths. The coordinator approved
`ctx.open_url` instead on 2026-12-05, with two limits: only the configured
loopback origin plus the two fixed paths, and never a token or other secret
in the URL (F558). Review RP2 accepted this deviation. No real browser
launch was tested: the tests check the `OutputCommand::OpenUrl` that egui
emits, not the `webbrowser` hand-off on Windows.

## Tests (read_tests.rs, module `api_docs`)

| Test | Covers |
| --- | --- |
| `urls_are_exactly_the_loopback_origin_plus_the_docs_path` | Exact URLs for `127.0.0.1`, `localhost`, `[::1]`, HTTPS and a default port |
| `urls_refuse_non_loopback_origins_paths_queries_and_credentials` | 17 refused origins: other hosts, `127.0.0.2`, `0.0.0.0`, look-alike hosts, a path, a query, a fragment, user info, other schemes |
| `urls_never_carry_the_token_or_a_query` | No fixture token, `?`, `#` or `@` in either URL |
| `only_a_served_docs_page_enables_the_actions` | Only `Available` enables |
| `probe_reports_docs_on_off_and_backend_down` | Fixture docs on → `Available`, `DocsOff` → `Disabled`, closed port → `Unavailable` |
| `probe_does_not_need_the_database_or_follow_other_statuses` | `DbDown` still serves docs; a non-loopback origin is never contacted |
| `probe_follows_no_redirect_and_counts_a_redirect_as_unavailable` | Added for RP2. The `DocsRedirect(port)` fixture answers 307 to a second, counting loopback server; the probe reports `Unavailable` and the second server sees zero requests. The test first checks that the 307, its `Location` and the counter really work |
| `fixture_docs_refuse_a_token_or_query_so_the_probe_test_can_see_one` | Fixture serves both docs paths, and refuses a bearer or a query |
| `background_probe_delivers_the_result_for_its_origin` | `DocsProbe` thread result for on and off |
| `accessible_actions_open_exactly_the_docs_and_schema_urls` | A click emits exactly one `OpenUrl` with `<origin>/v1/docs` or `<origin>/v1/openapi.json` |
| `accessible_docs_off_explains_the_switch_and_opens_nothing` | The 404 notice; disabled buttons open nothing |
| `accessible_backend_down_and_checking_open_nothing_and_offer_recheck` | The down notice, **Check again** returns true; checking opens nothing |
| `accessible_invalid_origin_opens_nothing_even_if_marked_available` | A non-loopback origin opens nothing even when marked available |

**Red.** With only the tests added, `cargo test --locked api_docs` failed to
compile with four errors. The missing items were `crate::read_view::api_docs`,
the `crate::read_transport` docs items (`E0432`) and
`fixture::Scenario::DocsOff` (`E0599`, twice). After the implementation, 11 of
12 tests passed. `background_probe_delivers_the_result_for_its_origin` failed
because its own harness created a Tokio timer outside the runtime ("there is
no reactor running"). I fixed the test harness to keep the fixture runtime
alive with a oneshot channel. The code under test did not change.

**Green.** `cargo test --locked api_docs`: 12 passed.

## Mutations

Each mutation was applied, `cargo test --locked api_docs` was run, and the
file was restored with `git checkout`.

| ID | Mutation | Killed by (failing tests) |
| --- | --- | --- |
| M1 | Append `?token=secret` to the URL passed to `open_url` (brief: "append the token to the URL") | `accessible_actions_open_exactly_the_docs_and_schema_urls` (11 passed, 1 failed) |
| M2 | `docs_url` appends `?token=secret` | 6 failed: `urls_never_carry_the_token_or_a_query`, `urls_are_exactly_…`, both probe tests, `background_probe_…`, `accessible_actions_…` |
| M3 | The probe sends `Authorization: Bearer secret` | 3 failed: `probe_reports_docs_on_off_and_backend_down`, `probe_does_not_need_the_database_…`, `background_probe_…` |
| M4 | `enabled()` also accepts `Disabled` (brief: "enable the button on 404") | 2 failed: `only_a_served_docs_page_enables_the_actions`, `accessible_docs_off_explains_the_switch_and_opens_nothing` |
| M5 | `docs_url` parses any URL instead of `Origin::parse` (accepts non-loopback) | 3 failed: `urls_refuse_non_loopback_…`, `accessible_invalid_origin_…`, `probe_does_not_need_the_database_…` |

| RD | Probe follows redirects (`Policy::limited(10)` instead of `Policy::none()`) | `probe_follows_no_redirect_and_counts_a_redirect_as_unavailable` (12 passed, 1 failed) |
| RE | Probe counts any 2xx or 3xx as `Available` | `probe_follows_no_redirect_and_counts_a_redirect_as_unavailable` (12 passed, 1 failed) |

RD and RE are the reviewer's mutations. Both survived at `1075461` and are
killed from `4b5fed1` on.

After each run, `git checkout -- <file>` restored the source, and `git status
--short` showed no tracked change. Script:
`python -u mut.py <name> <file> <old> <new>` (scratch, not tracked).

## Verification

All runs used `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`, a
scratch `--basetemp` and `PLAYWRIGHT_BROWSERS_PATH` set as in the rules. No
API port 8765 was used: fixture servers bind ephemeral loopback ports and
skip 8765. The PostgreSQL cluster was not used.

| Check | Revision | Result |
| --- | --- | --- |
| `cargo test --locked` (in `gui/`) | `df3ebcb` baseline | 118 passed, 0 failed, 5 ignored |
| `cargo test --locked` | `ed4a9b0` | 130 passed, 0 failed, 5 ignored (118 + 12 new) |
| `cargo test --locked api_docs` | `ed4a9b0` | 12 passed |
| `cargo fmt --check` | `ed4a9b0` | clean |
| `cargo clippy --all-targets --locked -- -D warnings` | `ed4a9b0` | clean |
| `cargo clippy --all-targets --locked --features fixture -- -D warnings` | `ed4a9b0` | clean |
| `cargo clippy --lib --locked -- -D warnings` (the `expect(dead_code)` holds) | `ed4a9b0` | clean |
| Registration request applied in the working tree, then reverted: both clippy runs, `cargo test --locked` | `ed4a9b0` + patch | clean, clean, 130 passed, 5 ignored |
| Wired Help page test (below), with the patch | `ed4a9b0` + patch | 1 passed |
| `uv run --locked ruff format --check .` | `ed4a9b0` | 379 files already formatted |
| `uv run --locked ruff check .` | `ed4a9b0` | All checks passed |
| `uv run --locked mypy .` | `ed4a9b0` | Success: no issues found in 373 source files |
| `uv run --locked python -m pytest` (full default suite) | `df3ebcb` baseline | 1952 passed, 1 failed, 108 skipped (2061). Failed: `test_rekap_capture::test_capture_navigation_network_dom_measurements_and_hidden_search` (`stage` was `login`) |
| Same | `ed4a9b0` | 1952 passed, 1 failed, 108 skipped (2061). Failed: `test_rekap_shadow::test_shadow_uses_same_session_without_changing_outcome[duplicate_mask-completed-match]` |
| `uv run --locked python -m scripts.compare_junit base.xml cand.xml` | | Same totals. New failures 1 (the shadow case), now passing 1 (the capture case), vanished 0, added 0, new skips 0 |
| `npm exec --offline -- markdownlint-cli2` on the changed Markdown | branch | 0 issues in 2 files (this note, the findings index) |

**Full-suite difference.** The branch changes no Python file
(`git diff df3ebcb --stat -- '*.py'` is empty), so the two swapped results are
intermittent browser integration tests, not regressions. Three focused reruns
of `test_rekap_shadow.py::test_shadow_uses_same_session_without_changing_outcome`
(all cases) with the capture test gave 11 passed, then 1 failed and 10 passed,
then 11 passed. The integrator may want to track this flakiness separately;
these tests belong to the W1 Rekap files.

Nothing in `drift.rs` changed, and `drift::api_contract_drift` passes. The
OpenAPI snapshot, the contract projection and the Python code are unchanged,
so the golden master is unaffected. With the registration request unapplied,
the running GUI looks and behaves as before (F559).

## Review RP2 follow-up

Review RP2 approved `1075461` with one should-fix and some nits. The fixes are
test-first on this branch:

1. **Should-fix, redirect guard untested.** `4b5fed1` adds
   `Scenario::DocsRedirect(u16)` (test-only) and
   `probe_follows_no_redirect_and_counts_a_redirect_as_unavailable`. Red: the
   test failed to compile without the scenario (`E0599`). Green: 13 of 13
   `api_docs` tests pass. Both mutations, RD and RE, fail the new test (see
   [Mutations](#mutations)).
2. **Nit, 404 wording.** `e47a1a0` changes the notice to "API docs were not
   found. TASKBOT_API_DOCS=0 on the backend is one possible cause." Red: with
   only the test label changed,
   `accessible_docs_off_explains_the_switch_and_opens_nothing` failed (12
   passed, 1 failed). Green after the view change.
3. **Opener.** RP2 accepted `egui::Context::open_url` (F558). No real browser
   launch was tested. The per-visit probe thread stays as is.
4. **GUI flake.**
   `backend::tests::monitor_requires_confirmation_for_running_and_queued_work`
   failed intermittently in the reviewer's runs. It is pre-existing on
   `forge`, P2 does not touch `backend*.rs`, and it is already recorded as
   F564 on the P3 branch. No new finding is added here.

| Check (in `gui/` unless noted) | Revision | Result |
| --- | --- | --- |
| `cargo fmt --check` | `e47a1a0` | clean |
| `cargo clippy --all-targets --locked -- -D warnings` | `e47a1a0` | clean |
| `cargo clippy --all-targets --locked --features fixture -- -D warnings` | `e47a1a0` | clean |
| `cargo clippy --lib --locked -- -D warnings` | `e47a1a0` | clean |
| `cargo test --locked` | `e47a1a0` | 131 passed, 0 failed, 5 ignored (118 baseline + 13) |
| Registration request: `git apply --check`, then applied with the appended test: both clippy runs and `cargo test --locked` | `e47a1a0` + patch | `git apply --check` clean; `cargo fmt --check` clean (after reformatting the appended test in this note); clippy clean, clean; `cargo test --locked` run 1: 131 passed, 1 failed (`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`, the F564 flake), 5 ignored; runs 2 and 3: 132 passed, 5 ignored, `wired_help_page_shows_docs_card_and_opens_docs` ok |
| `npm exec --offline -- markdownlint-cli2` on this note | branch | 0 issues (this note, the findings index) |

## Findings

### F556 — VERIFIED — The drift test does not check GUI request paths

`gui/src/drift.rs` (`api_contract_drift`, `project`) projects only
`docs/api/openapi.json` into `gui/contract-projection.txt`. It does not scan
the GUI's request paths, so a GUI request to `/v1/docs`, which is outside
the schema, needs no drift or projection change. This resolves the plan's
UNVERIFIED item "Whether `gui/src/drift.rs` accepts a GUI request to
`/v1/docs`". Evidence: source read at `df3ebcb`, and `cargo test --locked`
passed with the change, including `drift::api_contract_drift`.

### F557 — VERIFIED — The backend serves docs by default and without the token

`src/api/http/config.py` defaults `TASKBOT_API_DOCS` to `1`.
`src/api/http/app.py` (`create_app`) registers `/v1/docs` and sets
`openapi_url="/v1/openapi.json"` only when docs are enabled. Otherwise both
fall through to 404. Neither route requires the bearer token; the module
docstring says the browser loads them without it. A probe without the token
therefore separates "on" (200) from "off" (404).

### F558 — VERIFIED — The Help guide mechanism cannot open a URL

`NativeDocs::open` in `gui/src/app.rs` finds `docs/<path>` in a checkout and
starts `notepad.exe` on it. `Intent::OpenDoc` in `controller/browse.rs`
allow-lists three file paths. P2 therefore opens the docs with
`egui::Context::open_url`. eframe already links the `webbrowser` crate, so
there is no dependency or lockfile change:
`cargo tree --locked -i webbrowser -e normal` shows
`webbrowser v1.2.8 ← egui-winit v0.33.3 ← eframe v0.33.3 ← taskbot-gui`.

### F559 — VERIFIED — The docs action is not visible until integrator wiring

The state field, the intent and the app loop that would show the card live in
integrator-owned files (`model.rs`, `controller.rs`, `app.rs`). Until the
[registration request](#registration-request) is applied, the Help page looks
the same as before. The new code runs only in tests, and the non-test build
marks it with `expect(dead_code)`. This keeps the change off by default and
easy to drop.

### F560 — VERIFIED — The fixture answered 401 for the docs paths

Before this change, the fixture's `guard` middleware required the bearer
token on every path except `/v1/health`, so `/v1/docs` returned 401. The real
backend returns 200 or 404 there (F557). The fixture now exempts the two docs
paths from the token and database checks, and adds `docs_off`. No existing
test requested these paths: `git grep -n -E "/v1/docs|openapi.json" df3ebcb
-- gui/src` finds only `drift.rs`, which reads the schema file.

## Registration request

To apply mechanically at merge. With these edits, remove both
`#[cfg_attr(not(test), expect(dead_code, …))]` attributes, one on
`pub mod docs` in `read_transport.rs` and one on `api_docs` in
`read_view.rs`. The compiler reports them as unfulfilled once the code is
used.

Exact patch, verified against `ed4a9b0` (apply with `git apply` after
saving the block; whitespace is LF in the repository):

```diff
diff --git a/gui/src/app.rs b/gui/src/app.rs
index 399c68e..c44cbb1 100644
--- a/gui/src/app.rs
+++ b/gui/src/app.rs
@@ -22,6 +22,7 @@ struct App {
     transport_error: Option<&'static str>,
     start: Instant,
     backend: crate::backend_view::Panel,
+    docs_probe: Option<crate::read_transport::docs::DocsProbe>,
     #[cfg(all(feature = "bench", windows))]
     bench: crate::bench::Bench,
 }
@@ -76,6 +77,7 @@ pub fn run() -> eframe::Result {
                 transport_error: None,
                 start,
                 backend: crate::backend_view::Panel::new(&cc.egui_ctx),
+                docs_probe: None,
                 #[cfg(all(feature = "bench", windows))]
                 bench: crate::bench::Bench::new(&origin),
             }))
@@ -172,6 +174,7 @@ impl eframe::App for App {
 
         self.backend
             .render(ctx, self.origin.as_ref().ok(), &self.controller);
+        self.poll_api_docs(ctx);
 
         // Render the model with scoped draft access.
         let intents = view::render(
@@ -266,7 +269,36 @@ impl App {
         }
     }
 
+    /// Probe `/v1/docs` while Help is open, again after an origin change or "Check again".
+    fn poll_api_docs(&mut self, ctx: &egui::Context) {
+        use crate::read_transport::docs::{DocsAvailability, DocsProbe};
+        let model = &mut self.controller.model;
+        if model.page != crate::model::Page::Help {
+            return;
+        }
+        if self
+            .docs_probe
+            .as_ref()
+            .is_none_or(|probe| probe.origin() != model.origin)
+        {
+            let context = ctx.clone();
+            self.docs_probe = Some(DocsProbe::start(model.origin.clone(), move || {
+                context.request_repaint()
+            }));
+            model.api_docs = DocsAvailability::Checking;
+        }
+        if let Some(state) = self.docs_probe.as_ref().and_then(DocsProbe::poll) {
+            model.api_docs = state;
+        }
+    }
+
     fn dispatch(&mut self, intent: Intent, clock: &Clock) {
+        if matches!(
+            intent,
+            Intent::CheckApiDocs | Intent::Navigate(crate::model::Page::Help)
+        ) {
+            self.docs_probe = None;
+        }
         let reconcile = matches!(
             &intent,
             Intent::RunQueue(crate::run_queue::Action::Reconcile)
diff --git a/gui/src/controller.rs b/gui/src/controller.rs
index 5ff7fbf..a468381 100644
--- a/gui/src/controller.rs
+++ b/gui/src/controller.rs
@@ -49,6 +49,7 @@ pub enum Intent {
     ForgetToken,
     ApplyOrigin,
     OpenDoc(&'static str),
+    CheckApiDocs,
     Edit(EditIntent),
 }
 
@@ -214,7 +215,11 @@ impl Controller {
                 }
                 self.query_changed(false, clock);
             }
-            Intent::UseSaved | Intent::ForgetToken | Intent::ApplyOrigin | Intent::OpenDoc(_) => {}
+            Intent::UseSaved
+            | Intent::ForgetToken
+            | Intent::ApplyOrigin
+            | Intent::OpenDoc(_)
+            | Intent::CheckApiDocs => {}
             Intent::Theme(theme) => self.model.theme = theme,
             Intent::AcceptPaste => {
                 let Some(text) = self.drafts.incoming_paste.take() else {
diff --git a/gui/src/model.rs b/gui/src/model.rs
index dac1597..0a18749 100644
--- a/gui/src/model.rs
+++ b/gui/src/model.rs
@@ -247,6 +247,7 @@ pub struct Model {
     pub problem: Option<Problem>,
     pub checked_at: Option<DateTime<Utc>>,
     pub last_success: Option<DateTime<Utc>>,
+    pub api_docs: crate::read_transport::docs::DocsAvailability,
 }
 
 /// Inputs use narrow mutable borrows. The controller applies state transitions
diff --git a/gui/src/read_transport.rs b/gui/src/read_transport.rs
index bcdd7c0..8727791 100644
--- a/gui/src/read_transport.rs
+++ b/gui/src/read_transport.rs
@@ -512,13 +512,6 @@ impl ReportRow {
 /// The backend serves Swagger UI at `/v1/docs` and the contract at `/v1/openapi.json` when
 /// `TASKBOT_API_DOCS` is on. Both carry only the contract, so the probe sends no bearer token
 /// and the desktop opens them in the system browser without one.
-#[cfg_attr(
-    not(test),
-    expect(
-        dead_code,
-        reason = "the integrator wires the Help card and probe (P2 registration request)"
-    )
-)]
 pub mod docs {
     /// Which backend documentation page an action opens.
     #[derive(Clone, Copy, Debug, PartialEq, Eq)]
diff --git a/gui/src/read_view.rs b/gui/src/read_view.rs
index 2d59064..868fe7e 100644
--- a/gui/src/read_view.rs
+++ b/gui/src/read_view.rs
@@ -76,7 +76,7 @@ pub fn show(ui: &mut Ui, model: &Model, drafts: &mut Drafts, intents: &mut Vec<I
         },
         Page::Batches => batches(ui, model, intents),
         Page::Runs => runs(ui, model, drafts, intents),
-        Page::Help => help(ui, intents),
+        Page::Help => help(ui, model, intents),
         Page::Dashboard
         | Page::QueuePreview
         | Page::DailyList
@@ -662,7 +662,7 @@ fn time(value: Option<chrono::DateTime<chrono::Utc>>) -> String {
     )
 }
 
-fn help(ui: &mut Ui, intents: &mut Vec<Intent>) {
+fn help(ui: &mut Ui, model: &Model, intents: &mut Vec<Intent>) {
     card(ui, |ui| {
         ui.label("Open the local TaskBot documentation from a repository checkout.");
         for (label, path) in [
@@ -676,6 +676,9 @@ fn help(ui: &mut Ui, intents: &mut Vec<Intent>) {
             ui.weak(format!("docs/{path}"));
         }
     });
+    if api_docs(ui, &model.origin, model.api_docs) {
+        intents.push(Intent::CheckApiDocs);
+    }
 }
 
 fn waiting(ui: &mut Ui, model: &Model) {
@@ -743,13 +746,6 @@ fn item_rows(ui: &mut Ui, id: &str, count: usize, mut row: impl FnMut(&mut Ui, u
 /// Help card for the running backend's API docs (P2, G03). Opens only
 /// `<origin>/v1/docs` or `<origin>/v1/openapi.json` in the system browser and never adds the
 /// token or a query. Returns true when the owner asks to check availability again.
-#[cfg_attr(
-    not(test),
-    expect(
-        dead_code,
-        reason = "the integrator calls this from Help (P2 registration request)"
-    )
-)]
 pub fn api_docs(ui: &mut Ui, origin: &str, docs: DocsAvailability) -> bool {
     let mut recheck = false;
     card(ui, |ui| {
```

Then append this test to `gui/src/read_tests.rs` (it needs the new
`Model::api_docs` field, so it can only land with the wiring):

```rust
#[test]
fn wired_help_page_shows_docs_card_and_opens_docs() {
    let help = |docs| Model {
        page: Page::Help,
        unlocked: true,
        origin: "http://127.0.0.1:9100".into(),
        api_docs: docs,
        ..Default::default()
    };
    use crate::read_transport::docs::DocsAvailability;
    show(help(DocsAvailability::Disabled)).get_by_label(
        "API docs were not found. TASKBOT_API_DOCS=0 on the backend is one possible cause.",
    );
    let mut harness = show(help(DocsAvailability::Available));
    harness.get_by_label("GUI user guide");
    harness.get_by_label("API documentation").click();
    let mut urls = Vec::new();
    for _ in 0..3 {
        harness.step();
        for command in &harness.output().platform_output.commands {
            if let egui::OutputCommand::OpenUrl(open) = command {
                urls.push(open.url.clone());
            }
        }
    }
    assert_eq!(urls, ["http://127.0.0.1:9100/v1/docs"]);
}
```

Other shared files:

- `src/api/http/*`, `docs/api/openapi.json`, `gui/contract-projection.txt`,
  `gui/src/drift.rs`, `pyproject.toml`, `.env.example`: no change (F556).
- `gui/README.md`: optionally add one line under Help: "**API
  documentation** and **API schema** open the running backend's
  `/v1/docs` and `/v1/openapi.json` in the browser when `TASKBOT_API_DOCS`
  is on."
- `docs/guides/gui-user-guide.md` (not owned by P2): the same sentence after
  "The **Help** buttons open local documentation …".

## Limitations and open items

- Parity Q6 still has no formal owner answer. The coordinator authorized the
  work.
- The registration request was compiled and tested in a scratch commit (see
  Verification) but is not on this branch, so the running GUI does not show
  the card yet.
- The GUI flake in `backend_tests.rs` is F564 (P3 branch), not P2.
- No real browser was launched. The tests assert the emitted
  `OutputCommand::OpenUrl`. eframe's `webbrowser` hand-off on Windows was not
  exercised here.
- The probe cannot tell a non-TaskBot server that answers 200 at `/v1/docs`
  from the backend. The origin is the operator's configured loopback origin,
  so this matches the existing trust model.
- No database-backed test is needed, and the PostgreSQL cluster was not used.
