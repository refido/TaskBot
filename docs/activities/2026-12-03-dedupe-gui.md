# Deduplication in the TaskBot GUI

## F440 · VERIFIED · Reviewed API and GUI integration

Branch `refido/dedupe-gui` starts from backend `816714c`. Merge `412eb6b`
integrates the reviewed customer-search and live-summary GUI at `4e1fe60`.
The findings index was the only conflict. It preserves both parents' entries.
The OpenAPI export returned 27 paths. The GUI projection was regenerated from
that export.

Before adding the screen, the integrated Python code compiled with
`uv run --locked python -m compileall -q src api_server.py api_worker.py`.
The isolated default suite returned 1,618 passed and 108 skipped using
`uv run --locked python -m pytest -q --basetemp <scratch> --junitxml <report>`.
The browser cases used the installed Playwright browsers while the app used
scratch `LOCALAPPDATA`. The integrated Rust suite returned 76 passed and three
ignored, and the locked release build succeeded.

## F441 · VERIFIED · Preview, approval and confirmation

The screen shows 25 pairs per page. It keeps up to 100 approved selections
across a single preview snapshot, shows both operator rows, and projects
allocations before and after deletion per area. Held pairs cannot be selected.
Quota differences remain visible and follow DEC-050. The controller checks the
returned plan's selection count and allocation before presenting confirmation.
Confirmation requires both owner acknowledgements and a separate click. It uses
a single key and does not retry automatically. The countdown uses the server's
expiry and a local monotonic deadline.

The synthetic fixture serves 126 pairs and checks paging tokens, opaque pair
IDs, exact approval and confirmation bodies, and both idempotency headers.
Tests cover cross-page allocation, the 100-pair cap, all five held fixture
reasons, a lost confirmation response, a stale or expired plan, and expiry
between the click and dispatch. AccessKit drives preview, operator approval,
the countdown, explicit confirmation, and cancellation through the rendered
screen. [GUI tests](../../gui/src/features/dedupe/tests.rs)

## F442 · VERIFIED · Masking, availability and job control

The controller follows the other customer screens' reveal rules. It masks
by default, clears raw numbers returned under `mask_nik=true`, and rechecks
the settings version before a ten-second reveal. Page changes, lock, hidden
windows, stale results and failures clear reveal state. Late responses for a
closed view are ignored. The job view only decodes the number of reappearing
pairs.

The GUI checks the migration with a read against the nil UUID on the existing
job-status route. A specific job-not-found response confirms that the ledger
is installed. A missing route or migration disables writes. This uses the
existing UUID contract and leaves API routes and grants as implemented at the
merge. While queued, the GUI reads job status every three seconds and allows
explicit cancellation from a current status. Terminal statuses include success
counts, cancelled, and plain-language refusal. A fresh preview clears the
old job and selection. The fixture covers every currently defined worker
refusal code. [Operator workflow](../guides/gui-user-guide.md#deduplicate)

## F443 · VERIFIED · Synthetic verification and rollout

At `b286046`, the OpenAPI and GUI projection regenerated without a diff.
The first full GUI run caught that the keyboard-order assertion did not
include the new tab. It now checks **Deduplicate** between **Customer search**
and **Settings**, preserving each existing stop.

The following gates passed from `gui/`.

- `cargo fmt --check`
- `cargo clippy --all-targets --locked -- -D warnings`
- `cargo clippy --all-targets --locked --features bench -- -D warnings`
- `cargo clippy --all-targets --locked --features fixture -- -D warnings`
- `cargo test --locked` returned 86 passed and three ignored
- `cargo build --release --locked`

Ten separate deliberate mutations each failed its target test at `b9036ff`
with exit 101. The mutations confirmed automatically from the CLI checkbox,
allowed held pairs, dispatched an expired plan, retained raw numbers under
masking, enabled stale cancellation, skipped the reveal settings check, or
retained sensitive display state after navigation, lock, hiding, or paging.
Each mutation was reverted before the final runs. The first stale-cancel
experiment still passed because the dispatch guard stopped the request. The
current test also checks that the stale control itself is disabled.

Markdown lint and the relative-link audit passed for the changed documents.
Local verification files are under
`%LOCALAPPDATA%/TaskBot/phase1-pg18/verification/db-query-ba3161c/`.
The integration JUnit is `dedupe-gui-integration-fixed.xml`.
The final logs use `dedupe-gui-final-<check>.log`, and the targeted mutation
logs use `dedupe-gui-mutation-<mutation>.log`.

Verification used synthetic loopback fixtures. The three existing ignored
Rust tests include the separate API rehearsal. No cluster or live
deduplication was run for the GUI assignment. Live use requires the owner's
backup, migration and writer access checks, and one-pair rehearsal.
[Owner checklist](../guides/operator-api-guide.md#install-the-job-tables-and-restore-an-archived-row)

## F444 · VERIFIED · Recover an interrupted confirmation

The controller retains the dispatched plan ID and its confirmation key in
process memory. A dropped response, timeout or token rejection can leave the
job outcome unknown. Lock, navigation and expiry preserve the recovery path
at the same API origin while the GUI drops preview and review state.
**Check what happened** requires fresh API access and a renewed CLI-stopped
acknowledgement. It explicitly posts the same confirmation body and key.
There is no automatic replay. A successful reply or definitive refusal
clears the key. A new preview stays blocked while recovery is unresolved.

If the server still considers the plan valid and the original request never
arrived, the exact replay can queue the original job. After process exit or
an origin change the key is gone. The review screen displays the opaque plan
ID, and the guide gives the owner a read-only ledger lookup to use after
restart. The API and contract projection are unchanged. Accessible
checkboxes include the pair's snapshot position and area without exposing
customer numbers. [Recovery steps](../guides/gui-user-guide.md#recover-a-confirmation)

## F445 · VERIFIED · Independent review mutation follow-up

The review log lists ten initial passes under mutation. The review marks
D28 equivalent in the ordinary flow because a prepared plan clears the
selections. The new controller test injects a stale selection during review
to verify that a delayed approval intent leaves it untouched.

The following individual mutations each made its targeted test fail with
Cargo exit 101. The source was restored after each mutation.

- D4 omitted the deletion acknowledgement.
- D14 allowed navigation while a request was being submitted.
- D15 accepted a plan with a mismatched allocation.
- D19 kept the review after a definitive confirmation refusal.
- D20 treated a plain HTTP 404 as an installed ledger.
- D23 omitted the unknown-confirmation recovery state.
- D25 removed the countdown cap under clock skew.
- D26 accepted a server plan longer than ten minutes.
- D27 rendered selection controls for held rows.
- D28 applied a delayed approval during review.

At `d89c26a`, the clean run passed `cargo fmt --check`, all three Clippy
configurations from F443, and `cargo build --release --locked`.
`cargo test --locked` returned 92 passed and three ignored. Markdown lint
passed, and the link audit found no new broken links. No cluster was used.

Local logs use `dedupe-gui-review-D<id>.log` for the mutations and
`dedupe-gui-review-final-<check>.log` for the clean run, in the same scratch
directory as F443. [Targeted tests](../../gui/src/features/dedupe/tests.rs)

## F446 · VERIFIED · Integrated Recovery and Deduplicate on forge

Merge `4358966` takes `5384825` and forge `08acb66` as parents. It resolves
ten conflicts and includes both pages' controller state, request dispatch,
fixture routes and views. The sidebar and keyboard test cover 11 tabs,
with **Recovery** immediately before **Deduplicate**. The integrated API
export has 30 paths and matches forge's OpenAPI document. The regenerated
GUI projection covers both workflows.

The baseline and merged default Python suites ran separately with
`python -m pytest -q --basetemp <scratch> --junitxml <report>`, the same
dependencies, the installed Playwright browsers, and scratch
`LOCALAPPDATA`. Each run returned 1,668 passes and 108 skips.
`scripts/compare_junit.py` returned zero additions, removals, or changed
outcomes against `08acb66`. The comparison against the earlier
deduplication parent found 50 tests added by forge and preserved every
earlier outcome. Ruff format, Ruff lint and mypy also passed.
The reports use `dedupe-gui-forge-{baseline,candidate}.xml` and
`dedupe-gui-forge-test-id-comparison.txt` in the scratch directory from F443.

## F447 · VERIFIED · Final recovery review assertions

The added checks cover the four gaps in the independent review. Each
individual mutation reproduced the proposed break and failed its targeted
test with Cargo exit 101 at `9a268e1`.

- R4 kept the key after a known job. Returning from the **Recovery** page
  recreated the old confirmation recovery card.
- R5 kept the key after a definitive refusal. Navigating away and back
  exposed the stale recovery card.
- R10 allowed **Check what happened** after the connection check went
  stale. The test detected the wrongly queued request.
- R11 suppressed the pending-job warning after Lock and Unlock.

The first focused command reused the forge binary from the shared Cargo
target and matched zero Deduplicate tests. The rerun forced a rebuild of
the integrated crate and checked that the focus filter matched. All 17
focused tests passed before the four mutations. The files were restored
byte-for-byte before the clean gates.

At `9a268e1`, `cargo fmt --check`, the default, `bench` and `fixture`
Clippy checks with `-D warnings`, and `cargo build --release --locked`
passed. `cargo test --locked` returned 102 passed and three ignored.
The integrated test list preserved all 104 distinct test IDs from the
two parents and added the stale-recovery test. The ID comparison is
`dedupe-gui-forge-rust-compare.txt`. Markdown lint passed. Verification
used synthetic fixtures without starting PostgreSQL.

Mutation logs use `dedupe-gui-forge-R<id>.log`. The clean logs use
`dedupe-gui-forge-final-<check>.log`. [Deduplicate tests](../../gui/src/features/dedupe/tests.rs)
