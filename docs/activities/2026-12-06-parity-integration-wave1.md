# Parity integration wave 1 (I1): P2, P3 and P7

**Task.** I1 of the CLI/API/GUI parity plan
([plan](../plans/2026-12-06-plan-cli-api-gui-parity.md), section "Shared
files and the integrator"). Merge the reviewed packages P2 (API docs in
Help), P3 (Settings history rows) and P7 (first-run Setup page), then apply
their registration requests to the integrator-owned GUI shell files.

**Branch.** `refido/parity-integrate-w1`, from local `forge` at `9fdc208`.
Nothing was merged into `forge`, `development` or `main`, and nothing was
pushed. Findings F598–F600.

## Progress

- [x] Step 1: three `--no-ff` merges, findings conflicts resolved, GUI tests run
- [x] Step 2: P2, P3 and P7 registrations, one commit each, checks after each
- [x] Final verification (Rust twice, Python lint and types, Markdown lint)
- [x] Full Python suite against a `9fdc208` baseline by test ID
- [x] Follow-up: guide updates (F600) and merge of `forge` at `76b12ef`

## Commits

| Commit | Content |
| --- | --- |
| `62e998c` | Merge `refido/parity-p2-docs` (`20ab3a5`) |
| `aaffe8f` | Merge `refido/parity-p3-settings` (`c4e73a6`) |
| `84be688` | Merge `refido/parity-p7-setup` (`7fad8d5`) |
| `cf972ed` | P2 registration: Help card API docs action |
| `cfda2ca` | P3 registration: Settings history-rows selector |
| `c34fc2d` | P7 registration: Setup page in navigation |

## Step 1: merges

Each merge conflicted only in `docs/plans/2026-11-23-findings.md`, where
each package appended rows after F550 and `forge` had already added F571 and
F572. I kept every row and sorted the conflicting block numerically. The
index now reads F550, F556–F560 (P2), F561–F565 (P3), F566–F570 (P7), F571,
F572: `git diff 9fdc208 --stat -- docs/plans/2026-11-23-findings.md` shows
15 insertions and no deletions.

`cargo test --locked` in `gui/` after the three merges, before any
registration: **154 passed, 0 failed, 5 ignored**.

## Step 2: registrations

Checks after each commit, from `gui/`, with a scratch `LOCALAPPDATA`:
`cargo fmt --check`; `cargo clippy --locked <cfg> -- -D warnings` for the
default, `--features fixture`, `--lib`, `--all-targets` and
`--all-targets --features fixture` configurations; `cargo test --locked`.

| Step | Applied how | fmt | clippy (5 configurations) | `cargo test --locked` |
| --- | --- | --- | --- | --- |
| P2 | The note's diff with `git apply` (clean); test appended to `read_tests.rs` | ok | clean | 155 passed, 5 ignored |
| P3 | The note's diff with `git apply`; the `read_view.rs` hunk applied at a one-line offset, so no context edit was needed; test appended to `write_tests.rs` | ok | clean | 1st run: 155 passed, **1 failed** (F564 flake, see below); 2nd run: 156 passed, 5 ignored |
| P7 | Prose steps 1–7 applied by exact-string replacement; optional step 8 test appended to `setup_tests.rs`, then `cargo fmt` as the note asks | ok | clean | 157 passed, 5 ignored |

Details:

- **P2.** `app.rs` docs probe and `poll_api_docs`, `Intent::CheckApiDocs`,
  `Model::api_docs`, Help calls `api_docs`. Removed exactly the two
  `expect(dead_code)` attributes the request names (`pub mod docs` in
  `read_transport.rs`, `api_docs` in `read_view.rs`). Appended
  `wired_help_page_shows_docs_card_and_opens_docs`.
- **P3.** `Query::SettingsWithHistory`, the `browse.rs` mapping, the
  Settings arm through `write_transport::settings_history`, and
  `edit_view::history_limit` after `show_settings`. P2 had not touched the
  Settings arm, so the diff applied as written. Removed exactly the two
  `expect(dead_code)` attributes in `edit_view.rs` and `write_transport.rs`.
  Appended `chosen_history_limit_reaches_the_settings_read`.
- **P7.** The corrected request: `setup`, `setup_transport` and `setup_view`
  shipped in `lib.rs` (`setup_tests` stays test-only); `Page::Setup` **last**
  in `enum Page` and `Page::ALL` (11 → 12) with its label; `Query::Setup`
  and `Data::Setup`; the `read_transport.rs` arm placed before P3's rewritten
  `Query::Settings | Query::SettingsWithHistory(_)` arm, as reviewer RP2
  noted; the `browse.rs` and `view.rs` arms; `Page::Setup` in both
  `unreachable!()` arms of `read_view.rs`. P7 names no `expect(dead_code)`
  attribute, and the setup modules contain none. Appended the optional
  `registered_setup_page_polls_existing_routes_and_navigates`.
- **`gui/README.md`.** The optional one-line mentions each request
  suggested: the API docs actions under Help (P2), **Settings history rows**
  (P3) and a link to `docs/guides/gui-first-run.md` (P7).

Reviewer RP2's combined trial gave 156 passed / 5 ignored. This branch has
157 because it also includes P7's optional end-to-end test.

No change to `drift.rs`, `gui/contract-projection.txt`,
`docs/api/openapi.json`, any Python file or `pyproject.toml`.

## Final verification

| Command | Result |
| --- | --- |
| `cargo fmt --check` | ok |
| `cargo clippy --locked -- -D warnings` (default, `--features fixture`, `--lib`, `--all-targets`, `--all-targets --features fixture`) | clean |
| `cargo test --locked`, run 1 | 156 passed, **1 failed**, 5 ignored (11.70 s; failing test name not captured, see F599) |
| `cargo test --locked`, run 2 | 157 passed, 0 failed, 5 ignored |
| `uv run --locked ruff format --check .` | 382 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | no issues in 376 source files |
| `npm exec --offline -- markdownlint-cli2` on the changed docs | 0 issues (this note, the findings index, `gui/README.md`) |
| Full default Python suite, `9fdc208` worktree vs this branch | baseline 1989 passed, 1 failed, 109 skipped; branch 1990 passed, 0 failed, 109 skipped; `compare_junit`: 0 new failures, 0 vanished, 0 added, 0 new skips, 1 now passing (see below) |

The Python suite ran with `PYTHON_DOTENV_DISABLED=1`, a scratch
`LOCALAPPDATA` and `--basetemp`, and
`uv run --locked python -m pytest -q -p no:cacheprovider --junitxml <file>`,
compared with `python -m scripts.compare_junit base.xml cand.xml`. No Python
file differs between `9fdc208` and this branch. The PostgreSQL cluster was
not used.

The single difference is
`tests.integration.test_rekap_shadow::test_shadow_uses_same_session_without_changing_outcome[duplicate_mask-completed-match]`,
which failed on the baseline and passed on the branch. This is the known
Rekap shadow decoy flake (F571, F572; Test migration Q13), and it is
unrelated to this branch, which changes no Python. The 109 skips are the
same PostgreSQL opt-in tests in both runs.

## Findings

### F598 · VERIFIED · The wave-1 registration requests apply without behavior adaptation

P2's diff applied cleanly; P3's diff applied with git's one-line offset in
`read_view.rs` (the offset RP2 reported), so no context line was edited; P7's
prose steps matched the post-P3 code exactly once each, with step 4 placed
before P3's combined Settings arm. Evidence: the three registration commits
and the per-step check table above.

### F599 · VERIFIED · The launcher flake (F564) recurred during integration

`backend::tests::monitor_requires_confirmation_for_running_and_queued_work`
failed at `src\backend_tests.rs:185` in the first full run after the P3
registration (155 passed, 1 failed). Run alone it passed (1 passed), and the
full rerun passed (156 passed).

In the final verification, the first of the two required runs had 156
passed and 1 failed in 11.70 s. My filter kept only the summary line, so
the failing test name was not captured (**UNVERIFIED** which test it was).
The run time matches the earlier F564 failure (11.53 s), not a normal run
(about 6.8 s), which points to the same 5 s launcher deadline. The second
run passed (157). After that, five more full runs logged with test names
passed (157 each), and the launcher test passed alone (1 passed). No test
was changed. The registration commits do not touch the backend launcher.

In the follow-up after merging `forge`, the test failed again in a full run
(156 passed, 1 failed, panic at `srcackend_tests.rs:185`, 12.01 s) and
once when run alone (11.54 s). Five further runs alone and two full runs
passed. So it can fail without parallel load from other tests; it is still
the F564 launcher deadline, and it was not changed.

### F600 · VERIFIED · Two guide follow-ups were outside this task's files

- `docs/guides/gui-first-run.md` still says the Setup page "appears in the
  desktop app after the integrator registers it; until then it exists only
  in the GUI unit tests". After `c34fc2d` that status line is stale.
- P2 suggested the same API docs sentence for
  `docs/guides/gui-user-guide.md`, and P7 suggested linking the first-run
  guide from it. That guide is not a file the requests name for the
  integrator, so it was not edited.

Both were one-line documentation follow-ups for the coordinator.

**Resolved in the follow-up task**, which allowed both guides. The
first-run guide's status line now says P7 is registered and **Setup** is
the last navigation entry. The user guide now has P2's API docs sentence
under the **Help** buttons, **Setup** in the navigation order with a link to
the first-run guide (P7), and P3's **Settings history rows** sentence in
Settings (P3 suggested it for `gui/README.md`; the coordinator asked for it
here too). See "Follow-up" below.

## Follow-up: guides and merge of forge

| Commit | Content |
| --- | --- |
| `2f742e3` | `gui-first-run.md` status line; `gui-user-guide.md` sentences for the API docs action (P2), **Setup** in the navigation order with a link to the first-run guide (P7) and **Settings history rows** (P3) |
| `7a65dcd` | `git merge --no-ff forge` at `76b12ef` (Q13 test fix, parity P1 terminal client) |

The merge conflicted only in the findings index. Every row is kept in
F-number order: F551–F553 (forge), F556–F570, F571–F572, F598–F600.
`git diff forge --stat -- docs/plans/2026-11-23-findings.md` shows 18
insertions and no deletions.

| Command | Result |
| --- | --- |
| `npm exec --offline -- markdownlint-cli2` on both guides and this note | 0 issues |
| `cargo fmt --check` | ok |
| `cargo clippy --locked -- -D warnings` in the five configurations | clean |
| `cargo test --locked`, run 1 | 156 passed, 1 failed (F564 launcher test, see F599), 5 ignored |
| `cargo test --locked`, runs 2 and 3 | 157 passed, 0 failed, 5 ignored each |
| `uv run --locked ruff format --check .` | 388 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | no issues in 382 source files |
| `pytest tests/unit/test_terminal_client.py tests/integration/test_rekap_shadow.py` (scratch `LOCALAPPDATA` and `--basetemp`, `PYTHON_DOTENV_DISABLED=1`) | 158 passed |

No full Python suite was run: only the findings index conflicted.

## Manual check list for the owner

Run the GUI against the loopback backend (or `--features fixture`) and look
at:

1. **Help → API docs card.** With `TASKBOT_API_DOCS` on, the card shows
   **API documentation** and **API schema**; each opens
   `<origin>/v1/docs` or `<origin>/v1/openapi.json` in the browser with no
   token. With it off, the card says the docs were not found and offers
   **Check again**.
2. **Settings → Settings history rows.** The selector appears under the
   settings; choosing a value reloads history with `?limit=<n>`; leaving it
   on the default sends no query string.
3. **Setup page.** It is the last navigation entry, after Help. It shows the
   first-run checklist ("n of 4 steps done.") and each **Open …** button
   opens the matching screen without changing anything.
