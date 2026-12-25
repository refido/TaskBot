# TaskBot packaged backend plan

**Status 2026-12-25.** An offline pilot is built and passes its rehearsal on this PC, with
synthetic data only (DEC-110). It is not signed, not shared and not a release.
[How it works, its evidence and its gaps](../activities/2026-12-25-packaged-backend-pilot.md)

| Phase | State |
| --- | --- |
| P0 · Owner decisions | Decided for the pilot. The size budget, a certificate, distribution and P4 are open |
| P1 · Offline boot | Done on this PC, isolated from its Python, uv, checkout and browser cache. **Open:** a clean Windows VM, and SmartScreen on a signed candidate |
| P2 · Artifact parity | Partly: a run without a sale works, and native libraries and puzzle answers equal the checkout's. **Open:** a confirmed sale, the GUI starting a package, crash recovery and the golden master cases on a package |
| P3 · Upgrade and rollback | Done with unsigned packages: refused during a run, damaged packages refused, back in one command. **Open:** signatures, and going back over a database migration |
| P4 · Live cutover | Not started. It needs its own approval |

Packaging Q5 is postponed by the owner. [Its design for later](#later-show-the-revision-packaging-q5)

**Status 2026-12-22.** Nothing is built and Packaging Q1–Q5 are open. The
[cross-plan audit](../activities/2026-12-22-plan-audit.md#butir-gui-lain) recommends
building Packaging Q5 (revision in `/v1/health` and the GUI) first and on its own: today
nobody can see which revision runs. The signed installer waits for the certificate decision.
The recommended path starts scripts by absolute path, so it needs no console entry points
(R16) and no move of `taskbot_serve.py` (R14b).

**Status 2026-12-05.** Plan only. Nothing is built, measured or installed. The owner asked for the plan first on December 5, after the GUI launcher shipped. Agent D wrote the advice and Agent A's documentation worker turned it into this plan. Claims marked **VERIFIED** were checked by Agent D against `forge` `fd828a7`. Claims marked **INFERRED** are estimates that a build must measure. [GUI launcher evidence](../activities/2026-12-04-gui-runs-backend.md) · [Shutdown review](../activities/2026-12-05-gui-shutdown-review.md)

## Goal

Install the TaskBot backend on a Windows PC with one download and no checkout, Python, uv or browser cache. The GUI starts and stops the backend as it does today. Updates never interrupt a sale, and the owner can always go back to the previous release.

Today the GUI runs `uv run --locked python taskbot_serve.py --gui-control` inside a backend checkout. That needs Git, uv and a Python install on the PC, and every merge into the checkout changes what runs on the next start. [Launcher](../../gui/src/backend/mod.rs#L251)

## What the backend contains

**VERIFIED** by Agent D on `fd828a7`:

- **Processes.** The launcher starts the FastAPI/uvicorn API and the worker supervisor separately. The supervisor starts `api_worker.py --execute [--stop-file path] <run_ids…>` through `sys.executable`, passes the bootstrap configuration and disables dotenv in the executor. A package must keep these separate roles, the control files, exit codes and the stop between customers. [Supervisor](../../api_worker.py#L97) · [Shutdown evidence](../activities/2026-12-05-gui-shutdown-review.md)
- **Python and libraries.** `pyproject.toml` requires Python 3.14 or newer. `uv.lock` pins FastAPI 0.165.0, uvicorn 0.55.0, psycopg2-binary 2.9.12, Playwright 1.57.0, OpenCV 4.11.0.86, NumPy 2.4.1, Pillow 12.1.0, Loguru 0.7.3, python-dotenv 1.2.1 and cryptography 50.0.2. The puzzle code uses OpenCV, NumPy and Pillow. [Lockfile](../../uv.lock)
- **Data files.** The package must carry the locked production dependencies, their native DLLs and extensions, SQLite support, `nik_region_mapping.json` and the runtime query [`db_query/queries/db2-customer-selection-preview.sql`](../../db_query/queries/db2-customer-selection-preview.sql) at their expected paths. Migrations are staged separately for the DBA and for test databases. [DB2 staging in the rehearsal](../../gui/rehearsal/run_gui_runs_rehearsal.py#L54)
- **Firefox.** Playwright launches Firefox through its bundled Node driver. The default Windows cache is `%USERPROFILE%\AppData\Local\ms-playwright`. Playwright 1.57.0 selects Firefox 144.0.2, revision 1497. The cached Firefox measured **298.1 MiB** of file contents, plus 3.4 MiB for FFmpeg and 0.2 MiB for winldd. [Playwright browser management](https://playwright.dev/python/docs/browsers)

**INFERRED** (not measured yet): download and installed sizes, start-up time to a healthy API, time to the first usable Firefox, and how Defender and SmartScreen treat each option.

## Options compared

All three options carry the same large browser and native payload. The comparisons are **INFERRED** estimates. Each option uses the same versioned update and rollback mechanism.

| Option | Build effort | Start-up and debugging | Antivirus risk | Rollback |
| --- | --- | --- | --- | --- |
| **Private CPython with launcher scripts** | Lowest. Launch the bundled interpreter by absolute path and keep the script-based child arguments. Vendor the locked wheels into a private CPython, or use the embeddable distribution with explicitly staged packages and search paths. A relocatable uv virtual environment still needs its base interpreter. | Direct Python start with no uv resolution. Best tracebacks. | Lowest extra risk. | Replace the whole runtime, scripts and browser. |
| **PyInstaller one-dir** | Moderate: hooks, lazy imports, native DLLs and data files. The API, supervisor and executor roles need explicit dispatch through the frozen binary or sibling executables. The Playwright driver's DLL lookup must be checked with the external browser folder. | No unpacking on each launch. Missing imports are harder to debug. | Extra false-positive exposure from the bootloader. | Replace or restore the whole bundle. |
| **Nuitka standalone** | Highest: compiler toolchain plus import and data configuration. Same role dispatch and external Firefox. | Gains for HTTP and browser start-up are unproven. | Newly compiled binaries need their own scanner check. | Replace or restore the whole distribution. |

References: [CPython embeddable package](https://docs.python.org/3.14/using/windows.html#the-embeddable-package) · [Portable CPython builds](https://docs.astral.sh/python-build-standalone/) · [PyInstaller runtime](https://pyinstaller.org/en/latest/runtime-information.html) · [PyInstaller subprocess DLL lookup](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html) · [Nuitka manual](https://nuitka.net/user-documentation/user-manual.html)

## Recommendation

Agent D recommends a **signed installer with a private CPython and a pinned Firefox** first. Evaluate **PyInstaller one-dir** only if the owner requires a frozen executable. Nuitka is not recommended: one installer already meets the one-download goal, and its extra cost buys no proven gain.

- **Installer.** Use a signed, timestamped Inno Setup installer for the first Win32 release, and keep a portable ZIP for rehearsals. Choose WiX only if managed MSI deployment is needed. Consider signed MSIX or App Installer only after proving that it can launch the browser child process, keep durable state, defer updates and roll back. Turn off the installer's automatic closing of running applications. [GUI signing decision](2026-11-29-plan-gui.md#owner-decisions-needed) · [Inno Setup close applications](https://jrsoftware.org/ishelp/topic_setup_closeapplications.htm) · [WiX upgrades](https://docs.firegiant.com/wix/tutorial/sprint1/spike-explore-package/) · [MSIX troubleshooting](https://learn.microsoft.com/windows/msix/msix-troubleshooting-guide)
- **Firefox.** Run `playwright install firefox` at build time. Point every process at an absolute, release-owned `PLAYWRIGHT_BROWSERS_PATH` and include the helpers. Ship the driver and the patched browser together, and keep both versions for rollback.
- **Configuration and secrets.** Give the API and the supervisor an explicit bootstrap path outside the install folder, such as `%LOCALAPPDATA%\TaskBot\config\.env`. Create the dotenv file and the PostgreSQL passfile with access limited to the owner's Windows account. Import the existing configuration through an owner-controlled step, and keep environment variables ahead of the file. Keep the existing `TASKBOT_SECRET_KEY` for stored credentials and back it up safely. The GUI token stays in Windows Credential Manager.
- **State outside the install folder.** Move reports, logs and control files out of the install tree. Keep the `%LOCALAPPDATA%\TaskBot\quota-recovery` journals across upgrades, uninstall and rollback.

## Safety

- **Known revision.** Build only from an approved, clean `forge` commit. Review any change to the packaging entry points, and check the sale code and SQL hashes against the reviewed revision. Sign a manifest that lists the full commit, the lockfile, the runtime files and the browser revision with hashes. Verify the manifest and files before launch, keep operators from writing to the install folder, and keep the interpreter from importing from the checkout or user folders.
- **Revision in health and the GUI.** Add the version and full commit to `/v1/health`, which today returns only status and a database probe. Show both in the GUI, and turn off live controls in a packaged GUI when the backend's identity does not match. Check that the worker reports the same manifest.
- **No two backends.** Keep the port check. Add an atomic supervisor lease per database destination, shared by checkout and package, and take it before recovering interrupted runs. Prove it holds for the executor's whole lifetime. Require a database-backed lock before more than one user or machine uses one database. Old checkouts do not have the lease, so retire their live launch path at cutover.
- **Updates while runs are active.** Stop admitting queued work and let active sales and maintenance finish before switching packages. If the state is unknown, wait. Keep the last signed package, including its Firefox, and rehearse rollback with a compatible schema and the existing journals. Never roll back transaction data.

## Phases, proof and rollback

| Phase | Proof to advance | Rollback |
| --- | --- | --- |
| **P0 · Owner decisions** | The owner approves the private-runtime path, the target Windows architecture, the offline size budget, the signing cost and the manual update policy. | Nothing to undo. Keep the checkout launcher. |
| **P1 · Offline boot** | Build the package from a clean `forge` commit. Boot it on a clean Windows VM with no checkout, Python, uv or browser cache. Record download and installed size, cold and warm time to health and first Firefox readiness, and Defender and SmartScreen results on the signed candidate. | Delete the VM and the package. The checkout launcher is unchanged. |
| **P2 · Artifact parity** | Point the GUI and T5 harness launchers at the installed package with scratch app data, dotenv turned off, the loopback dummy shop and an allow-listed disposable PostgreSQL database. Launch the unmodified package and keep test hooks out of it. Compare receipts, report bytes, queue order, shutdown, restart and recovery with the checkout. Exercise the real native imports and puzzle processing on synthetic fixtures, because the GUI rehearsal substitutes the puzzle result. The external golden master stays blocking on the exact source commit, with an added parity check on the package where today's replay patches Python source. | Keep using the checkout. Discard the candidate. |
| **P3 · Upgrade and rollback rehearsal** | Rehearse duplicate launches on different ports, update deferral while a run is active and rollback to the previous package. Record signature, hashes, provenance and measurements. | Reinstall the previous signed package. |
| **P4 · Live cutover** | Separate owner acceptance after P1–P3. Retire the checkout's live launch path at the same time. | Reinstall the previous package. Journals and transaction data stay as they are. |

## Later: show the revision (Packaging Q5)

**Postponed by the owner on 2026-12-25, and not built:** "tunda perubahan api dan gui ini, masukan ke dalam plans dulu
untuk penerapannya nanti" (reported by the coordinator). Build it when the owner asks. Each step is a package of its own.

| Step | Change | Done when |
| --- | --- | --- |
| **1 · API** | `/v1/health` also returns `version`, `commit` and `source` | The API of a package and of a checkout each name their own commit, also after a merge into the folder while they run |
| **2 · Worker** | The worker reports the commit it runs beside its existing lock reading | A worker of another commit is visible on the Dashboard |
| **3 · GUI shows it** | One line under **Service health**: version, short commit, source | An older API without the fields shows "Revision unknown" and works as before |
| **4 · GUI refuses a mismatch** | Only in a packaged GUI: no change can be sent to another backend | Every changing control is off and says why. Reading and **Stop** still work |

Details of step 1:

- Read the identity **once, when the process starts**. A merge changes the folder of a running checkout, so a later look
  would name code that does not run.
- In a package, read `id` and `commit` from `package.json`, one folder above `app`. In a checkout, ask Git for `HEAD` and
  whether tracked files are changed. Otherwise, or without Git, answer null. Never guess.
- `source` is `package`, `checkout` or `changed checkout`. All three fields are optional, so an old GUI and a new API work
  together, and the other way round.
- `/v1/health` needs no token. So any program on this PC could then read the version. That reveals no data, and the API
  listens on this PC only.
- Regenerate both OpenAPI files, and extend `Health` in `gui/src/wire.rs` and the drift test in the same package.
- The package's own tool accepts only `{"status": "ok"}` today. Extend `is_healthy` in
  `scripts/backend_package/taskbot_package.py` in the same change, and let it compare the commit with its manifest.
  Then a start can no longer be satisfied by another TaskBot on that port.

Details of step 2: the API and the worker are separate processes, so the API cannot vouch for the worker. The least
change is the name of the worker's database connection, which another login can probably read without extra rights. Check
that first. A column in the database would need a migration. This step touches `api_worker.py`, so the external golden master must
pass.

Details of step 4:

- The GUI package already has a manifest with its commit. Add the commit of the backend that it was tested with. A GUI built
  by hand has none, so it only shows the revision and disables nothing.
- Put the check into `Model::write_block` in `gui/src/controller/write.rs`. It already stops every change with a reason beside
  the button. Prove with one test per changing page that none goes around it.
- This prevents a mix-up. It is no security limit, because the API still accepts every client that has the token.

**Going back:** no step needs a migration, and each can be undone alone.

## Owner decisions needed

**2026-12-25:** Q1, Q2 and Q4 are answered for the pilot, Q3 for now and Q5 is postponed (DEC-110). Open: the size budget
(Q2), and Q1 and Q3 for a release.

Each item is registered in the [owner questions file](2026-11-26-plan-owner-questions-and-answers.md#packaged-backend-plan-questions).

- **Packaging path.** Private CPython installer first (recommended), PyInstaller one-dir, or stay on the checkout launcher for now. [Packaging Q1](2026-11-26-plan-owner-questions-and-answers.md#packaging-q1--which-packaging-path)
- **Target architecture and size budget.** Which Windows architecture to support, and how large an offline download is acceptable given about 300 MiB for Firefox alone. [Packaging Q2](2026-11-26-plan-owner-questions-and-answers.md#packaging-q2--target-architecture-and-size-budget)
- **Signing cost.** A signed installer needs the code-signing certificate that GUI Q4 left open. [Packaging Q3](2026-11-26-plan-owner-questions-and-answers.md#packaging-q3--code-signing-certificate)
- **Update policy.** Manual owner-run updates with deferral while runs are active, or an automatic channel later. [Packaging Q4](2026-11-26-plan-owner-questions-and-answers.md#packaging-q4--update-policy)
- **Revision in health.** Approve adding the version and full commit to `/v1/health` and showing them in the GUI. This is an API change. [Packaging Q5](2026-11-26-plan-owner-questions-and-answers.md#packaging-q5--show-the-backend-revision-in-health-and-the-gui)
