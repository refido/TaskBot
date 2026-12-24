"""Build the FastAPI application: `create_app`.

Swagger UI is served at `/v1/docs` and the OpenAPI document at `/v1/openapi.json` when docs
are enabled. Both carry only the contract and synthetic examples, no data, so the browser
can load them without the token; the server listens on loopback only. Every data route
requires the bearer token (Authorize in Swagger UI).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping

from fastapi import FastAPI, Request, Response
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse
from starlette.middleware.base import RequestResponseEndpoint

from src.api.http.anomaly_routes import router as anomaly_router
from src.api.http.errors import (
    BodyLimitMiddleware,
    install_error_handlers,
    is_owner_action_path,
)
from src.api.http.recovery_routes import RevealLimiter, is_recovery_path
from src.api.http.recovery_routes import router as recovery_router
from src.api.http.routes import customer_counts_router, health_router, router
from src.api.http.switches import install_optional_features
from src.controllers import ControllerContext

API_VERSION = "1.0.0"
# Pinned so the docs page never changes under us (API Q7).
SWAGGER_UI_VERSION = "5.17.14"
_SWAGGER_CDN = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{SWAGGER_UI_VERSION}"
SWAGGER_UI_PARAMETERS = {
    "persistAuthorization": False,
    "validatorUrl": None,
    "displayRequestDuration": True,
}
# Swagger UI shows a parameter's bare name as the empty input's placeholder. These hints
# show an example input instead; `{today}` becomes the viewer's local date (YYYY-MM-DD).
# A key "<path> <name>" overrides the plain name for that operation path. Only the
# placeholder changes: inputs stay empty, so a stale example can never be sent by accident.
PARAMETER_PLACEHOLDERS: dict[str, str] = {
    "Idempotency-Key": "e.g. {today}-run-1",
    "/v1/operators/{operator_id}/runs Idempotency-Key": "e.g. {today}-operator_01-run-1",
    "/v1/operators/{operator_id}/batches Idempotency-Key": (
        "e.g. {today}-operator_01-batch-1"
    ),
    "/v1/operators/{operator_id}/queue-preview limit": "e.g. 100",
    "/v1/operators/{operator_id}/queue-preview first_processing_day": "e.g. false",
    "/v1/operators/{operator_id}/daily day": "e.g. {today}",
    "/v1/operators/{operator_id}/daily limit": "e.g. 100",
    "/v1/operators/{operator_id}/daily offset": "e.g. 0",
    "/v1/customers/search body": 'e.g. {"updated_from":"{today}","limit":100}',
    "/v1/operators/{operator_id}/anomalies limit": "e.g. 100",
    "/v1/operators/{operator_id}/anomalies offset": "e.g. 0",
    "/v1/operators/{operator_id}/anomalies/{review_id}/return If-Match": (
        "the row's fingerprint from the anomalies list"
    ),
    "If-Match": "e.g. 7 (version from GET /v1/settings)",
    "operator_id": "e.g. operator_01",
    "batch_id": "e.g. 3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "run_id": "e.g. 3fa85f64-5717-4562-b3fc-2c963f66afa6",
    "review_id": "e.g. 3fa85f64-5717-4562-b3fc-2c963f66afa6 (from the anomalies list)",
    "job_id": "e.g. 3fa85f64-5717-4562-b3fc-2c963f66afa6 (from the request that queued it)",
    "event_id": "e.g. 3fa85f64-5717-4562-b3fc-2c963f66afa6 (from recovery inventory)",
    "status": "e.g. running or needs_review",
}
# Swagger UI renders each parameter as <tr data-param-name=...> inside an operation whose
# summary carries data-path; React re-renders on "Try it out", so a MutationObserver
# re-applies the hints. React keeps a DOM attribute it did not change itself.
_PLACEHOLDER_SCRIPT = """
<script>
(function () {
  const hints = %s;
  const now = new Date();
  const today = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, "0"),
    String(now.getDate()).padStart(2, "0")].join("-");
  function apply(root) {
    root.querySelectorAll(".opblock").forEach(function (block) {
      const pathNode = block.querySelector("[data-path]");
      const path = pathNode ? pathNode.getAttribute("data-path") : "";
      const hint = hints[path + " body"];
      if (!hint) return;
      block.querySelectorAll("textarea").forEach(function (input) {
        const placeholder = hint.split("{today}").join(today);
        if (input.getAttribute("placeholder") !== placeholder) {
          input.setAttribute("placeholder", placeholder);
        }
      });
    });
    root.querySelectorAll("tr[data-param-name]").forEach(function (row) {
      const name = row.getAttribute("data-param-name");
      const block = row.closest(".opblock");
      const pathNode = block && block.querySelector("[data-path]");
      const path = pathNode ? pathNode.getAttribute("data-path") : "";
      const hint = hints[path + " " + name] || hints[name];
      if (!hint) return;
      const text = hint.split("{today}").join(today);
      row.querySelectorAll("input:not([type]), input[type=text], textarea")
        .forEach(function (input) {
          if (input.getAttribute("placeholder") !== text) {
            input.setAttribute("placeholder", text);
            input.setAttribute("title", text);
          }
        });
    });
  }
  new MutationObserver(function () { apply(document); })
    .observe(document.body, { childList: true, subtree: true });
  apply(document);
})();
</script>
"""


def _swagger_page() -> HTMLResponse:
    page = get_swagger_ui_html(
        openapi_url="/v1/openapi.json",
        title="TaskBot operator API",
        swagger_js_url=f"{_SWAGGER_CDN}/swagger-ui-bundle.js",
        swagger_css_url=f"{_SWAGGER_CDN}/swagger-ui.css",
        swagger_favicon_url=f"{_SWAGGER_CDN}/favicon-32x32.png",
        swagger_ui_parameters=SWAGGER_UI_PARAMETERS,
    )
    hints = json.dumps(PARAMETER_PLACEHOLDERS).replace("</", "<\\/")
    html = bytes(page.body).decode("utf-8")
    head, tail = html.rsplit("</body>", 1)
    return HTMLResponse(head + _PLACEHOLDER_SCRIPT % hints + "</body>" + tail)


DESCRIPTION = """\
The local API of TaskBot for the owner's GUI.

* **Settings, operators and credentials** replace editing `.env`; changes apply to runs
  that start afterwards, without a restart.
* **Batches** replace `NIK_n`: send a comma-separated list; entries that cannot or need not
  run are skipped with a reason.
* **Runs** are queued here and executed by the separate worker process (`api_worker.py`).
* **Recovery review** shows outstanding quota events and interrupted runs. Check
  Rekap Penjualan independently. Recovery actions require the optional worker queue.

Every route except `/v1/health` needs `Authorization: Bearer <TASKBOT_API_TOKEN>`.
Errors never contain customer numbers, emails, PINs, tokens or file paths. All examples
are synthetic.
"""


def create_app(
    context_factory: Callable[[], ControllerContext],
    *,
    token: str,
    docs_enabled: bool = True,
    environ: Mapping[str, str] | None = None,
) -> FastAPI:
    """Create the app. `context_factory` runs on the first request, never at import.

    `environ` is the mapping the API process loaded at start. Each optional feature in
    `src.api.http.switches` reads and validates its own switch from it (an invalid value
    raises `ValueError` naming the variable). `None` installs no optional feature.
    """
    app = FastAPI(
        title="TaskBot operator API",
        version=API_VERSION,
        description=DESCRIPTION,
        openapi_url="/v1/openapi.json" if docs_enabled else None,
        docs_url=None,
        redoc_url=None,
        swagger_ui_parameters=SWAGGER_UI_PARAMETERS,
    )
    app.state.api_token = token
    app.state.context_factory = context_factory
    app.state.context = None
    app.state.recovery_reveal_limiter = RevealLimiter()
    install_error_handlers(app)
    app.add_middleware(BodyLimitMiddleware)

    @app.middleware("http")
    async def protect_recovery_cache(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        response = await call_next(request)
        path = request.url.path
        if is_recovery_path(path) or is_owner_action_path(path):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(health_router)
    app.include_router(router)
    app.include_router(customer_counts_router)
    app.include_router(anomaly_router)
    app.include_router(recovery_router)
    if environ is not None:
        install_optional_features(app, environ)
    if docs_enabled:

        @app.get("/v1/docs", include_in_schema=False)
        def swagger_ui() -> HTMLResponse:
            return _swagger_page()

    return app
