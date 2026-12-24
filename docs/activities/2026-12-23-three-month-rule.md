# Three-month rule and monthly history, 2026-12-23

Branch `feature/monthly-anomaly-rule` from local `forge` `ad1d73d`. This builds steps 1, 3 and 4
of the [monthly history plan](../plans/2026-11-25-plan-database-customer-selection.md#anomaly-rule-and-monthly-history--status-2026-12-23).
The rule is the owner's (Database Q16 and Q23). Decision: DEC-097.

**Not operational.** Nothing is installed in the owner's database, and no history exists there.
The rule starts with [the owner's steps](../guides/three-month-rule.md), and cannot hold anyone
back before three complete months are recorded: 1 April 2027 at the earliest. Everything below
ran on synthetic rows, a disposable database and the dummy shop.

## What changed for the owner

| Situation | Before | With migration 010 |
| --- | --- | --- |
| A customer reaches **Max kuota** | Only the latest status is stored (F812) | The WIB month is remembered as well, in the same transaction |
| Three complete months in a row at the limit, without a sale | The customer comes back every month | Left out of the database queue, with the reason in the preview |
| Who waits | Nobody could tell | **Queue preview → Owner review** in the GUI, `customers anomalies` in the terminal, `GET /v1/operators/{operator_id}/anomalies` |
| Bringing one back | – | Only by an explicit decision for one reviewed customer |

Without the migration nothing changes. Manual lists are not filtered: the rule is about the
database queue.

## How it works

The module [customer_anomalies.py](../../src/database/customer_anomalies.py) owns the
[three tables](../../db_query/migrations/010-customer-month-history.sql) and the
[query](../../db_query/queries/customer-anomalies.sql). The rest of TaskBot sees four functions:
record an outcome, read the history, add a return and read a return.

- **A month counts** when it was recorded from its first instant, is over, has a limit and has no
  confirmed sale. The current month never counts.
- **A month without a record is unknown.** It breaks the streak and is never read as "no sale".
- **Confirmed sales** of any operator count: receipts minus voids, sales synced by hand without
  their own receipt, and the two sale times on the customer's rows, which cover sales from before the
  receipts.
- **A streak belongs to the customer**, also after a move to the other operator.
- **A flag stays** until the owner decides. A sale found later inside the three months removes it,
  because the rule is then no longer met. A sale after them does not.
- **A return** starts the count again with the next full month. This is an assumption, not an owner
  answer ([Database Q28](../plans/2026-11-26-plan-owner-questions-and-answers.md#database-q28--hitungan-setelah-kustomer-dikembalikan)).

### When something is missing

| Missing | What happens |
| --- | --- |
| Migration 010 | Rule off, everything as before |
| A right to record a limit | The status is stored, a warning is logged, and that customer's month stays unknown |
| A right to record a hand-synced sale without a receipt, or its time | The whole report is refused with the way to repeat it. A sale from the worker always has a receipt and is not affected |
| The preview login's right to read the history, or one of its tables | Before the first three complete months: the queue works as before. After that: no database queue, because it could offer a customer whom only the owner returns |
| Three complete months | `collecting`, with the first possible day |

### Who may decide

TaskBot has no user accounts. The API listens on this PC only and trusts the holder of one token,
which is the owner's (Structure Q7). So "only the owner" means here:

- nothing in TaskBot returns a customer by itself;
- a decision names one review by a random ID and carries the fingerprint of the row that was
  shown, so an old list or a changed customer is refused (404 or 412);
- the GUI asks again with **Keep waiting** in focus, the terminal asks for a typed confirmation,
  and the API needs the literal `decision`;
- `source` is only the client's own label. It does not prove who decided.

No customer number is in a URL or in the API log, and `mask_nik` applies.

## Counter-examples from Agent A

| Case | Result |
| --- | --- |
| Is the limit recorded on the worker's normal path? | Yes. The harness case `api_db_anomaly` runs the real API, supervisor, worker and browser against the dummy shop. The worker met the limit and the month was in PostgreSQL |
| A login with part of its rights | Real in the first version: the status was lost with the history. Now the status is stored |
| **Customer A waits since April. In May a sale of customer B cannot be recorded. In June A is back in the queue** | Real in the second version, which moved the start of the recording for everyone. Now B's report is refused and A still waits |
| A change between reading the review and storing the decision | Ends like a change right after the decision. Tested for a sale, a limit and a move to the other operator |
| An old decision sent again | Returns the first decision and never releases a new streak |
| A list that is not empty while the rule is stopped or still collecting | Possible, because of months of the other operator. All texts now say so |
| **A receipt of another outcome, or of the other operator, at the moment of a sale synced by hand** | Real until `a4d68fd`: the sale was taken for one with a receipt and was forgotten, so its customer could be held back. Now only a sale receipt of the same operator explains it, with the same status check as the query |
| Customer data for every login | No. `PUBLIC` reads only `taskbot_month_recording`: two table names and two times |

The search for more cases like A and B found two others, both fixed: a preview login that lost its
rights released everyone, and a hand-synced sale from before the start of its table was forgotten.

## Historical evidence

No earlier month can be proved from the database. The operator tables keep the latest status only
(F812), and receipts record sales, not limits. The 2026 report files may hold the limits, but they
were not opened. The owner answered Database Q27 no on 2026-12-23 (DEC-101), so nothing is filled in.
The history starts empty and counts from the first full month after the installation.

## Speed

Medians on the test cluster, 20,000 customers per operator unless noted.

| Operation | Without 010 | With 010 |
| --- | --- | --- |
| Store one status | 1.2 ms | 1.4 to 1.8 ms with two years of history |
| Read the queue | 521 ms | 501 ms with an empty history |
| The rule alone, 5,000 customers, 24 months, 10% at the limit | – | 0.15 s |
| The rule alone, 122,000 months at the limit and 192,000 receipts | – | 1.0 s |

The first version of the query needed 5 seconds for the last row. It now looks for sales only where
three limits follow each other. Q24's index rule was not needed.

## Verification

Code tip `5d8b441`, on Windows with PostgreSQL 18, without a dotenv file. Every database name was
new and matched the allow-list before the run. Only documents were committed after this tip.

| Check | Result |
| --- | --- |
| Full Python suite with PostgreSQL, 13 parts at the same time, each with its own database | 4,899 passed, 0 failed, 4 skipped. The four need the Windows right to make symbolic links |
| `ruff format --check`, `ruff check`, `mypy` | Clean, 429 files typed |
| GUI: `cargo fmt`, `cargo test`, three `clippy` runs | Clean, 400 passed, 5 ignored, at `955ba96`. The GUI did not change after it |
| Harness case `api_db_anomaly` | PASS. The held customer was never looked up in the shop. No customer number in the API log |
| 13 more harness cases: direct, crash, sequence, parallel and isolated batches, database selection, limits, settlements, recovery | PASS |
| Golden master | PASS, 7 pairs, 56 business file comparisons |
| The commands of the owner guide, exactly as written | Ran on a test database: backup, install, rights and stop. A second install and an undo with history are refused. Both backups restore, from before the migration and with history |
| 116 deliberate mistakes in the rule, the routes, the migration and the GUI | Every one makes a test fail. The ones that first went unnoticed led to new tests or to less code |

The first full run, on an earlier tip, had 3 failures: tests with a fake database cursor did not know
the new write. They now say that they run without the migration.

What the tests simulate: three and four months at the limit, a missing month, a partly recorded
month, sales on both sides of midnight in WIB and UTC, receipts that arrive late, voids, sales
synced by hand, a repeated report, both operators, a stopped and a restarted recording, missing
rights, and a decision that meets a change or a second decision.

## Limits and what is left

- The dummy shop shows the limit page. The real page is the one TaskBot already recognises, but no
  real limit was recorded yet.
- `void-sale` refuses a sale after the quota was reset in a later month. That is older behaviour.
  Such a sale keeps counting, so its customer is not held back.
- A sale that is synced by hand before its receipt arrives keeps counting after a later void, so its
  customer is not held back.
- A customer who is only on a manual list is not filtered.
- The two new routes are default operations and are in the operation matrix. The 18 operations
  behind switches joined it later the same day ([W18](2026-12-23-api-operation-matrix.md)).
- Database Q28 (count after a return) waits for the owner. Q27 is answered: earlier months are not
  filled in (DEC-101).
