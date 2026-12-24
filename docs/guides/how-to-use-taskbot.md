# How to use TaskBot after the restructuring (R0–R10)

- **Who this is for.** The owner, who runs TaskBot and reads its results, and whoever builds the owner's GUI on the read-only API.
- **What changed for you.** Almost nothing in daily use. The command, the `.env` settings, the report files and the database tables are the same as before R0. The code now lives in one folder per service, and a read-only API reads a run's totals. The detailed reference stays in the [README](../../README.md).
- **R10 is done.** On 2026-12-08, at the owner's request, R10 removed the old import paths, the old quota recovery command and unused code. Every command in the table below is unchanged. [R10 activity doc](../activities/2026-12-08-structure-r10-cleanup.md)

## Daily use

1. **Install once.** Run `uv sync --locked`, then `uv run --locked playwright install`, then copy `.env.example` to `.env`. [Install](../../README.md#install)
2. **Configure.** In `.env`, set the shop address, and for each operator `EMAIL_n`, `PIN_n` and its customer number list, in order ([`.env.example`](../../.env.example) shows the keys). Set the database settings if quota sync is used. [Configuration](../../README.md#configuration) · [PostgreSQL](../../README.md#postgresql)
   **Slow internet or a slow shop?** Four `TASKBOT_WAIT_…_SECONDS` lines in `.env.example` make this command wait longer, each with a suggested range. An invalid value is replaced by the default, with a warning in the log. Runs from the API or the GUI use the [Settings page](operator-api-guide.md#wait-times) instead.
3. **Run.** `uv run --locked main.py`. Each operator runs in its own browser. At the end the console prints `RUN SUMMARY` and one line per operator, for example `operator_01: completed=5 skipped=1 failed=0 status=completed_with_errors remaining=0`. [Run](../../README.md#run)
4. **Read the results.** Each run writes a folder `reports/<yyyy>/<mm>/<dd>/<run_id>/`. `run_meta.json` holds the run's status; `operators/<operator_id>/items.jsonl` holds one line per customer. [Reports](../../README.md#reports) · [Find an operator's input, result and quota](../../README.md#find-an-operators-input-result-and-quota)
5. **Read the totals from a program.** Use the API described [below](#the-read-only-api-5w1h) instead of parsing the report files.

To check the database queue against the manual list during a normal run, follow the [DB2 and DB6 operator guide](db2-db6-operator-guide.md).

### The other tools

| Tool | Command | Use it to |
| --- | --- | --- |
| Database set-up and manual sync | `uv run --locked python -m scripts.db_management init`, `… sync-report <path-to-items.jsonl>` | Create the operator tables; load an unmasked report into the database by hand. A sale that the database may already know is held, so it is not counted twice. See [below](#synchronize-a-report-from-the-terminal) |
| Quota recovery | `uv run --locked python -m src.database.quota_delivery.recover_quota <operator> list` (also `drain`, `confirmed <event_id> <receipt_time>`, `no-sale <event_id>`, `sales <customer_number>`, `void-sale <event_id>`) | Inspect and settle quota events that were left open, after checking the shop receipt; [void a delivered sale the shop never made](#void-a-sale-the-shop-never-made) |
| Rekap reconcile (off by default) | `uv run --locked python -m scripts.rekap_reconcile --operator <operator> --run <run_id>` (add `--apply` to settle) | Check a stopped run's held sales against Rekap Penjualan. See [below](#reconcile-a-stopped-run-with-rekap) |
| Session export | `uv run --locked user_sessions.py` | Export the configured operators' browser sessions. The API and the GUI can do it for one operator, in a private folder that is emptied after 24 hours: [session export](operator-api-guide.md#export-a-shop-session) |

### Capture Rekap Penjualan for review

Run this yourself from your main TaskBot folder, as for a daily run. The
capture loads your existing TaskBot configuration, including the normal
dotenv file. Agents run this capture on synthetic loopback pages only.

```powershell
uv run --locked python -m scripts.rekap_capture --operator operator_01
```

The capture also needs `TASKBOT_REKAP_API_ORIGIN`, described under
[the Rekap shadow check](#run-the-rekap-shadow-check). Without a valid value it
refuses before the browser starts.

Add `--date YYYY-MM-DD` to request a single WIB date. The capture verifies the
displayed range after selecting the day twice in the calendar. It selects the
month and year through the calendar headers when needed. The calendar must
show the requested year in its decade view. With the date omitted, the capture
leaves the displayed range in place. Add `--search` to enter a full customer number at the
hidden prompt after the capture reopens Rekap Penjualan from the dashboard. The search
counts the rows that the shop shows. It does not open the customer that it finds.

The API and the GUI can start the same capture after your passphrase:
[Capture Rekap Penjualan](operator-api-guide.md#capture-rekap-penjualan).

The tool uses the existing login, opens Laporan Penjualan and Rekap Penjualan,
and visits both recap tabs. It uses the full accessible name of the report tile
and the recap card's test ID. It opens the first visible customer row only if
the row contains exactly one button. It locates the first history row with a
displayed minute and opens it only if the row has exactly one button. The
receipt that opens has no Back control. The capture leaves it with KEMBALI KE
HALAMAN UTAMA and waits for the dashboard's report tile. With `--search`, it
then opens Laporan Penjualan and Rekap Penjualan again. A route outside
the known dashboard, report, recap and detail routes stops the capture. The
tool checks for the receipt's KEMBALI KE HALAMAN UTAMA button on the known
detail path.

After login the capture blocks every non-GET request to every host and closes
WebSockets. Fetch and XHR schemas include the hostname and the stage that
initiated each request. The dashboard stage starts when the capture enters
the dashboard and switches to read-only, so its initial API calls include
schemas. Login entries contain the stage, host, method,
sanitized path and status. Blocked entries include the host, sanitized path and
stage. The host summary groups the configured shop host, its siblings on the
same registrable domain and the exact host of `TASKBOT_REKAP_API_ORIGIN` under
`shop_domain`. Every other host is third party, including other hosts on the
API's domain.
When expected content is missing after a shop request was blocked,
`possible_blocked_load_dependency` flags it for review. Other blocked non-GET
requests appear in `blocked_third_party`. The terminal's `blocked_non_get` count
includes both groups. Path segments may show approved lowercase API words and
versions such as `v1`. The capture replaces other segments with a shape and
checks remembered names across whitespace, hyphen, underscore and dot variants.

If a selector fails, `failed_selector` identifies the step. On a known
read-only page, `visible_controls` lists approved button and tab names and
test IDs, with a count for entries that were withheld. DOM test IDs may appear verbatim when they
meet the structural word and length rules. An opaque customer suffix appears
only as a shape such as `btnDetail<opaque:96>`.
The capture leaves Catat Penjualan and logout unused. It presses KEMBALI KE
HALAMAN UTAMA only on the receipt's detail route, at the `return_home` stage.

Look under `%LOCALAPPDATA%\TaskBot\rekap-capture\<timestamp>\` for
`capture.json` and `README.txt`. The files contain request and response shapes,
sanitized DOM, and counts and timings. The epoch check compares the displayed
minute and selected date with the decoded timestamps of the IDs seen in the first
customer's history. DOM row counts and the sum of the `N Tabung` chips reflect
the rows rendered during capture. Review both files for private or identifying
information and share only `capture.json` and `README.txt`. Check the published
test IDs and path words as well. Ordinary words can carry identifying information.
Keep the terminal output private because the folder path includes your Windows
profile. A leak check failure reports counts and creates no folder. The
`leak_match` lines give the category, observation source, and structural output path, for example
`network[].host` or `other_hosts.third_party.<host>`. The path uses `[]` for
list entries, `<host>` for hostname keys, and `<key>` for other unrecognized keys.
An aggregate match with no single location uses `<output>`.
For a match traced to an HTTP header, `header=` shows an approved header name
or `<other-header>`. The lines omit observed values. The raw scan excludes
standard structural header values, capture output keys and their component
words. Explicit credential and identifier headers and cookie values are
checked as private at any length. A header identified only by a private name
marker is checked as private from eight characters onward. Shorter values
and other unknown header values go through the raw scan.

On a leak check failure, the console also prints the stage reached, the stop
reason and the page and request counts. The summary line includes
`stopped_reason`. A completed capture normally
prints `none`. An incomplete capture includes a fixed reason such as
`selector_not_found`, `expected_page_not_reached`, `unexpected_route` or
`date_range_not_verified`. An unexpected route is recorded as a sanitized path
in the capture.

When a click check fails, `capture.json` and the console summary include
`click_failure_detail`. The leak refusal line includes it when present.
`not_visible` means the click target failed its visibility check.
`forbidden_name` means the target matched a blocked button name.
`not_allowed` means the control failed the read-only click check.
`click_error` means Playwright reported a click error and the capture stopped.
`click_error_after_route_change` means Playwright reported a click error after
the URL changed to the expected destination. The capture still checks the URL
and waits for the destination marker before advancing. Each of those waits
allows up to 20 seconds. The pre-click visibility timeout is 8 seconds.

### Run the Rekap shadow check

`TASKBOT_REKAP_SHADOW=0` is the default. TaskBot runs as usual and makes no
Rekap Penjualan reads during an operator run.

With `TASKBOT_REKAP_SHADOW=1`, TaskBot reads Rekap Penjualan at the end of
each operator's run using the same login. It writes a private
`rekap-shadow.json` comparison and a `rekap-attempts.jsonl` list of click
times, which has no customer data. The check leaves sales, customer statuses,
quota and the run result untouched. If a Stop or a dashboard failure ends
the run, TaskBot skips the reads and records the reason. From login through the end
of the operator session, the browser blocks service workers and proxies
WebSockets through Playwright. TaskBot ignores the switch while `DEBUG`,
`PWDEBUG` or `TASKBOT_INTERACTION_DEBUG` is on. The capture tool works
independently of this switch.

For the supervised pilot, add these lines to your TaskBot `.env` file and
restart the backend. Run one operator with a small queue. To turn it off,
set the line to `TASKBOT_REKAP_SHADOW=0` and restart the backend again.

```dotenv
TASKBOT_REKAP_SHADOW=1
TASKBOT_REKAP_API_ORIGIN=https://<host of the shop's data API>
```

`TASKBOT_REKAP_API_ORIGIN` is the one origin the shop's pages read their sales
data from. TaskBot reads Rekap data only from that exact origin. Write it as
`https://` and the host, in lowercase, with a port only if it is not 443, and
with no path, slash, query or credentials. Documentation and placeholder names
(`*.example`, `*.invalid`, `*.localhost`, `example.com`, `example.net`,
`example.org`) are refused. Without a valid value the check records
`unsupported_origin` and reads nothing, nothing settles, and the sale itself
runs as usual. Refusals name the setting, never its value. The synthetic
loopback shop used by the tests needs no value.

With the default reports folder, find the file beside the operator's `items.jsonl` at
`reports/<yyyy>/<mm>/<dd>/<run_id>/operators/<operator_id>/rekap-shadow.json`.
Beside it, `rekap-policy.json` keeps whether the check was on for this run and the limits it had.
The run page in the GUI shows it under **Rekap check settings**
([meaning of each state](operator-api-guide.md#the-rekap-check-settings-of-a-run)).

Keep the file private. After the pilot, share the verdict counts, reason codes
and lag values, along with the `pilot_evidence` values listed below. Leave out
customer data, URLs and receipt IDs.
Each checked attempt has a verdict.

- `match` means the check found a Rekap row that matches the attempt.
- `no_match_yet` means the expected row was still missing at the last read.
  A sale may appear later.
- `ambiguous` means the available evidence could not establish a unique
  match. Check the attempt by hand in Rekap.
- `error` means the check could not complete for that attempt. Read its reason code.

`pilot_evidence.stock.fields` compares the integer fields from the dashboard's
products response with locally confirmed sales and with confirmed plus
unconfirmed sales. The browser observes its usual dashboard requests and counts
receipt navigations during the sales flow. It reads each response between
customers and keeps only integer fields below 10,000,000.

After the pilot, print the values to share with this command, from your main
TaskBot folder:

```powershell
uv run --locked python -m scripts.rekap_shadow_evidence
```

It prints the newest run that has a `rekap-shadow.json`. Add
`--day YYYY-MM-DD` for every run started that day, or `--run <run_id>` for one
run. It prints counts, reason codes, failure classes, the
`pilot_evidence` values below and stock changes. Customer data, URLs, IDs and
stock levels never appear. Copy its whole output into your message. A field
that an older run did not record prints as `(not recorded)`.

Without the command, copy these `pilot_evidence` values into your message:

- `observer`, `attempts_observed`, `attempt_counts`, `post_submit_other`,
  `unclassified_attempts` and `observation_complete`.
- `stock.available`, `stock.dropped_snapshots`, `stock.undecodable_snapshots`,
  `stock.snapshots_without_integers` and `stock.omitted_large_fields`.
- For each field name under `stock.fields`: the name, `delta`,
  `matches_confirmed` and `matches_confirmed_and_unconfirmed`.
- `receipts.by_attempt`, `receipt_attempts` and `receipts.matches_confirmed`.

Do not share `stock.snapshots` or the `first`, `last` and per-attempt stock
values. They hold the shop's stock levels and times.

Read the values with these rules:

- `observer` is `disabled_debug` when a debug switch was on. The run then
  has no stock or receipt evidence.
- `attempt_counts.pre_submit_failures` includes skipped customers, such as
  a customer with no quota left. `post_submit_other` counts outcomes after
  submission that were neither confirmed nor unconfirmed, such as a failed
  puzzle.
- If `observation_complete` is `false` or a comparison is `null`, draw no
  conclusion from that run.
- `receipts.by_attempt` counts every receipt page load. One sale can load the
  receipt page twice. `receipt_attempts` counts each attempt once.
- A stock delta of 0 after an unconfirmed sale is weak evidence that the sale
  did not happen. The only dashboard reload after that sale is the session
  recovery right after it, which may come before the shop updates its stock.
  Check the attempt's Rekap verdict as well.

Keep the pilot run short, a handful of customers, so the evidence stays
easy to check.

`visible_after_seconds` measures the time from the shop's sale timestamp to
the first re-read that matched. It is an upper bound on how long the row
took to appear. It is `null` when no re-read established a match, including
when the first read already found it. Each day's `rereads` counts the repeat reads.

- `TASKBOT_REKAP_SECONDS=120` sets the total time limit in seconds.
- `TASKBOT_REKAP_REQUESTS=40` caps data GET requests. Page navigation and static assets count only toward the time limit.
- `TASKBOT_REKAP_INTERVAL_MS=500` sets the minimum time between data GET requests in milliseconds.
- `TASKBOT_REKAP_REREADS=2` sets how many times to re-read when a confirmed sale is still missing.
- `TASKBOT_REKAP_REREAD_SECONDS=30` sets the wait before each re-read in seconds.
- `TASKBOT_REKAP_SKEW=5` adds five seconds to each side of the attempt's matching window by default.
- `TASKBOT_REKAP_WINDOW_SECONDS=300` sets the longest attempt duration eligible for matching, in seconds.

See the [Rekap shadow activity note](../activities/2026-12-05-rekap-shadow.md)
for the pilot details and reason codes.

### Deferred quota journal

`TASKBOT_QUOTA_DEFERRED_EVENTS=0` is the default. An unconfirmed sale stops the
operator in mode 0. Set the exact value `1` for supervised runs with manual
settlement at the end (DEC-077).

In mode 1, TaskBot can hold a first-attempt completion off the receipt route
or a confirmation timeout when it can recover an actionable dashboard in the
same authenticated session. If the shop signed the operator out at such a
sale, or at the click itself, TaskBot stores the hold, waits at least two
minutes, logs in once and goes on with the next customer (DEC-094). It does
this at most once per run and never repeats the sale. It stops for review
instead when the login fails, the shop shows another profile name or another
problem, or you ask it to stop. Other unconfirmed results stop the operator
for review. TaskBot records each hold before continuing. It stops after two
consecutive holds or three total holds per run. A confirmed sale, a definitive
rejection, or a definitive failed puzzle breaks the streak. Duplicates and
technical failures preserve it. The next run starts at zero once all events
have been settled. The run shows `needs_review`, the stop cause, and the
number of events to settle, including any undeferred event that stopped the
run. Use the Recovery link in the API or GUI for the outstanding events.

#### Settle holds after the run

1. Use `uv run --locked python -m src.database.quota_delivery.recover_quota <operator> list`.
2. Check each outstanding attempt in Rekap Penjualan. For a verified sale, run
   the same command with `confirmed <event_id> <receipt_time>` in place of
   `list`. Include the time-zone offset from the verified receipt. TaskBot
   delivers the quota through the ordinary sale path and completes the
   original batch item if there was one. Use `drain` if delivery is pending.
   Exit code `9` means the receipt was delivered and batch settlement is
   still pending. `drain` retries that batch step.
3. When you verify that no sale took place, use `no-sale <event_id>`. The
   customer is eligible for ordinary processing on the next run.
4. Read the result of the requested action before the remaining-event
   guidance. Exit code `3` means another event still needs attention, even
   when the requested action succeeded. Repeat `list` and settle all events
   before starting another run for the operator.

With `TASKBOT_REKAP_SETTLEMENT=1`, `confirmed` and `no-sale` also end the
customer's Rekap hold, for a database-mode run too. If Rekap settlement already
decided that sale differently, the command refuses the answer with exit code 1
and changes nothing: the event stays open and the hold stays as settlement
decided it. Check the sale in Rekap Penjualan; the run's settlement finishes it.
If the command cannot read the settlement, it also exits with 1 and changes
nothing; retry when the database is reachable.

A batch with an unsettled hold cannot be deleted or expire until the hold
is settled. [R1 in the accepted risks register](../plans/2026-12-12-accepted-risks.md#r1--a-held-customer-can-be-queued-again-after-their-batch-is-deleted).

Settle all outstanding holds before turning off mode 1, removing quota
delivery configuration or rolling back TaskBot. Mode-1 holds fence the
operator until settled. Other operators can continue their work.

### Void a sale the shop never made

Use this only after Rekap Penjualan shows that a sale TaskBot recorded as
`completed` never happened. The void reverses that one sale's quota on the
customer's row and records the void. It does not change any file under
`reports/`: the report keeps the run as it happened.

Run it yourself from your main TaskBot folder. Agents never run it against the
real database. Stop TaskBot for that operator first: the command takes the
operator's quota journal lock, like `list`.

The first void creates the table `public.taskbot_quota_voids` in your database.
It holds one row for each void: the event ID, the customer number, the time of
the void, and the columns the void can change (`KUOTA`, `MAX_KUOTA`,
`LAST_TRANSACTION_TIME`, `PREVIOUS_TRANSACTION_TIME`, `STATUS_CODE`,
`STATUS_CODE_DESCRIPTION`) plus `UPDATED_TIME`, before and after. It does not
store the customer's name. The receipt in `public.taskbot_quota_receipts`
stays, so the same sale can never be delivered again. Creating the table
briefly locks the receipts table. If TaskBot is delivering for another
operator at that moment, the first void can stop on a timeout. Nothing is
written then, so run it again.

The command refuses, and changes nothing, unless the sale:

- has a receipt on this operator's table and is a confirmed sale;
- is not voided yet;
- is the customer's most recent sale: `LAST_TRANSACTION_TIME` is the sale's
  time and no other unvoided sale of that customer is at or after it;
- left the row consistent: `KUOTA` is above 0, `UPDATED_TIME` is not before
  the sale, and `PREVIOUS_TRANSACTION_TIME` is empty or before the sale.

To void an older sale, void the later ones first.

The void writes, in one transaction:

| Column | After the void |
| --- | --- |
| `KUOTA` | One less |
| `MAX_KUOTA` | Unchanged if it is above `KUOTA`; otherwise one less |
| `LAST_TRANSACTION_TIME` | The old `PREVIOUS_TRANSACTION_TIME` |
| `PREVIOUS_TRANSACTION_TIME` | The customer's newest other unvoided sale receipt before that time, or empty |
| `STATUS_CODE`, `STATUS_CODE_DESCRIPTION` | `0`, `Sale voided`, if the sale is still the row's latest outcome; otherwise unchanged |
| Every other column, including `UPDATED_TIME` | Unchanged |

Exit codes: 0 voided or listed, 5 journal locked, 7 not confirmed at the
prompt, 8 refused. Any other exit, for example 1 with a traceback after a
database error or timeout, also means nothing was written. Report its last
line. The `sales` list shows only event IDs, sale times and statuses, but the
void preview shows the customer's name. Do not paste the preview into chats,
issues or messages.

#### Procedure for the F694 sale (run `…_c3b6`, operator_02, row 93)

1. Stop TaskBot for operator_02.
2. Open `reports/2026/12/09/<run folder ending in _c3b6>/operators/operator_02/items.csv`.
   Find row 93: the 93rd row below the header line, which is line 94 in a
   plain text editor. Check that its `status` is `completed` and that its
   `finished_at` is about 09:19:31 WIB. Note its customer number and `finished_at`, and
   keep them on your computer.
3. List that customer's delivered sales. PowerShell saves every command you
   type, including the full customer number, in its history file. To see
   where that file is, run `(Get-PSReadLineOption).HistorySavePath`; the
   name differs between the normal console and the VS Code terminal.
   To keep it out, first run this in the same window:

   ```powershell
   Set-PSReadLineOption -HistorySaveStyle SaveNothing
   ```

   Otherwise, delete that line from the file at that path afterwards. Then run:

   ```powershell
   uv run --locked python -m src.database.quota_delivery.recover_quota operator_02 sales <customer-number>
   ```

   Each line is `<event_id> | Sale time: … | Status: … | Voided: …`. Find the
   line whose sale time is the same moment as the `finished_at` from step 2.
   If no line or more than one line matches, stop and report it without the
   customer number.
4. Void it:

   ```powershell
   uv run --locked python -m src.database.quota_delivery.recover_quota operator_02 void-sale <event_id>
   ```

   The command prints every column of the customer row as before and after
   values, with the customer number masked. Expect `KUOTA` one less,
   `LAST_TRANSACTION_TIME` back to the customer's previous sale and the
   status `0` / `Sale voided`. Type `y` to write it; anything else
   changes nothing.
5. Run step 3 again. The line now shows `Voided:` with the time of the void.
   Report the exit codes and whether the preview matched, without customer
   values.

If the command refuses with `is not the customer's most recent sale`, the
customer had a later sale. Do not void that later sale to get there; report
the refusal instead.

### Synchronize a report from the terminal

Use this for a run without the API, or for an older report. For a run that the API or the GUI
started, [Re-sync report](gui-user-guide.md#synchronize-a-runs-report-again) does the same.

```powershell
uv run --locked python -m scripts.db_management sync-report <path-to-items.jsonl>
```

1. Let the operator's run end first, and settle its open sales in **Recovery**.
2. Name the file in its own report folder. The `summary.json` beside it tells which sales were
   corrected later.
3. Begin with the oldest report. A newer status or sale holds the older sales.

| The command prints | Meaning |
| --- | --- |
| `sales_added` | The database had no trace of these sales. Each one added 1 to the quota |
| `unchanged` | The database already knows these rows |
| `held` | TaskBot cannot tell, so it changed nothing. The quota can be too low: compare Rekap Penjualan |
| *Without the monthly history (migration 010)…* | No missing sale was added. Statuses were stored. Install the [three-month rule](three-month-rule.md) first, then repeat the command |
| *Without the summary.json…* | The same, because the file stands alone |
| *A quota journal on this PC cannot be read…* | The same. Check the operators in **Recovery** first |
| *A customer of this report has a sale without a final outcome in another quota journal…* | Only that customer's missing sale was held. Settle it with the operator and the database settings of its run, then repeat the command |
| *Nothing was stored.* and a reason | The whole report was refused. Follow the reason, then repeat the command |

- **You can repeat it safely.** The same report, another of its files or **Re-sync report** never adds
  a sale twice.
- **`--table OPERATOR_1`** replaces the operator of the report, for an old report whose operator has
  another name now. A report whose results are already in another operator's table is refused.
- **`items.csv` and `items_snapshot.json`** work as well.

[What is checked and why](../activities/2026-12-23-sync-report-command.md)

### Reconcile a stopped run with Rekap

You approved the matching limits on December 15 (DEC-088): 5 seconds of clock
difference and 300 seconds per attempt, the defaults. If `.env` sets
`TASKBOT_REKAP_SKEW` or `TASKBOT_REKAP_WINDOW_SECONDS` to other values, this
command refuses with `owner-approved settlement policy` and nothing settles.
Settlement decides only sold or hold, never not sold. Keep
`TASKBOT_REKAP_RECOVERY=0` and `TASKBOT_REKAP_SETTLEMENT=0`, the defaults,
until you have backed up the database and applied migration
`007-rekap-settlement.sql`.

After that, every run started from the GUI or API can also settle its own
held sales after its last customer: a batch run, a run in input mode and
a run in database mode (DEC-091). That needs `TASKBOT_REKAP_SHADOW=1`,
`TASKBOT_REKAP_SETTLEMENT=1`, `TASKBOT_QUOTA_DEFERRED_EVENTS=1` and
`TASKBOT_REKAP_API_ORIGIN`.

While `TASKBOT_REKAP_SETTLEMENT=1`:

- A customer whose earlier sale is still being settled is not sold to
  automatically. A database-mode run leaves such customers out of its
  selection and takes the next free ones instead. Every run asks again
  before each customer and once more just before each sale, in every
  attempt. A customer held, or sold by another run, after its lookup is
  not submitted: TaskBot returns to the dashboard and goes on with the
  next customer. A customer sold anywhere after the run started is left
  out the same way and stays in the queue for later days. The worker log
  marks each customer left out (`rekap_hold_skipped`), never its number.
- If TaskBot cannot read the holds or another operator's quota journal, the
  run stops before that customer's sale and the log shows
  `rekap_fence_failed`. Check the database and Recovery, then start the run
  again. For a journal, see
  [a journal that TaskBot cannot verify](operator-api-guide.md#a-journal-that-taskbot-cannot-verify).
- Recovery that needs no login runs beside the sales of other operators.
  See [what the worker finishes by itself](operator-api-guide.md#what-the-worker-finishes-by-itself).
- With the switch on, the worker refuses a run of any source other than
  batch or database queue before login.
- A database-mode customer whose sale was settled as sold is offered again
  under the queue's usual rules, for example next month. A batch still
  never takes that customer again.
- The queue preview in the GUI and API does not mark held customers. The
  run leaves them out.
- The CLI (`main.py`) refuses to start and sells nothing, because it can
  neither check nor record holds. Start sales from the GUI or API.

Turning the switch off removes these checks, so settle every held sale
before you turn it off. Use the command below when the run was stopped,
or lost its login or dashboard.

After a run stopped with held sales, the command logs in to the shop once
in a new browser and reads Rekap Penjualan. It never opens the sales page
and never submits a sale. It needs these settings:

- `TASKBOT_REKAP_RECOVERY=1` and `TASKBOT_QUOTA_DEFERRED_EVENTS=1`.
- `TASKBOT_REKAP_API_ORIGIN`, the exact HTTPS origin of the shop's data API.
  Without it the command refuses before login.
- `DEBUG`, `PWDEBUG` and `TASKBOT_INTERACTION_DEBUG` off.
- A run started from the GUI or API, in batch, input or database mode.
  Other runs are refused; settle those with `recover_quota`.
- A run made with `TASKBOT_REKAP_SHADOW=1`. Other held sales stay held,
  because TaskBot has no record of the moment before the click.
- `--operator` and `--run` with the run ID, the folder name under
  `reports/<yyyy>/<mm>/<dd>/`. Use `--event <event_id>` to limit it to
  some held events.
- A quota journal in the deferred format. If the operator has no journal,
  or only the old format, the command refuses with exit code 2 and
  changes nothing. It never converts the old format. Running TaskBot once
  with `TASKBOT_QUOTA_DEFERRED_EVENTS=1` converts it.

Without `--apply` it is a dry run. It prints one line per event with its
verdict (`sold`, `not_sold`, `unverified_hold` or `audit_hold`) and a
reason code, then the totals. It writes no file and changes nothing. With `--apply` and `TASKBOT_REKAP_SETTLEMENT=1` it
settles the sold events. A not-sold verdict would also need
`TASKBOT_REKAP_NO_SALE=1` and an approved no-sale rule. No such rule is
approved (DEC-088), so keep `TASKBOT_REKAP_NO_SALE=0`. Every other event
stays held, and the operator stays blocked until it is settled.

The command refuses, with exit code 5, while TaskBot or another recovery
command uses that operator. It checks everything else before it logs in.
If the login is lost, the shop slows it down, its time or request limit
runs out, or you press Ctrl+C, it settles nothing new and leaves every
event held. Run it again later. A rerun finishes sold and not-sold settlements
that were already decided without reading the shop again. Held events
are read again, so a rerun can settle them. The run keeps its
original stop reason, such as your Stop.

| Exit code | Meaning |
| --- | --- |
| 0 | No held event is left in the selection. |
| 2 | A setting or check failed. Nothing was read or changed. |
| 3 | Some events are still held. The reason codes say why. |
| 5 | TaskBot or another recovery command is using this operator. |
| 130 | Interrupted. Events stay held. |

### Customer statuses and the queue

Since December 16 (DEC-089, DEC-090) one table,
[`status_rules.py`](../../src/shared/status_rules.py), gives every customer
status its stored description and its queue rule. The queue preview, the
database queue and the settlement re-queue follow it:

| Stored description (*summary* rows paraphrase the [exact text](../../src/shared/status_rules.py#L39)) | Queue |
| --- | --- |
| `Unusual transaction at another base` | Never again, also after a not-sold settlement. |
| Customer number mismatch (*summary*, new label for the number mismatch) | Never again. |
| `Transaction skipped` (older rows only) | Never again, as before. |
| Customer number parsing failed (*summary*) | Held for your check. The preview says it needs an owner check. |
| `Unknown skip, needs owner check` (a skip TaskBot has no rule for) | Held for your check, with that reason. |
| Customer number parsing failed, released after owner check (*summary*) | Offered again by the usual rules. |

Everything else keeps its rule: the other blocked statuses never come
back, `Max kuota reached` waits until next month, and every other result
waits until the next day. The rules apply at once to rows already stored,
after you restart the backend from `forge`. Nothing in the database is
rewritten.

A skip TaskBot does not know keeps its original text in the `PROBLEM`
column, so you can see what the shop said and decide its rule once. The
queue compares descriptions without surrounding spaces, and so do the
settlement re-queue and the release step below.

When a run had an item without its own rule, the end-of-run console
summary prints `Statuses without their own rule: …`, and the run writes
`operators/<operator_id>/status_fallbacks.json` with the counts per kind
and per status, never customer numbers. The kinds:

- `unknown_skip`: a skip TaskBot has no rule for, stored as
  `Unknown skip, needs owner check`.
- `error_text`: a result that contains `error` but is not `error`. Like
  `error`, it is code 500: it leaves a customer's existing row unchanged,
  and only a customer without a row gets a new `Transaction error` row.
- `unknown_status`: anything else, code 520, stored as
  `Unknown transaction status`. It replaces an existing row, also a
  blocked one.

Runs without them write the same files as before.

#### Release a customer held after a failed customer number check

A failed customer number check means TaskBot could not validate the number:
it is not 16 digits, its province, regency or district code is missing from
the [region mapping file](../../nik_region_mapping.json), or its birth-date
part is invalid. Correcting
the mapping file alone releases nobody, because the stored status stays.
After you checked the customers and corrected the file, run:

```powershell
uv run python -m src.database.operator_quota_store.nik_parsing_release
```

This dry run changes nothing. It reads the held rows of every operator
table, parses each number again with the mapping file as it is on disk
now, and prints how many parse now, how many still fail and on which
part, and a review token. Add `--show` to list each number and its result
in your terminal. The numbers are masked unless `MASK` is explicitly off
(`false`, `0`, `off` or `no`) in your configuration; a number that is not
16 digits is always masked. To release them:

```powershell
uv run python -m src.database.operator_quota_store.nik_parsing_release --apply <token>
```

`--apply` releases every held customer that parses now, in every operator
table: exactly the set the dry run counted. There is no partial
selection, so check every number in the dry run (`--show`) first. It releases only if the held rows and
their results are still exactly those of your dry run. If a run, another release or a new mapping changed
anything, it refuses with exit code 2, releases nothing, and asks you to
run the dry run again. A released row keeps its code, quota, times,
problem text and conflict flag; only its description changes. A number
that still fails stays held. A run that is writing a newer result for the
same customer waits a moment and then replaces the row as usual.

| Exit code | Meaning |
| --- | --- |
| 0 | Dry run shown, or the release committed. |
| 1 | The database could not be read or written. Nothing was released. |
| 2 | The mapping file or the database settings cannot be read, or the held rows changed since the dry run. Nothing was released. |
| 4 | The database did not confirm the release, so it may or may not be saved. Do not repeat `--apply`; run the dry run and check which customers are still held. |

#### Count the statuses before and after

Before the first run on the new rules, after your backup, count each
description once, and again after the first run. Share only the totals.
The query only reads:

```sql
SELECT 'OPERATOR_1' AS operator_table, "STATUS_CODE_DESCRIPTION", COUNT(*)
FROM public."OPERATOR_1" GROUP BY "STATUS_CODE_DESCRIPTION"
UNION ALL
SELECT 'OPERATOR_2', "STATUS_CODE_DESCRIPTION", COUNT(*)
FROM public."OPERATOR_2" GROUP BY "STATUS_CODE_DESCRIPTION"
ORDER BY 1, 2;
```

Rollback is reverting the commit and restarting the backend. Stored
descriptions stay valid either way. Only rows released with the command
above, or written with the new customer number mismatch description or
`Unknown skip, needs owner check` after the change, carry new text. The
old code has no rule for them and offers them again from the next day, so
check those rows before rolling back.

## Where things live now

Each service has its own folder under `src/`. [Where to look in today's code](where-to-look.md) has a link for every important function.

| Folder | Service | What it does |
| --- | --- | --- |
| `main.py` | command line | Reads the settings, runs one runner per operator, prints the run summary and writes `run_meta.json` |
| `src/business_workflow/` | business workflow | The customer loop, the prechecks, the session recovery and the pacing |
| `src/web_automation/` | web page automation | The browser session, one module per shop page and pop-up, the page diagnostics |
| `src/puzzle_solving/` | puzzle solving | Finding the puzzle position and dragging the slider |
| `src/reporting/` | reporting | Writing the report files, the summaries and analytics |
| `src/database/` | database | The operator tables, the quota rules and the report-to-database sync |
| `src/api/` | API (read-only) | `read_run_totals`, for the owner's GUI |
| `src/shared/` | shared | Settings, logging, privacy masking, run context, the customer-number parser |

The old import paths that pointed to these folders were removed in R10. Import from the folders above.

## The read-only API (5W1H)

### Who

- **Who may call it:** only the owner's GUI, on the machine that runs TaskBot (Structure Q7). The API is not public and is not for anyone else.
- **Who may see the result:** the owner. The result holds operator labels such as `operator_01` and counts, never customer numbers, names, emails or PINs.
- **Who maintains it:** the developer of TaskBot. The contract test `tests/contract/test_api_run_totals.py` must keep passing.

### What

- **One operation:** `read_run_totals(run_id, *, reports_root=None)` returns a `RunTotals` for one run. [Source](../../src/api/run_totals.py#L84)
- **Run fields:** `run_id`, `status` (`running`, `completed`, `completed_with_errors`, `failed`), `started_at`, `ended_at`, `finished`, and the sums `completed`, `skipped` and `failed`.
- **Per operator** (`operators`, in the configured order): `operator_id`, `status`, `completed`, `skipped`, `failed`, `requested`, `processed`, `remaining`, `results_found`.
- **The same numbers as the console.** `skipped` adds every kind of skip; `failed` adds errors and unsolved puzzles. The numbers match the console's `RUN SUMMARY` line for the same run.
- **What it is not:** no server, no web address, no new dependency. It cannot start, stop or recover a sale, and it writes nothing: no file, no database row, no log line.

### Where

- **The code:** `src/api/`; import it as `from src.api import read_run_totals`.
- **The data it reads:** the run's folder `reports/<yyyy>/<mm>/<dd>/<run_id>/`, namely `run_meta.json` and each `operators/<operator_id>/summary.json`. By default it uses the project's `reports` folder, the one TaskBot writes to. Pass `reports_root=` for another folder, such as a copy.
- **Where the run id comes from:** the run folder's name, the `run_id` field of `run_meta.json`, or the `run_id=` in each console and `application.log` line. It looks like `20261127_090000_beef`.

### When

- **After a run:** call it once the console has printed `RUN SUMMARY`, or when `status` is no longer `running`.
- **During a run:** it can be called at any time and returns `finished=False` with the counts written so far. This is also what a run that was stopped before its last write looks like.
- **Not for** per-customer progress (read `items.jsonl`) or the next-customer preview (Database Q13). The operator HTTP API provides the queue preview and daily list. [Customer views](operator-api-guide.md#preview-the-queue-and-list-daily-updates)

### Why

- **One safe way to read results.** The GUI gets typed totals instead of parsing report files, which hold customer numbers.
- **Privacy by design.** Only the approved fields leave the API (Structure Q36); a test checks that no customer number appears in the response.
- **A stable boundary.** The report files may change their layout; the API keeps its fields, and its contract test shows when something breaks.

### How

Call it from Python in the project folder, with the project's environment:

```python
from dataclasses import asdict
import json

from src.api import RunNotFoundError, RunNotReadableError, read_run_totals

try:
    totals = read_run_totals("20261127_090000_beef")
except RunNotFoundError:
    ...  # no run with this id in the reports folder
except RunNotReadableError:
    ...  # run_meta.json is damaged or belongs to another run
except ValueError:
    ...  # not a run id of the form YYYYMMDD_HHMMSS_xxxx (also a typo or a path)

if not totals.finished:
    ...  # still running, or stopped before its last write: the counts may grow
for operator in totals.operators:
    if not operator.results_found:
        ...  # this operator wrote no results; its counts are 0 and its status is None
print(json.dumps(asdict(totals), indent=2))
```

Catch `RunNotReadableError` before `ValueError`, as above: it is a kind of `ValueError`.

To try it from PowerShell, with the id of one of your runs:

```powershell
uv run --locked python -c "from src.api import read_run_totals; print(read_run_totals('20261127_090000_beef'))"
```

Example result as JSON (dummy values):

```json
{
  "run_id": "20261127_090000_beef",
  "status": "completed_with_errors",
  "started_at": "2026-11-27T09:00:00+07:00",
  "ended_at": "2026-11-27T09:30:00+07:00",
  "finished": true,
  "completed": 3,
  "skipped": 3,
  "failed": 3,
  "operators": [
    {
      "operator_id": "operator_01",
      "status": "completed_with_errors",
      "completed": 3,
      "skipped": 3,
      "failed": 3,
      "requested": 9,
      "processed": 7,
      "remaining": 2,
      "results_found": true
    }
  ]
}
```

| Situation | What you get |
| --- | --- |
| Finished run | `finished=True`, final counts |
| Run still running, or stopped early | `finished=False`, `ended_at=None`, the counts written so far |
| Operator without any results | `results_found=False`, zero counts, `status`, `requested`, `processed` and `remaining` are `None` |
| Unknown run id | `RunNotFoundError` |
| Malformed run id, for example `../x` | `ValueError`, before any file is touched |
| Damaged or foreign `run_meta.json` | `RunNotReadableError` |

## For maintainers

- **Checks.** Run `uv run --locked ruff format --check .`, `uv run --locked ruff check .`, `uv run --locked mypy .` and `uv run --locked pytest` in a test checkout without the real dotenv file. [Development](../../README.md#development)
- **Before changing behavior.** Run the golden master on the dummy shop and compare the logs; record the evidence in `docs/activities/`. Owner decisions are in [Owner questions and answers](../plans/2026-11-26-plan-owner-questions-and-answers.md).
- **Known follow-ups.**
  - The split of the single-customer step is done and waits for owner review. [Activity doc](../activities/2026-11-27-split-process-single-nik.md)
  - Let the console summary use `read_run_totals`, so the counting rule lives in one place.
