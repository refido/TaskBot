"""Record the page's fetch and XHR requests during a debugged run: `InteractionNetworkRecording`.

The browser context calls these handlers for each request, response, finished and failed
request; requests still open at cleanup are logged as pending. A mixin of
`InteractionDiagnostics` (`interaction_diagnostics.py`), split out of it in Phase R8 with no
code change.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.shared.logging_utils import logger
from src.web_automation.page_observation.diagnostic_sanitizing import (
    sanitize_diagnostic_text,
    sanitize_diagnostic_url,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from playwright.sync_api import Request, Response

_NETWORK_RESOURCE_TYPES = frozenset({"fetch", "xhr"})


class InteractionNetworkRecording:
    """Diagnostics methods that record network requests; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        _monotonic: Callable[[], float]
        _network_active: bool
        _phase: str
        _request_sequence: int
        _requests: dict[int, dict[str, Any]]
        _started_at: float
        operator_id: str

        def _log_failure(
            self, operation: str, exc: Exception, **fields: Any
        ) -> None: ...

    def _on_request(self, request: Request) -> None:
        self._network_callback(
            "request",
            request,
            lambda: self._record_request_event(request),
        )

    def _on_response(self, response: Response) -> None:
        if not self._network_active:
            return
        try:
            request = response.request
        except Exception as exc:  # noqa: BLE001 - event callbacks must never escape.
            self._log_failure(
                "network_callback",
                exc,
                network_event="response",
            )
            return

        def record() -> None:
            request_record = self._ensure_request_record(request)
            request_record["status"] = response.status
            logger.bind(
                event="playwright.interaction.network.response",
                operator_id=self.operator_id,
                phase=request_record["origin_phase"],
                observed_phase=self._phase,
                request_id=request_record["request_id"],
                method=request_record["method"],
                url=request_record["url"],
                resource_type=request_record["resource_type"],
                status=response.status,
                response_elapsed_ms=self._elapsed_since(request_record["started_at"]),
            ).info("Playwright interaction response observed")

        self._network_callback("response", request, record)

    def _on_request_finished(self, request: Request) -> None:
        def record() -> None:
            request_record = self._ensure_request_record(request)
            timing = {
                key: value
                for key, value in dict(request.timing).items()
                if isinstance(value, int | float)
            }
            logger.bind(
                event="playwright.interaction.network.finished",
                operator_id=self.operator_id,
                phase=request_record["origin_phase"],
                observed_phase=self._phase,
                request_id=request_record["request_id"],
                method=request_record["method"],
                url=request_record["url"],
                resource_type=request_record["resource_type"],
                status=request_record.get("status"),
                total_elapsed_ms=self._elapsed_since(request_record["started_at"]),
                playwright_timing=timing,
            ).info("Playwright interaction request finished")
            self._requests.pop(id(request), None)

        self._network_callback("requestfinished", request, record)

    def _on_request_failed(self, request: Request) -> None:
        def record() -> None:
            request_record = self._ensure_request_record(request)
            logger.bind(
                event="playwright.interaction.network.failed",
                operator_id=self.operator_id,
                phase=request_record["origin_phase"],
                observed_phase=self._phase,
                request_id=request_record["request_id"],
                method=request_record["method"],
                url=request_record["url"],
                resource_type=request_record["resource_type"],
                total_elapsed_ms=self._elapsed_since(request_record["started_at"]),
                failure=sanitize_diagnostic_text(request.failure or "unknown"),
            ).info("Playwright interaction request failed")
            self._requests.pop(id(request), None)

        self._network_callback("requestfailed", request, record)

    def _network_callback(
        self,
        event_name: str,
        request: Request,
        callback: Callable[[], None],
    ) -> None:
        if not self._network_active:
            return
        try:
            if request.resource_type not in _NETWORK_RESOURCE_TYPES:
                return
            callback()
        except Exception as exc:  # noqa: BLE001 - event callbacks must never affect Playwright.
            self._log_failure(
                "network_callback",
                exc,
                network_event=event_name,
            )

    def _ensure_request_record(self, request: Request) -> dict[str, Any]:
        key = id(request)
        existing = self._requests.get(key)
        if existing is not None:
            return existing
        self._request_sequence += 1
        record = {
            "request_id": self._request_sequence,
            "started_at": self._monotonic(),
            "method": sanitize_diagnostic_text(request.method),
            "url": sanitize_diagnostic_url(request.url),
            "resource_type": sanitize_diagnostic_text(request.resource_type),
            "origin_phase": self._phase,
        }
        self._requests[key] = record
        return record

    def _record_request_event(self, request: Request) -> None:
        request_record = self._ensure_request_record(request)
        logger.bind(
            event="playwright.interaction.network.request",
            operator_id=self.operator_id,
            phase=request_record["origin_phase"],
            request_id=request_record["request_id"],
            method=request_record["method"],
            url=request_record["url"],
            resource_type=request_record["resource_type"],
            session_elapsed_ms=self._elapsed_since(self._started_at),
        ).info("Playwright interaction request observed")

    def _elapsed_since(self, started_at: float) -> int:
        return max(0, round((self._monotonic() - started_at) * 1000))

    def _log_pending_requests(self) -> None:
        for request_record in list(self._requests.values()):
            logger.bind(
                event="playwright.interaction.network.pending",
                operator_id=self.operator_id,
                phase=request_record["origin_phase"],
                observed_phase=self._phase,
                request_id=request_record["request_id"],
                method=request_record["method"],
                url=request_record["url"],
                resource_type=request_record["resource_type"],
                status=request_record.get("status"),
                total_elapsed_ms=self._elapsed_since(request_record["started_at"]),
            ).info("Playwright interaction request was still pending at cleanup")
        self._requests.clear()
