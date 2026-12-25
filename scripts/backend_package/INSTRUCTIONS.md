# TaskBot backend package: offline pilot

**This is a trial, not a release.** It starts only against a disposable test database on
this PC. It refuses every database that is not named `taskbot_quota_test_...`. It also refuses
port 5432 (this PC's own PostgreSQL) and port 8765 (the installed TaskBot), for the database
and for the API, before it connects to anything. It is not signed. Do not share it, and do
not put real shop accounts in it.

The package brings its own Python and Firefox. It needs no checkout, uv or network. It
needs 64-bit Windows 10 or 11 with Media Feature Pack (only the Windows N editions lack
it), and a PostgreSQL 18 server with a prepared test database.

To see all of this at work without preparing anything, run the rehearsal from a checkout:
`uv run --locked python tests/harness/package_rehearsal.py <new folder> <older ZIP> <newer
ZIP>`. It makes a private database server and a dummy shop, and deletes them afterwards.

## Install

1. Compare the checksum with the `.sha256` file. In PowerShell:

   ```powershell
   Get-FileHash .\<id>-win-amd64.zip -Algorithm SHA256
   ```

2. Extract it into a short folder that is no Git checkout:

   ```powershell
   mkdir C:\TaskBotPilot\versions
   tar -xf .\<id>-win-amd64.zip -C C:\TaskBotPilot\versions
   ```

3. Make it the active version. This also checks every file:

   ```powershell
   C:\TaskBotPilot\versions\<id>\taskbot.cmd activate
   ```

4. Write `C:\TaskBotPilot\config\taskbot.env`:

   ```text
   DB_HOST=127.0.0.1
   DB_PORT=55432
   DB_NAME=taskbot_quota_test_example0
   DB_USER=<the worker's test login>
   DB_PASSWORD=<its password>
   DB_API_USER=<the API's test login>
   DB_PREVIEW_USER=<the read-only test login>
   TASKBOT_API_PORT=18765
   TASKBOT_API_TOKEN=<at least 32 characters>
   TASKBOT_SECRET_KEY=<a new Fernet key>
   ```

   The two ports must differ, and a port is written without a zero in front.

   Put the passwords of `DB_API_USER` and `DB_PREVIEW_USER` in
   `C:\TaskBotPilot\config\pgpass.conf`, one line each:
   `127.0.0.1:55432:taskbot_quota_test_example0:<login>:<password>`

## Use

The first command after extracting takes 10 to 15 seconds longer, because Windows Defender
looks at every new file once.

| Command | What it does |
| --- | --- |
| `C:\TaskBotPilot\taskbot.cmd start` | Checks every file, starts the backend without a window and waits until it is healthy |
| `C:\TaskBotPilot\taskbot.cmd status` | Shows the active and the previous version, and whether the backend is healthy |
| `C:\TaskBotPilot\taskbot.cmd stop` | Finishes the customer that is being sold to, then stops |
| `C:\TaskBotPilot\taskbot.cmd verify` | Compares every file of the active version with its manifest |

`stop --force` cuts a customer short. That sale then needs your review.

Only one command works at a time. A second one is refused and changes nothing, so type it again a moment later. If the
active version cannot run a command any more, `stop` also works from the folder of another version.

## Update and go back

- **Update:** stop, extract the new package beside the old one, then run `activate` from the
  new folder and start.
- **Go back:** stop, run `C:\TaskBotPilot\taskbot.cmd rollback`, then start.
- **If the active version is too damaged to run a command:** run `taskbot.cmd activate`
  from the folder of the older version.

Neither works while the backend runs. A damaged package is refused, and the active version
stays. Going back changes no data: reports, the quota journal and the database stay as they
are. `package.json` lists the database migrations that each version knows. Going back over a
migration needs its own check, which this pilot does not do.

## Remove

Stop first. Delete an old version with `rmdir /s /q <folder>` in Command Prompt. Its
`app\reports` is only a link, and your reports stay. Keep the version before the active one.
Everything else is in `C:\TaskBotPilot`: `config`, `reports`, `profile` (the quota journal
too) and `logs`.

## If it does not start

Read the newest folder in `C:\TaskBotPilot\logs`: `startup.log`, then `backend.log`.

If `stop` says that `last-run.txt` is missing or damaged, it does not guess which run you mean.
Create an empty file named `stop` in that newest folder. TaskBot then stops as usual.
