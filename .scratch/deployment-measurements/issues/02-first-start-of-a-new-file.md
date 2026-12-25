# 02 · A new GUI file needs 1.5 s for its first start, its proposed limit is 1 s

Status: needs-info

Follow-up of [GitHub #22](https://github.com/refido/TaskBot/issues/22).
[F848](../../../docs/activities/2026-12-25-deployment-measurements.md#f848--verified--the-first-start-of-a-new-gui-file-takes-longer-than-1-s)

## What was measured

Five starts each, until the window is ready:

| Case | Median | Range |
| --- | --- | --- |
| New file, as after an update, not in memory | **1.54 s** | 1.43 to 1.89 |
| New file, already in memory | **1.39 s** | 1.32 to 1.43 |
| Known file, not in memory | 0.49 s | 0.30 to 0.80 |
| Known file, started a moment ago | 0.31 s | 0.25 to 0.40 |

The dashboard shows its data 0.03 to 0.05 s later, so its limit of 2 s holds in every case.

## What it means

- It happens **once for each new file**, so once after each update or build. Every later start is below 1 s.
- **Windows takes the time, not TaskBot.** It needs 1.0 s to create the process of a new file, before any code of TaskBot runs. For a
  known file that takes 0.007 s. The likely reason is the check by Windows Defender, which is not proven.
- The disk is not the reason: without it a new file is only 0.15 s faster.

## What is missing

The owner's answer to
[GUI Q12](../../../docs/plans/2026-11-26-plan-owner-questions-and-answers.md#gui-q12--batas-waktu-start-pertama): may the first start of a
new file take up to 2 s? If yes, close this ticket.

If no, TaskBot's own code is the wrong place to look. Find out first whether a smaller or a signed program file changes the time.
The file grew from 7.2 to 10.3 MB since 2 December, and a signature needs a certificate (GUI Q4).
**Do not** exclude TaskBot from the virus scanner to pass the limit. That trades safety for one second per update.

## Done when

GUI Q12 is answered, and the median of five first starts is within the chosen limit. Measure with
`tests/harness/deployment_measurements.py <new folder> <package ZIP> --parts starts`.

## Comments
