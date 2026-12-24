"""The service layer between the HTTP API and the model (operator API plan, API Q1).

Each module holds one resource's use cases as plain functions that take a
`ControllerContext`. The HTTP routes in `src/api/http` and the worker call them; they call
`src/database`, `src/reporting` and `src/shared`. Only `run_execution` imports the sale
code (`business_workflow`), and only the worker imports `run_execution`, so the HTTP process
never loads the browser automation.
"""

from src.controllers.context import ControllerContext
from src.controllers.errors import (
    ConflictError,
    ControllerError,
    ForbiddenError,
    InvalidInputError,
    LockedError,
    NotFoundError,
    PreconditionFailedError,
    UnavailableError,
)

__all__ = [
    "ConflictError",
    "ControllerContext",
    "ControllerError",
    "ForbiddenError",
    "InvalidInputError",
    "LockedError",
    "NotFoundError",
    "PreconditionFailedError",
    "UnavailableError",
]
