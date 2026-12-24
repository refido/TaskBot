# TaskBot desktop user guide

TaskBot GUI connects to a TaskBot API on the same Windows PC. The Dashboard,
Operators, Batches, Runs, Queue preview, Daily list and Settings pages show API
data. Settings, operator changes and batch intake have been rehearsed with
synthetic data against an isolated API. The owner approved confirmed live
run queueing and queued cancellation from the GUI on December 4. [GUI plan](../plans/2026-11-29-plan-gui.md)

## Install, remove or roll back

1. Extract the approved portable ZIP to a folder where you can keep each
   version separately. Keep the previous approved ZIP for rollback.
2. Check the executable's SHA-256 against `manifest.json`, then run
   `taskbot-gui.exe`. The manifest also identifies the source revision.
3. To remove the program, **Lock**, quit TaskBot and remove its extracted
   folder. If you saved a token, choose **Forget token** before quitting.
   To remove desktop preferences too, remove
   `%APPDATA%\TaskBot GUI\preferences.json`.
4. To roll back, quit the current version, extract the previous approved ZIP
   to a separate folder and run its executable. Recheck the API origin and
   current data before proceeding. Replacing the desktop executable leaves the
   API's batch and settings records in place. The two versions share desktop
   preferences and saved tokens for the same Windows user and origin.

The ZIP is unsigned. Signing and MSIX remain open. The **Help** buttons open
local documentation when the corresponding files are available in a TaskBot
checkout. **API documentation** and **API schema** open the running backend's
`/v1/docs` and `/v1/openapi.json` in the browser when `TASKBOT_API_DOCS` is
on. [Portable README](../../gui/package/PORTABLE-README.md)

## Connect and unlock

1. Start the backend from the **Backend** panel or use the operator guide to
   start it separately. The GUI accepts
   loopback origins, for example `http://127.0.0.1:8765`. Enter the origin
   without a trailing slash, then click **Use origin** if you changed it.
2. Enter the API token and click **Unlock**. Confirm that the Dashboard shows
   the API and database as healthy.
3. Select **Remember on this PC** before unlocking if you want Windows
   Credential Manager to save the token after a successful API read. Use
   **Use saved token** on the next visit. **Forget token** removes the
   credential for the current origin. A rejected saved token can be forgotten
   and replaced.
4. Click **Lock** when you leave the workstation. Lock, a rejected token and
   changes to the API origin clear the current session data.

The desktop preferences store the origin, theme and last page. The Windows
credential is scoped to the current user and exact origin.
[Operator API setup](operator-api-guide.md)

The sidebar and keyboard order are **Dashboard**, **Operators**, **Batches**,
**Runs**, **Queue preview**, **Daily list**, **Customer search**, **Recovery**,
**Deduplicate**, **Settings**, **Shop tools**, **Help**, and **Setup**, under the headings
**Operations**, **Customer data** and **Administration**. **Setup** is a
read-only first-run checklist that opens the screen for each step; see
[GUI first run](gui-first-run.md).

Use the three-line button beside the TaskBot logo to switch between page
names and icons. Hover over an icon to see its name. Narrow windows default
to icons until you choose a layout for the session.

### Common controls

- **A disabled button has its reason beside or just below it**, with the step
  that makes it available again, for example refreshing stale data.
- **Grey bars** with a text such as **Loading…** stand where data will appear.
  They show only until the first answer and are not data themselves. If the
  read fails, the page says so instead.
- **A round `?` button** explains the words used on that page, such as DB2,
  Recovery, run statuses and item states. Open it with the mouse or with Enter,
  and close it with Esc.
- **Sort this page** below a table, or a click on a column title, sorts only
  the rows already loaded. Other pages keep the server's order, and **Original
  order** restores it. Queue preview and DB2 preview cannot be sorted because
  their order is the order of work. Customer numbers cannot be sorted. A small
  arrow marks the titles that sort.
- **Drag the edge of a column title** to change its width. Double-click the
  edge to restore it.
- **In a small window**, Batches and Runs show the button of a row before the
  later columns. Scroll the table sideways to see those, or open the row.
- **Next page** on Batches, batch items and Runs works only when there is
  another row to show.
- **Unavailable** in a customer number column means the record has no full
  16-digit number. **Masked by the API** means the backend sent a masked number.
  Neither Reveal nor privacy mode can change that.
- **Privacy mode off** in the header means that pages can show full customer
  numbers. **Hide numbers** beside it hides them at once.
  [Privacy mode](#show-customer-numbers-on-every-page)

## Start and stop the backend

Open **Backend** and check **TaskBot folder**. A GUI built inside the TaskBot
checkout finds the folder containing `taskbot_serve.py`. For a portable
executable, paste the absolute path of the updated TaskBot checkout. The GUI
saves it in `%LOCALAPPDATA%\TaskBot\gui\backend-folder`.

Install uv, the locked Python environment and the Playwright browsers in
advance. **Start backend** starts the API and worker with that checkout's
configuration. When health responds, unlock using the usual token. The
backend panel checks the configured loopback address automatically. If an API
is already available, unlock normally and use it. Do not start a second worker.
A busy port with an unavailable health check does not prove TaskBot is running.
The existing startup guard also checks port 8765.
**Backend log** shows the recent output and exit details. Logs rotate under
`%LOCALAPPDATA%\TaskBot\gui\backend-logs\`.

**Stop backend** controls the instance started by this window. A second
window can use **Stop existing backend…** after unlock when the updated
`taskbot_serve.py` launcher and API identify the same local control directory.
Read the activity check, then choose **Confirm stop of existing backend**.
Closing an attached window leaves that launcher running. Older sessions and
separately started API servers can be monitored but must be stopped from
their original launcher. No restart is needed just to inspect a run.

For a backend started by this GUI, confirm
the warning separately if work is queued or running, or if the GUI cannot
verify its status. The API stops serving and the worker stops claiming new
runs. Each running operator finishes its current customer, including the
outcome and report, before stopping. A run cut short this way shows
**Completed with errors** and **Stopped by owner**. The remaining customers
can be processed in a new run. Queued runs wait for the next backend start.

Wait up to three minutes for the current customer to finish. With an updated
Windows launcher and a private process group, **Force stop…** then **Confirm
force stop** asks the launcher to end its group. This can interrupt a sale.
If the group is unavailable, use the original launcher. Legacy launchers
started by this window can still be forcibly stopped automatically at timeout.
A force request alone does not prove that the worker exited. Check the
original launcher before restarting. On worker restart, interrupted runs
move to **Needs review**.
Check their receipts in **Rekap Penjualan** before attempting the work again.
[Receipt-check procedure](how-to-use-taskbot.md)

Only the launcher confirms the end. **Exited** means the launcher checked that
every process it started has ended; **Forced stop** after the exit code means
it had to end some of them. **Exited · shutdown not verified** means the
launcher ended without that check, for example after an error. The window then
stays open even if you asked it to close after the stop. Read **Backend log**,
then check **Needs review** and **Rekap Penjualan** before starting again. If
the stop request itself cannot be written, the panel names the cause and the
backend keeps running, so you can try again.

When closing the GUI with queued or running work or unknown run state,
choose **Close GUI, keep backend running**. With an idle backend, the GUI
also offers to stop it. [Operator API setup](operator-api-guide.md)

After the window that started the backend has closed, nobody is left to
confirm a force stop. A later stop, asked from another window or caused by
a backend program ending, then gives the current customer up to 170 seconds. The
launcher ends what is left itself, within three minutes in total, and that
run moves to **Needs review** as after a force stop.

## Dashboard

**Needs attention** comes first: operators whose latest run failed
or needs a review, with what to do next. **Active now** follows with
the progress of each running or queued run. Choose **Watch** to open one.
**Progress unknown** means no outcome could be read yet. It does not mean zero.
Both lists use each operator's latest run only, so open **Runs** for older ones.
Held sales, service health and the totals come below, and every other operator is
under **Other operators**. **Recent finished runs** links to the last ten
distinct finished runs in the loaded history. Use **View all runs** for
other run IDs. Running and queued details place **Summary** first, beside
the report on wide windows and above it on smaller windows. The
last API check and the operator snapshot time are separate. A successful
check can return the same snapshot. Pending work may have no snapshot yet.

Check **Service health**, **Open batches** and the latest run for each
operator. The **API runs ended today** totals use WIB and include failed and
cancelled runs. **Partial** means report totals or complete history were
unavailable. Use the Runs page to inspect the individual records.

Each bar counts API runs by the hour they ended today in WIB. Hover for
the count. The batch meters show the share processed across loaded batches
and for each batch. The numbers above each meter show pending work.

The worker line reads `GET /v1/worker`. **Worker supervisor running** means a
worker process holds its database lock, followed by idle, runs waiting or
processing, and the running and queued counts. A held lock shows a live process,
not that runs will finish. **Worker supervisor not running** is a warning when
runs are queued, and a failure when runs are still marked running: they go to
review when the worker starts. **Worker status unknown** means the backend is
older and has no worker reading; check recent run activity instead. Open
**Runs** to inspect, queue or cancel work.

**Today's run evidence** sums the API runs submitted today in WIB, per
operator: runs, completed, errors, skipped, out of stock and customers left.
**Partial** means there were more runs than were read. **Copy evidence** copies
the same counts and cause codes as text, without customer numbers, for sharing.
[Operator API guide](operator-api-guide.md#why-a-run-ended-the-worker-and-the-daily-evidence)

## Operators and credentials

Choose an operator to see its active state, legacy table and whether
credentials are configured. The registry offers **Create operator** and the
detail page offers **Edit operator**, **Set credentials** and **Delete
operator** when writes are available. Review changes before confirming.
Operators with existing records may be deactivated instead of deleted. Read
the result, then verify the current registry entry.

Open **Set credentials** to enter the replacement email and PIN. The PIN field
is obscured. After a timeout, refresh the operator and reconcile before
submitting any replacement. The screen displays whether credentials exist.
[Operator API guide](operator-api-guide.md)

## Batches and intake

On **Batches**, filter by status and open a batch to see the item states and
skip reasons. Finished and expired batches can retain counts after item
details are removed. An all-skipped intake can finish immediately.

1. Open **Paste measurement** and select an active operator. Review that
   operator's open batches and confirm you have checked them.
2. Paste comma-separated customer numbers. The preview masks digits and keeps
   separators and lengths, unless [privacy mode](#show-customer-numbers-on-every-page)
   is off. Review the entry, character and JSON byte counts.
   Correct any positions flagged by the API before submitting.
3. Click **Review batch submission**, then **Submit batch** once. The result tells you when the API
   created a new batch or replayed the result of the same request. Use **Open
   batch detail** to inspect the counts and skip reasons.

After a timeout or lost connection, the original request may have succeeded.
Use **Check / resubmit same request** after the view refreshes, if you still
intend the exact same intake. It uses the original operator, bytes and key.
After Lock or restart, review the operator's existing open batches before
starting again. When a completed intake is ambiguous, reconcile with API
records before submitting another batch.
If a save was in progress when you locked, the next unlock reminds you to
check the result before retrying.

Delete a batch only after checking it is the one you intend to remove and
confirming the separate prompt. If a run claimed it, the conflicting delete
refreshes the record so you can check current state.
[Batch and replay behavior](operator-api-guide.md)

## Runs and reports

The API list shows submission, start and end times in WIB. A dash means
the timestamp is unavailable. In narrower panes, hover over a time to see
the year or over a shortened run ID to see the full ID. Select the ID to
open the run. The report rows and the summary have separate scrolling
areas. Expand a section such as **Performance** to inspect its metrics.

### Queue or cancel a run

For an existing batch, open **Batches** and choose **Run batch…** in the row
or select its ID and choose **Run batch…** in the details. This shortcut is available for open batches with pending
items. It checks the active operator and batch again, then opens **Runs**
with both selected. Set the item cap if needed and continue at step 3.
Opening the form does not submit a run. If a previous submission is
unresolved, check **Runs** first.

To run several operators at the same time, tick one batch per operator in
**Batches** and choose **Run ticked batches…**. The form opens in
**Multi-operator** with every ticked batch selected. The runs are queued
together, and the worker runs them in parallel up to the account limit in
**Settings**. Runs that you start one by one can wait for each other instead.
If one batch cannot run, for example because its operator already has a queued
or running run, nothing is queued and the message names that operator. Once
the runs have started, a failed run does not stop the other operators.

The run list shows an **Action** column only when the current page has
queued runs. A dash means the run cannot be cancelled.

1. Open **Runs** and choose **Start a run** beside the page title. Multi-operator mode starts with all
   active operators selected and follows the backend's database-queue
   setting. An explicit selection requires every selected operator to be
   eligible. Choose **Let the API select across all registered operators**
   to allow the API to skip ineligible operators.
2. Set the item cap or leave it blank for all eligible items. In database
   mode, choose the area and **First processing day** if applicable. For
   outside selection, supply confirmed inside and outside sales for the
   current WIB month and whether outside selection is closed. In input
   mode, select operators with existing open batches or paste inline
   comma-separated customer numbers. For specific batches, choose **Batch** and
   pick one batch for each selected operator. It works for one or several
   operators and with the database queue on or off. **Draft** beside or below the
   form repeats your choices. It is not checked yet and starts nothing.
3. Click **Review live run**. The review shows the shop, the time of the check,
   the settings and one card per operator with its batch. **At the same time**
   shows how many operators can run in parallel. Operators to check first are marked.
   **Waits for your decision** means that run stays queued until you settle the
   operator's open sales. **Open Recovery for** that operator closes the review and
   shows them. **TaskBot records … first** needs nothing from you. The other
   operators start without waiting.
   If the recovery inventory is incomplete, a count of zero does not mean there
   is nothing to check. The worker rereads the destination
   when preparing the run. Check outstanding sale receipts in Rekap
   Penjualan before starting related work. The keyboard starts on **Dismiss**.
   **Dismiss**, Esc and closing the review send nothing. Click **Start live run**
   when ready to make sales.
4. Review the returned runs and skip reasons. Runs filters to the returned
   IDs. After a timeout or lost reply, check Runs before using **Replay
   exact request**. It reuses the original body and key. Once the GUI
   offers replay, it remains available after Lock and Unlock on the same
   API origin. After an app restart, reconcile in Runs before starting a
   new request.
5. Select **Cancel…** beside a queued run and confirm. If the worker has
   already claimed it, the GUI refreshes the run's status.

### Inspect run status and reports

Filter by run status or operator ID, then open a run. Inspect its execution
and persistence status, timestamps and **Claim-time** settings version.
**Queued** is waiting for a claim. **Running** has been claimed. **Completed**
finished successfully. **Completed with errors** includes item failures.
**Failed** ended in a run-level failure. **Cancelled** ended through
cancellation. **Needs review** means follow the linked Rekap Penjualan
procedure before attempting another sale.

**Summary** shows the latest processed counts, rates, and the snapshot time. It updates
every three seconds while the running run is open and the window is visible. On the
final state it tries up to three times, stopping on the first successful read or
confirmation that the snapshot is unchanged. **Summary is not ready yet** means the
server has no readable snapshot. After retries are exhausted, the last snapshot stays
visible as stale, or the panel shows it is unavailable. A file over 8 MiB is unavailable.
**Partial report totals** identifies counts for an active or interrupted run.

Open **Performance**, **Puzzles**, **Workflow**, **Retries**, **Errors and parsing
failures**, or **Status breakdown and skip reasons** for more detail. Open **Summary
customer lists** and choose an outcome group to load a page. Customer numbers start
masked. **Reveal summary customer numbers** is available when current settings permit
reveal and the page has an unmasked number. A number masked in the original report
stays masked. While the list is open and visible, the GUI checks masking every three
seconds, including after the run ends. Numbers are masked during the check.
A settings version change clears reveal.
Closing the list, leaving the run or locking the app clears the page.

Open **Rekap check settings** in the summary to see whether the Rekap check was on for this run and
which limits it had. The run recorded them itself, so a later change to the backend does not
change them. **Not recorded** does not mean off: the run may be from an older version. Nothing can be
changed here.

Open **Why the run ended** on a finished run. It names one cause, for example
customer outcomes or a preparation failure, the error name where there is one,
the **Reasons** that kept the run from **Completed**, and the outcome counts.
For Rekap it shows customers held at selection and during the run, whether the
hold check could be read, the settlement state and the shadow-check verdicts.
A count that cannot be read shows as unavailable, never as 0. A run whose
preparation failed sold nothing; do not replay it to find out why.

**Report not linked yet** means the run has no report reference. A missing or
unreadable report gets its own message. Open report rows explicitly. **No rows
returned** means the items endpoint returned an empty list. Compare that with
the report availability and totals. Report numbers start masked. Turn on the switch that shows full customer numbers
to reload rows and check the current masking setting. The control is unavailable
if masking is enabled, the setting cannot be checked, or the file has no full
numbers. The next refresh, leaving the report or hiding the window masks them
again. The table omits customer names and raw errors. [Run and report behavior](operator-api-guide.md)

With [privacy mode](#show-customer-numbers-on-every-page) off, the customer lists and
report rows show full numbers without these switches. Report rows that you loaded
before turning it off must be loaded again.

### Synchronize a run's report again

Use this when an ended run is missing results in the database, for example after a database
restore. The button appears only when the backend offers it.

1. Open the run and choose **Re-sync report** in the **Run report** card.
2. Check the report, operator and operator table in the review. **Keep as is** closes it without a
   change.
3. Choose **Re-sync report**. The worker does the work before the next run. You can cancel while
   the request is queued.

The result counts the sales added, statuses updated, rows already known and rows held back. TaskBot
adds a sale to the quota only when the database has no trace of it, so repeating the request is
safe. Check a held sale in Rekap Penjualan. If the answer is lost, choose **Check what happened**:
it sends the same request again and never starts a second one. If maintenance was switched off
meanwhile, TaskBot says that it cannot tell what happened, because the worker may still do the work.
[What each result means](operator-api-guide.md#what-a-synchronization-does-with-each-row)

### Runs started outside the API

**Started outside the API** appears on Runs only after the backend has
answered that it has this history (`TASKBOT_API_STANDALONE_RUNS=1` on the
backend). If that check fails, the tab stays hidden until you lock and unlock
again. The tab lists runs started with `main.py` from the backend's own
checkout: choose the window and a status, page through the list and open a
run to see its per-operator counts. When a running row or detail is present,
the visible tab polls every three seconds. Otherwise it polls every 30 seconds.
It shows counts and statuses only, never
report rows, and TaskBot never deletes these folders.

## Settings

**Settings** shows the current version and change history. Click **Edit
settings**, change the available fields, then preview and explicitly **Save
settings**. **No configured limit** clears the configured concurrency value.
The worker still limits each claim group to 1,000 runs. Database-queue
enablement is shown read-only. **Settings history rows** chooses how many
changes to load (server default 50, up to 1000) for the unlocked session.

**Wait times** shows how long a run waits for four steps of the shop. Make them longer when the internet
connection or the shop is slow: the form shows the default, the suggestion and the maximum beside each
one. An invalid value does not block the form. The form and the preview say that the default will be
used, and the page repeats it after saving. A longer wait does not prove that no sale happened. If the page asks for
migration 013, [install it first](operator-api-guide.md#install-the-wait-settings). Runs that `main.py`
starts use `.env` instead.

**Background illustrations** sets the drawings behind the pages to **Off**,
**Dim** or **Standard**. The choice is saved on this PC.

The **Diagnostics** card below the settings shows the logging levels the
backend read when it started, and where each came from. It is read-only: to
change a level, edit the configuration on this PC and restart the backend. The
card appears only when the backend has `TASKBOT_API_DIAGNOSTICS=1`. If the
read fails, the card says so until you lock and unlock again.

The **Administration** card creates operator tables that are missing in the current database.
Choose **Initialize tables** and confirm. Existing tables keep their rows and quotas. A new table
needs the API login's rights once more; the card links to the steps. If maintenance is off, the card
says what to set. [Turn it on](operator-api-guide.md#turn-on-database-maintenance)

### Show customer numbers on every page

**Privacy mode** hides customer numbers, and it is on when you unlock. To see full numbers without a
reveal on each page, clear **Hide customer numbers on every page** in **Settings**. The header then says
**Privacy mode off** on every page.

- **It ends by itself.** Lock, minimizing or hiding the window, and closing TaskBot turn it on again. So do
  a rejected token and a new API address. **Hide numbers** in the header does the same at once. The choice is
  never saved.
- **The API still decides.** Numbers appear only after the API has confirmed that **Customer-number masking**
  is off. TaskBot asks again every ten seconds. While the answer is missing, failed or older than 20 seconds,
  numbers stay hidden.
- **No check, no numbers.** If TaskBot cannot set up its check for a hidden window, **Settings** says so and no page
  shows a full number, also not with its own reveal. Restart TaskBot to try again.
- **Old pages stay hidden.** When the settings changed after a page was read, the page says so. Load it
  again to show its numbers.
- **It changes nothing else.** The API, its masking setting, the logs, the reports and the CLI stay as they are.

With privacy mode off, the reveal switches of the pages disappear and these places show full numbers: Queue
preview, Owner review, DB2 preview, Daily list, Customer search, Deduplicate, the customer lists of a run
summary, report rows, batch items, the paste preview and an open Recovery event. Queue preview and Daily list
then also read their rows again every ten seconds.

These places stay masked or show only the last four digits: Rekap holds, the number typed for a Rekap
capture, the numbers pasted for Customer search or DB2 preview, sales waiting for a correction, runs started
outside the API and the backend log.

If the API reports **412** or a settings version conflict, compare the server
state and your draft. Use **Reapply changed fields** when those changes are
still intended, then preview and save again. Validation issues appear beside
their fields. A timeout leaves the result uncertain. Refresh and verify the
saved version and values before taking another action.
[Settings API behavior](operator-api-guide.md)

## Shop tools

**Session export** signs in to the shop as one operator and keeps the cookies and storage of that session
as files on this PC. If it is off, the card says what to set.
[Turn it on](operator-api-guide.md#turn-on-the-session-export)

1. Choose the operator and select **Export session**. When that operator is selling, nothing starts.
2. Read what will happen. The export signs out every other session of the account, also a manual sale in
   your own browser.
3. Type the text that is shown and your owner passphrase, then select **Export session**.

The card shows how the export ended. TaskBot never repeats one by itself. If the answer is lost, use
**Check what happened** in the dialog; it starts nothing.

**Exports on this PC** lists what is stored. **Open folder** shows the files, and appears only when the
GUI uses the backend on this PC. **Delete now** asks once more. TaskBot keeps one export per operator and
deletes it after 24 hours, but **only while the worker runs**. A file that another program has open stays
until that program closes it. **Whoever has these files can use the shop account.**
[What else to know about the files](operator-api-guide.md#where-the-files-are)

**Rekap capture** reads the shop's report pages of one operator and one day, and keeps how they are built as
files on this PC, without customer data. [Turn it on](operator-api-guide.md#turn-on-the-rekap-capture)

1. Choose the operator and the WIB day, from 31 days ago to today.
2. Only if you need it, tick **Search one customer number** and type all 16 digits.
3. Select **Start Rekap capture** and read what will happen. It signs out every other session of the account
   too. When that operator is selling, nothing starts.
4. Type the text that is shown and your owner passphrase, then select **Start capture**.

The card shows the pages, the requests and, after a search, how many rows the shop showed. **Open capture
folder** appears only when the GUI uses the backend on this PC. Review both files before you share them. They
stay until you delete them.

**The customer number is never shown again.** Another page, **Lock** or a hidden window wipes it, also from an
open dialog. Then type it again. TaskBot sends it once and never captures without the search instead.
[What a search does and does not show](operator-api-guide.md#search-one-customer-number)

## Customer search

Open **Customer search** to inspect records from either operator or both.
Choose an area and sort order. Expand **Status, quota and dates** for
optional filters. The header counts filters even when folded. Enter status
codes such as `409, 422`, quota bounds or update dates such as `2026-12-01`. Use one exact
description per line. The blank-status checkboxes explicitly include or
exclude blank descriptions. Date and quota bounds are inclusive.

Type a date or choose **Calendar**. The calendar uses WIB and does not offer a
day that would reverse the range. If you type a reversed range, the form says so.
**Active filters** lists what is set. Click a filter to remove only that one.
**Reset all filters** clears the filters, the pasted numbers and the old results
without starting a search.

Use **Paste customer numbers** for up to 100 numbers of 16 digits each, separated
by commas, whitespace, or both. The paste limit is 4,096 bytes including
separators. The form shows only how many numbers it received.
**Search customers** starts at the first page. **Previous search page** and
**Next search page** reuse the filters. **Refresh search results** rereads the
current page. A failed refresh keeps the last page visible as stale.

Customer numbers start masked. **Reveal search customer numbers** checks the
current masking settings and previews raw numbers for up to ten seconds when
the returned records permit it. Editing filters, paging, refreshing, hiding
the window, navigating away, and locking all hide numbers. Lock and navigation
also clear the pasted numbers. Search and counts run on request.

Choose **Load status list**, then **Find a code or description**. Type part
of a description or a code. Choose **Include description**, **Exclude
description** or **Filter by code**. Choose the same option again to remove it.
A code can have several descriptions. If you set both types of filter, records
must match both. Review your selections and choose **Search customers**.

With [privacy mode](#show-customer-numbers-on-every-page) off, results show full
numbers without the reveal and its ten seconds. Pasted numbers stay a count.

During reveal, **Unavailable** means that row did not contain a full 16-digit
number. TaskBot does not guess missing digits.

**Load status counts** reads totals per table and groups by table, stored
operator, conflict flag, status code, and description. These counts cover both
tables and are independent of the record filters. If the read-only preview
login is unavailable, follow the preview login setup in the API guide.
[API filters and saved-query mapping](operator-api-guide.md#search-customer-records-and-count-statuses)

| Saved query | Where it lives now |
| --- | --- |
| Today's Lowokwaru processing priorities for each operator | **Today's Lowokwaru queue preview** opens Queue preview with DB2 eligibility and order. |
| Inside Lowokwaru updates on a single WIB day | **Daily list**. |
| Updates from a WIB date, newest first | **Updated since today** starts with today's WIB date. Choose an operator and change **Updated from (WIB)** as needed. |
| All Operator 2 records, newest first | Select Operator 2 and **Newest update first**. Leave the date limits empty. |
| Both operator tables inside Lowokwaru, ordered by max quota | **Both operators in Lowokwaru**. The source table is included in the results. |
| Outside Lowokwaru records | **Outside Lowokwaru**. The API applies the saved outside exclusions and quota limit. Choose the actual area when a saved heading and its SQL disagree. |
| Region-neutral records with saved exclusions and quota at most 5 | Choose **All areas**, an operator, **Maximum quota** 5, and the saved exclusion descriptions from the API guide. |
| One or more customer numbers | **By customer number**, then **Paste customer numbers**. Choose an operator if needed. |
| Quota and max-quota checks | **Quota from 1 to 4** starts at the saved Operator 1 range. Set quota 2–3 for Operator 2's strict range, minimum quota 2 or 5 for the threshold checks, or minimum max quota 2 for max quota above 1. |
| Status exploration and exclusion | **Status code 409 or 422**, or enter exact descriptions in **Include statuses** and **Exclude statuses**. The saved SQL still covers status-code exclusions and comparing quota columns to each other. |
| Status counts | **Load status counts** on Customer search. |
| Duplicate numbers within a single table or overlapping ownership across both tables | The per-table primary key prevents same-table duplicates. **Deduplicate** previews overlaps between the two tables. |

## Recovery review

Open **Recovery** to see each operator's outstanding journal events. A busy
journal, unreadable journal, missing directory or wrong Windows account leaves
the inventory incomplete. A warning counts unattributed folders. Interrupted
runs appear separately. A clear journal can coexist with interrupted runs.
For an unreadable journal or a wrong Windows account, TaskBot writes nothing to
that journal, and the operator's next run may wait for
[your check](operator-api-guide.md#a-journal-that-taskbot-cannot-verify).
Check the reason and choose **Open run** to inspect the report. This action
only opens details. Use **Refresh recovery**
to read again. The GUI also checks every 30 seconds while the page is visible.

Choose **Review event** to see which local evidence is available. The receipt
window uses WIB and includes seconds. Only the correct operator's **Rekap
Penjualan** settles what happened in the shop. If the attempt has no valid
start time, leave the event open and review it with the owner.

The list and evidence show only the last four digits. **Show number** loads the
full customer number for the selected event on request, even when customer
masking is on. The number clears after ten seconds, on Lock, when the window is
hidden, when you leave the page, when you select another event, or when you
choose **Hide number**. If a refresh fails, refresh successfully before
showing the number again.

With [privacy mode](#show-customer-numbers-on-every-page) off and customer masking
off in the API, each event you open shows its number by itself, for as long as it is
open. While the API masks numbers, choose **Show number** for each event as before.

For manual recovery, first enable the [worker queue](operator-api-guide.md#enable-recovery-actions).
Without it, the page still shows evidence. Only a running run of the same
operator blocks a decision. A queued run waits for the decision and starts by
itself after the operator's last open sale. With Rekap settlement on, you can decide
while other operators sell. After a failed refresh, refresh successfully before
making a decision.

The details may say why Rekap left the sale open. When Rekap already settled the
sale, there is nothing to decide and TaskBot records it without you. When Rekap
shows more than one sale or page, TaskBot does not read it, so check the whole
list in Rekap Penjualan.

1. Select one event and check the operator, attempt and customer in Rekap.
2. For a matching sale, enter the receipt time in WIB as
   `YYYY-MM-DD HH:MM:SS` within the displayed window. Choose **Record verified sale**.
   If you verified that no sale occurred, choose **Record no sale**.
   This can make the customer eligible again, and a queued run can then sell to
   the customer at once. A timeout or missing search
   result alone is insufficient. If unsure, choose **Leave open**.
3. Review the proposed decision. Choose **Confirm decision** or **Cancel decision**.
   For **Pending delivery** or **Confirmed**, choose **Deliver recorded outcomes**
   to send all known outcomes for this operator. This leaves undecided events open.
4. Wait for the worker status and inventory refresh. If the reply is lost, stay
   on the page while TaskBot checks the job. After a restart or an uncertain
   result, refresh and verify the journal and Rekap before acting again.
   A completed recovery clears the event and updates the applicable hold.
   It does not resume the stopped run or rewrite its original status.

Decide each event separately, also when one run left several. You can decide a sale
that the automatic Rekap check left unverified. **Recovery refused** means nothing
was changed. Refresh first, then check that the operator has no running run, that the
backend runs, and that the receipt time is inside the window. A decision that waited over
10 minutes is also refused. If an automatic decision is stored but unfinished, the
worker finishes it before the operator's next run. If it stays unfinished, use
[Rekap reconciliation](how-to-use-taskbot.md#reconcile-a-stopped-run-with-rekap).

**TaskBot no longer lists this event as open** can appear after you confirm. The event
may already have a decision, from another window or an automatic check, or its journal
cannot be read now. TaskBot does not send your decision again. Check the refreshed events
and the run's report before you decide again.

[Recovery evidence and decisions](operator-api-guide.md#review-an-interrupted-quota-event)

When the owner has turned on `TASKBOT_REKAP_MANUAL_CORRECTION`, a **Needs
your decision** section appears above the inventory. It lists unverified
sales, marks items **Older than 1 day**, and records no sale only after a
review, ticked checks and a second confirmation. Follow
[How to review and correct an unverified sale](how-to-correct-an-unverified-sale.md).

## Queue preview and Daily list

**Queue preview** shows the upcoming queue for the selected active operator.
Set **First processing day** to match the intended API run parameter, then
check the business day, overall count and eligible count. The list shows up
to 100 rows, eligible first, followed by any held rows within that limit.
Use the reason to understand a priority or hold.

**Daily list** starts on today's WIB date. Use **Previous day**, **Next day**,
**Calendar** or enter an ISO date such as `2026-12-02` and click **Apply day**. Use
**Previous page** and **Next page** to browse 100 rows at a time. Each refresh
reads current data, so page boundaries can shift while the API processes
updates. Both tables show last process and transaction times in WIB. Scroll
horizontally to see the later columns.

These pages read on entry, when a filter or page changes, and on **Refresh**.
Customer names are visible on these two screens. Customer numbers start masked. When the
latest API snapshot confirms that masking is off and supplies raw numbers,
the switch that shows full customer numbers reveals them for the current view. Refresh, filter changes,
navigation, setting changes, hiding the window and Lock clear the reveal. Avoid sharing the
screen while full numbers are visible. The GUI drops customer rows when you
leave the screen or Lock and keeps them off disk. The owner still needs to
confirm the reveal behavior before live use.
[Show the numbers on every page instead](#show-customer-numbers-on-every-page)

**Owner review** is a tab on Queue preview. It lists the customers that the
three-month rule keeps out of the database queue, and says whether the rule
works for the selected operator. **Review** opens one customer. **Return to
queue** puts that customer back from the next run, and the three-month count
starts again with the next full month. **Keep waiting** changes nothing. If
the customer changed since you opened the list, nothing is stored and the list
loads again. [Install, use and stop the rule](three-month-rule.md)

**DB2 preview** is another tab on Queue preview. It appears only after the
backend has answered that it has the DB2 preview (`TASKBOT_API_DB2_PREVIEW=1`
on the backend). With the switch off, one line on Queue preview names the
switch, and the desktop does not ask again until you lock and unlock. If that
check fails, neither the tab nor the line is shown. The tab is read-only: it
shows the database queue's selection for inside or outside Lowokwaru, 200 rows
at a time, with the outside inputs the terminal preview asks for. **Compare
with my list** sends a pasted list once, clears it and shows counts only.
**Open today's comparison** saves the opening list in the backend's memory;
run the operator's final database sync, then **Close comparison** shows what
changed. The comparison ends at the end of the WIB day, after 12 hours or when
the backend restarts. **Lock** ends it too: the desktop discards each open
comparison on the backend. If the desktop closes without Lock or the backend
cannot be reached at that moment, the comparison stays open until it expires
or the backend restarts, and opening a new one for that operator is refused
until then. [DB2 preview API](operator-api-guide.md#db2-preview)

**Queue preview login unavailable** means the API's separate read-only login
is missing or unusable. Open the **Preview the queue and list daily updates**
section of the operator API guide. **This operator must use OPERATOR_1 or
OPERATOR_2** means the selected legacy table is unsupported. Choose another
operator. [Preview login and API parameters](operator-api-guide.md#preview-the-queue-and-list-daily-updates)

## Deduplicate

Open **Deduplicate** and choose **Load fresh preview**. Each overlapping
customer has side-by-side **OPERATOR_1** and **OPERATOR_2** rows with update
and sale times in WIB, quota, and status. The newer update is the suggested
keeper. Held pairs show the reason and cannot be selected. A quota difference
alone does not hold a pair.

Customer numbers start masked. **Reveal customer numbers** checks the current
mask setting and shows full numbers for up to ten seconds only when the API
allows it. Paging, hiding the window, navigating away, or locking clears the
reveal. With [privacy mode](#show-customer-numbers-on-every-page) off, the pairs
show full numbers without it.

1. Select up to **100** safe pairs across pages. Tick **Operator approved**
   for each selection. Each checkbox includes the pair's position and area.
   The allocation shows both tables' counts and shares per area before and
   after the proposed deletions.
2. Choose **Prepare deletion plan**. Review the per-table deletion counts and
   the countdown. Keep the displayed plan ID so the owner can look up the
   job if the app closes during confirmation. Confirm within ten minutes of
   plan creation. Keep the CLI stopped until the job finishes. The owner can
   restore deleted rows from
   the archive while the original row is absent and its schema still matches.
3. Tick **I confirm these deletions** and **The CLI is stopped and will stay
   stopped**, then choose **Confirm and queue deletion**. If the confirmation
   outcome is unknown, follow the recovery steps below.
4. Check the job status. **Cancel queued job** is available while the current
   status is queued. A job can finish before cancellation reaches the server.
   **Refresh job status** checks its latest state. A successful job shows
   deletion counts and any overlap that was detected again. A refused job
   shows the reason. Resolve it and choose **Load fresh preview**.

If the preview changed, reload from the first page and select the pairs again.
If the API is unavailable, a connection or status check must succeed before
the screen enables writes. If the screen asks for migration 006, check its
installation and grants before proceeding. Keep the job ID if you need to
check its status through the API after locking or closing the GUI. Use the
owner checklist before live use. [Installation, checks, and restore](operator-api-guide.md#install-the-job-tables-and-restore-an-archived-row)

### Recover a confirmation

Keep the CLI stopped. If needed, unlock the GUI and return to **Deduplicate**
at the same API origin. Choose **Check connection** if the connection is
stale, tick **The CLI is still stopped**, then choose **Check what happened**.
This explicitly replays the original confirmation with the same key, even
after the countdown ends. If the first request never arrived and the server
still considers the plan valid, the replay can queue the original job.

The GUI keeps the plan ID and key in memory until it learns the outcome, you
change the API origin, or the app exits. After a restart, use the plan ID you
saved from the review screen. The database owner can look up the recorded job
with this read-only query.

```sql
SELECT job_id, status
FROM taskbot_app.dedupe_job
WHERE plan_id = '<plan UUID>'::uuid;
```

Use the recorded job ID with `GET /v1/deduplication/jobs/{job_id}`. If the
query returns no row while the original request may still be in progress,
check again before starting a new plan.

## Troubleshooting

- **API unreachable** — check that the API is running at the configured
  loopback origin and port.
- **API slow / timed out** — refresh the read once the service recovers. For a
  write, verify the current state before deciding what to do. Use the
  recovery action for a retained batch request or deduplication confirmation.
- **Database unavailable** — check the API's database connectivity. Existing
  snapshots may be stale and writes remain blocked.
- **API dependency unavailable** — check the local API logs or service
  configuration. The API may be reachable while a dependency is unavailable.
- **Stale** — use the timestamp to see when a read last succeeded. Normal
  background polling pauses while the app is hidden. On either customer
  screen, use **Refresh** to request new data.
- **Token rejected** or **Saved token was rejected** — confirm the origin and
  use the correct token. Forget a stale saved token before remembering a new one.
- **Preview shows no rows** — verify the operator and business day. On the
  Daily list, apply the intended date and return to its first page.
- **Worker status unknown** — check worker deployment and run progress through
  the operational procedure. [Operator API guide](operator-api-guide.md)
