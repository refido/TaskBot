# Start a Rekap capture from the API and the GUI, 2026-12-24

Branch `feature/rekap-capture-job` from local `forge` `9916cc1`. This is step
[P11 of the parity plan](../plans/2026-12-06-plan-cli-api-gui-parity.md#p11--rekap-capture-trigger-g16)
(G16), with the customer search that the owner asked for in DEC-065
([Parity Q18](../plans/2026-11-26-plan-owner-questions-and-answers.md#parity-q18--rekap-capture-from-the-gui-search-day-range-and-output)).
Decision: DEC-104.

**Not operational.** It is off by default, and it needs migrations 011 and 012, which are not installed
in the owner's database. Everything below ran with synthetic accounts, loopback pages and disposable
databases. The real shop, its accounts, the owner's `.env` and `reports/` were never used.

## What it adds

`scripts/rekap_capture.py` signs in to the shop, reads the report pages of one day and stores how they are
built, without customer data. The owner can now start the same capture for one operator and one day from
the API or the GUI. Only the owner starts one (DEC-051): no schedule, no list, no repeat.

| Part | What it does |
| --- | --- |
| `POST /v1/operators/{operator_id}/rekap-captures` | Queues one capture, after the owner's confirmation with the passphrase |
| `GET /v1/rekap-captures/jobs/{job_id}` | How it ended: a fixed code, counts and the folder's name |
| `TASKBOT_API_REKAP_CAPTURE` | Off by default, for the API and the worker. Off as well without a passphrase |
| [rekap_capture_job.py](../../src/controllers/rekap_capture_job.py) | The request, the worker's handler and the login's own process |
| [rekap_search_channel.py](../../src/controllers/rekap_search_channel.py) | The private way of a searched number to the worker |
| [rekap_capture_files.py](../../src/controllers/rekap_capture_files.py) | The job's private folder, the checked result and the published capture |
| [private_files.py](../../src/controllers/private_files.py), [shop_login_jobs.py](../../src/controllers/shop_login_jobs.py) | Shared with the [session export](2026-12-23-session-export.md) (P10): private folders, the purge, one login at a time |
| **Shop tools** in the GUI | A second card: operator, day, an optional customer number, the job and its folder |

How the owner turns it on and uses it is in the
[API guide](../guides/operator-api-guide.md#capture-rekap-penjualan) and the
[GUI guide](../guides/gui-user-guide.md#shop-tools).

## How a capture runs

1. The API checks the day, the operator and its runs, then the owner's confirmation, and queues one job.
   With a search it first gives the number to the worker (below).
2. The worker takes the job between two groups of runs. After five minutes it is too late.
3. It takes the operator's journal lease, looks for a running run, and checks that the operator, its
   credentials and the shop address are still the confirmed ones.
4. One process makes the capture with the code of the command line: only GET requests after the login,
   only known pages, and the check for leaks before anything is stored. It writes no output and no log.
5. The worker ends whatever is left of that process. Only then it moves the two files to
   `%LOCALAPPDATA%\TaskBot\rekap-capture\<WIB time>`, in the transaction that ends the job.

## How the searched number reaches the worker

Written before the code, because the plan left it open. The API and the worker are two processes, and
the owner may start them separately. DEC-065 allows the number only in the memory of the worker process.

| Question | A named pipe of the worker, the API sends (chosen) | The worker reads it once over loopback | An unnamed pipe made by `taskbot_serve.py` |
| --- | --- | --- | --- |
| Who holds the number while the job waits | The worker | The API, for up to five minutes. That breaks DEC-065 | The worker |
| The API restarts after its answer | No effect | The number is lost | The launcher stops both |
| Who can connect | Only this Windows account. Windows checks it, and refuses other PCs | Every account on this PC, so it needs a shared secret of its own | Nobody else |
| Another program takes the place first | Windows then refuses the worker's pipe, and the API checks who owns the pipe before it sends | It could take the port and get the number | Not possible |
| Traces | None: no address, header or access log | An address and an access log | None |
| API and worker started separately | Works | Works | Does not work |

A worker that listens on loopback itself would hold the number in the right place, but every account on
this PC could still connect to it. That leaves the named pipe.

### The way of one number

1. The API asks the worker's pipe whether it answers. This comes before the passphrase, so a request
   that cannot work costs no try. No worker, or a worker with the switch off: `503`, nothing queued.
2. The owner's confirmation is checked, and the job's row is written with one fact: a search was asked
   for. The number and any digest of it stay out.
3. Before that row is committed, the API sends the job's ID and the number through the pipe. If the
   worker does not confirm it, everything is rolled back. So a job that the worker can see always has its
   number, or lost it afterwards.
4. The worker keeps one number, for five minutes at most: as long as its job may wait. The first number
   of a job stays; nothing replaces it. The listener throws an old number away beside the runs, also while
   it always answers somebody. When it stops or fails, the number goes with it.
5. When the job's turn comes, the worker takes the number out of its memory, whatever happens next. It
   gives it to the login's own process through that process's standard input. Command lines and
   environment variables never have it. Both processes hold it until the capture has ended.
6. A job that wants a search and has no number ends as `search_lost`, before any login. It is never done
   without the search.

### What this means in the hard cases

| Case | Result |
| --- | --- |
| The API restarts while the job waits or runs | The job goes on. The GUI finds it again by its key |
| The API stops between sending and committing | No job. The number in the worker belongs to nothing and is dropped within five minutes |
| The worker restarts while the job waits | `search_lost`, no login |
| The worker stops during the capture | The browser is ended first. The job is `interrupted`, and nobody repeats it |
| The same request comes again | It gets its first job, and sends no number. So a repeated request cannot change the search |
| The same key with another number | Also the first job. TaskBot stores nothing of the number, so it cannot tell. The key with a search and then without one is refused |
| The switch is off in the worker | A new search is refused by the API. A job that waits ends as `capability_disabled` |

### What the browser writes down

The capture types the number into the shop's page, and Firefox keeps its own files in a temporary
profile. The profile goes at the end of the capture, but a crash of the worker leaves it until the next
worker starts. DEC-065 allows the number in memory only. Measured with a page on this PC:

| What Firefox stores | An ordinary Firefox | The capture's Firefox (`private_input`), also from the command line | A capture that the API started |
| --- | --- | --- | --- |
| The typed number: session file, form history, disk cache | In all three | In none | In none |
| The address and the title of a page: history | Stored | Not stored | Not stored |
| The address and the title of a page: session file | About 15 seconds after the start, then every 15 seconds, and when it closes | The same | Never |

**Why the address matters.** TaskBot only types the number into the shop's search field and never opens
an address with it. The shop sends it to its own API as `search`. Whether the page then shows it in its
own address is not known: no capture with a search has run on the real shop yet. The shop does put the
chosen dates there ([after F535](2026-12-05-capture-return-home.md#f535--verified--the-receipt-has-no-back-control)),
and the capture allows any query on the report page, as its tabs change it.

**How the session file is kept away.** This Firefox has no setting that turns it off. Its private mode
does, but it also hides the cookies from Playwright. The check for leaks compares the output with them, so
that guard would get weaker. Firefox writes the file in two places, and always to a new file with a known
name first. Before the job's process gives the number to the page, it puts a folder with that name in both
places of its own profile. Firefox then writes nothing, and goes on. When that is not possible, the number
is never typed and the capture ends as `capture_failed`.

The three browsers stand beside each other in `tests/integration/test_browser_private_input.py`, from
before the first write until the browser is closed. `tests/integration/test_rekap_capture_job.py` runs the
whole job on a shop that shows the number in its address and title: to its end, with a stop, and with a
killed worker while the browser holds the number. No file had it at any look.

**The next capture with a search tells whether the shop does it.** If `capture.json` names `search` in the
`query_keys` of `report_routes`, the shop puts the number into the address. The command line's own capture
then leaves it in the session file of a temporary profile if the PC or the program stops in the middle.

### The worker's private folder

Everything of the browser and the process lies in one folder of the job. Its first file is a marker, on
the disk before anything else, and it is deleted last. A worker deletes what a crash left, also with the
switch off, but only a folder with that marker, or an empty one. A folder of something else that has an
ID as its name stays, and no link is followed.

The process says how the capture went with known words and counts. They are checked before they are
written, and again when the worker reads them: a count above 99,999 is refused (a PIN, a telephone and a
customer number are all longer), and so is a result that contradicts itself or its job, such as a success
that names a leak. Such a job is `capture_failed` and keeps nothing.

### Why the day is always named

The plan allowed `day: null` for "today at the start". The owner confirms a sentence with the day in it
(I2), and a null would let the worker choose another day than the one in that sentence when it starts after
midnight. So the request needs the day, and it must be the confirmed one. Around midnight WIB the confirmed
day stays: a capture that was confirmed for the 24th captures the 24th, also when it starts on the 25th.
The API checks only once, with WIB's today, that the day is not older than 31 days and not in the future.

## The cases from the task

| Case | Result |
| --- | --- |
| **The API restarts** | See [the hard cases](#what-this-means-in-the-hard-cases). A capture that waits or runs goes on, and the number is not in the API |
| **Midnight WIB** | The [confirmed day](#why-the-day-is-always-named) stays, also when the worker starts after midnight |
| **The operator, its credentials or the shop address change after the confirmation** | `operator_changed`, before any login. The worker checks it, and the login's process once more |
| **The answer to the POST is lost** | The GUI does not send it again. **Check what happened** starts nothing and hands over the job that it finds, to the card that asked |
| **The switch goes off while a job is open** | The worker refuses a waiting job as `capability_disabled`. When only the API has it off, the GUI says that it cannot tell what happened and starts no other capture. The worker cleans up all the same |
| **A stop, the time limit or a killed worker** | The operator's lease ends only when no process of the login is left. When that cannot be proven the job fails as `login_not_ended`, and that operator's runs wait |
| **The session export (P10) at the same time** | Only one job that signs in may be open, so the second request is refused. In the GUI each card gets only its own confirmation, answer and job |
| **The typed number in the GUI** | It is masked, has no undo and is never shown again. Another page, Lock and a hidden window wipe it from the field, the dialog and a request that was not sent. The owner then has to type it again. A search never becomes a capture without one |

## Agent A's challenges

| Found in the review | What happens now |
| --- | --- |
| The result of the capture's process was checked only when the worker read it | Checked before it is written too, so nothing unknown reaches a file |
| A count could be as long as a customer number | Above 99,999 it is refused |
| The cleaning deleted any folder that has an ID as its name | Only one with TaskBot's marker, or an empty one |
| A number stayed in the worker while the listener was busy, and after it failed | It goes after five minutes in every case, and with the listener |
| Firefox could write the number down with the page's address or title | [Nothing is written](#what-the-browser-writes-down) in a capture that the API started |

Two more were found while these were fixed: a deletion could follow a junction that replaced the job's
folder, and the cleaning could race the next capture. Both are closed, also for the session export.

## Choices that differ from the plan

- **The day is needed**, see [above](#why-the-day-is-always-named).
- **The codes** `browser_missing`, `capture_failed` and `took_too_long` are those of the session export. The
  plan had `browser_error` and `timeout`. A capture that stopped early is `incomplete` and is stored, as on
  the command line.
- **A queued run of the operator is only a warning**, as for the session export. It starts after the
  capture. A running one refuses the capture.
- **Two edits outside the plan's list.** `PlaywrightSession` has a new option `private_input`, and
  `scripts/rekap_capture.py` uses it. Without the option a browser starts exactly as before, so runs are
  not changed.
- **Captures stay until the owner deletes them**, as those of the command line. They have passed the check for leaks, and the owner still reviews them before sharing.

## What the work found

### F828 · VERIFIED · The browser of a sale run writes typed customer numbers into its profile

An ordinary TaskBot Firefox stores what is typed into a page in its temporary profile: in the session file,
the form history and the disk cache. Measured with a page on this PC (`test_browser_private_input.py`, the
ordinary case). A sale run starts its browser the same way (`PlaywrightSession` without the new option) and
types customer numbers. The profile goes when the browser closes. After a crash or a power cut it can stay in the Windows temporary folder.

Not changed here, because it would change the browser of every sale. The option `private_input` would close
it. That needs the owner's answer
([Parity Q23](../plans/2026-11-26-plan-owner-questions-and-answers.md#parity-q23--nomor-kustomer-di-profil-browser-saat-penjualan)),
the golden master and a supervised run. How many such profiles are on the owner's PC is not known; nobody
looked.

### F829 · VERIFIED · A capture with a search does not open the searched customer

The search is the last step of a capture. It counts the rows that the shop shows and ends
(`Capture.run` and `Capture.search` in `scripts/rekap_capture_browser.py`). The customer detail that it
opens earlier is always the first customer in the list of that day. So a search cannot show how a detail
with more than one page is built, although
[Rekap pilot Q11](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q11--bukti-detail-rekap-lebih-dari-satu-halaman)
counted on it.

- **What the owner can give safely today:** a description in words when such a customer appears. How many
  sales the detail shows, and whether more come by a button, a page number or scrolling. No number, no
  screenshot with a name and no copied address.
- **What that is not enough for:** a reader for the next page. It needs the exact request, which a capture
  can record only after it is changed to open the searched customer. That is a package of its own. Until
  then such a sale stays held, which is safe.

## Limits

- Python cannot overwrite a text in memory. The number passes through the API's memory during the request,
  and stays in the worker's until its text is thrown away.
- A program that already runs as the owner can read the memory of both. It could also send a number for a
  job of its own. The pipe keeps other accounts and other PCs out, not the owner's own programs.
- The tests look at the browser's files again and again, and find the number as plain text. A file that
  codes it in another way would not be found, and neither would what the shop's own page puts into its
  browser storage. Another Firefox could use other files: the tests above fail then, so run them after
  every update of Playwright.
- Windows may write memory to its own page file, and a crash report of Windows holds memory too.
- The channel exists on Windows only. Elsewhere a search is refused.
- No capture with a search has run on the real shop yet, from the command line or from here.
- While a capture runs, no new run starts, for ten minutes at most.
- No terminal command starts such a job (Parity Q21). `scripts/rekap_capture.py` stays the way for the
  terminal.

## Verification

All with disposable databases on this PC, synthetic accounts and loopback pages. Logs stay outside Git.

| Check | Code | Result |
| --- | --- | --- |
| Whole Python suite | `8e06919` | 5,765 tests and 22 subtests, which the first count added up to 5,787. 4 failed, 7 skipped. The four are worker tests with a search: the fake capture of the tests asked for the number before it had a browser profile, which a capture must have since `fbdd20c`. The program was right |
| The whole worker file of the capture, with the corrected fake | `b5ec9b6` | 47 passed. Nothing else uses that part of the fake |
| The 7 skipped tests | `8e06919` | 3 need the archived golden folders and passed in a separate run. 4 need the Windows right to make symlinks |
| Capture with real Firefox through the API, the queue and the worker | `8e06919`, `b5ec9b6` | 5 passed, 3 of them on a shop that shows the number in its address and title |
| What three browsers write down, the capture of the command line, and the session export with real Chromium | `8e06919` | All passed |
| What three browsers write down, again | `b5ec9b6` | Passed three times in a row, two at a time. Before, the ordinary browser's case failed in about half of the runs on a busy PC: Firefox can miss what is typed just after a page changed. The test now types on while it waits. The program did not change. In one session with the whole suite these cases still failed, because of the test. [Fixed later that day](2026-12-24-stable-suite.md#f830--verified--the-private-input-browser-test-failed-in-a-whole-session) (F830) |
| Harness `api_direct`, `api_parity`, `api_db_settlement`, `api_input_settlement` | `8e06919` | All pass |
| Golden master | `8e06919` | 7 pairs, 56 business file comparisons, all equal |
| GUI | `1bf76a4` | 517 passed, format and Clippy clean, 12 synthetic screenshots looked at |
| Faults put in on purpose | `b5ec9b6` | 78 in Python and 59 in the GUI, all caught in the end. The first rounds missed 4 and 7. A repeat, in which every selection of tests also had to pass without a fault, found one more. The tests were made stronger each time |
| Ruff, format, mypy | `b5ec9b6` | Clean |

After `8e06919` only one sentence of the GUI, three test files and documents changed. The default `openapi.json`
is unchanged. The two new routes are in the file for all switches and in the GUI's copy, and each has its
check in the [operation matrix](2026-12-23-api-operation-matrix.md).

Not proven: a capture from the real shop this way, and the page on a real screen.

## Rollback

Set `TASKBOT_API_REKAP_CAPTURE=0` for the API and the worker and restart them. The worker still deletes what
a crash left. An older version, such as `9916cc1`, does not: delete
`%LOCALAPPDATA%\TaskBot\rekap-capture-jobs` by hand before you go back to one. The captures in
`rekap-capture` are yours and stay.
