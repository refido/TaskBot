# Stable tests, 2026-12-22

W17, branch `test/stable-suite` from `forge` `55db63f`. The work crossed
midnight, so some runs are from 23 December. Nothing ran against the real shop, the real database
or the real journal. The [migration plan](../plans/2026-11-29-plan-playwright-test-migration.md#owner-decisions)
holds the list of items.

## Result

| Item | State | Before | After |
| --- | --- | --- | --- |
| F772, replay key of digits only | Fixed | The key was printed masked, so it could not be resent | 0 of 200,000 keys masked, half of them drawn as digits only |
| F791, PostgreSQL files share a database | Fixed | 19 files on one database: 52 bad results forward, 53 in reverse | 358 passed in both orders, nothing left behind |
| F792, redaction after a PostgreSQL file | Fixed | A dummy PIN stayed registered for the whole process | Each test forgets what it registered |
| Runs across local midnight (F817) | Fixed | 11 failures at 00:02:30 and 13 at 00:03:40, real clock | All passed at the same moments |
| F755, detach hint | Closed | 9 of 60 failed under load | 60 of 60 passed under load |
| F755, one hang | **Open** | Seen once | Not seen in 30 more loaded runs. Cause unknown |

No assertion was changed or removed. No test ID was removed. The only production change is the
replay key.

**Followed up on 24 December:** [the whole suite in one session](2026-12-24-stable-suite.md), after nine larger changes.

## F772

`new_idempotency_key` in `src/api/terminal_client.py` ended in 16 hexadecimal characters. A draw
without a letter looks like a customer number, and the output masks it. The random part now has a
fixed `k` in the middle. It keeps its 64 random bits, and the API accepts the new length.

`test_a_replay_key_drawn_as_digits_only_can_be_resent_as_printed` resends the key exactly as the
command printed it. It failed before the fix.

## F791

`test_quota_receipts_postgres.py` left the unlogged table `OPERATOR_99`, which has no customer
column. Later files read every operator table and failed on it. Other files left valid operator
tables, receipts and voids.

Each fixture that creates such tables now drops them by name, without `CASCADE`. `OPERATOR_99` is
dropped in its own test. The three fixtures that share an open connection roll it back first, so a
failed test cannot leave tables either. A broken statement was added on purpose to the 34 tests
that use those fixtures, and nothing was left.

A first draft dropped every new object after each file. It was never committed. It could have
removed objects that another process had just created.

| 19 PostgreSQL files and the redaction test, one session, one database | Forward | Reverse |
| --- | --- | --- |
| `55db63f` | 42 failed, 10 errors, 306 passed | 43 failed, 10 errors, 305 passed |
| This branch | 358 passed | 358 passed |

Fourteen of the files use the shared database. The other five create their own databases, which was
recorded from the connections that each file opened. Without the opt-in, 266 tests skip and no
connection is opened.

The smallest pair is `test_quota_receipts_postgres.py` and then
`test_held_item_survives_retry_finish_and_retention`: 1 failure before, 12 passes after.

## F792

The application remembers registered credentials until its process ends. That is on purpose and did
not change. In the tests, a dummy PIN then redacted part of a synthetic ID in a later file.

A fixture in `tests/conftest.py` gives every test its own copy of the set.
`test_a_registered_credential_is_forgotten_after_its_test` runs twice and failed on its second run
without the fixture.

## F817 · VERIFIED · Settlement tests fail in the first minutes of a day

`recent_start` said that it stayed inside one WIB day, but it returned "four minutes ago". Just
after midnight, the attempts of one test were on two days. Settlement holds such a sale for
review, which is correct, so the tests failed and the product did not.

- **Tests without a browser** now use a fixed noon on 18 November, through `fix_clock` in
  `tests/harness/settlement_run.py`. It sets the clock of four modules. Leaving out any one of
  them makes tests fail. Five more modules were tried, made no difference and were left out.
- **Four browser test files** cannot do that, because Firefox and the dummy shop use the real
  clock. Their tests wait when they would start between 23:57 and 00:01:30 WIB, for at most four and a
  half minutes.
- **New test.** `test_a_run_across_midnight_holds_only_the_sale_on_both_days` settles the sale
  before midnight and holds the one that crosses it. It fails if the product drops that rule. The
  older midnight tests are unchanged.

| `test_rekap_settlement_run.py`, real clock on 23 December | 23:59:50 | 00:02:30 | 00:03:40 |
| --- | --- | --- | --- |
| `55db63f` | 98 passed | 11 failed | 13 failed |
| This branch, before the new test had its second case | 99 passed | 99 passed | 99 passed |

It also passed at seven simulated times, including 1 January 2027 at 00:02:30. The final version,
with 100 tests, was repeated at three of them.

**Limit.** The browser files did not fail on `55db63f` when they crossed the real midnight: 70 of
70 passed. A failure needs the sale on one side of midnight and its check on the other. With the
Python clock simulated at 23:59:58, seven of their tests failed there. With the wait, the same
seven passed.

## F818 · VERIFIED · A reconcile test passed only after other tests

`test_fake_sessions_register_no_private_values` failed when it ran alone on `55db63f`. Its database
manager registers a password, and the test counted that as one from a shop session. It passed in
the suite because an earlier test had registered the same password. The manager is now created
before the count starts. The assertion is unchanged.

## F819 · PARTIAL · A CAPTCHA success test can fail on a busy machine

`test_browser_success_detector_observes_captcha_stage_only[chromium-selector]` failed once, on
`55db63f`, while more than 15 test sessions ran at the same time. `check_success` returned `False`.
It is the first browser test in its file, and the product gives the first element lookup 250 ms, so
a slow browser start is the likely cause. That is not proven. It passed in 60 later sessions, 20 at
a time. Nothing was changed for it.

## F755 measured again

30 invocations of both `test_interrupting_*` tests, ten at a time, with a median CPU load of 80%:
60 passed. Firefox left out the detach hint in 17 of the 60. Before
[F779](2026-12-20-recovery-handoff.md#f779) each of those would have failed, so the load was enough
to show the problem.

`test_operator_beforeunload_cannot_interrupt_the_reader[interrupt_get]` ran in the same 30
invocations and passed each time. Its one hang stays unexplained. Record the assertion text if it
returns.

## Checks

On `172953f`, with synthetic records and no `.env` file in the worktree. PostgreSQL was the local
test cluster `taskbot_phase1`. Before each run its identity and the database name were checked
against the allowed pattern. The commit after it changes documents only.

| Check | Result |
| --- | --- |
| `ruff format --check .`, `ruff check .`, `mypy .` | Clean, 415 files typed |
| Whole suite in one session on one test database, with the harness tests | 4707 passed, 4 skipped, because Windows made no symlinks |
| Every test file in its own session, no database | `55db63f`: 4400 passed, 270 skipped. Branch: 4411 passed, 270 skipped |
| Comparison by test ID | None missing, none with another result, 12 new |
| PostgreSQL files in reverse order on one database | 358 passed. The forward order is part of the whole suite and was also run alone, before the rollback and the shorter clock list |
| Golden master, `replay_external.ps1 -Mode golden` | PASS |
| Harness cases `api_db_settlement` and `api_input_settlement` | PASS |
| Ten mutations: midnight rule, key letter, two of the value copy, midnight wait, F818, and each of the four fixed clocks | Each failed at least one test |

- The branch runs per file, the golden master and the harness cases used the commit before
  `172953f` was amended. Only `test_rekap_settlement_run.py` differs, by one new case. That file
  then passed again, with 100 tests.
- The first version of the new midnight test did not notice when the product rule was removed. It
  now has a second case, a sale just before midnight, which does.

### New tests

| Test | Cases |
| --- | ---: |
| `test_a_replay_key_drawn_as_digits_only_can_be_resent_as_printed` | 1 |
| `test_a_registered_credential_is_forgotten_after_its_test` | 2 |
| `test_a_run_across_midnight_holds_only_the_sale_on_both_days` | 2 |
| `test_a_test_starts_only_when_its_day_has_room` | 7 |
