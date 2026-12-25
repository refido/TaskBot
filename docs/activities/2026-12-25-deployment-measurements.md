# The deployed setup in numbers, and the GUI with Windows Narrator, 2026-12-25

[Issue #22](https://github.com/refido/TaskBot/issues/22), and package A4 of the
[handoff](../handoff/2026-12-24-handoff.md#urutan-agen). Branch `test/deployment-measurements` from `forge` `8fa1f5a`.
Everything ran on this PC with synthetic rows, a private PostgreSQL 18 server and a dummy shop. The real shop, the real
database, dotenv files, the installed TaskBot and its settings were not used, except for
[one line that the GUI read](#limits).

**Status:** measured. Two budgets are missed, and the memory of a long run grows. Each has a ticket. The issue stays open for one
gate that needs a person: [the first start after a restart of the PC](#what-only-a-person-can-measure).

## Answer in short

| Question | Answer |
| --- | --- |
| How much memory does the backend need? | In a short run **1.1 GiB** at most with one operator, **1.7 GiB** with two at the same time. At rest 178 MiB |
| Does that stay so in a long run? | **No. It grew by 831 MiB in ten minutes**, up to 2.7 GiB in a run of 200 customers. That is an estimated 5 MiB for each customer. Most of the growth in the Python process that sells comes from a flaw in Python 3.14.2, fixed in 3.14.7. [Details](#f852--verified--memory-grows-with-every-customer-of-a-run) |
| How long does a run take? | 42 s for three sales and one skip. A second operator at the same time adds only 4 s |
| Does the GUI keep its memory budgets? | Three of four. The **signed-out window misses its 100 MiB with 109.9 MiB** |
| Does the GUI start in time? | A known file yes, in 0.3 to 0.5 s. **A new file misses 1 s with 1.5 s**, for example after an update |
| Does a large report need pages (`limit`, `offset`)? | **No, not now.** 3,000 rows take 0.2 s. [Why, and when it would](#large-reports-a4) |
| Can Narrator use the GUI? | All 13 pages can be opened and walked through with the keyboard. **Results are not spoken**, for example a rejected token. [What was checked](#windows-narrator) |

Every number is a median of at least five runs, with the lowest and highest in brackets.

## Environment

| | |
| --- | --- |
| PC | Lenovo Legion Pro 5 16IRX8 (82WK), Intel Core i7-13700HX, 32 GB RAM, about 20 GB of it free, on AC power, Balanced plan |
| Graphics | Intel UHD (driver 32.0.101.7095) and NVIDIA RTX 4060 Laptop (32.0.16.2147), 2560 × 1600 at 150 % |
| Windows | 11 Home, build 26300, running since 24 December 14:56 |
| Backend | The kept package `1.0.0-3f72e604af2c`, unchanged. Its application files are those of `forge` `8fa1f5a` |
| GUI | Release build of `forge` `8fa1f5a` with the locked `Cargo.lock`, rustc 1.100.1. Measured with the `bench` feature, walked with Narrator without it |
| Pinned stack | Python 3.14.2, Playwright's Firefox 1497, PostgreSQL 18, eframe 0.33.3 |
| Other load | 7 to 17 % CPU before each part, from programs that were open anyway |

## Backend

One operator has four customers in a run: three sales and one skip for a full quota. Every sale at the dummy shop asks for a
slider puzzle with a made-up picture, so TaskBot's own solver works too. All sales and skips were right in all ten runs.

| Median of five | At rest | One operator | Two operators at once |
| --- | --- | --- | --- |
| Total working set, MiB | 178 | 1,084 (1,078 to 1,093) | 1,752 (1,733 to 1,767) |
| Private working set, MiB | 105 | 634 (626 to 642) | 990 (971 to 995) |
| Commit, MiB | 115 | 1,765 (1,758 to 1,776) | 2,354 (2,336 to 2,366) |
| Processes | 6 | 16 | 23 |
| From queueing to finished, s | | 42.3 (42.1 to 42.8) | 46.6 (46.0 to 47.4) |

- **Which number to use.** The total counts memory that several processes share once for each of them, so it is too high for a
  group. The private number is too low by those shared parts. The truth lies between them.
- **Who uses it,** private, with two operators: Firefox 567 MiB, Python 326, Playwright's Node 82.
- **Start:** 5.0 s to healthy in all five (5.0 to 5.1).
- **After the runs** the backend keeps 138 MiB private instead of 105.
- **PostgreSQL** is not in these numbers: 258 MiB total and 35 MiB private at its peak.
- **No budget exists for the backend.** 32 GB are far more than enough for runs of this size.
- **These are short runs.** In a long one the memory keeps growing, see F852.

### F852 · VERIFIED · Memory grows with every customer of a run

Two operators at the same time with 100 customers each, 150 sales and 50 skips. Five such runs, each with a new database, a new
backend and new browsers.

| 200 customers | Median of five |
| --- | --- |
| From queueing to finished | 761 s (759 to 769), so 12.7 minutes |
| Private memory in the second minute | 1,065 MiB (1,033 to 1,103) |
| In the fifth minute | 1,370 MiB (1,366 to 1,428) |
| In the ninth minute | 1,715 MiB (1,687 to 1,756) |
| In the twelfth, the last full minute | 1,896 MiB (1,857 to 1,963) |
| Highest private memory | 1,976 MiB (1,943 to 2,049) |
| Highest total working set | 2,777 MiB (2,734 to 2,848) |
| **Added in the ten minutes** from the second to the twelfth | **831 MiB** (817 to 859) |
| Estimated growth for each customer | 5.3 MiB (5.2 to 5.4) |

- **How the estimate is made** (`growth()` in the harness): the added memory ÷ (200 customers × 600 s ÷ the time of the whole run). It
  does not count the customers of those ten minutes. It assumes that the work goes on at the same speed from start to end, which
  gives about 158 customers.
- **The assumption is nearly right.** By the times in the reports, 161 or 162 customers were finished between the middle of the second
  minute and the middle of the twelfth, and 15 to 17 in every full minute. With that count it is 5.2 MiB (5.1 to 5.3) for each customer.
- **It grows until the end of every run,** in uneven steps. How it goes on after 200 customers was not measured, so this is no number
  for a run of thousands.
- **Who has it at the peak,** private: Python 1,106 MiB (1,096 to 1,118), Firefox 753 (717 to 790), Playwright's Node 117 (107 to 131).
  In the short runs with two operators that was 326, 567 and 82.
- **It is given back when the run ends,** because each run has a process of its own.
- **What that means:** 200 customers are no problem on this PC.

**Most of the growth in the Python process that sells comes from a flaw in Python, not from TaskBot.** It is in Python 3.14.0 to
3.14.6, and TaskBot runs on 3.14.2.

- Every call to Playwright waits for its answer and also for a second signal, which only comes when the connection breaks. These Python
  versions keep everything that ever waited for such a signal. So each call leaves its finished task in memory, with a copy of the
  whole call stack.
- It is known and fixed in Python 3.14.7 ([report](https://github.com/python/cpython/issues/152569)). Playwright's authors
  leave the fix to Python on purpose ([report](https://github.com/microsoft/playwright-python/issues/3148)).

**Five pairs of runs show it,** with one operator and 16 customers in each run. One run of a pair uses Python as it is. In the other that
single step is switched off, in a copy that is thrown away. Which of the two goes first, and with which operator, changes from pair to
pair.

| The Python process that sells, median of five | As it is | With the step off |
| --- | --- | --- |
| Memory added from second 45 to the last look, 75 to 80 s later | **43.3 MiB** (39.1 to 46.4) | **5.6 MiB** (4.3 to 10.7) |
| Estimated growth for each customer | 4.8 MiB (4.3 to 4.9) | 0.5 MiB (0.4 to 0.7) |
| Finished tasks still in memory after two minutes | 3,076 (3,009 to 3,097) | 72 (47 to 144) |

- In every pair the run with the step off added less, by 28 to 41 MiB.
- **This estimate is made in another way:** the slope of a straight line through the looks after second 45 × the time of the whole run ÷ 16
  customers, about 8 s for each. The start of the run is part of that time, and the customers after second 45 were not counted.
- **Do not compare it with the 5.3 MiB above.** This is the memory that one process has reserved (commit), with one operator. The long
  run has the private working set of the whole backend, with two.
- **What the pairs do not show:** the reason for the small rest, and how much of the long run's growth is in Firefox and Node.
- The same waiting 1,000 times in ten lines without TaskBot, five times each: Python 3.14.2 keeps all 1,000 finished tasks, 3.14.9
  keeps 1.
- **One pair was repeated.** A made-up puzzle was not accepted in the first run of the fifth pair, so both of its runs were done
  again. It had added 29 MiB per minute, against 33 to 37 in the other runs as it is and 3 to 5 with the step off. The same happened
  once in an earlier trial with a probe. In the unchanged package all 822 puzzles of the final runs were accepted. The reason is
  **UNVERIFIED**.

TaskBot itself has **not** been run on a newer Python yet.

Open: [ticket 06](../../.scratch/deployment-measurements/issues/06-memory-grows-with-each-customer.md)

## GUI against its budgets

`gui/bench/measure.ps1 -Launches 10 -SettleSeconds 5 -IncludeLargeReport`, ten launches each. The limits are the
[proposed ones](../plans/2026-11-29-plan-gui.md#requirements), and the private ones are the alternative in
[GUI Q1](../plans/2026-11-26-plan-owner-questions-and-answers.md#gui-q1--memory-acceptance-gate).

| MiB | Total | Limit | Private | Limit | 2 December (F300), total / private |
| --- | --- | --- | --- | --- | --- |
| Signed-out window, idle | **109.9** (109.6 to 110.9) | **100, missed** | 35.4 (35.1 to 36.4) | 40 | 100.2 / 27.7 |
| Dashboard with data, idle | 122.5 (118.7 to 129.7) | 150 | 46.2 (43.4 to 54.4) | 50 | 107.6 / 33.8 |
| Largest paste, peak | 124.9 (123.6 to 132.9) | 250 | 47.4 (46.4 to 55.3) | 75 | 109.3 / 34.3 |
| Report with 50,000 rows, peak | 147.8 (146.7 to 150.3) | 250 | 71.1 (70.3 to 74.2) | 75 | 131.2 / 54.6 |
| The same rows from the real backend, peak | 148.3 (148.0 to 151.9) | 250 | 72.6 (71.9 to 76.2) | 75 | not measured |

- **The GUI grew** since 2 December: the signed-out window by 10 MiB, the dashboard by 15 and the report by 17.
- **The limits are compared with the median.** One of the ten dashboards was over its private limit, with 54.4 MiB.
- **Private peaks are samples,** so a very short one can be missed. The totals of the peaks come from Windows itself.
- **Graphics memory,** separate: 59 to 62 MiB shared, none dedicated.

### F847 · VERIFIED · The signed-out window is over its proposed limit

All ten launches were over 100 MiB. Most of the total belongs to Windows and the graphics driver, and the private part stays
within the alternative limit of 40 MiB. The owner has not chosen between the two yet. Open:
[ticket 01](../../.scratch/deployment-measurements/issues/01-signed-out-shell-memory.md)

### How long a start takes

From the start of the process until the window is ready, and until the dashboard shows its data. Five starts each, in turns. The
proposed limits are 1 s and 2 s.

| Case | Window | Dashboard | Read from the disks |
| --- | --- | --- | --- |
| New file, as after an update, not in memory | **1.54 s** (1.43 to 1.89), **missed** | 1.59 s (1.46 to 1.92) | 13.5 MiB |
| New file, already in memory | **1.39 s** (1.32 to 1.43), **missed** | 1.42 s (1.35 to 1.47) | 0.2 MiB |
| Known file, not in memory | 0.49 s (0.30 to 0.80) | 0.52 s (0.33 to 0.83) | 3.8 MiB |
| Known file, started a moment ago | 0.31 s (0.25 to 0.40) | 0.35 s (0.29 to 0.43) | 0 |

- **What a new file is:** a copy that Windows has never started. That happens once after each update or build.
- **"Not in memory"** means that Windows had to read the program again. The harness asks Windows to forget the files, and the last
  column shows that it did. This is **not** a restart of the PC.
- **Windows takes the time, not TaskBot.** For a new file Windows needs 1.01 s (0.87 to 1.08) only to create the process, before
  any code of TaskBot runs. For a known file that takes 0.007 s. Measured in a separate check, five starts each.
- **Why Windows needs it** is not proven. A check of new programs by Windows Defender is likely: its engine used 2.0 s of CPU time
  around such a start and 0.9 s around a relaunch. But it was also busy now and then without any start.
- **The disk is not the reason.** Without it a new file is only 0.15 s faster.
- **With the real backend** instead of the fixture, the dashboard has its data after 1.2 s (1.2 to 1.3). That is within 2 s.
- The benchmark script, which starts a known file ten times, gives 0.37 s (0.28 to 0.71) and 0.39 s (0.27 to 0.76).

### F848 · VERIFIED · The first start of a new GUI file takes longer than 1 s

All ten first starts took 1.3 to 1.9 s. Every later start stays below 1 s. Open:
[ticket 02](../../.scratch/deployment-measurements/issues/02-first-start-of-a-new-file.md)

## Large reports (A4)

`GET /v1/runs/{id}/items` from the packaged backend. A row has all 18 report fields and about 496 bytes. Each size had a
backend of its own.

| Rows | Answer | Time | Backend at its peak, private | GUI until it shows the report |
| --- | --- | --- | --- | --- |
| 300, a usual run | 0.1 MiB | 0.13 s (0.12 to 0.28) | 108 MiB | not measured |
| 3,000, more than 6 hours of work for one operator | 1.4 MiB | 0.19 s (0.16 to 0.24) | 112 MiB | not measured |
| 50,000, the largest batch | 23.6 MiB | 2.8 s (2.5 to 2.8) | 290 MiB | 3.1 s (3.0 to 3.3) |

**Proposal: no `limit` and `offset` now.**

- The sizes that really occur answer in 0.2 s and add less than 10 MiB.
- A customer takes about 7.6 s at the dummy shop. So 50,000 rows are more than four days of work for one operator, without a pause.
- The GUI stays below its limits with 50,000 rows too, because it draws only the visible rows.
- **When it would be needed:** the GUI waits four seconds for an answer (`gui/src/client.rs`). At this speed that is
  reached at about 70,000 rows, if the time grows evenly, and earlier on a slower PC. Before anyone raises the batch limit above
  50,000, pages are the right step.

## Windows Narrator

The normal executable, with made-up customers and addresses that only this PC can reach. Eight walks, three of them for the
privacy mode.

**How it was done.** Narrator ran on a Windows desktop of its own, so no other window was visible or read out. Real key presses
moved through the GUI. Two sources are kept apart:

- **What the GUI offers:** the accessibility tree that Windows passes on (UI Automation).
- **What Narrator says:** its own list of the last spoken phrases, Speech recap. No sound was recorded.

A walk would have ended at the first key or mouse movement of a person. That never happened.

| Checked | Result |
| --- | --- |
| Open each page with the keyboard | Yes, all 13 from the menu |
| Walk through a page with Tab | 134 stops on the 13 pages, in the state in which each page opens, up to the last stop each time |
| What Narrator says at a stop | Recorded for 62 stops, the first five on almost every page. The names of the others come only from the tree |
| Unlock form | Every field and button is named and spoken, except the handle of the side menu. A typed token is spoken as "Hidden" for each character |
| A rejected token | **Not spoken.** "Token rejected" is on screen, but after Enter Narrator says only "TaskBot window" ([F849](#f849--verified--narrator-does-not-speak-results)) |
| Opening a page | **Not spoken** |
| Names of the controls | Some Tab stops have no name, some names are equal, and nobody hears which choice is active ([F850](#f850--verified--controls-without-a-name-or-a-state)) |
| Text and tables | Readable in scan mode, one text after the other ([F851](#f851--verified--tables-are-read-as-loose-words)) |

**What this does not show:** that every control is among these stops. The stops were not compared with the controls on screen, and
dialogs, opened lists, other states of a page and the use of each control were not checked.

### Privacy mode with Narrator

**Queue preview** showed eight made-up numbers.

| Situation | Full numbers in the tree | Spoken by Narrator |
| --- | --- | --- |
| Privacy mode off, numbers shown on purpose | 8 | Yes, as expected |
| Privacy mode on | 0 | No |
| After **Hide numbers** | 0 | No |
| After minimizing and coming back | 0 | Not listened to |
| After **Lock** | 0 | Not listened to |

### F849 · VERIFIED · Narrator does not speak results

After Enter with a wrong token, after opening a page, after **Hide numbers** and after **Lock**, Narrator says at most
"TaskBot window". The result is on screen and in the tree, but nothing marks it as a message. egui 0.33.3 has no function for
that. A blind user must look for the result in scan mode. Open:
[ticket 03](../../.scratch/deployment-measurements/issues/03-narrator-results-not-spoken.md)

### F850 · VERIFIED · Controls without a name or a state

- The handle of the side menu is a Tab stop without a name on every page. 8 of the 13 pages have 18 more, most likely their scroll
  areas. Narrator says only "custom".
- "View details" and "Run batch…" exist four times each and "Cancel…" twice, all without the operator, batch or run.
- Narrator does not say which option or which page is the chosen one.

Open: [ticket 04](../../.scratch/deployment-measurements/issues/04-narrator-names-and-state.md)

### F851 · VERIFIED · Tables are read as loose words

The tree has no table, rows or cells. In scan mode every text is a stop of its own, with a "blank" after it, and a value comes
without the name of its column. A hidden number is silent, so nobody hears that something is hidden. Open:
[ticket 05](../../.scratch/deployment-measurements/issues/05-narrator-tables.md)

## What only a person can measure

**The first start after a restart of the PC is UNVERIFIED.** An agent cannot restart the PC in the middle of its own work. It is
expected to be slower than the table above, because Windows itself is still busy then. Issue #22 stays open for it.

The steps are in the [GUI README](../../gui/README.md#benchmark): one restart for each sample, five samples, and the backend or the
fixture running before the GUI starts.

## Limits

- **One PC.** A slower PC, another graphics driver or a slower disk gives other numbers. Other programs were open, as on a normal day.
- **The dummy shop answers at once.** The real shop is slower, so a real run takes longer. Memory should not depend on that, but it was
  not measured with the real shop.
- **The package is a pilot.** The TaskBot that the owner uses runs from a checkout, with the same application code. Its memory was not
  measured.
- **Short peaks can be missed.** The backend is sampled every 25 ms or so, and the private numbers of the GUI are samples too.
- **Narrator:** one voice, English, one zoom level. Narrator's own table commands, Braille and other screen readers were not tried.
- **One line of the owner's settings was read by the GUI.** Most GUI launches of the first round and of `measure.ps1` read the saved
  folder of the backend from the normal profile. It holds only the path of this repository. Nothing was written. The harness and
  `measure.ps1` now give every launch an empty profile (`b9fc265`), and the numbers of `measure.ps1` above were measured again
  that way. The last access times of the three real settings files were the same before and after, and the empty profiles stayed
  empty. In a separate check with a made-up profile, a read did change that time.
- **One set was thrown away.** Another program updated itself on this PC from 16:31 to 16:39, and one round took a third longer than the
  others. All five rounds of that set were measured again later, with a log of the PC's load beside them. The memory of the runs
  differed by 1 % at most.

## Two mistakes of the first round

Both were in the test, not in TaskBot, and all backend numbers above were measured again afterwards:

- The two operators got their runs in two requests. If the worker looks in between, the second run waits until the first has ended.
  The harness now queues both in one request, as the GUI does for ticked batches, and checks that the runs overlap.
- The dummy shop wrote "GANTI PELANGGAN" in capitals. TaskBot looks for "Ganti Pelanggan", so it waited about 23 s after every
  skip. Whether the real shop writes it exactly like that is **UNVERIFIED**. A long pause after a skipped customer in a real report
  would be the sign.

## How to repeat it, and the evidence

```powershell
uv run --locked python tests/harness/deployment_measurements.py <new folder> <package ZIP> --parts runs reports
uv run --locked python tests/harness/deployment_measurements.py <new folder> <package ZIP> --parts day
uv run --locked python tests/harness/deployment_measurements.py <new folder> <package ZIP> --parts starts
```

The harness starts its own PostgreSQL server, dummy shop and backend on free ports, refuses ports 5432 and 8765, and leaves nothing
running. It needs the GUI's `bench` build ([how](../../gui/README.md#benchmark)).

| Part | Revision of the harness, without local changes | Result |
| --- | --- | --- |
| `starts` | `926e611` | Finished |
| `runs`, `reports` | `78038ac` | Finished, 43 of 43 claims hold |
| `day`, five times | `78038ac` once, then `b9fc265` four times. The part itself is the same | Finished, every claim holds |
| `gui/bench/measure.ps1` | `b9fc265` | Finished |

The result files, the logs of the load, the transcripts of the eight walks, the pairs for F852 and the check of its estimate are on the owner's PC in
`%LOCALAPPDATA%\TaskBot-deployment-measurements`. They contain only made-up data and may be deleted at any time.
