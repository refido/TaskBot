# Export a shop session from the API and the GUI, 2026-12-23

Finished on 2026-12-24. Branch `feature/session-export-job` from local `forge` `9a5d212`. This is step
[P10 of the parity plan](../plans/2026-12-06-plan-cli-api-gui-parity.md#p10--session-export-g18) (G18).
The owner approved it in DEC-061 and DEC-064
([Parity Q14](../plans/2026-11-26-plan-owner-questions-and-answers.md#parity-q14--owner-passphrase-for-actions-that-sign-in-to-the-shop),
Q17 and Q19). Decision: DEC-103.

**Not operational.** It is off by default, and it needs migrations 011 and 012, which are not installed
in the owner's database. Everything below ran with synthetic accounts, a loopback shop and disposable
databases. The real shop, its accounts, sessions and profiles and the owner's `.env` were never used.

## What it adds

`user_sessions.py` signs in to the shop with a new browser profile and stores the cookies and storage of
that session. The owner can now start the same export for one operator from the API or the GUI. The
exporter and its command line are unchanged.

| Part | What it does |
| --- | --- |
| `POST /v1/operators/{operator_id}/session-exports` | Queues one export, after the owner's confirmation with the passphrase |
| `GET /v1/session-exports/jobs/{job_id}` | How the export ended, as a fixed code |
| `GET /v1/session-exports` | What is still stored: names, the fixed file names and five counts |
| `DELETE /v1/session-exports/{export_name}` | Deletes an export early |
| `TASKBOT_API_SESSION_EXPORT` | Off by default, for the API and the worker. Off as well without a passphrase |
| [session_export_job.py](../../src/controllers/session_export_job.py) | The request, the worker's handler and the login's own process |
| [session_export_files.py](../../src/controllers/session_export_files.py) | The private folders: what is listed, kept and deleted |
| [shop_login_jobs.py](../../src/controllers/shop_login_jobs.py) | Shared with P11: one login at a time, never repeated, never beside another login of the operator |
| **Shop tools** in the GUI | Start an export, see how it ended, open its folder, delete it |

How the owner turns it on and uses it is in the
[API guide](../guides/operator-api-guide.md#export-a-shop-session) and the
[GUI guide](../guides/gui-user-guide.md#shop-tools).

## How an export runs

1. The API checks the operator and its runs, then the owner's confirmation, and queues one job. The job
   keeps a digest of the operator, the time of its credentials and the shop address.
2. The worker takes the job between two groups of runs. After five minutes it is too late.
3. It takes the operator's journal lease first, and only then looks for a running run.
4. It starts one process for the login. That process checks the digest once more, and reads the
   credentials and the shop address from the same database snapshot. It writes no output and no log, and
   answers with an exit code.
5. The worker ends whatever is left of that process, and only then publishes the export, in the
   transaction that ends the job. The operator's older export goes after that.

## Agent A's challenges

Agent A's review of `a38f66b` found two real faults, and that of `d341ba0` one more. A look at the same
places found three. Each was reproduced first, and all are fixed:

| Case | What happened, and what happens now |
| --- | --- |
| **The shop address changes between two reads of the login's process** | It checked one address and signed in at the new one. It now reads everything from one snapshot |
| The same for the credentials | They were read after the check as well. The snapshot covers them |
| **The export is complete, but its browser cannot be ended** | It was published and the job succeeded, while the lease stayed taken. The job now fails as `login_not_ended`, and the export is not listed. The older test had an incomplete export, so it could not see this |
| **The operator's folder becomes a junction** during an export, or after a crash | Cleaning up went through it and deleted files at its target. Every deletion, and every change of the marker, now looks at the whole way first |
| A new worker cannot read which login an earlier one left | It could have made a new login beside the old one. It now makes none until it is restarted |
| **`%LOCALAPPDATA%\TaskBot` itself is a junction** (review of `d341ba0`) | Only the folders below it were looked at, so an export could be made, listed and deleted behind the link. It is now refused, also before `session-exports` exists and with the switch off. The quota journals under the same folder are read as before |

The cases from the task:

| Case | Result |
| --- | --- |
| **The answer to the POST is lost** | The GUI does not send it again. The dialog asks what happened, starts nothing, and hands over the job that it finds |
| **The operator changes after the confirmation** | Refused as `operator_changed` before any login. Tested for a new name, new credentials, another shop address, and an operator that was switched off, deleted, or deleted and made again with the same ID. Each is tested before the worker starts and just before the login |
| **The lease ends before the browser does** | It is given back only when the Windows job object of the login is empty. Tested with a browser that outlives a success, the time limit and a stop. When the end cannot be proven, the export does not count, no other export starts, and only that operator's runs wait |
| **The worker is killed** | Windows ends the login together with it. The next worker marks the job `interrupted` and deletes its folder. It waits when the login still runs |
| **A login after a restart, or with the switch off** | Never. An interrupted job is not taken again, and a queued one is refused or expires |
| **24 hours, and one export per operator** | Deleted at the start, before each export and every five minutes, also with the switch off. A failed export does not cost the older one |
| **Files that are not an export** | Only folders of the exact form with TaskBot's own marker are deleted. A folder of the owner in the same place stays |
| **Links and junctions** | Not followed, at any level from `TaskBot` down. A place that is itself a link is refused |
| **Half-written output** | Not listed. It is deleted when the export fails, or by the next worker |
| **Who can open the files** | This Windows account, the administrators and the system. Checked on the folders and on a file, below a folder that lets everybody in |
| **Details in errors and logs** | Planted cookie values, storage values, request addresses and page titles were looked for in every answer, the job and audit rows, and the output of the worker. None appeared |

## Choices that the plan left open

- **The purge runs every five minutes**, not hourly as planned, so 24 hours stay close to 24 hours.
- **The login is a process of its own.** The browser's temporary files go to the private folder too, and
  variables that make Playwright or the TLS library write secrets are taken away from it.
- **An operator ID must match exactly.** The registry ignores upper and lower case, folders and jobs do not.
- **After a failed or interrupted export the GUI says that TaskBot may have signed in.** After a refused or
  expired one it says that it did not.
- **The page looks at the runs before the dialog opens.** With a running run of that operator it does not
  ask for the passphrase at all.

## What the work found

### F827 · VERIFIED · The GUI suite was red on forge

Since `631d754` the maintenance job has three results for which the GUI had no words: `report_format`,
`sale_time_unreadable` and `archive_unreadable`. One GUI test failed on `forge`, because that change ran
no GUI tests. The owner would have read "a reason that this version does not know". Closed with
`5728f02`, which adds the three texts.

### Found and fixed before the merge

| Fault | Fix |
| --- | --- |
| A worker did not start when the job table could not be read | It says so and goes on selling. An open job only keeps other logins away |
| Any other fault of that look still ended the worker and the sales, such as a receipt that cannot be read. The whole suite showed it | Only a login that still runs makes the worker wait. After any other fault it says so, goes on selling and makes no new export |
| After a stop, two files of the real browser stayed until the next purge, because Windows still held them for a moment | The deletion is repeated for up to five seconds |
| A failure to read the list stayed above a list that was read since | It goes with the next answer |

## For P11

- Put the handler beside the export's: `ShopLogins.operator_alone`, then `ShopLogins.run`. Raise `Refused`
  before the login and `Ended` after it.
- `api_worker.py --login <job_id>` runs only exports. `log_in` must choose by the kind of the job.
- In the GUI, `session_export_take_request` takes any confirmation, and `owner_action_reply` hands every
  job that was found to the export. Both must look at `Work` once a second screen asks.
- `Work::RekapCapture` has one `dead_code` mark left.
- **Shop tools** is the page for the capture too.

## Limits

- An export signs out every other session of that shop account, also a manual sale in a browser. The API
  cannot see a manual sale.
- **The files are as safe as the Windows account.** They are not encrypted, and every program that runs as
  the owner can read them. Such a program could also swap a folder for a link in the moment between a check
  and a deletion. The checks are there for a wrong set-up, not for an attacker who already is the owner.
- TaskBot trusts `%LOCALAPPDATA%` itself, wherever Windows has put it.
- **Nothing is deleted while the worker does not run**, and a file that another program has open stays until
  that program closes it. An export of more than 24 hours can then still be on the disk, but it is not listed.
- Deleting is no guarantee on an SSD.
- The export includes the browser profile, as with `user_sessions.py`.
- The worker does one thing at a time: while it exports, no new run starts, for ten minutes at most.
- An operator ID of close to 64 characters may give paths that are too long for the browser. Then the
  export fails, and says so.
- No terminal command starts such a job. `user_sessions.py` stays the way for the terminal, and it has
  neither the 24 hours nor the private folder.

## Verification

All with disposable databases on this PC, synthetic accounts and a loopback shop. Logs stay outside Git.

| Check | Code | Result |
| --- | --- | --- |
| Whole Python suite | `8b1425d` | 5,605 tests. 13 failed, all in two older files that fake the worker's database; the fault that they showed is in the table above. 7 skipped: 4 need the Windows right to make symlinks, 3 need the archived golden folders and passed in a separate run |
| What the last fix can reach: the worker, its start and stop, recovery, the launcher and the export | `a94c347` | 425 passed, 0 failed, 0 skipped, with the 13 from above |
| Export with real Chromium | `a94c347` | 4 passed |
| Harness `api_direct`, `api_parity`, `api_db_settlement`, `api_input_settlement` | `a94c347` | All pass |
| Golden master | `8b1425d` | 7 pairs, 56 business file comparisons, all equal. The last fix does not touch `main.py` or the sales code |
| GUI | `8b1425d` | 483 passed, format and Clippy clean, 13 synthetic screenshots looked at |
| Faults put in on purpose | up to `8b1425d`; four for the last fix on `a94c347` | 70 in Python and 35 in the GUI, all caught. In the first rounds 9 and 6 were missed, and the tests were made stronger |
| Ruff, format, mypy | `a94c347` | Clean |

The default `openapi.json` is unchanged. The four new routes are in the file for all switches, in the GUI's
copy, and each has its check in the [operation matrix](2026-12-23-api-operation-matrix.md).

Not proven: an export from the real shop, and the page on a real screen.

## Rollback

Set `TASKBOT_API_SESSION_EXPORT=0` for the API and the worker and restart them. The worker still deletes
the exports that are left. An older version, such as `9a5d212`, does not: delete
`%LOCALAPPDATA%\TaskBot\session-exports` by hand before you go back to one.
