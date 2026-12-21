# DEC-079 harness rehearsal case results

The [activity note](2026-12-10-harness-job-cleanup.md) gives the commands and limits.
The original run exercised the harness at `cb8f675` against the isolated Phase 1
test cluster on `127.0.0.1:55432`. Every completed invocation recorded the same
postmaster before and after its case. The independent check after each invocation
also matched. The final observation was at `2026-12-10T15:56:22.9098451Z`.

## Tracked and replay cases

Replay labels encode the mode and optional case arguments. Exit 0 is a pass.
The evidence column confirms that the wrapper wrote matching before and after snapshots.

```csv
case,exit,postmaster_pid,postmaster_created_utc,evidence_complete
api_run_all_input,0,7632,2026-12-10T15:05:11.0620279Z,true
direct,0,7632,2026-12-10T15:05:11.0620279Z,true
close,0,7632,2026-12-10T15:05:11.0620279Z,true
type_nib,0,7632,2026-12-10T15:05:11.0620279Z,true
consent_nib,0,7632,2026-12-10T15:05:11.0620279Z,true
both_nib,0,7632,2026-12-10T15:05:11.0620279Z,true
both_update,0,7632,2026-12-10T15:05:11.0620279Z,true
unclear,0,7632,2026-12-10T15:05:11.0620279Z,true
stock,0,7632,2026-12-10T15:05:11.0620279Z,true
month,0,7632,2026-12-10T15:05:11.0620279Z,true
jsonl,0,7632,2026-12-10T15:05:11.0620279Z,true
permanent,0,7632,2026-12-10T15:05:11.0620279Z,true
db_once,0,7632,2026-12-10T15:05:11.0620279Z,true
db_always,0,7632,2026-12-10T15:05:11.0620279Z,true
after_confirm,0,7632,2026-12-10T15:05:11.0620279Z,true
after_commit,0,7632,2026-12-10T15:05:11.0620279Z,true
journal_order,0,7632,2026-12-10T15:05:11.0620279Z,true
operator_01_first,0,7632,2026-12-10T15:05:11.0620279Z,true
operator_02_first,0,7632,2026-12-10T15:05:11.0620279Z,true
api_direct,0,7632,2026-12-10T15:05:11.0620279Z,true
api_crash,0,7632,2026-12-10T15:05:11.0620279Z,true
api_sequence,0,7632,2026-12-10T15:05:11.0620279Z,true
api_parity,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_inside,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_max,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_empty,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_unresolved,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_missing,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_writer,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_writable,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_outside_refused,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_outside_cap,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_outside_closed,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_outside_max,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_outside_below,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_switch_inflight,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_switch_claim,0,7632,2026-12-10T15:05:11.0620279Z,true
api_db_run_all,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-paired,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-golden,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-routes-type_nib,1,7632,2026-12-10T15:05:11.0620279Z,true
replay-routes-consent_nib,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-routes-both_nib,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-routes-close,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-routes-both_update,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-routes-unclear,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-routes-stock,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-month,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-persistence-jsonl,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-persistence-permanent,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-persistence-db_once,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-persistence-db_always,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-recovery-after_confirm,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-recovery-after_commit,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-recovery-journal_order,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-recovery-remote_only,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-recovery-after_begin,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-workers-operator_01_first,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-workers-operator_02_first,0,7632,2026-12-10T15:05:11.0620279Z,true
replay-postgres,0,7632,2026-12-10T15:05:11.0620279Z,true
```

`review_audit` was excluded because it rewrites the shared historical manifest.

## Type_nib comparison

The six invocations alternated clean Forge `f8daad7` and branch `eeea99f`.
Each invocation ran the three inner archive trials. A count of zero indicates no
`Page.goto` line reporting an interrupted navigation.

```csv
revision,run,exit,interrupted_navigation_lines,inner_exit_codes,postmaster_pid,postmaster_created_utc
f8daad7,1,0,0,0/0/0,1456,2026-12-10T19:59:09.4481439Z
eeea99f,1,0,0,0/0/0,1456,2026-12-10T19:59:09.4481439Z
f8daad7,2,0,0,0/0/0,1456,2026-12-10T19:59:09.4481439Z
eeea99f,2,0,0,0/0/0,1456,2026-12-10T19:59:09.4481439Z
f8daad7,3,0,0,0/0/0,1456,2026-12-10T19:59:09.4481439Z
eeea99f,3,0,0,0/0/0,1456,2026-12-10T19:59:09.4481439Z
```

The postmaster matched on both sides of every invocation. `pg_isready` returned 0
when the worker released the slot.
