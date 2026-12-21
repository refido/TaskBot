# Desktop tables and recovery review

Tested GUI revision `b67ba41` on `feature/gui-tables-1212`.
See the [GUI guide](../guides/gui-user-guide.md) for the revised controls.

## Design and scope

Reviewed `src/theme.rs` and `src/ui/widgets.rs` in the local
`D:\MyProject\ytm-rs-main` checkout. The shared [table](../../gui/src/ui/components/table.rs)
uses consistent row heights, stable identities and visible-row rendering.
The ShareX examples informed the outcome bar and peak hour. The dashboard
reads a bounded run history, so these figures describe the loaded data.

Keep journal coverage separate from interrupted runs. A clear journal does
not resolve a past interruption. Review the reason and open the run to check
its outcome before taking further action. Incomplete inventory stays visible.
Opening a run does not retry work.

## Verification

Run from a clean isolated copy of `gui` without production dotenv files,
using a private Cargo target directory and temporary local app data.

```powershell
cargo fmt --check
cargo test --locked --offline --features fixture
cargo clippy --locked --offline --features fixture --all-targets
cargo build --locked --offline --release --bin taskbot-gui
```

Formatting and release build passed. Tests passed with 279 successful,
5 ignored and 0 failed. Clippy finished with the existing large enum
variant warning in `src/read.rs` at line 99.

The initial keyboard test failed when Tab focused the batch scroll area.
After fixing focus order, `accessible_settings_operators_batches_runs_and_help`
passed. A separate regression test covers rows with an empty action cell.

Synthetic egui previews were used for layout review. Native Windows scaling,
live API data and shop operations were outside this verification.
