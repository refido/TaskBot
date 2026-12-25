# 06 · A run needs about 5 MiB more memory for each customer

Status: needs-info

Follow-up of [GitHub #22](https://github.com/refido/TaskBot/issues/22).
[F852](../../../docs/activities/2026-12-25-deployment-measurements.md#f852--verified--memory-grows-with-every-customer-of-a-run)

## What happens

Two operators with 100 customers each, median of five runs: the private memory of the backend grows from 1,065 MiB in the second
minute to 1,896 in the twelfth, 5.3 MiB (5.2 to 5.4) for each customer. The highest value is 1,976 MiB. It is given back when the
run ends.

No budget exists for the backend, so this is no missed limit. Runs of more than 200 customers were not measured.

## The cause

Most of the growth in the Python process that sells comes from a flaw in Python 3.14.0 to 3.14.6: `asyncio.wait` keeps
everything that ever waited for a signal that never comes. Every Playwright call waits for such a signal. TaskBot runs on
3.14.2. Fixed in Python 3.14.7
([report](https://github.com/python/cpython/issues/152569)), and Playwright leaves it to Python
([report](https://github.com/microsoft/playwright-python/issues/3148)).

In five pairs of runs with 16 customers each, that process grows by 4.8 MiB (4.3 to 4.9) for each customer as it is, and by
0.5 MiB (0.4 to 0.7) with that step switched off in a throwaway copy. The pairs do not split the long run's growth between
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

- `tests/harness/deployment_measurements.py <new folder> <package ZIP> --parts day`, five times, has a median `growth` clearly below
  the 5.3 MiB for each customer of today. The owner decides then whether the rest needs work.
- The golden master and the full suite pass on the new Python, because it also runs the sales.

## Comments
