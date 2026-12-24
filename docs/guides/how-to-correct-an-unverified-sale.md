# How to review and correct an unverified sale

An **unverified sale** is a customer where TaskBot pressed the sale button
but could not see the result. TaskBot never guesses. It keeps the
customer's quota unchanged and blocks that operator until someone decides.
Use this page when TaskBot's automatic Rekap check could not decide, or when
the run had no Rekap check at all.

You need the TaskBot GUI, and the shop's web app logged in as the **same
operator** the item shows.

## Before you start

The owner turns the correction on once. It stays off until then.

1. Enable [recovery actions](operator-api-guide.md#enable-recovery-actions)
   first (migration 008 and `TASKBOT_API_RECOVERY_ACTIONS=1`).
2. Stop the API, worker and CLI between runs. Back up the database. Have the
   schema owner apply
   [009-recovery-correction.sql](../../db_query/migrations/009-recovery-correction.sql)
   after 008, then run
   `SELECT taskbot_app.grant_correction_access('<DB_API_USER>', '<DB_USER>');`
   with your API and worker role names.
3. Set `TASKBOT_REKAP_MANUAL_CORRECTION=1` for the API and the worker and
   restart both. The value is exactly `1` or `0`. The API refuses to start
   with any other value, or with the correction on and recovery actions off.

Without migration 009 the list still shows, and every item says
"The database needs migration 009 before corrections."

## Steps

1. **Open the list.** In TaskBot, open **Recovery**. The **Needs your
   decision** section lists every unverified sale. Items marked **Older
   than 1 day** come first: their customers' quota is unknown and the next
   day's runs depend on it. Use the operator buttons or **Overdue only** to
   narrow the list. An **Audit hold** is shown for information only.
2. **Open one item.** Choose the item's **Review** button.
   Note the **operator**, the **date** and the **attempt window** (start
   and finish, to the second, in WIB) under **Check in Rekap Penjualan**.
   Read **What Rekap showed**. If TaskBot warns "Rekap showed a row that
   looked like this sale", do not record no sale unless you know that row
   belongs to a different attempt.
3. **Wait if it is recent.** If the attempt finished less than 60 minutes
   ago, TaskBot will not let you record no sale yet and shows the earliest
   time. The shop's report can show a sale late. Come back later.
4. **Get the full number.** Choose **Review event** in the operator's list
   below, then **Show number**. It hides itself after ten seconds. Do not
   copy it into messages or notes.
5. **Check Rekap Penjualan.** In the shop's web app, logged in as that
   operator:
   1. Open **Rekap Penjualan** and set the date to the attempt date. If the
      attempt was close to midnight, also check the next day.
   2. Search the **full customer number**.
   3. Look for a sale for this customer whose time is **between the attempt
      start and a few minutes after the attempt finish**.
   4. If you find one, the sale happened. **Do not record no sale.** Leave
      the item open, or record the verified sale with its receipt time on
      the event.
   5. A sale for this customer at another time is not proof either way for
      this attempt. Compare its time with the window.
   6. If there is **no sale** for this customer on that day, or only sales
      clearly outside the window, continue.
6. **Review the changes.** TaskBot lists warnings first, then what **will
   change**: the open event is removed, the run's report shows **no sale
   (owner decision)**, the batch item returns to its batch unless the
   customer's status blocks it, the Rekap hold becomes not sold, and the
   operator is free when this was its last open event. It also lists what
   **will not change**: the quota, the customer status and other events.
7. **Tick what you checked.** Tick each box only if you really did that
   check. **Continue** stays off until every box is ticked. **Cancel**
   sends nothing.
8. **Confirm twice.** Read the summary. The focus starts on **Go back**.
   Choose **Record no sale** to send it.
9. **Wait for the result.** The worker applies the change between runs,
   usually within a minute ("Waiting for the worker", then "Applying"). If
   TaskBot shows **Not sure the request arrived**, choose **Check what
   happened**. It sends the same request again and never a second one. If it
   also says that the API does not offer corrections now, turn the switch on
   again and restart both processes first.
10. **If it is refused.** "The evidence changed since your review" means
    something happened to this item since you reviewed it, for example an
    automatic check settled it or a Rekap check now shows a row that looks
    like this sale. Nothing was changed. Review the new evidence and tick
    the boxes again; a new warning can add a box. "The operator has a run"
    means a run used that operator. Try again after the run. A job that
    waited more than 10 minutes is refused and changes nothing.
    "TaskBot no longer lists this event as open" means that another window or
    an automatic check may have settled it, or that its journal cannot be read
    now. TaskBot does not send your request again. Choose **Close**, then check
    the refreshed list and the run's report. If the event is listed again,
    review it from the start.
11. **Afterwards.** The item leaves the list. The customer returns to its
    own batch and the next run may submit it again, unless its status
    blocks it (DEC-083).

## From the API or the CLI

The API offers the same steps under `/v1/recovery`: list
`GET /v1/recovery/corrections`, preview
`GET /v1/recovery/events/{event_id}/correction-preview` (send its `ETag`
back as `If-Match`), confirm
`POST /v1/recovery/events/{event_id}/corrections` with a new
`Idempotency-Key`, and follow `GET /v1/recovery/corrections/jobs/{job_id}`.
A queued job can be cancelled with
`POST /v1/recovery/corrections/jobs/{job_id}/cancel`. With the switch on, the
plain `POST .../no-sale` answers 409 `correction_required`.

With the switch on, `recover_quota no-sale` also corrects the report and
waits 60 minutes after the attempt (exit code 6 until then), and
`recover_quota confirmed` records the sale in the report. With the switch off
the CLI behaves as before.

## Turning it off

Let queued corrections finish, then set `TASKBOT_REKAP_MANUAL_CORRECTION=0`
for both processes and restart them. A correction still queued is refused
with "Manual correction is off for the worker" and changes nothing. While
recovery actions are on, its job stays readable at
`GET /v1/recovery/jobs/{job_id}`; it can no longer be cancelled, because the
correction routes are off. The audit table keeps every correction.

Give the API and the worker the same value. If they differ for a while,
nothing is applied without the owner's checks: with the API on and the
worker off, a correction is refused as above. With the API off and the
worker on, a plain no-sale from the old route waits the same 60 minutes
and also corrects the report.

Rolling back migration 009 needs a separate backup and approval:

1. Stop the API and the worker.
2. Archive the `taskbot_app.recovery_correction` table.
3. Run
   [009-recovery-correction.undo.sql](../../db_query/migrations/009-recovery-correction.undo.sql)
   as schema owner. In one transaction it refuses every correction still
   queued and marks one found running as needing a check, so none of them
   can run later as a plain no-sale. Then it deletes the audit table and
   its functions, and cancelled jobs become refused.
