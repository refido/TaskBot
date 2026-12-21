"""Optional debug traces, screenshots and DOM logs, switched on by environment settings.

Used by the browser session and the dashboard page. Text is sanitised before it is
written.

`InteractionDiagnostics` starts and stops the trace and network listeners, saves
screenshots and pauses. Since Phase R8 its other methods live in two mixins: reading the
page in `interaction_page_probing.py` and recording requests in
`interaction_network_recording.py`. The sanitizers are in `diagnostic_sanitizing.py` and
the page scripts in `interaction_dom_scripts.py`; this module still provides the public
names listed in `__all__`.
"""

from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from playwright.sync_api import BrowserContext, Page

from src.shared.logging_utils import logger
from src.web_automation.page_observation.diagnostic_sanitizing import (
    sanitize_diagnostic_message,
    sanitize_diagnostic_text,
    sanitize_diagnostic_url,
)
from src.web_automation.page_observation.interaction_network_recording import (
    _NETWORK_RESOURCE_TYPES,
    InteractionNetworkRecording,
)
from src.web_automation.page_observation.interaction_page_probing import (
    InteractionPageProbing,
)

_DEBUG_ENV = "TASKBOT_INTERACTION_DEBUG"
_PAUSE_ENV = "TASKBOT_INTERACTION_PAUSE"
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"", "0", "false", "no", "off"})
_SAFE_LABEL_PATTERN = re.compile(r"[^A-Za-z0-9_.-]+")
_PAGE_DIAGNOSTICS_ATTRIBUTE = "_taskbot_interaction_diagnostics"


def _parse_env_flag(
    name: str,
    environ: Mapping[str, str] | None = None,
) -> bool:
    source = os.environ if environ is None else environ
    value = source.get(name, "").strip().casefold()
    if value in _TRUE_VALUES:
        return True
    if value in _FALSE_VALUES:
        return False
    raise ValueError(f"{name} must be one of: 1, 0, true, false, yes, no, on, or off.")


def interaction_debug_enabled(environ: Mapping[str, str] | None = None) -> bool:
    return _parse_env_flag(_DEBUG_ENV, environ)


def interaction_pause_enabled(environ: Mapping[str, str] | None = None) -> bool:
    return _parse_env_flag(_PAUSE_ENV, environ)


def attach_page_diagnostics(page: Page, diagnostics: InteractionDiagnostics) -> None:
    setattr(page, _PAGE_DIAGNOSTICS_ATTRIBUTE, diagnostics)


def get_page_diagnostics(page: Page | object) -> InteractionDiagnostics | None:
    return getattr(page, _PAGE_DIAGNOSTICS_ATTRIBUTE, None)


def detach_page_diagnostics(
    page: Page | object,
    diagnostics: InteractionDiagnostics,
) -> None:
    if get_page_diagnostics(page) is diagnostics:
        try:
            delattr(page, _PAGE_DIAGNOSTICS_ATTRIBUTE)
        except AttributeError:
            pass


class InteractionDiagnostics(InteractionPageProbing, InteractionNetworkRecording):
    """Collect temporary, secret-safe evidence for selected UI interactions."""

    def __init__(
        self,
        *,
        page: Page,
        context: BrowserContext,
        run_dir: str | Path,
        operator_id: str,
        pause_enabled: bool = False,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.page = page
        self.context = context
        sanitized_operator = sanitize_diagnostic_text(operator_id)
        self.operator_id = (
            _SAFE_LABEL_PATTERN.sub("_", sanitized_operator).strip("._")
            or "unknown_operator"
        )[:64]
        self.pause_enabled = pause_enabled
        self.trace_path = (
            Path(run_dir) / "artifacts" / "traces" / self.operator_id / "trace.zip"
        )
        self.screenshot_dir = (
            Path(run_dir)
            / "artifacts"
            / "screenshots"
            / self.operator_id
            / "interaction_debug"
        )
        self._monotonic = monotonic
        self._started_at = monotonic()
        self._trace_started = False
        self._network_active = False
        self._screenshot_sequence = 0
        self._request_sequence = 0
        self._requests: dict[int, dict[str, Any]] = {}
        self._phase = "post_login"

    def start(self) -> None:
        attach_page_diagnostics(self.page, self)
        try:
            self.trace_path.parent.mkdir(parents=True, exist_ok=True)
            self.context.tracing.start(
                screenshots=True,
                snapshots=True,
                sources=True,
            )
        except Exception as exc:  # noqa: BLE001 - diagnostics must not alter the workflow.
            self._log_failure("trace_start", exc)
        else:
            self._trace_started = True
            logger.bind(
                event="playwright.interaction.trace.started",
                operator_id=self.operator_id,
                artifact_path=str(self.trace_path),
            ).info("Playwright interaction trace started")

        try:
            self.context.on("request", self._on_request)
            self.context.on("response", self._on_response)
            self.context.on("requestfinished", self._on_request_finished)
            self.context.on("requestfailed", self._on_request_failed)
        except Exception as exc:  # noqa: BLE001 - diagnostics must not alter the workflow.
            self._log_failure("network_listener_start", exc)
        else:
            self._network_active = True
            logger.bind(
                event="playwright.interaction.network.started",
                operator_id=self.operator_id,
                resource_types=sorted(_NETWORK_RESOURCE_TYPES),
            ).info("Playwright interaction network diagnostics started")

    def stop(self, *, context_manager_failed: bool) -> None:
        self._network_active = False
        try:
            try:
                self._log_pending_requests()
            except Exception:  # noqa: BLE001 - trace finalization has priority.
                self._requests.clear()

            if self._trace_started:
                try:
                    self.context.tracing.stop(path=str(self.trace_path))
                except Exception as exc:  # noqa: BLE001 - do not mask the workflow.
                    try:
                        self._log_failure("trace_stop", exc)
                    except Exception:  # noqa: BLE001, S110 - cleanup has priority.
                        pass
                else:
                    try:
                        logger.bind(
                            event="playwright.interaction.trace.saved",
                            operator_id=self.operator_id,
                            artifact_path=str(self.trace_path),
                            context_manager_failed=context_manager_failed,
                        ).info("Playwright interaction trace saved")
                    except Exception:  # noqa: BLE001, S110 - cleanup has priority.
                        pass
        finally:
            self._trace_started = False
            detach_page_diagnostics(self.page, self)

    def mark_phase(self, label: str) -> None:
        self._phase = sanitize_diagnostic_text(label)

    def screenshot(self, label: str) -> Path | None:
        self.mark_phase(label)
        self._screenshot_sequence += 1
        safe_label = _SAFE_LABEL_PATTERN.sub("_", self._phase).strip("._")
        safe_label = (safe_label or "interaction")[:80]
        output_path = self.screenshot_dir / (
            f"{self._screenshot_sequence:04d}_{safe_label}.png"
        )
        try:
            self.screenshot_dir.mkdir(parents=True, exist_ok=True)
            sensitive_fields = self.page.locator(
                "input:not([type='radio']):not([type='checkbox']), textarea"
            )
            self.page.screenshot(
                path=str(output_path),
                full_page=True,
                mask=[sensitive_fields],
                mask_color="#000000",
            )
        except Exception as exc:  # noqa: BLE001 - diagnostics must not alter the workflow.
            self._log_failure(
                "screenshot",
                exc,
                label=self._phase,
                artifact_path=str(output_path),
            )
            return None

        logger.bind(
            event="playwright.interaction.screenshot.saved",
            operator_id=self.operator_id,
            label=self._phase,
            artifact_path=str(output_path),
        ).info("Playwright interaction screenshot saved")
        return output_path

    def pause(self, label: str) -> None:
        if not self.pause_enabled:
            return
        self.mark_phase(label)
        logger.bind(
            event="playwright.interaction.pause",
            operator_id=self.operator_id,
            label=self._phase,
        ).info("Playwright interaction pause reached")
        try:
            self.page.pause()
        except Exception as exc:  # noqa: BLE001 - diagnostics must not alter the workflow.
            self._log_failure("pause", exc, label=self._phase)

    @classmethod
    def _scrub_value(cls, value: Any) -> Any:
        if isinstance(value, Mapping):
            return {str(key): cls._scrub_value(item) for key, item in value.items()}
        if isinstance(value, list | tuple | set):
            return [cls._scrub_value(item) for item in value]
        if isinstance(value, str):
            return sanitize_diagnostic_text(value)
        return value

    def _log_failure(self, operation: str, exc: Exception, **fields: Any) -> None:
        logger.bind(
            event="playwright.interaction.diagnostic_failed",
            operator_id=self.operator_id,
            operation=operation,
            error_type=type(exc).__name__,
            error=sanitize_diagnostic_message(exc),
            **self._scrub_value(fields),
        ).warning("Playwright interaction diagnostic failed")


__all__ = [
    "InteractionDiagnostics",
    "attach_page_diagnostics",
    "detach_page_diagnostics",
    "get_page_diagnostics",
    "interaction_debug_enabled",
    "interaction_pause_enabled",
    "sanitize_diagnostic_message",
    "sanitize_diagnostic_text",
    "sanitize_diagnostic_url",
]
