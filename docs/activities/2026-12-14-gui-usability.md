# GUI usability work

Revisions `56ea297` and `1cd7a70` on `forge`, based on `80fe4e8`. Implements sections 1 and 2 of the
[GUI usability plan](../plans/2026-12-13-plan-gui-usability.md) under
[DEC-084](../plans/2026-11-23-decisions.md). How to use it is in the
[GUI user guide](../guides/gui-user-guide.md#common-controls).

Only `gui/src` changed. The API contract, Python code, database, `Cargo.toml` and
`Cargo.lock` did not.

## What changed

| Area | Change |
| --- | --- |
| Customer numbers | Every page uses one rule for the text in a number cell. A number is drawn only when it has exactly 16 ASCII digits. Otherwise the cell says **Unavailable** or **Masked by the API**, and the page explains how many rows can be revealed |
| Customer search | Calendar in WIB, reversed ranges refused while typing, removable active filters, **Reset all filters** |
| Disabled controls | The reason and the next step are written beside the control, not only on hover |
| Dashboard | **Needs attention**, then **Active now** with progress, then holds, health and totals. Unknown progress is never shown as zero |
| Tables | Column width by dragging, page-only sorting, declared alignment. Queue preview and DB2 preview keep the order of work |
| Help and navigation | Short `?` explanations, and navigation grouped into Operations, Customer data and Administration |
| Runs | A draft summary beside the form, and a review that starts focus on **Dismiss** and always shows both buttons |
| Appearance | Background illustrations Off, Dim or Standard. Clearer field edges, focus ring and headings in both themes |

## Findings

### F766 · VERIFIED · Hiding the window left customer numbers revealed

On `80fe4e8`, minimizing the window ended the reveal on Customer search, Deduplicate and the
run report, but not on Queue preview and Daily list. The numbers were still on screen when the
window came back. The window now ends every reveal when it is hidden. Test:
`usability_tests::hiding_the_window_ends_reveal_on_queue_and_daily_pages`.

### F767 · VERIFIED · A late answer could reveal numbers again

Reveal on Customer search and Deduplicate first asks the API. If the window was hidden while
that request ran, the answer still switched the reveal on. The answer now grants nothing.
Tests: `a_search_reveal_answered_after_hiding_grants_nothing` and
`a_dedupe_reveal_answered_after_hiding_grants_nothing`.

With the two lines that end the reveal removed from `controller.rs`, all three tests fail.
With them restored, all three pass.

### Found in review

Agent B found that the run report still called a number the API had masked **Unavailable** and
gave no count. Fixed in `1cd7a70`. Test: `read_tests::a_mixed_report_names_why_each_number_stays_hidden`.
The synthetic report it reads has two more rows, one masked and one without a number.

## F768 · VERIFIED · Long tables shrank to two rows on a scrolling page

The owner reported it with a screenshot of Customer search. egui gives a scroll area inside a
scrolling page only 64 points of height once the page itself is full, so a search that returned
100 rows showed two. The floating scroll bar also lay on top of the last column.

- **Tables.** On a page that scrolls, a long table now takes most of the visible page. On Queue
  preview and Daily list, which do not scroll, it fills the space that is left.
- **Scroll bars** are always visible and have their own space beside the content. A table that
  fits no longer gets a horizontal bar, and the bar of a table further down stays with it.
- **Clickable things look clickable.** Choices on a page, such as **API runs** and **Started
  outside the API**, had no edge unless chosen. They are buttons now and the chosen one has an
  accent edge. Text links that act in the app are buttons too, and so are the month steps of
  the calendar. The filters of Runs and Batches sit in a card, off the illustrated background.
- **Sortable columns** show a faint arrow after the title. The title no longer moves when a
  sort is chosen, and narrow titles such as **Code** stay readable.

A new test scrolls to a table low on a page and expects at least 12 rows beside a bar that
does not cover them. It fails when the height fix is removed. No existing test changed. The
suite has 332 passed, 5 ignored and 0 failed. The pages were drawn again with synthetic data,
100 search rows, both themes, wide and narrow.

## Changed existing test

One line of one existing test changed. No test was removed or skipped.

| Test | Before | After | Why |
| --- | --- | --- | --- |
| `db2_preview_tests.rs` `masking_hides_numbers_and_offers_no_reveal` | `row.nik_label(true)` | `row.nik_label(screen.reveal)` | The cell text now also names a masked number when reveal is on. The test asserts `!screen.reveal` on the line before and still expects 16 dots |

## Verification

Run from `gui/` with a private `CARGO_TARGET_DIR`, on Windows 11, with synthetic data only.

| Check | Result |
| --- | --- |
| `cargo test --offline --locked` on `80fe4e8` | 312 passed, 5 ignored, 0 failed |
| `cargo test --offline --locked` on `1cd7a70` | 331 passed, 5 ignored, 0 failed |
| The same with `--features fixture` | 331 passed, 5 ignored, 0 failed |
| Test names | All 317 earlier names present, 19 added |
| `cargo fmt --check` | Clean |
| `cargo clippy --offline --locked --all-targets -- -D warnings`, default, `bench` and `fixture` | Clean |
| `cargo build --release --offline --locked` | Built |

Every page was also drawn with synthetic data in light and dark themes, wide and narrow, and
the dashboard at 150% scale. The render harness stayed outside the repository.

`Data::Run` in `read.rs` is now boxed. The current Clippy already refused its size on
`80fe4e8`, so this is not a behavior change.

## Not done

- **Section 3 of the plan** (feature folders and splitting `read_view.rs`) was left out here and
  [done later the same day](2026-12-14-gui-feature-folders.md).
- **An API flag that says why a number is missing** was not added. It changes the contract and
  would tell the GUI nothing new. The cause of the **Unavailable** row in the owner's screenshot stays unknown.
- **A worker heartbeat** does not exist, so the dashboard still says **Worker status unknown**.
- **UNVERIFIED:** Narrator, real Windows display scaling, and use against the owner's live
  backend. Keyboard order and control names were tested through AccessKit only.
