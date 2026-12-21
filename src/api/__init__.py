"""API SERVICE: the owner's GUI reaches TaskBot through it (operator API plan).

`run_totals.py` is the read-only operation of Structure Phase R9. `http/` serves the whole
API over HTTP (FastAPI, Swagger UI). Structure Q7's read-only rule protected the
restructuring; API Q1 (2026-11-28) allows CRUD and queueing runs, always through
`src/controllers`. This package never imports `web_automation`, `business_workflow` or
`src.controllers.run_execution`: an HTTP request never opens a browser or starts a sale,
and the worker (`api_worker.py`) executes queued runs. Responses never contain credentials;
customer numbers follow the report files' masking.
"""

from src.api.run_totals import (
    OperatorTotals,
    RunNotFoundError,
    RunNotReadableError,
    RunTotals,
    read_run_totals,
)

__all__ = [
    "OperatorTotals",
    "RunNotFoundError",
    "RunNotReadableError",
    "RunTotals",
    "read_run_totals",
]
