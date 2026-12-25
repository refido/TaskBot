# 04 · Controls without a name, and choices without their state

Status: needs-triage

Follow-up of [GitHub #22](https://github.com/refido/TaskBot/issues/22).
[F850](../../../docs/activities/2026-12-25-deployment-measurements.md#f850--verified--controls-without-a-name-or-a-state)

## What happens

- **Nameless Tab stops.** Narrator says only "custom". The handle of the side menu is one on every page. 8 of the 13 pages have
  18 more in their scroll areas. egui lets anything that can be dragged take the focus.
- **Choices sound like plain buttons.** "Off, button", "Dim, button", "Standard, button": nobody hears which one is chosen. The
  same goes for the current page in the menu, and for **Queue list**, **Owner review** and **DB2 preview**. `egui::Button` does
  not pass the chosen state on.
- **Equal names.** Four times "View details" on the Dashboard, four times "Run batch…" on Batches and twice "Cancel…" on Runs.
  Nobody hears which operator, batch or run a button belongs to.
- **The order.** The first Tab goes to the backend panel at the bottom, and only then to the header and the menu.

## What to build

- Take handles and scroll areas out of the Tab order, or give them a name if they are useful with the keyboard.
- Give `theme::option` and the menu a `WidgetInfo::selected`, as the calendar already does.
- Add the operator, batch or run to the names of repeated buttons. The visible label can stay as it is.
- Decide on purpose whether the backend panel comes first or last.

## Done when

- A test goes through all Tab stops of every page: each has a name, and no two on one page have the same.
- The same test compares the stops with the enabled controls in the accessibility tree, so that none is out of reach. The walks did not
  check that.
- A test reads the chosen state of the menu and of `theme::option` from the accessibility tree.

## Comments
