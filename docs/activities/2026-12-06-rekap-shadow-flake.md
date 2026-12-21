# Rekap shadow flake: `duplicate_mask-completed-match`

Branch `refido/rekap-d1-flake`, based on local `forge` at `df3ebcb`.
Diagnosis only: no shadow code, harness or test file was changed on this
branch. Every probe ran against uncommitted scratch copies that were removed
afterwards.

## Verdict

- **Where the defect is:** in the **test**
  (`tests/integration/test_rekap_shadow.py`). The test stamps the decoy row
  with the wall-clock time at test start. Whether that stamp lands inside the
  sale's attempt window depends on how long Chromium takes to launch and log
  in. The production counting rule and the dummy shop behave as designed.
- **Monday pilot:** this defect **cannot produce a wrong verdict**.
  `earlier_explained` is a day-level diagnostic count. The per-attempt
  verdict comes from the mask, name, category and window filter, and it was
  `match` in every failing run (the assertion on it, line 181, passed before
  line 224 failed). For a real sale that happened before the run started,
  counting it as `earlier_explained` is the correct answer.
- **What the flake hides (F572):** when the decoy falls outside the window,
  the case no longer tests the duplicate-mask guard. A mutant that drops the
  name comparison then still gets `match`.

## F571 — VERIFIED — The decoy's timestamp races the browser launch

`Comparison.run` (`src/business_workflow/operator_run/rekap_shadow.py`)
counts a row as `earlier_explained` when
`row.timestamp < earliest`, where

```text
earliest = min(run_started, attempt.started - skew)        skew = 5 s
attempt.started = reporter started_at, whole seconds only  (now_iso, timespec="seconds")
```

The test adds the decoy with `when=now`, taken a few milliseconds **before**
`ShadowRun` stamps `run_started`. So the decoy is earlier exactly when

```text
floor_to_second(attempt.started) - 5 s  >  decoy time
```

The gap between test start and attempt start is the Chromium launch plus
login, about 4–6 s on this machine. That straddles the 5-second skew, and
the whole-second truncation of `started_at` adds up to 1 s of jitter. Under
load from parallel workers the launch takes longer, which matches the 4/5
and 5/5 failure rates reported on 2026-12-05 evening. It passed at merge
time because launch was faster then.

### Evidence: instrumented runs (original placement)

A tagged probe in a scratch copy of the test printed the `Comparison.run`
inputs and the ledger rows. Times are WIB, synthetic data.

| Run | Decoy | `run_started` | Attempt start | Window start | Result |
| --- | --- | --- | --- | --- | --- |
| 1 | 18:24:41.861 | 18:24:41.873 | 18:24:46 | 18:24:41.000 | pass (decoy inside) |
| 2 | 18:24:57.679 | 18:24:57.694 | 18:25:03 | 18:24:58.000 | **fail 2 vs 1** (decoy 0.321 s before) |
| 3 | 18:25:13.734 | 18:25:13.781 | 18:25:18 | 18:25:13.000 | pass (decoy inside) |

The unmodified test file failed in all 4 runs whose result was captured
(`assert 2 == 1` at `tests/integration/test_rekap_shadow.py:224`). The
scratch copy with the original placement failed 2 times and passed 3 times
later in the evening.

### Evidence: the cause controlled on demand

The scratch copy took two switches. `D1_DECOY` places the decoy at the
sale's own timestamp plus an offset (the shop records the sale at
`/submit`). `D1_DELAY` sleeps before the browser launch to simulate a
loaded machine.

| Decoy placement | Launch delay | Runs | Result |
| --- | --- | --- | --- |
| test start (original) | +6 s | 3 | **3 failed**, `assert 2 == 1` |
| sale − 20 s | 0 | 3 | **3 failed**, `assert 2 == 1` |
| sale + 0 s | +6 s | 3 | 3 passed |
| sale + 0 s | 0 | 5 | 5 passed |
| sale − 3 s | 0 | 3 | 3 passed |

The deterministic, browser-free form drives `Comparison.run` directly with
the two observed gaps from the table above. It runs in 0.04 s (proposed
test below). Results: −4.139 s gives 1 earlier, −5.0 s gives 1, −5.001 s
gives 2 and −5.321 s gives 2.

## F572 — VERIFIED — A late decoy silently disarms the duplicate-mask case

Mutant: in `Attempt.candidates`
(`src/business_workflow/operator_run/rekap_matching.py`), replace
`and row.name == name` with `and True`. The mutant was applied temporarily
and reverted with `git checkout`.

| Test version | Decoy | Mutant result |
| --- | --- | --- |
| current | sale − 20 s (out of window) | verdict still `match`; red only through the incidental `earlier_explained` assert |
| proposed | sale time (in window) | **killed**: `assert 'ambiguous' == 'match'` |

So the current case catches the guard only by accident, through the count
that flakes.

## Proposed fix (for W1, who owns the test file)

This anchors the decoy to the sale's own time, so it is always inside
`[attempt start − 5 s, finish + 6 s]` whatever the launch time. It also
asserts the day counts, so the decoy's position is checked explicitly
instead of through `earlier_explained` alone. No production or dummy-shop
change is needed.

```diff
@@ -78,7 +78,17 @@ def test_shadow_uses_same_session_without_changing_outcome(
     if case == "duplicate_mask":
         decoy = number[:3] + "0" * 10 + number[-3:]
         assert number != decoy
-        ledger.add(operator, decoy, "Decoy Shopper", when=now, lag=0)
+        record = ledger.add
+
+        def record_with_decoy(seller: str, nik: str, *args, **kwargs) -> None:
+            record(seller, nik, *args, **kwargs)
+            if nik == number:
+                # Stamp the decoy with the sale's own time so it always falls inside
+                # the attempt window; only the name can then tell the two apart.
+                sold = ledger.sales[seller][-1].when
+                record(seller, decoy, "Decoy Shopper", when=sold, lag=0)
+
+        monkeypatch.setattr(ledger, "add", record_with_decoy)
 
     monkeypatch.setenv("TASKBOT_REKAP_SHADOW", "0" if case == "switch_off" else "1")
     monkeypatch.setenv("TASKBOT_REKAP_REREAD_SECONDS", "6")
@@ -222,6 +232,10 @@ def test_shadow_uses_same_session_without_changing_outcome(
             SUMMARY,
         ]
         assert payload["days"][0]["earlier_explained"] == 1
+    if case == "duplicate_mask":
+        # Earlier row, sale and decoy; the decoy is in the window but unclaimed.
+        day = payload["days"][0]
+        assert (day["rekap_rows"], day["matched"], day["unexplained"]) == (3, 1, 1)
     if case == "websocket":
```

An equivalent shop-side option is a `decoy` argument on `RekapLedger` that
`WorkerShop` records at `/submit`. Use it if W1 prefers not to patch
`ledger.add`.

**Test-change approval.** This modifies an existing case, so it needs owner
review under the test policy (DEC-057 and DEC-058 precedents):

| Case | Before | After |
| --- | --- | --- |
| `duplicate_mask-completed-match` | decoy at test start; asserts verdict `match`, `earlier_explained == 1` | decoy at the sale's timestamp; same two assertions plus `(rekap_rows, matched, unexplained) == (3, 1, 1)` |

No assertion is removed or loosened. The new assertion is stricter.

Proposed file checks (run as an uncommitted copy): `ruff format --check`
and `ruff check` passed. The `duplicate_mask` case passed in 11 of 12 runs.
The one failure (the third run of the first batch) came after 3.6 s, and
its output was not captured. The nine runs after it, four of them reusing
the same basetemp, all passed. See "Open items".

### Proposed deterministic regression test

`tests/unit/test_rekap_shadow_earlier_boundary.py` pins the counting rule
without a browser. It passes before and after the test fix, because it
documents the production rule that the integration test must respect. It
was run as an uncommitted copy: 4 passed in 0.04 s, and `ruff format
--check`, `ruff check` and `mypy` passed on it. Mutation: removing
`earliest = min(earliest, instant(window[0]))` from `Comparison.run` fails
2 of its 4 cases (killed).

```python
"""Where the shadow's "earlier" boundary falls relative to a same-mask decoy."""

from datetime import date, datetime, timedelta

import pytest

from src.business_workflow.operator_run.rekap_matching import (
    WIB,
    Attempt,
    RekapRow,
    instant,
    masked,
)
from src.business_workflow.operator_run.rekap_shadow import Comparison, Settings

NUMBER = "1234567890123456"
# The terminal reporter stores the attempt start in whole seconds.
START = datetime(2026, 12, 5, 18, 25, 3, tzinfo=WIB)


def row(key: str, name: str, when: datetime) -> RekapRow:
    return RekapRow(
        key * 88, masked(NUMBER) or "", name, "Rumah Tangga", when.date(),
        instant(when), 1,
    )  # fmt: skip


class Reader:
    def __init__(self, rows: list[RekapRow]) -> None:
        self.rows = rows

    def snapshot(self, day: date) -> list[RekapRow]:
        return self.rows

    def search(self, day: date, number: str) -> list[RekapRow]:
        return []

    def detail(self, day: date, row: RekapRow) -> object:
        raise AssertionError("a confirmed sale needs no detail read")

    def wait(self, seconds: int) -> None:
        pass


@pytest.mark.parametrize(
    "decoy_offset,earlier",
    (
        (-4.139, 1),  # observed passing run: decoy inside the skew
        (-5.0, 1),  # exactly at the window start
        (-5.001, 2),  # just outside the 5-second skew
        (-5.321, 2),  # observed failing run
    ),
)
def test_decoy_before_the_window_counts_as_earlier(
    decoy_offset: float, earlier: int
) -> None:
    sale = START + timedelta(seconds=3.4)
    decoy = START + timedelta(seconds=decoy_offset)
    rows = [
        row("a", "earlier shopper", START.replace(hour=0, minute=0, second=0)),
        row("b", "decoy shopper", decoy),
        row("c", "synthetic shopper", sale),
    ]
    finished = START + timedelta(seconds=5)
    attempt = Attempt(
        None, NUMBER, "Synthetic Shopper", "Rumah Tangga", START,
        sale - timedelta(seconds=0.1), finished, True,
    )  # fmt: skip
    comparison = Comparison([attempt], Settings())
    # In the integration test the run starts a few milliseconds after the decoy.
    comparison.run(Reader(rows), decoy + timedelta(milliseconds=15), finished)

    assert comparison.results[0]["verdict"] == "match"
    assert comparison.days[0]["earlier_explained"] == earlier
```

## Suspects ruled out or left open

| Suspect | Status |
| --- | --- |
| Decoy timestamp relative to the attempt window (launch time) | **Cause**, F571 |
| Per-operator ledger ordering | Ruled out: rows are sorted by `when`, and the counts do not depend on order |
| Lag between sale and decoy | Ruled out: both use `lag=0`, and a decoy at the sale's exact time passes |
| Test interdependence | Ruled out for this cause: it fails when run alone |
| Midnight (WIB) | Not observed. Latent hazard: `earlier` is today's 00:00:00. In the first ~10 s after midnight it falls inside the window. If the run crosses midnight, `days[0]` is the previous day. Either way the test fails. W1 could use `now - timedelta(hours=1)` and skip the test within a minute of midnight. |
| Minute boundaries | Ruled out: only whole-second truncation matters |

## Open items

- `switch_off-completed-None` failed once on `forge` (reported by another
  worker; output not seen here). On this branch it passed 5 of 5 runs. That
  case returns before any shadow assertion, so F571 cannot explain it.
  **UNVERIFIED**: the cause is unknown. Capture `-rA` output if it
  recurs.
- One proposed-version run failed after 3.6 s, with output not captured.
  The nine runs after it all passed. A 3.6 s failure is too early to
  reach the shadow, so it is probably the same unknown as the item above
  (browser start or loopback setup). **UNVERIFIED**.

## Commands

All runs used `PYTHON_DOTENV_DISABLED=1`, a scratch `LOCALAPPDATA`, a scratch
`--basetemp` and
`PLAYWRIGHT_BROWSERS_PATH=C:\Users\user\AppData\Local\ms-playwright`. No
PostgreSQL was used.

```text
uv run --locked python -m pytest "tests/integration/test_rekap_shadow.py::test_shadow_uses_same_session_without_changing_outcome[duplicate_mask-completed-match]" -p no:cacheprovider --basetemp=<scratch> -q
```

`uv run --locked pytest` without `python -m` fails to collect with
`No module named 'src'` in this worktree. `python -m pytest` puts the
worktree on `sys.path`.

## Verification

| Check | Result |
| --- | --- |
| `uv run --locked ruff format --check .` | 379 files already formatted |
| `uv run --locked ruff check .` | All checks passed |
| `uv run --locked mypy .` | no issues in 373 source files |
| `npm exec --offline -- markdownlint-cli2` on this note and the findings index | 0 issues |
| Full suite, `forge` `df3ebcb` (detached in this worktree) | 1 failed, 1952 passed, 108 skipped |
| Full suite, this branch at `3bb0fc5` | 1953 passed, 108 skipped |
| `python -m scripts.compare_junit forge.xml branch.xml` | 0 new failures, 0 vanished, 0 added, 0 new skips; 1 now passing |

The branch differs from `forge` only in documentation. The one status
change is this flake itself: `duplicate_mask-completed-match` failed in the
`forge` run and passed in the branch run on identical code. The 108 skips
are the PostgreSQL tests (`TASKBOT_QUOTA_TEST_DB` unset). The comparison
exits 1 because of that status change.

## Progress

- Done: reproduced the failure, built an instrumented loop, controlled the
  cause both ways, confirmed the mutation, wrote the proposed fix and test,
  and wrote this note.
- Left for W1: apply the proposed diff and add the unit test on
  `refido/rekap-w1-stock`, after the owner approves the test change.
- Applied on 2026-12-06 by the coordinator on `refido/rekap-q13-test-fix`,
  after the owner approved Test migration Q13. W1 had merged first, and its
  dummy shop now reads the sale that `RekapLedger.add` returns. The diff as
  proposed returned `None` and failed 5 of 5 runs with
  `'NoneType' object has no attribute 'transaction_id'`. The applied wrapper
  returns the recorded sale. The assertions are as proposed. Results: the
  case passed 5 of 5 runs, and the unit test passed 4 of 4.
