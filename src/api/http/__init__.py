"""The HTTP adapter of the operator API (FastAPI): routes, models, auth, errors, Swagger.

Routes call `src/controllers` only. This package never imports `business_workflow`,
`web_automation` or `src.controllers.run_execution`, so the HTTP process never loads the
browser automation. Start it with `api_server.py` (or `taskbot_serve.py` for API + worker).
"""

from src.api.http.app import create_app
from src.api.http.config import ApiSettings

__all__ = ["ApiSettings", "create_app"]
