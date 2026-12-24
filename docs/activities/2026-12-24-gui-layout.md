# GUI layout, small and large windows, and loading states, 2026-12-24

Branch `feature/gui-layout-and-loading` from `forge` `eac5100`. The owner asked for a tidier GUI: loose text in cards
or tables where the data asks for it, a layout that works in small and large windows, and loading skeletons.
Reviewed with Impeccable in Operate mode.

**Only the GUI changed.** The API, the worker, the database, the settings and the dependencies are the same. Nothing
ran against the real shop, the real database, real reports or a real dotenv file.

## What changed on screen

| Before | Now |
| --- | --- |
| Facts as loose lines, with the value far to the right in a wide window | Names in one column, each value beside its name, and a second or third column in a wide card |
| Counts run together in one sentence, for example on a batch, a comparison or a deletion plan | Each figure under its own name. They wrap in a small window |
| Changes written as `field · before → after` | A small table with the value before and after, for settings and for a manual correction |
| Held sales and the settings history as text lines | Tables |
| Form names and fields far apart, each with its own spacing | One column of names, the field right beside it, and below it when there is no room |
| Errors, warnings and results in plain text | A coloured dot with the same words. A long sentence wraps beside its dot |
| Page actions in different places | Beside the page title. The reason for a disabled action is on the line below |
| In a 720×520 window the button of a batch, and the ID and **Cancel…** of a run, were outside the view | They come before the later columns. The sort and the dragged width follow their column when the order changes |
| The icon rail did not show every page at 720×520 | Every page is in view |
| "Loading…" as one line on an empty page | Grey bars where the data will stand, with the same words. Only before the first answer |
| The Dashboard could say that it waits for data after the read had failed | It says **No data available** |

Some buttons moved, so Tab reaches them at another point: **Unlock** now comes before **Use saved token**, and
**Edit settings**, **Refresh recovery** and **Start a run** stand at the top of their page.

What stayed: the colours, the page names, every confirmation, the masking of customer numbers, and the text of the
warnings. The palette questions [K1 to K4](../plans/2026-12-17-plan-gui-mascot-palette.md#12-keputusan-pemilik)
are still the owner's. The dark primary button therefore keeps its fill (K2) and only got a visible edge.

## Defects closed

- **[F813](2026-12-22-plan-audit.md#f813--verified--error-and-warning-text-in-the-gui-misses-the-contrast-minimum):**
  no page writes an error or a warning in coloured words any more. The words have the normal text colour, at least
  10:1 on every ground, and a dot in the status colour stands beside them. The dots are at least 4.4:1 on the page, a
  card, a striped row and a row under the pointer. A dot needs 3:1.
- **[F814](2026-12-22-plan-audit.md#f814--verified--the-primary-button-barely-shows-hover-press-and-focus-in-the-light-theme):**
  the primary button has its own fill at rest, under the pointer and pressed, and a focus ring around it.
- **[F815](2026-12-22-plan-audit.md#f815--verified--field-edges-are-below-31-in-both-themes):** field edges are at
  least 3:1 on a card and on the page. On a table row under the pointer they are 2.95:1 (light) and 2.77:1 (dark).
- **Step T1 of the palette plan:** every colour is named in `ui/theme.rs` or `ui/brand.rs`. A test fails when a page
  names its own.

[F816](2026-12-22-plan-audit.md#f816--verified--the-palette-plan-leaves-visible-colour-roles-undefined) stays with the
palette (T2). Its two failing pairs, warning text at 4.44:1 and failed text at 4.10:1 on a selected row, are figures of
the planned mascot palette. With the colours of today the lowest is warning text in the light theme, 4.48:1. **No page
uses that pair:** tables have no selected rows. The same fill marks the row under the pointer, and there the warning
is a dot. Keep it that way in T2: no coloured words on that fill.

### F833 · VERIFIED · Next page could open an empty page

The page was full at 50 rows, so **Next page** was offered although no row followed. Batches, batch items and Runs now
ask for 51 rows and show 50. The API already accepts that `limit`. A test walks through 60 items and gets every
position once.

### F834 · VERIFIED · Open comparisons on Deduplicate shared one identity

Every pair drew its table under the same name. Widget IDs clashed, and a width that was dragged in one pair changed
all of them. Each table now has the ID of its pair. With the old name the new test fails.

### F835 · PARTIAL · A backend test can lose its port to another test

`backend::tests::monitor_requires_confirmation_for_running_and_queued_work` failed once in a full GUI run. It passed
six times alone and in every full run after that. The test binds a free port, releases it and binds it again, so
another test can take it in between. That is read from the code and not reproduced. The test and `backend` were not
changed for it. If it returns, keep the error text.

## Checks

| Check | Result |
| --- | --- |
| `cargo fmt --check`, and clippy with warnings as errors for the default, `bench` and `fixture` builds | Clean |
| GUI tests, default and `fixture` build | 542 passed in each, 0 failed, 7 opt-in tests ignored. Before: 521 and the same 7 |
| [The Recovery page against the real API](2026-12-24-gui-recovery-real-api.md), database and worker handler | 2 of 2 passed, with unchanged test code |
| Release build | Built from the locked dependencies, offline |
| Tests that existed before | None removed or switched off, and no assertion changed. Three test files changed: `usability_tests.rs` shares four helpers, one call in `maintenance/tests.rs` passes the new argument of its view, and `standalone_runs/tests.rs` has one new test |
| New tests | 21: seven in the new file `layout_tests.rs`, one in `standalone_runs/tests.rs`, and 13 beside the shared parts and colours in `gui/src/ui/` |
| Two deliberate errors: one shared table name on Deduplicate, and a sort that is kept by position | Each fails its own new test |
| Nine deliberate errors in the rows of Batches and Runs: no **Run batch…** in all rows or in one, no **Details**, no batch ID, no run ID, no **Cancel…**, the old column order on either page, and a button left of its card | Each fails. The test looks for the ID and the action of each row by itself, between both edges of the card. At 720×520 it checks the first five runs, because the later rows are drawn once the table is scrolled |
| Every text, action and enable condition of the changed files, compared with `forge` by script | No action or guard is missing. Texts that disappeared were split into a name and a value |

The sort by position was a real error: an earlier version of this change kept the sort of a table that way.
Sorting Batches by **Done** and then making the window smaller sorted it by **In run**.

The images were drawn by the test renderer at 720×520, 1100×760 and 1920×1080 from synthetic data, with long names,
empty lists, failed reads and first loads. They were compared with the same pages before the change. A few pages were
also drawn in the dark theme, at 2560×1440 and at 150% scaling.

## What this does not prove

- Nobody opened the program in a Windows window, and no screen reader was used. The tests read the accessibility tree.
- The owner's own data can be longer or stranger than the synthetic data.
- `edit::view::queue_switch` is not reachable in the app, so its new layout was only compiled.

## For the next agent

- Use the shared parts in `gui/src/ui/components/`: `facts`, `form`, `skeleton` and `table`. They are described in
  the [design document](../../.impeccable/design-full.md#facts-and-counts).
- `impeccable context` warns that `PRODUCT.md` has `Platform: desktop`, which it does not know. Nothing was changed for
  that warning.
- **To undo:** revert the merge and build the GUI again. No stored data or setting depends on it.
