# 05 · Tables are read as loose words, and a hidden number is silent

Status: needs-triage

Follow-up of [GitHub #22](https://github.com/refido/TaskBot/issues/22).
[F851](../../../docs/activities/2026-12-25-deployment-measurements.md#f851--verified--tables-are-read-as-loose-words)

## What happens

Scan mode is how a Narrator user reads text that is no button. On **Queue preview** it reads:

> "Position", "blank", "NIK", "blank", "Name", "blank" …

- Every text needs two key presses, because a "blank" follows it.
- The accessibility tree has no table, only separate texts: neither egui 0.33.3 nor TaskBot's own table sets a table role. So a
  value is read without the name of its column.
- A hidden number is dots, and Narrator says nothing for them. Nobody hears that a number is hidden there.

## What to build

- Give a hidden number a spoken name such as "hidden". Small, and useful on its own.
- Find out whether egui 0.33.3 can report rows and cells through AccessKit. If not, give each row one name that holds its values.
- Find out where the "blank" comes from: TaskBot's labels, or egui's own text output for screen readers.

## Done when

Narrator reads one row of **Queue preview** with its values in order, says "hidden" for a hidden number, and needs one key press per item.

## Comments
