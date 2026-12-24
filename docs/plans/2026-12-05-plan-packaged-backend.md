# TaskBot packaged backend plan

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

## Owner decisions needed

Each item is registered in the [owner questions file](2026-11-26-plan-owner-questions-and-answers.md#packaged-backend-plan-questions).

- **Packaging path.** Private CPython installer first (recommended), PyInstaller one-dir, or stay on the checkout launcher for now. [Packaging Q1](2026-11-26-plan-owner-questions-and-answers.md#packaging-q1--which-packaging-path)
- **Target architecture and size budget.** Which Windows architecture to support, and how large an offline download is acceptable given about 300 MiB for Firefox alone. [Packaging Q2](2026-11-26-plan-owner-questions-and-answers.md#packaging-q2--target-architecture-and-size-budget)
- **Signing cost.** A signed installer needs the code-signing certificate that GUI Q4 left open. [Packaging Q3](2026-11-26-plan-owner-questions-and-answers.md#packaging-q3--code-signing-certificate)
- **Update policy.** Manual owner-run updates with deferral while runs are active, or an automatic channel later. [Packaging Q4](2026-11-26-plan-owner-questions-and-answers.md#packaging-q4--update-policy)
- **Revision in health.** Approve adding the version and full commit to `/v1/health` and showing them in the GUI. This is an API change. [Packaging Q5](2026-11-26-plan-owner-questions-and-answers.md#packaging-q5--show-the-backend-revision-in-health-and-the-gui)
