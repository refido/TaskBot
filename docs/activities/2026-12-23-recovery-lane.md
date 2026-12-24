# Recovery without a login, beside and between runs, 2026-12-23

Branch `feature/recovery-lane` from local `forge` `a0f4699`. This builds stages 0, 1a and 1b
of the [automatic recovery plan](../plans/2026-12-22-plan-automatic-recovery.md), and the two
items that were left from Phase 3 of the
[settlement plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md): stop and restart
validation, and the part of the multipage case that can be proved. Decision: DEC-096.

Nothing ran against the real shop, the real database or a real journal. Nothing logs in to a
shop for recovery. There is no migration, no new switch and no new dependency.

## What changed for the owner

| Situation | Before | Now |
| --- | --- | --- |
| The operator has a queued run and an uncertain sale | The worker refused the decision because of the queued run, and the run waited for the decision. Only cancelling the run helped | The decision is applied, then the same run starts |
| Another operator is selling | Every decision waited until all runs of that group had ended, and was refused after 10 minutes | The decision is applied beside the runs, with Rekap settlement on |
| The queue never empties, or one recovery step failed | Recovery got no turn, or stayed off until a restart | Recovery gets a turn before every claim, and retries a failed step |
| A crash left a sale with a known result | The next run recorded it, ended without selling and had to be queued again | The worker records it before the claim, and the run sells |
| A crash left a Rekap decision half done | The owner had to run `rekap_reconcile`, which logs in | The worker finishes it from the stored decision, without a login |
| A crash came before the hold was stored | The batch showed the customer as free | The worker stores the hold |
| One operator's journal is damaged and it has a queued run | The worker ended with an error, for every operator | Only that operator waits, and TaskBot says why |
| A queued run waits | "Waiting", without saying for whom | The run, the review before a start and the dashboard name the operator, the reason and who has to act |

What still needs the owner: a sale that nobody can prove. TaskBot never decides "no sale" by
itself, and an empty Rekap search is not proof.

## How it works

`RecoveryLane` ([recovery_lane.py](../../src/controllers/recovery_lane.py)) is one background
thread of the supervisor. It serves the owner's queued decisions, and `finish_stored_outcomes`
([stored_outcomes.py](../../src/controllers/stored_outcomes.py)) for each operator without a
running run:

1. deliver known outcomes to the quota tables;
2. replay stored Rekap decisions that have steps left;
3. publish a hold that a crash left only in the journal.

It writes only to a journal that it can verify: the recovery root, the operator's folder, the
journal and the stored Rekap decisions beside it are plain folders and files of this Windows
account. Anything else stays untouched. The queued run then shows `waiting_for_journal_check`, and
the guide has [the steps](../guides/operator-api-guide.md#a-journal-that-taskbot-cannot-verify). The
one thing it repairs is a write that a crash cut short, when the leftover file is its own too.

The claim asks the same question first, because opening a journal already writes to it. So a run is
never claimed on a journal that the owner still has to check. There are two exceptions that hold
nobody up: an empty journal of the PC's Administrators group, which TaskBot leaves when it was
started as administrator, and the journal of a new operator whose first opening was cut short.

The worker asks it once more before it applies a decision that the owner queued, because the files
may have changed since. Such a decision is refused with `journal_unavailable`, writes nothing and is
not repeated. The owner decides again.

The two kinds take turns, and so do the operators, so neither a backlog of decisions nor a slow
operator can starve the rest. The order continues across turns.

It gets a turn before every claim, and runs beside the selling group when
`TASKBOT_REKAP_SETTLEMENT=1`. A turn begins no new step after 15 seconds, but always does at least
one, so a slow database cannot use up every turn before the first step. The supervisor waits at most
5 seconds for it at the end of a group or at a stop, so a stalled disk or database cannot hold up a
stop.

If a step outlives its turn:

- **With settlement on**, the other operators start selling. The stalled step keeps its operator's
  lease, so only that operator waits. When the step ends during the group, the same thread goes on
  serving the group.
- **With settlement off**, no run starts until the step has ended, because that run would not ask
  again before a sale. The supervisor did the same before, when it ran recovery itself. After such a
  turn the run is claimed first, so slow steps cannot keep every run waiting.

If the thread itself dies, the next turn starts a new one.

### Options that were compared

| Option | Result |
| --- | --- |
| A. Recovery and claims take turns only | Fair, but a long group still blocks every idle operator. A 10-minute limit then refuses decisions |
| B. A lane beside the runs, only for work without a login | **Chosen.** No waiting between operators and no shop session at risk. It needed the sale fence below |
| C. Login for recovery beside the runs | Not built. It needs the owner's answers to Rekap pilot Q7 and Q10. **2026-12-24:** closed by the answer to Q7 (DEC-105) |

### Counter-examples from Agent A

Agent A attacked the design twice. Each case became a test.

| Case | Result |
| --- | --- |
| Another operator chose the customer before the old sale was recorded | Real for a design without the fence (F822). It is the reason for `JournalFence` |
| Settlement off, a step outlives its turn, and a run starts while it still writes | Real in the first version of the lane. Now no run starts |
| Settlement on, a step outlives its turn and ends during a long group | Real in the first version: nobody restarted the lane, and new decisions would have expired. Now the thread takes the newest shift |
| Decisions that never stop coming | Real in the first version: a known sale was never recorded and its operator never started. Now both kinds take turns. The same was true for a slow operator |
| Two operators at the same customer at the same moment | Already safe, see below |

Eight more came out of the own review, three later challenges by Agent A and two failures under
load. Each had a red test first:

- a slow database used up whole turns without one step;
- a thread that died was never replaced;
- with settlement off, a row of steps longer than a turn kept every run waiting. The first fix
  missed a late step that ended while the supervisor did its other work, which a slow database also
  makes slow. Now a run that had to wait for a turn is claimed before recovery gets the next one;
- a journal that an elevated backend had created was skipped, while the claim waited for exactly
  that journal, and nobody was told. A first fix let recovery write to it. Agent A refused that,
  because it treated any other account the same way. Now recovery writes nothing there and names
  the owner's check;
- a write that a crash cut short was never undone, because a read before the repair failed;
- the claim opened an unverified journal for writing, and started a run while the GUI said that it
  waits for the owner's check;
- a queued decision was applied although its journal was no longer verified.

### No second sale

The database check before a sale (`sold_since`) finds only sales newer than the start of the run.
An **old** sale that is recorded while another operator already chose the customer is older, and
its hold is final by then, so that check alone lets it through (F822). `JournalFence`
([journal_fence.py](../../src/database/quota_delivery/journal_fence.py)) closes this. A sale
attempt is in its journal before the click and leaves it only after the quota is committed. Each
run therefore reads the other operators' journals before it chooses customers and again before
every sale, remembers every customer it saw there, and reads the journals before the database.
It sends no request to the shop.

Two operators can also open the same customer at the same moment. Each run stores its own attempt
first and asks the fence last, just before the click. So of two attempts at least one sees the
other, in every order, and sometimes both step back. This needs no lock between the operators.

The fence only reads. It accepts a journal of this Windows account, or of the PC's Administrators
group, which owns the files after TaskBot was started as administrator. That operator's own runs go
on writing to such a file, so leaving it out could allow a second sale. With any other owner, an
unknown one, a link or a damaged file for 5 seconds, the run stops before the sale. Customer numbers
stay in memory, and the error names only the operator and the state.

### No two processes on one operator

`claim_runs` now keeps the journal leases until the claim is committed. Recovery takes the same
lease and then asks for a running run. So either the run stays queued or recovery sees it running.
Nobody waits for a lease, so there is no lock order to get wrong. The table of the plan with a
separate reservation is not needed for this and was not built.

## Findings

### F820 · VERIFIED · A queued run blocked the decision it waited for

`process_next_recovery` and `rekap_reconcile` counted a queued run as busy, while `claim_runs`
kept that run queued because of the open sale.
`test_a_decision_is_applied_while_the_operator_has_a_queued_run` fails with the old check. Fixed:
only a running run counts.

### F821 · VERIFIED · A full queue or one error kept recovery from working

Recovery ran only when no run could be claimed, and one unexpected error switched it off until a
restart. `test_a_queue_that_never_empties_does_not_starve_recovery` and
`test_a_failed_recovery_step_does_not_end_recovery` fail with the old order. Fixed.

### F822 · VERIFIED · An old sale recorded during a run was not fenced for another operator

The case above. By the code it could already happen when the owner used `recover_quota` or
`rekap_reconcile` while another operator was selling. No real case is known.
`test_an_old_sale_recorded_during_a_run_is_not_sold_again` shows that the database check alone
answers "free". Fixed with settlement on.

### F823 · VERIFIED · A crash before the hold was stored left the customer free in the batch

`recover_interrupted_runs` returned the customer to `pending`, and only the journal knew about the
sale. The operator itself was still blocked, but no other view showed the hold. Reproduced by
`test_a_crash_before_the_hold_was_published_is_repaired`. Fixed.

### F824 · VERIFIED · One damaged journal ended the worker for every operator

`claim_runs` opens the journal of each operator with a queued run and expected only a lease error.
A damaged file, or a folder that cannot be opened, raised another error, which ended the
supervisor. The same code is in `forge` `a0f4699`.
`test_a_damaged_journal_keeps_only_its_own_operator_waiting` failed with it. Fixed: the operator
stays queued, and the file is not changed. With Rekap settlement on, the other operators
still stop at the fence until the file is checked, because it can hide a sale.

## Detail with more than one page

TaskBot accepts a Rekap detail only when it holds exactly one sale and says that nothing follows.
Nobody has seen another shape, so there is still no reader for a second page (Rekap pilot Q11).
What is proved now, for a detail that announces a next page and for one with two sales:

- the sale stays held, no quota changes, and nothing reads on;
- the stored reason is `detail_pagination_unverified` instead of the general
  `insufficient_evidence`, and the API (`hold_reason`) and the Recovery page show it;
- the owner's answer settles it and the queued run goes on.

`summary.json` is not used as proof. It is TaskBot's own report, not what the shop recorded.

## Crash and restart cases

This is the row-to-test map that the
[settlement plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md#crash-and-restart-cases-across-packages)
asked for. **Kill** means that a real process was ended with `TerminateProcess`.

| Kill or failure point | Test | Kill |
| --- | --- | --- |
| After the checkpoint, before or during the click, or before Unverified | `test_journal_survives_abrupt_process_exit`, `test_a_crash_before_the_hold_was_published_is_repaired`, `test_an_old_sale_recorded_during_a_run_is_not_sold_again` | First one |
| After the shop commit, before the local receipt | `test_the_command_settles_a_stopped_run_once`, `test_a_settlement_killed_at_every_step_is_finished_once` | Yes |
| After the deferral, before the hold is published | `test_a_hold_killed_before_its_publication_reaches_the_owner` | Yes |
| After the decision, before the database delivery | Steps `decision stored`, `batch decided`, `report corrected`, `published`, `sale in journal` | Yes |
| After the quota commit, before the journal acknowledgement | Step `quota committed`, harness `after_commit` | Yes |
| After the report commit, before its acknowledgement or the batch update | Step `report corrected` | Yes |
| After the report and batch effects, before the resolver | Step `published` | Yes |
| After the resolver deleted the journal row | Steps `journal row deleted`, `resolved` | Yes |
| Across midnight or the first of the month | `test_attempt_across_wib_midnight_and_month_reads_both_days`, `test_a_run_across_midnight_holds_only_the_sale_on_both_days` | No |
| After the batch commit, before or after the acknowledgement | Steps `resolved`, `acknowledged`. The store keeps its claims and has no retirement | Yes |
| Confirmed sale, then the worker dies | Harness `api_crash` | Yes |

The steps belong to `test_a_settlement_killed_at_every_step_is_finished_once`. It kills nine
processes in a row, each one step later than the one before, and then lets the supervisor finish
the work twice. The quota is 1 from `quota committed` on, and the batch, the report and the store
end the same each time. `api_crash` counts sales in the independent shop ledger: one login, one
submit.

### Stop, without a killed process

A Stop is the owner's stop file. The worker sees it, finishes the step that it is in and ends by
itself. These tests are the evidence for Stop. The table above is only about processes that die.

| Stop | What the test shows | Test |
| --- | --- | --- |
| While a group sells | No new recovery step and no claim. The decision and the run stay queued, and the next start finishes both once | `test_a_stop_during_a_group_leaves_the_rest_for_the_next_start` |
| While a stored Rekap decision is finished | The step ends, no run starts, and the next start goes on | `test_a_stop_during_a_resumed_settlement_loses_nothing`. Its setup uses one killed process |
| While a recovery step hangs | The worker ends within seconds, before a claim and beside a group | `test_a_stop_does_not_wait_for_the_turn_of_a_stalled_recovery`, `test_a_stalled_recovery_holds_up_only_its_own_operator[stop]` |
| During a sale | The open sale is finished, the next customer is not started | `test_executor_finishes_open_sale_before_honoring_stop`, in `forge` before |
| Before a claim | Nothing is claimed | `test_supervisor_never_claims_after_stop_file`, in `forge` before |

## Acceptance tests of the plan

Every mutation ran on a private copy of the tree and was caught.

| ID | Test | Mutation that was caught |
| --- | --- | --- |
| A1 | `test_a_decision_is_applied_while_the_operator_has_a_queued_run` | `has_open_run` back in the worker |
| A2 | `test_a_decision_for_a_running_operator_is_refused`, `test_the_reconcile_command_refuses_a_running_operator` | No check for a running run, in the worker and in the command |
| A3 | `test_a_queue_that_never_empties_does_not_starve_recovery` | A turn only when nothing can be claimed |
| A4 | `test_a_failed_recovery_step_does_not_end_recovery` | An error ends recovery |
| B1 | `test_recovery_restart_postgres.py` | Stored decisions ignored |
| B2 | `test_a_sale_that_a_crash_left_undelivered_is_recorded_without_the_owner`, `test_a_run_waits_while_a_known_sale_cannot_be_recorded` | No delivery before the claim, and a claim despite an undelivered sale |
| G1, without a login | `test_a_claim_keeps_the_lease_until_the_run_is_stored` | Lease given back before the claim commits |
| G3 | `test_a_stop_during_a_resumed_settlement_loses_nothing` | A claim after the stop |
| Beside the runs | `test_an_idle_operator_is_served_while_another_one_sells`, `test_without_settlement_a_decision_waits_for_the_running_group` | No lane beside runs, and a lane without settlement |
| Stalled step | `test_a_stalled_recovery_holds_up_only_its_own_operator`, `test_a_stall_that_ends_during_a_group_gives_the_lane_back`, `test_without_settlement_no_run_starts_while_recovery_still_writes`, `test_a_stop_does_not_wait_for_the_turn_of_a_stalled_recovery` | Unlimited wait, an old turn that is kept, a claim during the write, and a stop that waits for the turn |
| Dead thread | `test_a_recovery_thread_that_dies_is_replaced` | A dead thread that is kept |
| Fair turns | `test_endless_decisions_do_not_starve_a_known_sale`, `test_a_slow_operator_does_not_take_every_turn`, `test_without_settlement_steps_longer_than_a_turn_do_not_starve_a_run` | Decisions always first, a fixed order of operators, a turn without a step, a turn without an end, a new turn after a late one, and a late turn that is forgotten once its step ends |
| Two operators, one customer | `test_two_operators_at_one_customer_never_both_sell` | The fence is read only at the start |
| No second sale | `test_an_old_sale_recorded_during_a_run_is_not_sold_again`, `test_journal_fence.py` | No journal check, a check that forgets, an unreadable journal that allows, a journal of an elevated process that stops others, and a journal of any account that is accepted |
| Hold repair | `test_a_crash_before_the_hold_was_published_is_repaired` | Hold not published |
| Unverified journal | `test_recovery_never_writes_to_a_journal_it_cannot_verify` (seven cases), `test_a_claim_leaves_an_empty_journal_that_it_cannot_verify` (six cases), `test_no_hold_is_published_from_a_journal_of_another_account`, `test_a_queued_run_names_a_journal_that_taskbot_cannot_verify` | A lane that accepts the Administrators, a claim that opens the journal, an unchecked root, lease or Rekap decision file, a write despite a damaged row, and no reason for the owner |
| Nobody is blocked for good | `test_a_new_operator_starts_after_a_crash_at_its_first_opening` (five cases), `test_an_empty_journal_of_an_elevated_start_blocks_no_run` | A new operator that waits, any folder that counts as new, and an elevated start that holds its run |
| Stop | See [Stop](#stop-without-a-killed-process) | A claim after the stop, and recovery that goes on after it |
| Queued decision | `test_a_queued_decision_is_refused_when_its_journal_changed_hands` (three actions, both journal formats), `test_a_journal_that_changed_hands_refuses_the_correction_by_name` | A decision that opens the unverified journal |
| Cut write | `test_a_write_that_a_crash_cut_short_is_undone`, `test_a_queued_decision_that_meets_a_cut_write_is_applied` | No repair by recovery or by a decision, and a repair with another account's leftover |
| Damaged journal | `test_a_damaged_journal_keeps_only_its_own_operator_waiting` | The worker ends |
| Multipage | `test_a_detail_with_more_than_one_page_ends_with_the_owner` | No own reason, and a command that refuses beside a queued run |

## Changed tests

| Test | Before | After | Why |
| --- | --- | --- | --- |
| Harness `api_crash` | The retry ended `needs_review`, `previous_quota_recovered`, exit 1 | The retry ends `completed`, `nothing_to_process`, exit 0, without a report. The batch is finished | The sale is delivered before the claim. One login, one submit and the same receipt are still checked |
| Harness `observed_lease` | Three arguments | Also passes the new `held` argument on | Same check |
| `test_manual_correction_engine.py`, `test_rekap_effective_outcome.py` | 30 reason codes | 31 | The new reason |
| `test_vocabulary_covers_every_emitted_reason` | | The new reason is listed | Same check |
| `test_rekap_settlement_run.py` | The fake answered `has_open_run` | It answers `active_operator_ids` | The command asks the new question. The new contract test covers the refusal |
| `test_rekap_reconcile_command.py`, `test_rekap_reconcile_loopback.py`, `test_api_app_store_postgres.py`, `test_run_diagnosis.py`, `test_dedupe_supervisor.py` | Test doubles of the old interface | Doubles have the new field, argument or name | No assertion changed |

## Rollback

There is no migration to undo, and the journal and store formats are unchanged.

**Stop using it** when a customer is sold twice, a quota differs from Rekap Penjualan, or runs
stop again and again because a journal cannot be read. Stop the runs first, then choose:

| Step | What it does | What must be true first |
| --- | --- | --- |
| 1. Set `TASKBOT_REKAP_SETTLEMENT=0` and restart the backend | Nothing runs beside a selling group any more. The turn before each claim stays. This also turns off the Rekap settlement and every check before a sale (DEC-091) | No run is active, and **every held sale is settled** |
| 2. Go back to `forge` `a0f4699` and restart the backend and the GUI | The old order comes back, with F820 to F824 | As step 1 for held sales with the reason `detail_pagination_unverified`, which the old version does not know. No decision is waiting in Recovery |

There is no switch for the lane alone. A decision or a sale that is already recorded is never
undone by a rollback.

## Limits that stay

- An operator that becomes free still waits for the running group to end before it can **start
  selling**. Only recovery runs beside the group.
- There is one lane. While one step hangs on a dead disk or database, no other recovery is served.
  With settlement on, sales go on.
- If the owner's own command takes the lease in the seconds between a claim and the start of the
  child process, the run still fails before its login and its customers return to the batch.
  Putting such a run back in the queue would need new execute-once receipts and was not built.
- The fence covers one PC, one Windows account and one database, as the journal does. A command
  on another PC is not seen.
- With the fence, a customer that another operator tried during the run is skipped for the rest of
  that run, also when that attempt ended without a sale. In a batch the item then ends as skipped.
- An elevated start and another account's files are simulated in the tests, because making them needs
  administrator rights. The link, the cut write and the owner check itself are real.
- A stored "sold" decision from an earlier month, or on a PC whose clock is not WIB, stays held.
- Going back to an older version: it does not know the reason `detail_pagination_unverified` and
  refuses to show the settlement of such a sale. Decide those sales first.
- The GUI was tested through its accessibility tree, and the review before a start also in small
  windows. Nobody has looked at the new text on a screen yet.

## Verification

On `b13a3a6`, with synthetic records, loopback only, `PYTHON_DOTENV_DISABLED=1`, and no `.env`
file in the worktree or above it. The PostgreSQL runs used disposable databases named
`taskbot_quota_test_dec23*` on the Phase 1 test cluster (`taskbot_phase1`, port 55432), checked
against the allow-list before each run. Later commits on the branch change documents only.

| Check | Result |
| --- | --- |
| `ruff format --check`, `ruff check`, `mypy .` | Clean, 432 and 422 files |
| Full suite, 4783 tests, in 30 parallel parts | 4773 passed, 10 skipped, 0 failed. 1193 of them ran on PostgreSQL |
| The 10 skipped tests | 3 only need a database and pass with one. 4 need the Windows right to make symbolic links. 3 need the archived golden master, which is not on this PC |
| Golden master, `replay_external.ps1 -Mode golden` | PASS, 7 pairs, 56 business file comparisons |
| Harness `api_crash`, `api_direct`, `api_sequence`, `api_db_settlement`, `api_input_settlement`, `api_batches_parallel`, `api_batches_isolated`, `after_confirm`, `after_commit` | All PASS |
| 48 mutations of the new rules, one at a time | Each failed at least one test |
| GUI: `cargo fmt`, `clippy`, `cargo test` | Clean, 374 passed, 5 ignored. Run on `cae1ba1`; the GUI has not changed since |

### Results that do not count

The code changed after these runs, so none of them is used as evidence:

| Commit | What ran | Why it does not count |
| --- | --- | --- |
| `94699e1` | Every gate, all passed | Recovery could still write to a journal of another account |
| `1ab53b2`, `9f859f5` | Gates stopped halfway | The claim, and then the queued decision, did not verify the journal |
| `cae1ba1` | Every gate. Two lane tests failed, everything else passed | See below |

The two failures had one cause: the tests stopped the supervisor after 2 or 8 seconds, and on a busy
PC that was before recovery had finished its turn. A test that expects no write could have passed
for the same reason. The tests now count turns. A repeat under load then failed in a third test, and
that was a fault in the code: the late step in
[Counter-examples](#counter-examples-from-agent-a). The test now makes that case happen every time.
