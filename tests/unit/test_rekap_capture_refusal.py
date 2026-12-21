"""Verify the capture CLI's value-free refusal output."""

import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import rekap_capture
from scripts.rekap_capture_browser import Capture, StopReason
from src.business_workflow.operator_run.rekap_reader import API_ORIGIN_SETTING
from src.shared import settings


def test_refused_capture_prints_structural_run_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv(API_ORIGIN_SETTING, "https://api.shop-api.test")
    monkeypatch.setattr(
        settings,
        "load_environment",
        lambda *args, **kwargs: {
            "URL_APPLICATION": "https://127.0.0.1",
            "EMAIL": "synthetic@example.invalid",
            "PIN": "123456",
        },
    )
    capture = Capture(Mock(), "https://127.0.0.1")
    capture.stage = "recap"
    capture.stopped_reason = StopReason.UNEXPECTED_ROUTE
    capture.visited.append({})
    marker = "synthetic-widget"
    capture.scan.remember(marker, source="dom_tag")
    capture.requests.extend([{"body_schema": {marker: 0}}, {}])
    monkeypatch.setattr(
        rekap_capture, "capture_operator", lambda *args, **kwargs: capture
    )
    monkeypatch.setattr(rekap_capture, "logger", Mock())
    monkeypatch.setattr(sys, "argv", ["rekap_capture", "--operator", "operator_01"])

    assert rekap_capture.main() == 3
    output = capsys.readouterr()
    assert not output.out
    for field in (
        "stage=recap",
        "stopped_reason=unexpected_route",
        "pages=1",
        "requests=2",
    ):
        assert field in output.err.split()
    assert marker not in output.err
    assert not (tmp_path / "TaskBot").exists()


def test_standard_tag_name_from_another_source_remains_raw_scanned(
    tmp_path: Path,
) -> None:
    capture = Capture(Mock(), "https://127.0.0.1")
    capture.scan.remember("linearGradient", source="storage")
    capture.requests.append({"body_schema": {"linearGradient": 0}})
    target = tmp_path / "capture"

    hits = capture.publish(target)

    assert hits["raw_values"] == hits["source_storage"] == 1
    assert not target.exists()
