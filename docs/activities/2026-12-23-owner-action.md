# The owner's confirmation for actions that sign in to the shop, 2026-12-23

Branch `feature/owner-action-confirmation` from local `forge` `5214691`. This is step
[I2 of the parity plan](../plans/2026-12-06-plan-cli-api-gui-parity.md#i2--owner-action-confirmation-shared-by-p10-and-p11).
The owner approved it as
[Parity Q14](../plans/2026-11-26-plan-owner-questions-and-answers.md#parity-q14--owner-passphrase-for-actions-that-sign-in-to-the-shop).
Decision: DEC-100.

**Not operational, and nothing uses it yet.** It is off without a verifier, and migration 012 is not
installed in the owner's database. No session export or Rekap capture exists in the API: P10 and P11
add them. Everything below ran on synthetic rows, disposable databases and a loopback API. The shop,
the owner's `.env` and a real passphrase were never used.

## What it adds

| Part | What it does |
| --- | --- |
| `uv run --locked python -m src.api.owner_action_setup` | Asks for a passphrase twice, hidden, and prints one line for `.env` |
| `TASKBOT_OWNER_ACTION_VERIFIER` | A salted scrypt hash that can check the passphrase. Empty means off |
| `POST /v1/owner-actions/challenges` | Opens a confirmation for one action, operator and day. It starts nothing |
| `POST /v1/owner-actions/challenges/{challenge_id}/close` | After a lost answer: is there a job? It starts nothing, and ends the confirmation |
| Migration 012 | The audit of every try. The lock after five wrong passphrases is computed from it |
| [owner_action.py](../../src/controllers/owner_action.py) | `OwnerActions.submit`, the one way for P10 and P11 to queue their job |
| [The GUI dialog](../../gui/src/features/owner_action/mod.rs) | Text, passphrase, countdown, and what every refusal means |

How the owner sets it up, turns it off, replaces a forgotten passphrase and reads the audit is in the
[API guide](../guides/operator-api-guide.md#confirm-an-action-with-the-owners-passphrase).

## The interface for P10 and P11

**API.** The route takes `OwnerConfirmationIn` in its body, extended with its own fields, and calls:

```python
job, created = owner.submit(
    context,
    Target("rekap_capture", operator_id, body.day),
    confirmation(body),
    key=key, client=client, lifetime=lifetime, check=check,
    details={"search": body.search is not None},
)
```

- **The job is for the confirmed target.** `submit` makes it from `Target`, so an action's own code cannot
  name another operator or day. Even a `check` that returns them changes nothing.
- **The worker reads the target from the job** with `Target.of(job)`. A capture that is confirmed at
  23:59 and starts after midnight still reads the confirmed day. P11 must not use today's date, and a
  request without a day is refused.
- `check` refuses what cannot be done now, and returns what it saw for the worker. It runs before the
  passphrase, so such a request costs no try.
- What `check` returns is stored, and so is a digest of `details`. **Never pass the searched customer
  number**: pass that there was one.
- The route adds `OWNER_CHECK` to its documented answers, goes after I2 in
  [switches.py](../../src/api/http/switches.py), and stays away when `app.state.owner_actions` is
  `None`.
- Its path must contain `session-exports` or `rekap-captures`. These paths already get `no-store`, no
  access log of the URL, and errors that never repeat what was sent. Its own new body fields need a
  place in the field list of [errors.py](../../src/api/http/errors.py).
- The worker leaves both kinds alone until P10 and P11 add their handlers.

**GUI.** The screen opens the dialog with `Intent::OwnerAction(Action::Ask(…))`, takes the
confirmation once, sends it with `Api::confirmed_post`, and reports the end with `answered`. After a lost
answer the dialog finds the job by itself, and the screen takes its ID with `take_found`. The screen can
forget a searched number as soon as it was sent. The tests of the dialog do all this with a stand-in for
the export, so they show the whole order.

## How a try is judged

1. The queue takes its lock. The same request again gets its first job, without a passphrase check.
2. The action's own checks, then whether another shop-login job is open.
3. The challenge is used up, whatever follows.
4. In a transaction of its own: the lock, the challenge, the text, the passphrase, and one audit row.
5. Only after that row is stored does the answer say what was wrong, or is the job queued.

| Rule | Reason |
| --- | --- |
| The lock comes from the audit in the database only | A second API process and a restart share it. A counter in memory would give each process five tries |
| The queue's lock covers the check | Six tries at once cannot all see four failures |
| The audit row has its own transaction | A rollback of the request cannot remove the try |
| When the audit fails, a right and a wrong passphrase get the same 503 | Nobody can guess without a trace |
| The queue itself refuses these two kinds without a confirmation | A later route cannot forget the check |
| The API's login can add a row, but not change one, delete one or choose its time | It cannot hide a try or end a lock |

## Agent A's challenges

Agent A's review of `2e688a7` found two real gaps, both fixed:

| Case | Result |
| --- | --- |
| **The code of P10 or P11 confirms operator A and queues a job for B**, or for another day | The first interface allowed it: the action made the job itself. Now the shared part does. A test lets that code name another operator and day, and moves the clock past midnight: the job is for the confirmed ones |
| **After a lost answer, "Check what happened" sent the action again** | If the first request had never arrived, the check would have started the action, signed out a selling session and sent a searched number twice. The check is now a request of its own that starts nothing |
| The answer "it did not start" while the first request is only slow | Closing uses up the confirmation under the queue's lock, so the late request is refused. Both at the same time always agree |
| A second failure before the first request is looked up, such as a migration or grant that changed | The GUI keeps saying that the request may have started, whatever the check answers. An answer without the expected field counts as no answer |

The cases from the task:

| Case | Result |
| --- | --- |
| **Two requests at the same time for one challenge** | One of six is accepted and one job exists. The others get `challenge_reused` or `shop_login_busy` |
| A wrong and a right answer at the same time | One try. The second never helps the first |
| The same request five times at once | One job. Four answers are its repeat, and the audit has one row |
| **At the edge of the lock** | After four failures, three API instances with separate memory send six wrong passphrases at once: one is checked, five are `locked` |
| **Rollback after a failure** | The job is lost, but the try stays in the audit and the challenge stays used up |
| **Restart**, tested as a new API instance | Open challenges end (`challenge_unknown`). The lock and the audit stay |
| **Invalid input that comes back** | Neither values nor invented field names are repeated, also for broken JSON, wrong types, extra fields, and text that is not valid Unicode |
| **Replay** | The stored key and digest are hashes of the request without the passphrase and the typed text. The same request again returns its first job |
| **Audit** | Eight fixed results, an allow-list for the client name, 90 days |
| **Cache** | `no-store` on every answer of these paths, also on refusals and errors |
| **The default OpenAPI document** | Byte for byte the same as on `5214691` |

A planted passphrase, verifier, hash and typed text were searched for in every answer, the audit, the
job row, the logs and the process output. None appeared.

## In the GUI

- The start button works only when the text matches and the passphrase has 12 characters. The API checks
  both again.
- **The passphrase is wiped** when the request is sent, on Cancel, Escape, another page, **Lock**, a
  hidden window and after two minutes. It is never remembered, and other programs that read the window
  see only dots. Undo cannot bring it back.
- **A lost answer is not called "nothing was started".** The dialog says that the action may have started.
  **Check what happened** finds out, without the passphrase and without sending the action again.
- During a lock the dialog shows the minutes that are left. Without a verifier or migration 012 it says
  so and opens the guide.

No screen opens the dialog yet. In a normal build it is compiled but cannot be reached.

## Limits

- The passphrase proves that somebody knew it, not who. TaskBot keeps the Windows account of the API and
  the name that the client gives itself.
- A program that already runs as the owner's Windows user could read the keyboard while the owner types.
  I2 does not protect against that. It stops an agent, a script or an old request that has only the
  token.
- Whoever has the token can lock owner actions for 15 minutes with five wrong passphrases. Runs, sales
  and recovery are not affected.
- The database administrator can change the audit.
- "It did not start" is final for one API process, which is how TaskBot runs. A second API on the same
  database has its own confirmations, so ask the one that got the request.
- There is no terminal command for a confirmation. A person can use Swagger.

## Verification

All with synthetic data on this PC: a loopback shop, a loopback API and disposable test databases whose
names were checked against the allow-list. The Python code is that of `1d24424` and the GUI that of
`793149f`. The later `6588fc2` changes one older test only.

| Check | Result |
| --- | --- |
| Red first | The tests for Agent A's two cases failed before the fix: 6 in Python |
| The confirmation, `test_api_owner_action.py` and `test_owner_action.py` | 120 passed: 90 with PostgreSQL and 30 without |
| Operation matrix, switches and API documents | 83 passed: 41 default and 24 switched operations |
| Full Python suite with PostgreSQL, in parts, each with its own database | 5,308 passed, 4 skipped. The four need the Windows right to make symlinks. The count includes the two rows above |
| Golden master | PASS, 7 pairs, 56 business file comparisons |
| Harness | PASS: `api_direct`, `api_parity`, `api_db_settlement` and `api_input_settlement` |
| Deliberate mistakes | 122 of 122 caught: 68 in Python and 54 in the GUI. Examples are a lock that restarts with every try, an audit row in the request's own transaction, a job for another operator, a check with a new key, and a failed check that reads as "nothing was started" |
| GUI | 455 passed. Format and clippy are clean for the default and `fixture` builds |
| `ruff format`, `ruff check`, `mypy` (447 files), Markdown lint | Clean |

The first rounds of deliberate mistakes missed seven, four of 57 in Python and three of 54 in the GUI.
Each got a test:

- in Python: a lock counted from the oldest failure, a try during the lock that makes it longer, another
  open shop-login job that is not looked at, and a verifier that a log could show;
- in the GUI: a check before anything was sent, buttons pushed out of a small window, and a wiped
  passphrase that Undo brings back.

One GUI test found a real fault: Escape took the keyboard focus off **Check what happened**. The check
now gets it back.

The full suite found one older test that queued a session export without a confirmation. The queue refuses
that now, as intended. The test gives a confirmation, and its checks are unchanged.

**The suite did not run in one go.** The PC went down without warning between 16:32 and 16:58, for an
unknown reason, and the test database stopped once more at 17:33 after a Ctrl+C in its console. The first
17 parts had finished before that and count, because neither the code nor their tests changed. All other
parts, the golden master and the harness ran afterwards. Two harness cases had timed out beside the
suite. They are not counted, and all four then ran one at a time. Three tests that read the archived
golden folders ran on their own, because the scratch profile has no archive.

Thirteen synthetic images of the dialog were checked, in the light and dark theme and at a narrow
width. Nobody has looked at it on a real screen. In the light theme the ring around a focused main button
has the button's own colour, so it cannot be seen. That is so in the whole app and was not changed here.

## Rollback

Empty `TASKBOT_OWNER_ACTION_VERIFIER` and restart the API. For an older version, go back to `5214691`: it
ignores the new table and the new variable. The
[undo script](../../db_query/migrations/012-owner-action.undo.sql) removes the audit, and with it a
running lock.
