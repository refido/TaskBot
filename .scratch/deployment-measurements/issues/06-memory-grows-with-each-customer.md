# 06 · A run needs about 5 MiB more memory for each customer

Status: needs-info

Follow-up of [GitHub #22](https://github.com/refido/TaskBot/issues/22).
[F852](../../../docs/activities/2026-12-25-deployment-measurements.md#f852--verified--memory-grows-with-every-customer-of-a-run)

## What happens

Two operators with 100 customers each: the private memory of the backend grows evenly from about 1.0 to 2.0 GiB in 12.7
minutes. Most of it is in the Python process that sells. It is given back when the run ends.

No budget exists for the backend, so this is no missed limit. But a run of thousands of customers could fill the PC's memory.
If the growth goes on evenly, 3,000 customers need about 15 GiB.

## The cause

A flaw in Python 3.14.0 to 3.14.6: `asyncio.wait` keeps everything that ever waited for a signal that never comes. Every Playwright
call waits for such a signal. TaskBot runs on 3.14.2. Fixed in Python 3.14.7
([report](https://github.com/python/cpython/issues/152569)), and Playwright leaves it to Python
([report](https://github.com/microsoft/playwright-python/issues/3148)). With that step switched off in a throwaway copy, the growth
stopped.

## What to build

No change in TaskBot's code. Python goes to 3.14.9, or a later 3.14:

- `requires-python` in `pyproject.toml` becomes `>=3.14.7`, so nobody runs with the flaw by accident.
- `scripts/backend_package/inputs.json` pins the new Python for the package.
- The owner's PC gets the new Python, and `.venv` is made again with `uv sync --locked`.

## What is missing

The owner's yes, because this is a version change:
[Operator API Q30](../../../docs/plans/2026-11-26-plan-owner-questions-and-answers.md#operator-api-q30--python-diperbarui-ke-3149)

## Until it is fixed

Several runs with a few hundred customers each instead of one with thousands. **Item cap** in the run form does that.

## Done when

- `tests/harness/deployment_measurements.py <new folder> <package ZIP> --parts day` shows less than 2 MiB of growth for each
  customer after the first two minutes.
- The golden master and the full suite pass on the new Python, because it also runs the sales.

## Comments
