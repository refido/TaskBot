# The Rekap check settings each run really had, 2026-12-23

Branch `feature/rekap-run-policy` from local `forge` `a00d6ca`. This is parity package
[P4, phase A](../plans/2026-12-06-plan-cli-api-gui-parity.md#p4--rekap-shadow-policy-and-diagnostics-view-g05g07),
approved as Parity Q8. It is read-only: a run records its settings, and the API, the terminal client
and the GUI show them. Phase B, choosing the check per run, is not built and has no input anywhere.

No migration, switch, route, database query or shop request was added.

## What is shown

`GET /v1/runs/{run_id}/summary` has one new optional block, `rekap_policy`:

| `status` | Meaning | `limits` | `limits_used` |
| --- | --- | --- | --- |
| `on` | The check runs after the last customer | The seven limits the check has | `true` when it started to read Rekap Penjualan, `false` when it ended before that, `null` while unknown |
| `invalid_limits` | Switched on, but a limit is not valid, so nothing is read | `null` | `null` |
| `not_started` | Switched on, but the check could not start; the run sells without it | `null` | `null` |
| `off` | Switched off | `null` | `null` |
| No block | The run did not record it. This never means "off" | – | – |

The GUI shows it on the run page under **Summary**, as **Rekap check settings · On**, **Off** or
**Not recorded**, with one sentence of explanation and the limits with their units.
`scripts.taskbot_api runs summary` prints the same block as JSON.

The logging part of P4 (G07) was already built as `GET /v1/diagnostics/logging` and the GUI card
under Settings (DEC-063, DEC-064). Nothing was added to it.

## F825 · VERIFIED · No run says which Rekap limits it had

Before this change three things could mislead a reader:

- The switch was read when the account started and the seven limits only after the last customer.
  Neither was kept.
- The API shows a run's shadow results only while **its own process** has `TASKBOT_REKAP_SHADOW=1`.
  After a restart with another value, the same run looks different.
- When the check could not be created, the run sold without it and no report file said so.

The new block closes the first and the third. The second stays for the results themselves. The
policy does not depend on it, and the GUI says why the results of a used check are missing.

## How it works

- **The run writes it, once, before login.** `rekap-policy.json` in the operator's report folder
  holds the run ID, the operator ID, the status and the limits. The file appears in one step, so a
  reader sees all of it or nothing.
- **The recorded limits are the ones in use.** The check now reads its limits once, when the account
  starts, and uses that same object after the last customer. A change to the environment in between
  has no effect on either.
- **The check itself says whether it used them.** `rekap-shadow.json` has a new key,
  `limits_used`.
- **A failed write changes nothing else.** The run logs `account.rekap_policy_unrecorded` and sells as
  usual. A limit that is not valid is still refused after the last customer, as before, so
  start and login fail at the same moments as they did.
- **The API reads the record only.** It never looks at its own environment for this block.

`src/shared/rekap_policy.py` holds both the writer and the reader. The plan named
`src/api/rekap_policy.py`, but the sale workflow writes the record and may not import the API.

### Why "off" is not always recorded

Agent A decided this (DEC-098). With the check and Rekap settlement both off, a run writes no new
file, so its report files stay byte for byte as they were. That is what the golden master and
`api_parity` compare. TaskBot has no reliable version mark in a report, so such a run cannot be told
from an older one, and the honest answer is "not recorded". With settlement on, "off" is recorded.

### The OpenAPI exception

Shared rule 5 of the parity plan and the P4 test line ask that the OpenAPI document stays the same
while every switch is off. This change adds an optional block to it, so it breaks that rule as
written. The implementer reported this only as a risk at the review. It should have been a question
before the work started.

A switch cannot solve it. A switch belongs to the API process, but the record belongs to a run on
disk. An API that starts with every switch off must still show the record of an older run that had
the check on. If the document then left the block out, the API would send something that Swagger and
the drift test of the GUI cannot see.

**The owner approved a limited exception on 2026-12-23** (DEC-098): the optional block is documented,
so that Swagger and the GUI can check it. It covers these three parts of both documents and nothing
else:

- the optional property `rekap_policy` of `RunSummaryOut`;
- the schema `RekapPolicyOut`;
- the schema `RekapLimitsOut`.

Proof that nothing else changed, made in a copy outside the repository:

| Check | `openapi.json` | `openapi-all-switches.json` |
| --- | --- | --- |
| Generated again from the code of `a00d6ca` and of `435ec86` | Same bytes as in Git | Same bytes as in Git |
| The three parts removed from the new document | Same bytes as `a00d6ca`, 249,938 | Same bytes as `a00d6ca`, 341,835 |
| Only two of the three removed, each way | Differs, as it must | Differs, as it must |
| Paths | The same 35 | The same 53 |
| Required fields of `RunSummaryOut` | The same | The same |

What stays byte for byte the same with the check and settlement off: the report files, the summary
that the API sends, and its `ETag`.

A version without the schema was built and tested in between (`6cd3494`) and taken back after the
owner's answer (`d467e62`). The files after that are exactly those of `435ec86`.

### Privacy and damaged files

Only the fixed status and seven small numbers can leave the reader. A record is dropped whole when:

- it belongs to another run or operator;
- it has an unknown status, a missing or extra limit, or a value that is not a whole number from 0
  to 99,999;
- it is cut off, too large, a folder, or reached through a link that leads out of the report folder.

Other keys in the file are ignored and never shown. The summary then has the same bytes and `ETag`
as without a record.

## Verification

All with synthetic data on this PC: a loopback shop, a loopback API and disposable test databases
whose names were checked against the allow-list. The application code is that of `b73bf1a`. After the
owner's answer the whole tree was again that of `435ec86`, so these results hold for it.

| Check | Result |
| --- | --- |
| Red first | The record, the run, the HTTP and the GUI tests each failed before their code existed |
| New tests, `tests/contract/test_rekap_policy.py` | 65 passed. They run the real `AccountRunner` and reporter, and a real HTTP server whose own settings are the opposite of the run's, in both directions |
| Real browser, `test_rekap_shadow.py` | The 10 end-to-end cases also compare the recorded limits and their use, and passed |
| Operation matrix | Passed: 59 operations, with the block compared in the summary check |
| Full Python suite with PostgreSQL, in 33 parts, each with its own database | 4,974 passed, 4 skipped. The four need the Windows right to make symlinks. That is the 4,909 of W18 plus the 65 new tests |
| Golden master | PASS, 7 pairs, 56 business file comparisons |
| Harness `api_direct`, `api_parity`, `api_db_settlement`, `api_input_settlement` | PASS. The two settlement cases go through the real API, worker and browser, and now require the status `off` in the summary |
| Deliberate mistakes | 39 of 39 caught: 33 in Python and 6 in the GUI. Examples are the API's own settings instead of the run's, an old report called "off", limits read twice, and a followed link |
| GUI | 405 passed. Format and clippy are clean for the default, `bench` and `fixture` builds |
| `ruff format`, `ruff check`, `mypy` (431 files), Markdown lint | Clean |

The first full run had two failures, in `test_fraud.py` and `test_synthetic_page.py`. Both ran out
of their own short time limits, 100 ms and 20 s, while other heavy work ran on the PC. Both groups
passed when repeated whole, 355 tests. Three tests that read the archived golden folders were
run on their own, because the scratch profile has no archive. The 4,974 include both.

Synthetic images of the GUI section were checked in the light and dark theme and at a width of 640
points: used, used without results, not valid and not recorded. They were drawn from the GUI's own
output in a private copy and are not in the repository. Nobody has looked at it on a real screen.

## Limits

- Reports from before this version stay "Not recorded". Nothing is filled in afterwards.
- `limits_used: true` means that the check started to read. Whether it found every sale is in the
  shadow results.
- A run that is killed keeps `limits_used: null`, because the check never ended.
- The OpenAPI documents gain the optional block and its two schemas, also with every switch off
  ([the owner's exception](#the-openapi-exception)). There is no new operation, so the operation
  matrix keeps its 59 rows, and its summary check now compares the whole block.
- **Rollback.** Return to `a00d6ca`. Older code ignores the new file and the new key.
