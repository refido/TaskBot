# 03 · Narrator does not speak the result of an action

Status: needs-triage

Follow-up of [GitHub #22](https://github.com/refido/TaskBot/issues/22).
[F849](../../../docs/activities/2026-12-25-deployment-measurements.md#f849--verified--narrator-does-not-speak-results)

## What happens

| The user presses | On screen | Narrator says |
| --- | --- | --- |
| Enter with a wrong token | "Token rejected" | "TaskBot window" |
| Enter on a page in the menu | The page opens | Nothing |
| **Hide numbers** | The numbers are gone | "TaskBot window" |
| **Lock** | The unlock form | "Lock disabled. TaskBot window" |

After **Unlock**, **Hide numbers** and **Lock** the pressed control is gone or off. The focus is then on the window and on no
control, so the user does not hear where they are.

## What to build

- Mark the line that carries a result or an error as a live message, so Narrator speaks it when it changes. egui 0.33.3 has no
  function for it. Its `accesskit_node_builder` can set the property on the label's node.
- Start with `status::sentence`, `page_status` and the error in the unlock form. They cover most messages.
- Not for lines that change by themselves every few seconds, such as "Last checked", or Narrator would never be quiet.
- After a page change, speak the page's name, or move the focus to it.
- After **Unlock**, **Lock** and **Hide numbers**, put the focus on a control that still exists.

## Done when

- A test reads the live property and the focus from the accessibility tree for the four cases above.
- Narrator speaks each of the four results, heard on a private desktop as in the activity note.

## Comments
