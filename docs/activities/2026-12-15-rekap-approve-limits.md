# Approve the Rekap matching limits

On 2026-12-15 the owner answered
[Rekap pilot Q3](../plans/2026-11-26-plan-owner-questions-and-answers.md#rekap-pilot-q3--approve-the-rekap-matching-limits):
the owner confirmed that both read limits of pilot 6 had the default values and approves 5
seconds and 300 seconds ("ya keduanya pakai default, saya setuju 5/300 detik"). This records
the effective values only. Whether `.env` names `TASKBOT_REKAP_SKEW` or
`TASKBOT_REKAP_WINDOW_SECONDS` was not stated, and agents do not read `.env`. Recorded as DEC-088. Pilot 6 matched all 200 confirmed sales with
these limits ([F770](2026-12-15-rekap-shadow-pilot-6.md#f770--verified--pilot-6-compared-every-sale-with-rekap)).

## What changed

[`rekap_settlement.APPROVED`](../../src/business_workflow/operator_run/rekap_settlement.py)
is now `Approval(Policy("pilot6-2026-12-15"), skew=5, window_seconds=300)`.

- **Sold only.** The policy has no stock rule and no no-sale rule, and `no_sale_enabled` is
  false. Settlement can decide sold or hold, never not sold.
- **Exact limits.** `approved_policy` returns the policy only when the limits read at start
  are exactly 5 and 300. Any other value gets no policy, so a run or `scripts.rekap_reconcile`
  refuses to settle, as before the approval.
- **Still switched off.** Nothing settles until the owner applies migration
  `007-rekap-settlement.sql` after a backup. Every settlement write then needs
  `TASKBOT_REKAP_SETTLEMENT=1` and `TASKBOT_QUOTA_DEFERRED_EVENTS=1`: in a run with
  `TASKBOT_REKAP_SHADOW=1`, or with `scripts.rekap_reconcile --apply` and
  `TASKBOT_REKAP_RECOVERY=1`. Without `--apply`, or with `--apply` while settlement is off,
  the command writes nothing (`--apply needs TASKBOT_REKAP_SETTLEMENT=1`). Agents ran no live
  action, migration or switch.
- The rule version stored with each settlement is `pilot6-2026-12-15`.

The other items of owner gate 3 in the
[settlement plan](../plans/2026-12-06-plan-rekap-settlement-continuation.md#owner-gates-and-supervised-pilots)
stay with the owner: a small supervised run with settlement on, and the comparison of every
outcome before wider use.

## Test mapping

Two tests relied on the state before approval. One is replaced, one gets the refusal it
checks by a named cause. No other test changed.

| Before | After | Assertions |
| --- | --- | --- |
| `test_the_released_code_has_no_approval_yet` | `test_the_released_approval_is_the_owners_pilot_6_limits` | `APPROVED is None` becomes `APPROVED == Approval(Policy("pilot6-2026-12-15"), 5, 300)`, with no stock rule, no no-sale rule, the no-sale switch false and rule version `pilot6-2026-12-15` |
| same | `test_the_real_default_limits_get_the_approved_policy` | `approved_policy(Settings()) is None` becomes: with both variables unset, `Settings.from_environment()` gives 5 and 300 and gets the approved policy. `Settings()` and explicit `5` and `300` get it too |
| (new) | `test_limits_the_owner_did_not_approve_get_no_policy` | Skew and window from the environment, 4/300, 6/300, 5/299, 5/301 and 0/900, give no policy |
| `test_default_dependencies_refuse_until_packages_are_joined` (in `test_rekap_reconcile_command.py`) | same name, cases `no_approval` and `other_skew` | Same assertions: exit `EXIT_REFUSED`, no shop login. The message check `This build lacks the` is narrowed to `This build lacks the owner-approved settlement policy`. The case sets `APPROVED` to `None` or `TASKBOT_REKAP_SKEW=6` |

The P1 and P4 packages have been joined since December 14, so the command test passed only
because of the missing approval. With the approval the command went on to a database lookup,
which the test forbids, and the full suite failed there (1 failed, 3764 passed). With the
change, 104 of 104 pass in that file.

`test_without_an_approved_policy_nothing_is_read` and the other tests that set `APPROVED` to
`None` or to a test policy are unchanged. `test_an_approval_holds_only_for_its_own_read_limits`
still covers a test policy.

## Verification

Windows 11, separate worktree without real dotenv files, synthetic data only.

- Focused: `test_rekap_settlement_run.py`, `test_rekap_settlement_table.py` and
  `test_rekap_in_run_settlement.py`, 84 passed.
- Mutations: with `APPROVED = None`, 2 of the 7 approval tests fail. With the window at 301,
  3 fail. When `approved_policy` ignores the limits, the `other_skew` case of the command test
  fails. The file was restored after each.
- Ruff format and check clean. `mypy .`: no issues in 378 source files.
- Full suite, `uv run --locked python -m pytest`, three runs:
  1. Before the command test change: 3764 passed, 202 skipped, 1 failed, the command test
     described above.
  2. After it: 3765 passed, 202 skipped, 1 failed. The failure was
     `test_terminal_client.py::test_ambiguous_write_prints_the_replay_key`, from F772 below, in
     code this change does not touch. That test then passed 5 of 5 alone, and its file 138 of
     138.
  3. On the final code, after a comment-only edit in `rekap_settlement.py`: 3766 passed,
     202 skipped, 0 failed.
- PostgreSQL tests on the synthetic cluster (port 55432, `cluster_name` `taskbot_phase1`
  checked), each file on its own new `taskbot_quota_test_*` database, dropped afterwards:
  settlement run 3, settlement 2, batch fence 31, quota receipts 11. All 47 passed.
- Golden master, `tests/harness/replay_external.ps1 -Mode golden` into a new folder under the
  Phase 1 verification directory, dotenv loading off: PASS, 7 pairs, 56 business-file
  comparisons, both operator tables and diagnostic signatures. Raw comparison passed for all
  7 cases. Recovery `[2, 0, 1]` to `[3, 1, 0]`, second drain identical.

## F772 · VERIFIED · A replay key made only of digits is printed masked

Incidental, not part of this change. The terminal client makes a replay key from the date and
`secrets.token_hex(8)` ([`terminal_client.py`](../../src/api/terminal_client.py)). When all 16
hex characters are digits, about 1 key in 1,850, the customer-number masking of the output
treats them as a customer number. The hint `Resend the same command with --replay-key ...`
then shows `572943****136904` instead of the key, so the operator cannot resend with it.
`test_ambiguous_write_prints_the_replay_key` failed once in the full suite on such a key. The
code is unchanged from `forge`. A fix, for example a key with a letter in a fixed place, is a
separate task.
