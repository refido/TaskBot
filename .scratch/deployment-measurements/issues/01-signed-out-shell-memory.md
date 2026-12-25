# 01 · The signed-out window uses 110 MiB, its proposed budget is 100 MiB

Status: needs-info

Follow-up of [GitHub #22](https://github.com/refido/TaskBot/issues/22).
[Measurements](../../../docs/activities/2026-12-25-deployment-measurements.md)

## What was measured

Ten launches of the release build, five seconds after the window was ready:

| Signed-out window, idle | 2 December (F300) | 25 December | Proposed limit |
| --- | --- | --- | --- |
| Total working set | 100.2 MiB | **109.8 MiB** (108.4 to 111.8) | 100 MiB |
| Private working set | 27.7 MiB | 35.3 MiB (33.9 to 37.2) | 40 MiB, the alternative in GUI Q1 |

Every launch was over 100 MiB. The other two memory budgets hold.

## What is missing

The owner has not chosen the gate yet:
[GUI Q1](../../../docs/plans/2026-11-26-plan-owner-questions-and-answers.md#gui-q1--memory-acceptance-gate).

- **Private working set, 40 MiB:** the window passes. Close this ticket.
- **Total, raised to 110 MiB:** it passes by 0.2 MiB, so the next small addition fails it.
- **Total, 100 MiB:** about 10 MiB must go, and most of the total belongs to Windows and the graphics driver.

## Where to look, if it has to shrink

Not measured, only read in the code:

- `theme::configure` copies two whole Windows fonts into the program's own memory.
- `brand::icon` decodes a 256-pixel picture for the window icon.
- The program file grew from 7.2 to 10.3 MB since 2 December.

Measure one change at a time with `gui/bench/measure.ps1`, ten launches each. A change that saves less than the spread
between launches (about 3 MiB) proves nothing.

## Done when

GUI Q1 is answered, and the median of ten launches is within the chosen limit.

## Comments
