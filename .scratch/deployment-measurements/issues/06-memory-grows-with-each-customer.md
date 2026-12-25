# 06 · The backend's memory grows during a run, an estimated 5 MiB for each customer

Status: needs-info

Follow-up of [GitHub #22](https://github.com/refido/TaskBot/issues/22).
[F852](../../../docs/activities/2026-12-25-deployment-measurements.md#f852--verified--memory-grows-with-every-customer-of-a-run)

## What happens

Two operators with 100 customers each, median of five runs: the private memory of the backend grows by 831 MiB (817 to 859) in
ten minutes, from 1,065 MiB in the second minute to 1,896 in the twelfth. The highest value is 1,976 MiB. It is given back when
the run ends.

**Estimate:** 5.3 MiB (5.2 to 5.4) for each customer. It assumes that the work goes on at the same speed during the whole run, and
does not count the customers of those ten minutes.
[Formula and check](../../../docs/activities/2026-12-25-deployment-measurements.md#f852--verified--memory-grows-with-every-customer-of-a-run)

No budget exists for the backend, so this is no missed limit. Runs of more than 200 customers were not measured.

## The cause

Most of the growth in the Python process that sells comes from a flaw in Python 3.14.0 to 3.14.6: `asyncio.wait` keeps
everything that ever waited for a signal that never comes. Every Playwright call waits for such a signal. TaskBot runs on
3.14.2. Fixed in Python 3.14.7
([report](https://github.com/python/cpython/issues/152569)), and Playwright leaves it to Python
([report](https://github.com/microsoft/playwright-python/issues/3148)).

In five pairs of runs with 16 customers each, that process grows by 43.3 MiB (39.1 to 46.4) in 75 to 80 s as it
is, and by 5.6 MiB (4.3 to 10.7) with that step switched off in a throwaway copy. The estimates for each customer are 4.8 and
0.5 MiB, from the time of the whole run divided by 16 and not from a count. The pairs do not split the long run's growth between
Python, Firefox and Node.

## What to build

A proposal, nothing is changed yet. No change in TaskBot's code. Python goes to 3.14.9, or a later 3.14:

- `requires-python` in `pyproject.toml` becomes `>=3.14.7`, so nobody runs with the flaw by accident.
- `scripts/backend_package/inputs.json` pins the new Python for the package.
- The owner's PC gets the new Python, and `.venv` is made again with `uv sync --locked`.

## What is missing

The owner's yes, because this is a version change:
[Operator API Q30](../../../docs/plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-q30--python-diperbarui-ke-3149)

## Until it is fixed

For a very long list, several runs of about 200 customers instead of one long run. **Item cap** in the run form does that.

## Done when

- `tests/harness/deployment_measurements.py <new folder> <package ZIP> --parts day`, five times, adds clearly less than the 831 MiB of
  today between the second and the twelfth minute. The owner decides then whether the rest needs work.
- The golden master and the full suite pass on the new Python, because it also runs the sales.

## Comments
