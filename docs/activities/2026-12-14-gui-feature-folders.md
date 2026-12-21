# GUI feature folders

On December 14, 2026 the owner asked to build the postponed section 3 of the
[usability plan](../plans/2026-12-13-plan-gui-usability.md)
([DEC-085](../plans/2026-11-23-decisions.md)). Files moved, and nothing a user sees changed.

## Where things are now

| Folder in `gui/src/` | Holds |
| --- | --- |
| `ui/` | The window around every page (`shell.rs`), navigation, theme, brand, background drawings |
| `ui/components/` | Pieces several pages use: table, calendar, glossary, number visibility, status marks, primary button and blocked reason (`action.rs`), paging, small page pieces |
| `features/<name>/` | One screen each: `mod.rs` (state), `view.rs`, `transport.rs`, `tests.rs` |
| `features/batches.rs`, `operators.rs`, `settings.rs`, `help.rs`, `dashboard.rs` | Screens that only draw |
| `backend/` | Starting, stopping and watching the backend process |
| `controller/`, `fixture/` and the files beside `lib.rs` | Unchanged |

`read_view.rs` is gone. Its five pages are in `operators.rs`, `batches.rs`, `runs/view.rs`,
`settings.rs` and `help.rs`. `lib.rs` re-exports the modules, so `crate::search` means
`features::search`.

## Test paths

All 337 tests kept their names and bodies. Only the module path in front changed:

| Before | After |
| --- | --- |
| `<name>_tests::` | `features::<name>::tests::` |
| `<name>_transport::`, `<name>_view::` | `features::<name>::transport::`, `features::<name>::view::` |
| `db2_preview::` | `features::db2_preview::` |
| `hold_label::`, `hold_status::`, `hold_tests::` | `features::hold::label::`, `::status::`, `::tests::` |
| `backend_session::`, `backend_view::` | `backend::session::`, `backend::view::` |
| `view::` | `ui::shell::` |
| `table::`, `calendar::`, `glossary::`, `number_visibility::` | `ui::components::` with the same name |

## Verification

Run from `gui/` with a private `CARGO_TARGET_DIR` and synthetic data only.

| Check | Result |
| --- | --- |
| `cargo test --offline --locked` | 332 passed, 5 ignored, 0 failed |
| Test names before and after, mapped as above | 337 and 337, none missing, none added |
| Code lines before and after, whitespace ignored | Only paths, imports, visibility and the page dispatch differ |
| Clippy with `-D warnings`, default, `bench` and `fixture`; `cargo fmt --check` | Clean |
| 16 rendered pages before and after, light wide and dark narrow | Identical apart from the clock |

## Not done

- **`view.rs` redesign.** It moved to `ui/shell.rs` and lost its shared pieces. Its
  behaviour was not restructured.
- **The icon font and the translation dependency** stay with DEC-065.
- **An API flag for a missing number** is not needed. The GUI already receives the value and
  tells a masked number from a missing or incomplete one, so the flag would change the
  contract without telling it anything new.
