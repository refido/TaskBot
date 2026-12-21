# TaskBot desktop layout and navigation review

The reviewed monitor branch landed on local forge at `c30e8bb`.
The desktop revision checked here is `d179ddc`. The [operator guide](../guides/gui-user-guide.md)
covers the menu, run history and progress indicators.

## Changes by page

| Page | Change |
| --- | --- |
| Dashboard | Four, two or one summary columns. WIB chart counts distinct run endings, including those with missing totals. Active work appears first. The last ten finished runs come from the already loaded history. |
| Operators and Batches | List height follows window height. Dashboard links open existing runs and batch bars show processed share alongside pending counts. |
| Runs | Live summaries and details share a row on wide windows. Queue review and report lists adapt to window height. |
| Queue preview and Daily list | Customer columns share spare width while retaining horizontal scrolling. DB2 preview height adapts. |
| Customer search | Stack paired filters in narrow panes and scale the results area. |
| Recovery | Two columns for operator inventories on wide windows. Keep selected evidence and interrupted runs full width. |
| Deduplicate | Stack the two sides below 680 logical points. |
| Settings and Help | Pair settings with history and local guides with API documentation on wide windows. |
| Setup | Display progress alongside the existing checklist count. |

The [robot mark](../../gui/assets/taskbot.svg) represents checked work. The header
and window icon use the same grid in [brand.rs](../../gui/src/ui/brand.rs).
The application sets the window icon at runtime. File Explorer packaging is unchanged.

## Verification

Run in an isolated archive of `gui` and `docs/api` without real configuration,
with a unique Cargo target and temporary local application data. From `gui` run

```powershell
cargo fmt --check
cargo test --locked --offline --features fixture -- --test-threads=3
cargo clippy --locked --offline --features fixture --all-targets
cargo build --release --locked --offline --bin taskbot-gui
```

- **VERIFIED** Formatting and release build passed. Fixture suite passed 277 tests,
  with 5 ignored. Clippy retained the large enum variant warning in `src/read.rs:99`.
- **VERIFIED** The tests in [view.rs](../../gui/src/ui/shell.rs) cover labelled menu
  controls, switching pages in icon mode and history at 720, 1100 and 1706
  logical points. Controller tests cover the WIB date boundaries.
- **PARTIAL** Visual review used synthetic egui renders of Dashboard and Runs.
  Other pages received source review and fixture coverage. Physical Windows
  scaling, live backend sessions and real transactions were outside this check.

## Impeccable Doctor

The initial check identified four issues. The [design map](../../DESIGN.md)
now links to the [full guide](../../.impeccable/design-full.md). The stale
widget path was replaced, the sidebar and breakpoints were updated in the
design metadata, and the Codex installer wrote the hook to the user profile.
Hook trust is separate from installation and can be checked with `/hooks`.
Running `impeccable doctor` at the repository root reported no drift on this PC.
