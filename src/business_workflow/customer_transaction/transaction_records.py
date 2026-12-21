"""Log and record what happens to each customer in the loop: `TransactionRecords`.

Transaction outcomes and stages go to the log; workflow events and retries go to the
reporter; failure screenshots go to the run folder; a failure after a confirmed sale is
logged without reopening the sale. A mixin of `TransactionProcessor`
(`transaction_processor.py`), split out of it in Phase R8 with no code change.
"""

from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.shared.logging_utils import logger
from src.shared.privacy import artifact_nik
from src.shared.transaction_outcome import TransactionOutcome
from src.web_automation.pages.dashboard_texts import (
    _CANNOT_TRANSACT_AT_BASE_TITLE,
    _CANNOT_TRANSACT_MODAL_TITLE,
    _FAILED_PUZZLE_MODAL_TITLE,
    _FRAUD_MODAL_TITLE,
    _REGISTRATION_REQUEST_LIMITED_MODAL_TITLE_TEXT,
    _UNUSUAL_TRANSACTION_MODAL_TITLE,
)

if TYPE_CHECKING:
    from playwright.sync_api import Page

    from src.reporting.transaction_report_coordinator import TransactionReporter
    from src.shared.config import Config


_PUBLIC_DIALOG_TITLES = {
    title.casefold(): title
    for title in (
        _CANNOT_TRANSACT_AT_BASE_TITLE,
        _CANNOT_TRANSACT_MODAL_TITLE,
        _FAILED_PUZZLE_MODAL_TITLE,
        _FRAUD_MODAL_TITLE,
        _REGISTRATION_REQUEST_LIMITED_MODAL_TITLE_TEXT,
        _UNUSUAL_TRANSACTION_MODAL_TITLE,
        "Jenis Pelanggan",
        "NIK Pelanggan Tidak Padan",
        "Perbarui Data Pelanggan",
        "Segera Lengkapi NIB",
        "Stok Tabung Kosong",
    )
}


class TransactionRecords:
    """Customer-loop methods that log and record; see the module docstring."""

    if TYPE_CHECKING:
        # Defined on the class this mixin belongs to or its other mixins; for mypy only.
        config: Config
        operator_id: str
        page: Page
        reporter: TransactionReporter
        _RETRY_PROCESS: str

        def _handle_session_recovery(self) -> None: ...

    def _log_transaction_outcome(self, nik: str, outcome: TransactionOutcome) -> None:
        # DEC-073 route diagnostics: allow-listed classes only, when the sale page
        # recorded them.
        diagnostics = (
            outcome.diagnostics.log_fields() if outcome.diagnostics is not None else {}
        )
        logger.bind(
            event="transaction.outcome",
            operator_id=self.operator_id,
            nik=str(nik),
            transaction_outcome=outcome.status,
            transaction_confirmed=outcome.success_confirmed,
            reason=outcome.reason,
            evidence=outcome.evidence,
            url=self.page.url,
            **diagnostics,
        ).info("Transaction outcome observed")

    def _handle_post_processing_failure(self, nik: str, exc: Exception) -> None:
        logger.bind(
            event="transaction.post_processing_failed",
            operator_id=self.operator_id,
            nik=str(nik),
            transaction_confirmed=True,
        ).exception(f"Post-processing failed after confirmed transaction: {exc}")
        # Diagnostics and recovery are best effort and cannot reopen the transaction.
        for action in (
            partial(
                self._record_workflow_event,
                nik,
                "post_processing_failed",
                reason=f"Transaction confirmed; post-processing failed: {exc}",
            ),
            partial(self._capture_failure_artifact, nik, "post_processing_failed"),
            self._handle_session_recovery,
        ):
            try:
                action()
            except Exception:  # noqa: BLE001 - preserve confirmed success on cleanup failure.
                logger.bind(
                    event="transaction.post_processing_cleanup_failed",
                    operator_id=self.operator_id,
                    nik=str(nik),
                ).exception("Post-processing diagnostics or recovery failed")

    def _record_retry(
        self,
        *,
        nik: str,
        exc: Exception,
        trigger: str,
        attempt_number: int,
        retry_number: int,
        max_retries: int,
    ) -> None:
        record_retry = getattr(self.reporter, "record_retry", None)
        if record_retry is None:
            return

        record_retry(
            nik,
            process=self._RETRY_PROCESS,
            trigger=trigger,
            attempt_number=attempt_number,
            retry_number=retry_number,
            max_retries=max_retries,
            exc=exc,
            url=self.page.url,
        )

    def _capture_failure_artifact(self, nik: str, label: str) -> Path | None:
        """Capture a best-effort screenshot inside the shared run tree."""
        run_dir = getattr(getattr(self.config, "run_context", None), "run_dir", None)
        if run_dir is None:
            return None
        output_dir = Path(run_dir) / "artifacts" / "screenshots" / self.operator_id
        output_path = output_dir / f"{artifact_nik(nik)}_{label}.png"
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(output_path), full_page=True)
        except Exception:  # noqa: BLE001 - diagnostics must not alter workflow handling.
            logger.bind(
                event="artifact.screenshot.failed",
                operator_id=self.operator_id,
                nik=nik,
                artifact_path=str(output_path),
            ).exception("Failed to capture workflow failure screenshot")
            return None
        logger.bind(
            event="artifact.screenshot.saved",
            operator_id=self.operator_id,
            nik=nik,
            artifact_path=str(output_path),
        ).info("Workflow failure screenshot saved")
        return output_path

    def _capture_navigation_failure(self, nik: str, label: str) -> None:
        """Keep the screen before recovery changes it. Log only static shop titles."""
        try:
            dialog = self.page.locator(
                "dialog:visible, [role='dialog']:visible, [role='alertdialog']:visible"
            ).last
            if dialog.count():
                role, title = dialog.evaluate(
                    r"""element => {
                        const label = element.getAttribute('aria-label');
                        const labelIds = element.getAttribute('aria-labelledby') || '';
                        const referenced = labelIds.split(/\s+/).map(
                            id => document.getElementById(id)?.textContent || ''
                        ).join(' ').trim();
                        const heading = element.querySelector(
                            'h1, h2, h3, h4, h5, h6, [role="heading"]'
                        );
                        return [
                            element.getAttribute('role') === 'alertdialog' ? 'alertdialog' : 'dialog',
                            (referenced || label || heading?.textContent || '').trim()
                        ];
                    }""",
                    timeout=500,
                )
                logger.bind(
                    event="transaction.navigation.dialog",
                    operator_id=self.operator_id,
                    dialog_role=role,
                    dialog_title=_PUBLIC_DIALOG_TITLES.get(
                        " ".join(title.casefold().split()),
                        "[redacted]" if title else "",
                    ),
                    reason=label,
                ).warning("Visible dialog during customer navigation failure")
        except Exception:  # noqa: BLE001 - diagnostics must not alter recovery.
            logger.bind(event="transaction.navigation.dialog_unavailable").debug(
                "Could not read the visible dialog during navigation failure"
            )
        self._capture_failure_artifact(nik, label)

    def _record_workflow_event(self, nik: str, event: str, *, reason: str = "") -> None:
        callback = getattr(self.reporter, "record_workflow_event", None)
        if callback is not None:
            callback(
                nik,
                event=event,
                stage="transaction",
                url=self.page.url,
                reason=reason,
            )

    def _log_transaction_stage(
        self, nik: str, stage: str, *, attempt_number: int, **fields: Any
    ) -> None:
        logger.bind(
            event=f"transaction.stage.{stage}",
            operator_id=self.operator_id,
            nik=str(nik),
            stage=stage,
            attempt_number=attempt_number,
            **fields,
        ).info(f"Transaction stage reached: {stage}")
