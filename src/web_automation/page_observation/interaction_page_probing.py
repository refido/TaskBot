"""Log what the page shows during a debugged interaction: `InteractionPageProbing`.

Captures the visible dialogs, buttons and customer-type radios, every match of a target
locator, and how named page states change over a polling window. A mixin of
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
from src.web_automation.page_observation.interaction_dom_scripts import (
    _DOM_STATE_SCRIPT,
    _ELEMENT_FROM_POINT_SCRIPT,
    _LOCATOR_PROBE_TIMEOUT_MS,
    _NODE_ID_SCRIPT,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from typing import Any

    from playwright.sync_api import Locator, Page


class InteractionPageProbing:
    """Diagnostics methods that read the page; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        _phase: str
        operator_id: str
        page: Page

        def mark_phase(self, label: str) -> None: ...

        @classmethod
        def _scrub_value(cls, value: Any) -> Any: ...

        def _log_failure(
            self, operation: str, exc: Exception, **fields: Any
        ) -> None: ...

    def debug_interaction_state(self, label: str) -> None:
        self.mark_phase(label)
        try:
            raw_state = self.page.evaluate(_DOM_STATE_SCRIPT)
            state = self._scrub_value(raw_state)
            dialogs = list(state.get("dialogs", []))
            buttons = list(state.get("buttons", []))
            radios = list(state.get("customer_type_radios", []))
            safe_url = sanitize_diagnostic_url(self.page.url)

            logger.bind(
                event="playwright.interaction.state",
                operator_id=self.operator_id,
                label=self._phase,
                url=safe_url,
                visible_dialog_count=len(dialogs),
                visible_button_count=len(buttons),
                customer_type_radio_count=len(radios),
            ).info("Playwright interaction state captured")

            for index, dialog in enumerate(dialogs):
                logger.bind(
                    event="playwright.interaction.dialog",
                    operator_id=self.operator_id,
                    label=self._phase,
                    index=index,
                    **dialog,
                ).info("Visible dialog captured")

            for index, button in enumerate(buttons):
                logger.bind(
                    event="playwright.interaction.button",
                    operator_id=self.operator_id,
                    label=self._phase,
                    index=index,
                    **button,
                ).info("Visible button captured")

            for index, radio in enumerate(radios):
                logger.bind(
                    event="playwright.interaction.radio",
                    operator_id=self.operator_id,
                    label=self._phase,
                    index=index,
                    **radio,
                ).info("Customer-type radio captured")
        except Exception as exc:  # noqa: BLE001 - diagnostics must not alter the workflow.
            self._log_failure("state_capture", exc, label=self._phase)

    def debug_target_locator(
        self,
        label: str,
        target_name: str,
        locator: Locator,
    ) -> None:
        self.mark_phase(label)
        safe_target_name = sanitize_diagnostic_text(target_name)
        try:
            locator_count = locator.count()
        except Exception as exc:  # noqa: BLE001 - diagnostics must not alter the workflow.
            self._log_failure(
                "target_count",
                exc,
                label=self._phase,
                target_name=safe_target_name,
            )
            return

        logger.bind(
            event="playwright.interaction.target",
            operator_id=self.operator_id,
            label=self._phase,
            target_name=safe_target_name,
            locator_count=locator_count,
        ).info("Target locator captured")

        for index in range(locator_count):
            record = self._read_target_match(locator.nth(index), index=index)
            logger.bind(
                event="playwright.interaction.target_match",
                operator_id=self.operator_id,
                label=self._phase,
                target_name=safe_target_name,
                **record,
            ).info("Target locator match captured")

    def poll_state_changes(
        self,
        label: str,
        probes: Mapping[str, Callable[[], bool]],
        *,
        duration_ms: int = 20_000,
        interval_ms: int = 250,
        on_change: Callable[[str, bool | None, bool, int], None] | None = None,
    ) -> None:
        if duration_ms < 20_000:
            raise ValueError(
                "Interaction diagnostic polling must run for at least 20000ms."
            )
        if interval_ms <= 0 or interval_ms > 1_000:
            raise ValueError(
                "Interaction diagnostic polling interval must be 1..1000ms."
            )

        self.mark_phase(label)
        poll_label = self._phase
        previous: dict[str, bool] = {}
        probe_errors: dict[str, str] = {}
        elapsed_ms = 0
        logger.bind(
            event="playwright.interaction.poll.started",
            operator_id=self.operator_id,
            label=poll_label,
            duration_ms=duration_ms,
            interval_ms=interval_ms,
        ).info("Playwright interaction state polling started")

        while True:
            for state_name, probe in probes.items():
                try:
                    current = bool(probe())
                except Exception as exc:  # noqa: BLE001 - one probe must not stop evidence.
                    error_signature = f"{type(exc).__name__}: {exc}"
                    if probe_errors.get(state_name) != error_signature:
                        probe_errors[state_name] = error_signature
                        self._log_failure(
                            "state_probe",
                            exc,
                            label=poll_label,
                            state_name=state_name,
                        )
                    continue
                probe_errors.pop(state_name, None)

                prior = previous.get(state_name)
                if prior is current:
                    continue
                previous[state_name] = current
                logger.bind(
                    event="playwright.interaction.state_change",
                    operator_id=self.operator_id,
                    label=poll_label,
                    state_name=state_name,
                    previous=prior,
                    current=current,
                    elapsed_ms=elapsed_ms,
                ).info(f"{state_name}: {prior} -> {current}")
                if on_change is not None:
                    try:
                        on_change(state_name, prior, current, elapsed_ms)
                    except Exception as exc:  # noqa: BLE001 - callback is diagnostic only.
                        self._log_failure(
                            "state_change_callback",
                            exc,
                            label=poll_label,
                            state_name=state_name,
                        )
                    finally:
                        self._phase = poll_label

            if elapsed_ms >= duration_ms:
                break
            wait_ms = min(interval_ms, duration_ms - elapsed_ms)
            try:
                self.page.wait_for_timeout(wait_ms)
            except Exception as exc:  # noqa: BLE001 - diagnostics must not alter the workflow.
                self._log_failure("poll_wait", exc, label=poll_label)
                break
            elapsed_ms += wait_ms

        logger.bind(
            event="playwright.interaction.poll.finished",
            operator_id=self.operator_id,
            label=poll_label,
            observed_ms=elapsed_ms,
            final_states=previous,
        ).info("Playwright interaction state polling finished")

    def _read_target_match(self, locator: Locator, *, index: int) -> dict[str, Any]:
        record: dict[str, Any] = {
            "index": index,
            "attached": False,
            "visible": False,
            "enabled": False,
            "text": "",
            "aria_disabled": None,
            "bounding_box": None,
            "element_from_point": None,
            "errors": [],
        }

        def capture(field: str, callback: Callable[[], Any], default: Any) -> Any:
            try:
                return callback()
            except Exception as exc:  # noqa: BLE001 - DOM can change between probes.
                record["errors"].append(
                    f"{field}: {sanitize_diagnostic_text(type(exc).__name__)}"
                )
                return default

        identity = capture(
            "attached",
            lambda: locator.evaluate(
                _NODE_ID_SCRIPT,
                timeout=_LOCATOR_PROBE_TIMEOUT_MS,
            ),
            {},
        )
        record.update(identity)
        record["visible"] = capture("visible", locator.is_visible, False)
        record["enabled"] = capture(
            "enabled",
            lambda: locator.is_enabled(timeout=_LOCATOR_PROBE_TIMEOUT_MS),
            False,
        )
        record["text"] = sanitize_diagnostic_text(
            capture(
                "text",
                lambda: locator.inner_text(timeout=_LOCATOR_PROBE_TIMEOUT_MS),
                "",
            )
        )
        record["aria_disabled"] = (
            sanitize_diagnostic_text(
                capture(
                    "aria_disabled",
                    lambda: locator.get_attribute(
                        "aria-disabled",
                        timeout=_LOCATOR_PROBE_TIMEOUT_MS,
                    ),
                    "",
                )
                or ""
            )
            or None
        )
        bounding_box = capture(
            "bounding_box",
            lambda: locator.bounding_box(timeout=_LOCATOR_PROBE_TIMEOUT_MS),
            None,
        )
        record["bounding_box"] = bounding_box
        if bounding_box is not None:
            center = {
                "x": bounding_box["x"] + bounding_box["width"] / 2,
                "y": bounding_box["y"] + bounding_box["height"] / 2,
            }
            hit_test = capture(
                "element_from_point",
                lambda: locator.evaluate(
                    _ELEMENT_FROM_POINT_SCRIPT,
                    center,
                    timeout=_LOCATOR_PROBE_TIMEOUT_MS,
                ),
                None,
            )
            record["element_from_point"] = self._scrub_value(hit_test)

        return record
