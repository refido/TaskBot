# Packaged backend: an offline pilot, 2026-12-25

[Issue #28](https://github.com/refido/TaskBot/issues/28). Branch `feature/packaged-backend-pilot` from `forge` `78b0831`.
Everything ran on this PC with synthetic rows, a private PostgreSQL 18 server and a dummy shop. Nothing touched the real
shop, a real database, a real dotenv file, the installed TaskBot or its settings.

**Status:** the backend runs from one folder without a checkout, Python, uv or a browser cache, and one command goes back
to the version before. **It is a pilot, not a release.** It is unsigned and stays on this PC, and it was not tested on a clean
Windows. The issue stays open for that.

## Answer in short

| The issue asks for | State |
| --- | --- |
| Decisions on path, architecture and size | Path and architecture are decided for the pilot (DEC-110). The size is measured, its limit is open |
| Decision on signing | No certificate now. Open for a release |
| Decision on updates | By hand, with a way back |
| The version in the health check and the GUI | Postponed by the owner. [Design for later](../plans/2026-12-05-plan-packaged-backend.md#later-show-the-revision-packaging-q5) |
| A packaged build starts, passes the health check and can be rolled back | **Yes on this PC, isolated and with synthetic data.** Not yet on a clean Windows |

| Measured | Result |
| --- | --- |
| Download | 240.9 MiB |
| Installed, per version | 643 MiB in 4,136 files: Firefox and its helpers 302, Python packages 314 (OpenCV alone 109), Python 22, TaskBot 6 |
| From launching the backend to healthy | 5.0 s |
| The whole `start` command, which also checks every file | 9.9 s |
| `stop` without a customer in progress | 2.6 s, of which 1 s makes sure that the backend really runs |
| Playwright's first page in Firefox | 5.3 s, and 5.5 s from the checkout |
| Extracting one version | 11 s |

The times are medians of five on this PC, after a first use. Extracting is the middle of two. The first start after
extracting took 5.1 s to healthy, but the first file check took about 11 s instead of 4 s. A start right after switching
the PC on was not measured. No limit was set for any of these numbers.

## What is in the package

```text
C:\TaskBotPilot
├─ taskbot.cmd            runs the active version
├─ selection.txt          the active version and the one before
├─ last-run.txt           the last start: its logs, version and port
├─ command.lock, run.lock keep commands apart, see below
├─ config, reports        yours: settings, reports
├─ profile, logs          yours: quota journal, logs
└─ versions
   └─ 1.0.0-6e06bc4487df  never changes
      ├─ runtime          Python 3.14.2
      ├─ site-packages    the packages of uv.lock
      ├─ browsers         Firefox 1497 and its two helpers
      ├─ app              TaskBot, from Git
      ├─ package.json     commit, inputs, and every file with its SHA-256
      └─ taskbot.cmd, taskbot_package.py, INSTRUCTIONS.md
```

- **TaskBot's code is unchanged.** The package starts the same `taskbot_serve.py` that the GUI starts today.
- **Nothing of the PC gets in.** Python's `python314._pth` file ignores `PYTHONPATH`, `PYTHONHOME`, the registry and user
  packages. The backend gets a closed environment and a Windows profile folder of its own.
- **It starts only against a test database.** It refuses another host than 127.0.0.1, port 5432, port 8765, any database
  not named `taskbot_quota_test_...`, and any setting that is not a database, API or log setting. The shop's address is no
  setting: it is stored in that database, so the tool cannot check it.
- **One command at a time.** A command reads and changes the folder only while it holds `command.lock`, so what it has read
  is still true when it acts. A second command says so and changes nothing.
- **One backend at a time.** The running backend holds `run.lock`, and nothing else does. Until everything has ended, also
  while a customer is being finished, no command can switch the version.
- **`stop` and `status` speak about one recorded run.** `start` writes its record before it launches the backend.
- **Left out:** migrations and the owner's commands in `scripts`. The four files that the worker needs for a Rekap capture are
  in.

[Instructions, also inside the package](../../scripts/backend_package/INSTRUCTIONS.md)

## Races found in review

The coordinator's review found that commands typed at the same moment could mix up versions and runs. Each case was first
reproduced with the old tool, then closed:

| Before | Now |
| --- | --- |
| `start` looked up the active version before it had the lock. After an `activate` in between, it started the older version | It looks while it holds the lock, and refuses when another version is active |
| `rollback` also read its two versions too early, and went back from an outdated pair | It reads, checks and switches under one lock. Two at the same moment go back once |
| `stop` took any busy lock for a running backend. During an `activate` it reported the end of an earlier run as "Stopped" | It is refused while another command works, and it asks only the recorded run |
| `status` said "Running: yes" during an `activate` | It is refused too, and otherwise names the version that runs |

`stop` works from the folder of any version on purpose. So a backend whose own folder is damaged can still be stopped.

## Build and rehearse it again

Only `fetch` uses the network. The rehearsal needs PostgreSQL 18 programs and port 55432 free. It takes about eight minutes.

```powershell
uv sync --locked
uv run --locked python -m scripts.backend_package.build fetch D:\inputs
uv run --locked python -m scripts.backend_package.build package D:\inputs D:\packages
uv run --locked python -m scripts.backend_package.build package D:\inputs D:\packages --commit <older commit>
uv run --locked python tests/harness/package_rehearsal.py D:\rehearsal <older ZIP> <newer ZIP>
```

A package comes from a commit, never from the working folder. The builder refuses uncommitted changes in its own folder, an
input without the pinned SHA-256, a browser that the locked Playwright does not start, and an application that imports
something the package lacks.

## The rehearsal

Every command is typed into `taskbot.cmd` in Command Prompt, on a pretended PC: `PATH` has only Windows, the user's folders
are empty, and `PYTHONPATH`, `PYTHONHOME`, the browser folder and the database settings all point to traps. The older version
is TaskBot at `9c02a4b`, the newer one at `6e06bc4`. **All 70 claims hold**, from the clean commit `6e06bc4`.

| Part | What was shown |
| --- | --- |
| Boot | Healthy with the private Python. The API asks for its token. Without its database the start fails and leaves no process |
| A run | The packaged worker and Firefox log in at the dummy shop, look a customer up, record "needs data" and finish. The report lies outside the version |
| Isolation | A watcher looked at every process of the backend: only programs of that version and of Windows ran, and only their files were loaded. Connections went to 127.0.0.1 only. No trap was touched, and no file of a version changed |
| Update | A package with one changed byte, a missing or an added file is refused, and the older version stays active. The newer version shows the older one's run |
| At the same moment | While the newer version is being activated, `stop`, `status` and `rollback` are refused and leave the record of the earlier run alone. The older version never starts, neither during nor after it. Two rollbacks at once change the version once |
| During a run | `activate` and `rollback` are refused, also while `stop` waits. `stop` lets the customer finish, and the run needs no review |
| Back | One command. The older version is healthy and shows the runs of both. 24 tables, the reports and the quota journal are unchanged |
| A broken version | Without its Python DLL it cannot run a command. `activate` in the older version's folder repairs that |
| Removal | Deleting an old version keeps every report |
| Same results | 20 made-up puzzle pictures give the same answers as in the checkout, with the same library versions |

The version before the review passed its rehearsal twice, with 66 claims. One run between those two stopped at the
connection claim. Nothing had left the PC, but the control of the watcher depended on luck: it had to notice a connection of
one or two milliseconds. The control is now a slower page.

**How far the watcher sees.** It looks at the connections about every 15 ms and at the files several times a second, so
something shorter can be missed. As a control it must see one page that the dummy shop holds back for 0.2 seconds. One other program on this PC loads its
own DLLs into every program, also into ones that have nothing to do with TaskBot. The rehearsal finds such programs
first and lists them. A package cannot prevent that.

## Pinned inputs

A second, separate check compared the finished ZIP with its sources and used nothing of the builder:

| Part | Compared with | Result |
| --- | --- | --- |
| 28 Python packages, 2,369 files | The wheels from the addresses in `uv.lock`, with its hashes | Equal, except the installer's own notes (`RECORD`) and the folder of one header file |
| Firefox, FFmpeg, winldd | The pinned archives | Equal |
| Python | The archive with the SHA-256 that python.org lists | Equal, except the search path file, which the builder replaces on purpose |
| TaskBot, 244 files | Git's own IDs at that commit | Equal |
| Names of this PC, folders, dotenv files | Every file, also compiled ones | None |

- **The same commit gives the same ZIP.** Two builds side by side have the same SHA-256.
- **Signatures:** Python and Playwright's Node are signed by their makers. Playwright's Firefox is not signed.
- **Microsoft Defender:** a scan of the finished ZIP found no threats (signatures of 2026-12-25). It took 5.5 minutes beside other work.

## Found on the way

- **The first package lacked the Rekap capture.** The worker imports `scripts.rekap_capture` only when a capture starts, so
  a healthy start did not show it. The builder now asks the package's own Python for every import of the application and
  refuses to build when one is missing.
- **`start` noticed the health too late.** Windows takes two seconds to say that nobody listens on a port. The tool no longer
  waits for that.

### F846 · VERIFIED · A picture of one colour stops the puzzle solver

When the puzzle's background has a single colour, `PuzzleSolver.discern_xy` ends with
`ValueError: cannot convert float NaN to integer` (`puzzle_legacy_matching.py`, line 186). `PuzzleSolvingService.solve` does not
catch it, so the customer leaves the puzzle's own retries, which would ask for a new picture, and gets the handling of any
other error. White, grey and black pictures do this, and so do some smooth made-up ones. The checkout and the package behave
the same.

**Not known:** whether the shop ever gives such a picture, for example one that is not drawn yet, and what it then costs that
customer. Nothing was changed, because this is code of a sale and needs its own package with the golden master.

## What this does not prove

| Gap | Why it matters | Closes with |
| --- | --- | --- |
| A clean Windows | This PC may have something that a clean one lacks. Every DLL that the package needs is in it or part of Windows, but Windows N lacks the Media Foundation that OpenCV needs | A clean virtual machine (P1) |
| SmartScreen and a signature | An unsigned download warns, and nothing proves who built it. The checksum only shows that a copy is complete | Packaging Q3 |
| A confirmed sale in the package | The dummy shop cannot check a real puzzle, and the rehearsal does not replace TaskBot's code. So no sale was made, and the quota journal had no open sale when going back | P2, with the golden master's cases |
| The GUI starting a package | The GUI still starts a checkout with uv | P2, a change in the GUI |
| Force stop, a crash and recovery in a package | The code is the same, but it was not run there | P2 |
| Going back over a database migration | The package lists the migrations it knows, but nothing compares them. The two versions here know the same ones | P3 |
| Who may read `config` | It has the rights of the folder that you choose. Enough for test passwords, not for real ones | Before P4 |
| Licence notices | Needed as soon as somebody else gets the package | Before any distribution |
| Real use | Not allowed by this pilot | P4, with its own approval |

## Checks

The packages come from `6e06bc4` and were checked again after the review. After that commit only one unit test and
documentation were added. The whole suite and the golden master ran before the review, at `f00cf57`. Since then only the
package tool, its instructions, its unit tests and the rehearsal changed. TaskBot's own code is the same as in `forge`.

| Check | At | Result |
| --- | --- | --- |
| The rehearsal with both packages | `6e06bc4` | 70 of 70 claims hold |
| The new unit tests | `598267d` | 90 passed |
| Whole suite (6,236 tests), each file with its own database, six at a time | `f00cf57` | 6,229 passed, 7 skipped: 4 because this PC cannot make a symbolic link, 3 because they need a built GUI program. The GUI is unchanged |
| External golden master | `f00cf57` | 7 of 7 pairs equal, 56 comparisons of business files |
| ruff format, ruff check, `mypy .`, markdownlint, links of the changed documents | The last commit | Clean |

**Deliberate errors.** 55 errors were put into private copies of the tool and the builder, one at a time, for example a
selection that is read before the lock, a port written as `05432`, or a damaged package that is accepted. The unit tests
catch all 55, one of them by never ending. Five survived at first and got a test. The most serious was a start without the
check of its target.
