# Overdue Rekap holds (H+1) and a selectable hold label (P5b)

Branch `refido/rekap-p5b-holds`, based on `refido/rekap-p2-reporting` at `2d3361a`
(P5, [effective reporting](2026-12-06-rekap-effective-reporting.md)). The owner
answered on 2026-12-06 (DEC-063): Operator API Q25 (holds never expire, open holds
from an earlier day are listed as needing action) and Test migration Q14 (the GUI
label for the `rekap_hold` skip reason is selectable). Everything API-side is behind
`TASKBOT_REKAP_SETTLEMENT` (default 0). `taskbot_app.rekap_hold` and migration 007
keep their P5 meaning; no migration changed.

## Progress

- Done: the hold view, API route, OpenAPI export, GUI contract projection, the GUI
  status and the selectable label, with tests and mutations (commit `0375a09` and
  later).
- Done: GUI checks (below) and Python lint, types and focused tests.
- Done: the PostgreSQL test and mutations ran under the coordinator's grant. The
  cluster was left running as instructed. The full-suite comparison is under
  [Verification](#verification).
- Open: `drift::api_contract_drift` is red until the integrator registers the route in `gui/src/drift.rs` (F619, Registration request). Expected, not a regression.

## F614 — VERIFIED — The H+1 rule is the WIB calendar day

`src/controllers/rekap_holds.py` defines it:

- `held_at` is the hold row's `created_at`, the time the unverified sale was published.
- A hold made on WIB day D is **overdue** from 00:00 WIB on day D+1. A hold made at
  23:59 WIB on 5 December is overdue one minute later, and a hold made at 00:00 WIB is
  not overdue until 00:00 WIB the next day. This replaced the first version (strictly
  more than 24 hours, a difference of instants with no time zone), after review RP5b
  found it hides a late-evening hold for most of the next working day.
- WIB is UTC+7 with no daylight saving. Both times are converted to WIB and their dates
  compared; a UTC time on a different calendar date is handled by that conversion.
- The rule lives only in `is_overdue`. A naive time is refused. A hold stamped in the
  future (clock skew) is never overdue and has age 0. `age_seconds` is informational.
- An open hold is `outcome = 'unverified_hold'` and `acknowledged_at IS NULL`. A hold
  settled as sold or not sold, acknowledged or not, is not open.

Tests in `tests/unit/test_rekap_holds.py` cover both sides of the boundary
(23:59:59.999999 and 00:00:00 WIB, for a hold at 23:59 and for one at 00:00), the
morning-after case, a year change, UTC times on a different WIB date (16:59 and 17:00
UTC), the same instant in another zone, and the future hold.

## F615 — VERIFIED — Read-only API view of open holds

`GET /v1/rekap-holds?limit=` (default 200, 1–1000 per operator) returns:

| Field | Meaning |
| --- | --- |
| `enabled` | False with the switch off: nothing is read. |
| `checked_at` | The reading time, in WIB. |
| `operators[]` | `operator_id`, `open_count`, `overdue_count` (from an earlier WIB day; both totals), `oldest_age_seconds`, `holds[]`. |
| `holds[]` | Oldest first, at most `limit`: `run_id`, `held_at` (WIB), `customer_number`, `age_seconds`, `overdue`. |

The customer number is masked with the batch rule (`display_customer_number`: the
first and last six digits, the middle four hidden). The full number never leaves the
controller; tests check the response text for it. The route needs the token, and with
the switch off the response is `enabled: false` with no database access. A database
without migration 007 returns no holds. The route is read-only and uses a read-only
transaction.

- **VERIFIED** (non-PostgreSQL): `tests/unit/test_rekap_holds.py` and
  `tests/contract/test_rekap_holds_http.py` (token, switch off, masking, WIB offset,
  limit validation, and that `limit` reaches the controller and caps only the listing).
  `docs/api/openapi.json` was regenerated.
- **VERIFIED** on the test cluster: the SQL in `batch_store.open_holds`, covered by
  `test_open_holds_lists_only_unverified_unsettled_rows_with_their_age` (PG, opt-in).
  See [PostgreSQL run](#postgresql-run).

## F616 — VERIFIED — GUI needing-action status

`gui/src/hold_status.rs` draws a "Rekap holds" card on the Dashboard and the Runs
page: a warning line "Needs action: N holds from an earlier day", a calm line when none
is overdue, nothing when there is no open hold. Per operator it shows the open and
overdue counts and the oldest age, and for each overdue hold the run ID, the WIB hold
time and the masked number. A number that arrives without a mask is hidden.

With `TASKBOT_REKAP_SETTLEMENT=0` the GUI shows and sends nothing new beyond one
question per session:

- After a Lock or a new session the transport asks the route once, on any poll. If it
  answers `enabled: false`, or 404 (an older API), the GUI never asks again in that
  session. A transient failure learns nothing and asks again on the next poll. With
  settlement on it asks with each Dashboard and Runs poll. The decision is
  `wants_reading`; the answer is `reading`.
- Only then are the Settings label card and the "Skip reason" filter entry for the hold
  reason shown (`Model.holds_enabled`, false by default and after Lock). With it off
  there is no card, no Settings label card and no filter entry.
- The read runs after the poll's own reply, inside the same `select!` on the session
  change as the other reads, with a 5 s bound, so a Lock is never held up by it. The
  reply carries the poll's session; `Controller::set_holds` drops a reply from an
  earlier session and Lock clears the holds and the enabled flag.

The one question per session is the only request the switch-off GUI adds; the owner can
accept it or ask for a build-time gate. The item state `held` and the reason `rekap_hold`
can only appear with settlement on, so a switch-off batch never shows the new label.

The CLI has no status command that reads this database on this branch (`main.py` only
aggregates run status in memory), so the CLI part is not applicable here. The terminal
client is on the parity branch; it can call the same route (see Contract).

## F617 — VERIFIED — Selectable hold label

`gui/src/hold_label.rs`. The owner picks one of the four suggestions, or enters their
own text, in Settings ("Rekap hold label"). Default: "Held for Rekap check".

- Own text is trimmed, not empty, at most 60 characters (not bytes), and plain: no
  control character, no line or paragraph separator (U+2028, U+2029), no format
  character (soft hyphen U+00AD, Arabic letter mark U+061C, zero-width, bidirectional
  controls, BOM, word joiners, tag characters), and no `<` or `>`.
  The reason is shown when it is refused.
- The read layer labels `rekap_hold` with the default (`read::SKIP_REASONS`); the
  views swap in the chosen label everywhere a skip-reason label is shown: the item
  rows, the batch reason counts and the "Skip reason" filter (selected text and list).
- The batch item state `held` was already labelled "Held" by P5, so it is not "Unknown".
- Storage: `hold-label.json` beside `preferences.json` in the preferences folder,
  written atomically, and only when the label is not the default (choosing the default
  removes the file). A stored value that is no longer valid falls back to the default.
  The label did not go into `preferences.json` itself because adding a field to
  `Preferences` forces an edit to the existing test
  `preferences_round_trip_only_origin_theme_and_nav`, which builds `Preferences` by
  literal and asserts three keys. A separate file keeps that test and the file shape
  unchanged.

## F618 — VERIFIED — Approved change to an existing test

The owner approved changing `phase_two_batch_status_state_reason_and_offset_filters`
(Test migration Q14). Adding `rekap_hold` to `read::SKIP_REASONS` adds a sixth sample
skipped row to the fixture, which derives its rows from that list. The test's loop
over `SKIP_REASONS` now also checks the new reason with no text change. Exact
before and after:

| Assertion | Before | After |
| --- | --- | --- |
| Pending items at offset 50 | `page.items.len() == 5` | `page.items.len() == 4` |
| Position of the first of them | `page.items[0].position == 56` | `page.items[0].position == 57` |
| Finished batch (total, skipped, pending) | `(5, 5, 0)` | `(6, 6, 0)` |

Why: the 60-row batch now has 6 skipped rows (positions 1–6), so 54 are pending and
the page at offset 50 holds positions 57–60. The finished batch has one sample per
reason. `fixture.rs` no longer hard-codes 5 skipped and 55 pending: both are derived
from `sample_reasons()`, so a future reason does not need another edit. Nothing was
removed or loosened. With the old numbers the test failed with `left: 4, right: 5`
once the reason was added (observed before the edit).

## F619 — RISK — Open points

- **`gui/src/drift.rs` is red by design** until the integrator registers the route
  (see Registration request). Test ID: `drift::api_contract_drift`. It is the only red
  GUI test. With the entry and the committed projection added temporarily, `cargo test
  --locked` gave 143 passed and 1 failed, the F564-type backend launcher flake
  (`backend::tests::startup_health_existing_listener_activity_graceful_shutdown_and_logs`),
  which passed when rerun alone. The temporary entry was reverted.
- With settlement off the GUI sends one question per session to the route (F616). That
  is the only new request; the owner may accept it or ask for a build-time gate.
- Three mypy errors and one unused-ignore (the same four at `2d3361a`) in `tests/contract/test_rekap_batch_fence_postgres.py`
  and `tests/unit/test_rekap_settlement_effects.py` were already in P5 and are not in
  files this task changed (see Verification).
- An item `held` without a published hold row (the crash window P5 describes) is not
  in the open-hold view, which reads `rekap_hold` only.
- The calendar-day rule follows the owner's H+1 wording (DEC-063) as the coordinator
  decided after review RP5b; the earlier 24-hour reading was dropped.
- Hold expiry stays an owner decision as before; Q25 says never on its own.
- The hold time is the row's `created_at`. A hold replaced by a later `unverified_hold`
  keeps the first time.

## Verification

Python tests used `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`, a scratch
`--basetemp`, `PLAYWRIGHT_BROWSERS_PATH` and no `TASKBOT_QUOTA_TEST_DB`.

| Command | Result |
| --- | --- |
| `pytest tests/unit/test_rekap_holds.py tests/contract/test_rekap_holds_http.py` | 28 passed |
| `pytest tests/contract/test_api_openapi.py tests/contract/test_api_http.py tests/contract/test_rekap_settlement_surfaces.py tests/contract/test_rekap_holds_http.py tests/unit` | 1471 passed, 16 skipped (after review RP5b; 1468 before) |
| `ruff format --check .`, `ruff check .` | 393 files formatted, all checks passed |
| `mypy --strict --follow-imports=silent src/controllers/rekap_holds.py` | Passed |
| `pytest tests/contract/test_rekap_batch_fence_postgres.py tests/contract/test_api_app_store_postgres.py` with the cluster | 38 passed |
| `mypy .` | 4 errors, the same 4 at `2d3361a`, in P5's `test_rekap_settlement_effects.py` and, in lines this task did not change, `test_rekap_batch_fence_postgres.py` (to which this task appended a test) |
| `cargo fmt --check` (in `gui/`) | Passed |
| `cargo clippy --all-targets --locked -- -D warnings`, with `--features fixture`, and `--lib` | Passed |
| `cargo test --locked` | 143 passed, 1 failed (`drift::api_contract_drift`, expected until registration). With the drift entry added temporarily: 143 passed, 1 failed (backend launcher flake, passed alone) |

### Full suite compared with the parent

The baseline is the parent `2d3361a` (P5), not `forge`, so only this task's change
shows. Both runs used `python -m pytest -q --junitxml` with the settings above, in a
detached worktree for the baseline and this worktree at `ca49e61` for the candidate
(later commits change only documentation and one PG test fix).

| Run | Result |
| --- | --- |
| `2d3361a` | 2052 passed, 122 skipped |
| This branch | 2077 passed, 123 skipped |
| `python -m scripts.compare_junit base.xml cand.xml` | 0 failing before or after, 0 new failures, 0 vanished, 0 status or message changes; 26 added (25 pass, 1 is the opt-in PostgreSQL test, skipped without the cluster) |

The baseline's first run was cut off by a session interruption and was rerun in full.
The PostgreSQL run is under [PostgreSQL run](#postgresql-run).

## PostgreSQL run

The coordinator granted the cluster (`127.0.0.1:55432`, cluster `taskbot_phase1`),
already running; it was checked with `pg_isready` and not started or restarted, and
port 5432 was not touched. Each run used a disposable database
`taskbot_quota_test_p5bholds02` (and `..._p5bmut1` to `3` for the mutations), created
as the cluster admin with the DPAPI-protected password that `tests/harness/run.ps1`
uses, and dropped afterwards. The password was not printed.

- `test_rekap_batch_fence_postgres.py` and `test_api_app_store_postgres.py`: 38 passed.
  The first run of the new test failed in its own cleanup (the migration undo also
  refuses held items); the test was fixed to delete them, and it then passed.
- Mutations of `batch_store.open_holds`:

| Mutation | Result |
| --- | --- |
| Settled (sold or not sold) holds included | 1 failed |
| Order newest first | 1 failed |
| The `acknowledged_at IS NULL` condition removed | survived: an equivalent mutant, because migration 007's check already forbids an acknowledged hold with the `unverified_hold` outcome |

After review RP5b the PG test uses fixed hold times (23:59 WIB on 5 Dec and 00:00 WIB
on 6 Dec, read at 10:00 WIB on 6 Dec) for the calendar-day rule. It was rerun on the
already running cluster (`pg_isready` accepted connections; not started or restarted)
with the disposable databases `taskbot_quota_test_p5bfix01` and `..._p5bfixm1`, `..._p5bfixm2`,
dropped afterwards: 38 passed. The two mutations (settled holds included, newest first)
each gave 1 failed. The cluster was left running.

## Mutations

Each mutation was applied, the named tests were run, and the file was restored.

| Mutation | Result |
| --- | --- |
| Boundary `>=` instead of `>` | 1 failed |
| Limit 25 h instead of 24 h | 1 failed |
| Switch ignored | 1 failed |
| Number not masked | 1 failed |
| Overdue count always 0 | 1 failed |
| Oldest age taken from the youngest hold | 1 failed |
| Hold time shown in UTC | 1 failed |
| Listing not limited | 1 failed |
| GUI: `apply` ignores the chosen label | 3 failed |
| GUI: `<` and `>` allowed | 4 failed |
| GUI: no trim | 2 failed |
| GUI: 61 characters allowed | 1 failed |
| GUI: control characters allowed | 1 failed |
| GUI: default label keeps its file | 1 failed |
| GUI: unmasked number kept | 1 failed |
| GUI: disabled API still shown | 2 failed |
| Calendar rule replaced by 24 h | 8 failed |
| Hold day taken in UTC | 6 failed |
| Reading day taken in UTC | 5 failed |
| `>=` instead of `>` on the day | 9 failed |
| Route drops `limit` (review M3) | 1 failed |
| GUI: `set_holds` ignores the session (review M5) | 1 failed |
| GUI: Lock keeps the holds (review M6) | 1 failed |
| GUI: Lock keeps the enabled flag | 1 failed |
| GUI: "off" keeps the status | 1 failed |
| GUI: asks again after "off" | 1 failed |
| GUI: never asks while unknown | 1 failed |
| GUI: an earlier session's decision reused | 1 failed |
| GUI: 404 learns nothing | 2 failed |
| GUI: any error means off | 1 failed |
| GUI: disabled answer read as on | 1 failed |
| GUI: Settings label card ungated | 1 failed |
| GUI: filter entry ungated | 1 failed |
| GUI: holds read outside the session select | 1 failed |
| GUI: U+2028 to U+202D allowed, soft hyphen allowed, U+061C allowed | 1 failed each |
| GUI: reason filter ignores the chosen label | 10 passed, 1 failed after adding `the_reason_filter_shows_the_chosen_label_when_it_is_selected`; the first run survived (0 failed) |

## Contract

| Party | Function or type | Semantics |
| --- | --- | --- |
| Any reader | `GET /v1/rekap-holds` | See F615. |
| Controller | `rekap_holds.open_holds(context, now=, limit=) -> RekapHolds` | The one place the H+1 rule lives (`is_overdue`). |
| Store | `batch_store.open_holds(cursor) -> list[(run_id, operator_id, customer_number, created_at)]` | Unverified, unacknowledged rows, oldest first. |
| Terminal client (parity P1) | The same route | A run status command can print `overdue_count` per operator; the rule is the API's. |

## Registration request

Shared GUI files that P5 did not touch were edited with the coordinator's approval,
minimal and additive only. The integrator should expect conflicts only at these hunks:

| File | Hunk |
| --- | --- |
| `gui/src/lib.rs` | `mod hold_label; mod hold_status;` and `#[cfg(test)] mod hold_tests;` |
| `gui/src/model.rs` | `Model.hold_label`, `Model.holds`, `Model.holds_enabled`; `Drafts.hold_label`, `Drafts.hold_label_problem` |
| `gui/src/controller.rs` | `Intent::HoldLabel` and its arm; `Controller::set_holds`; `self.model.holds = None` and `self.model.holds_enabled = false` in `lock()` |
| `gui/src/app.rs` | load the label at start; `Reply::Holds` arm; persist the label after `Intent::HoldLabel` |
| `gui/src/transport.rs` | `Reply::Holds(session, reading)`; the per-session `settlement` state and the bounded `read_holds` after a poll; `use std::sync::Arc`, `HOLDS_TIMEOUT` |
| `gui/src/view.rs` | one line in `dashboard()`: `crate::hold_status::show(ui, model.holds.as_ref())` |
| `gui/src/fixture.rs` | the two hard-coded skipped counts derived from `sample_reasons()` |
| `gui/src/drift.rs` | **Not changed** (the coordinator's decision). Registration step: add the one entry `("/v1/rekap-holds", "get"),` to the `OPERATIONS` list, in sorted position after `("/v1/recovery/events/{event_id}/customer-number", "get")`. Until then `drift::api_contract_drift` is red by design; it is the only red GUI test |

The other changes are in files P5 already touched (`read.rs`, `read_view.rs`,
`read_transport.rs`, `wire.rs`, `storage.rs`, `models.py`, `routes.py`,
`batch_store.py`) or new files. `docs/api/openapi.json` was
regenerated.

- Add `src.controllers.rekap_holds` to the mypy strict-module list (it passes
  `mypy --strict --follow-imports=silent`).
- **Regenerate `gui/contract-projection.txt`** together with the drift entry. The
  regeneration test (`cargo test --locked regenerate_api_contract_projection -- --ignored`)
  reads `OPERATIONS`, so it can only add the route after the entry exists. This branch
  commits the regenerated file (22 added lines for the route, its parameter, responses,
  security and the `RekapHoldOut`, `RekapOperatorHoldsOut` and `RekapHoldsOut` schemas),
  produced with the entry added temporarily and then reverted. After both are merged,
  rerun the regeneration; it must produce no diff. Review RP5b counted 23 lines for an
  earlier model that still had `overdue_after_hours`; the field was removed with the
  calendar-day rule. The first version of this note said the projection was regenerated,
  but it was not committed; that was wrong.
- `docs/guides/gui-user-guide.md` and `operator-api-guide.md` (integrator-owned) need a
  line each: the hold status, the calendar-day rule (a hold is overdue from 00:00 WIB the day
  after it was made) and the label setting.
