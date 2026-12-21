# Desktop readability and batch selection

GUI revision `a3ca475`. See [Runs and reports](../guides/gui-user-guide.md#runs-and-reports).

## Behavior

The batch detail shortcut refreshes the active operator and open batches,
then fills the existing single-operator form. The user still reviews and
confirms the request. The existing route is
`POST /v1/operators/{operator_id}/runs` with `source` set to `batch`
and the selected `batch_id`. No API contract changed.

Table headers follow their cells. Labels read from the left, short codes
and positions sit in the center, and quantities align on the right.
The Action column appears on pages with queued runs. The pen drawings
use the theme accent and disappear when the content pane is too narrow.
Segoe UI and Semibold load locally on Windows with egui fallbacks.

## Reproduction

Copy the tracked GUI and documentation into an isolated directory without
production dotenv files. Use a fresh private Cargo target and temporary
local app data. From the isolated GUI directory run the following commands.

```powershell
cargo fmt --check
cargo test --offline --locked --features fixture -- --test-threads=4
cargo clippy --offline --locked --features fixture --all-targets
cargo build --offline --locked --release --bin taskbot-gui
```

The backend control test first caught a changed accessible label. Restoring
the original spacing fixed it. A later run reused a temporary preview binary
with a forced-open backend panel. Its extra preview test identified the
wrong binary. I discarded that run, cleaned the GUI package and verified
that the isolated Rust sources matched the checkout.

The clean rerun passed 281 tests with 5 ignored and 0 failures. This included
`run_list_reserves_actions_only_for_pages_with_queued_runs`,
`batch_shortcut_prepares_only_the_reviewed_operator_and_never_submits`
and the backend stop confirmation test. Formatting passed. Clippy finished
with the existing large enum warning at `src/read.rs` line 99.

Synthetic render checks covered the narrow Runs list, the batch shortcut
and both Queue preview themes. The expanded backend log used simulated
output. Native Windows DPI and live operations remain unverified.
