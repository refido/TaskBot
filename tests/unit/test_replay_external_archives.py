"""Check that golden-master replay output never lands inside an archive (DEC-070)."""

import importlib
from pathlib import Path

import pytest

HARNESS = Path(__file__).resolve().parents[1] / "harness"
VERIFICATION = Path("C:/phase1/verification")
# Recorded on 2026-11-23 and kept unchanged as the rollback and comparison reference.
OLD = ("acceptedgold-37984ff0", "acceptedcrash-45a12f05", "workers-53009644")
# Re-recorded on 2026-12-09 and shown equivalent to OLD (DEC-070).
NEW = ("acceptedgold-c3305501", "acceptedcrash-c3305501", "workers-f54735a0")


@pytest.fixture
def replay(monkeypatch):
    # The harness modules import each other by bare name, as in test_rekap_shadow.
    monkeypatch.syspath_prepend(str(HARNESS))
    return importlib.import_module("replay_external")


def test_every_archive_old_and_new_refuses_replay_output(replay):
    archives = (replay.ARCHIVE, replay.CRASH_ARCHIVE, replay.WORKER_ARCHIVE)

    assert archives == NEW
    assert replay.OLD_ARCHIVES == OLD
    for name in (*archives, *OLD, "acceptance-cb9407b8"):
        for target in (VERIFICATION / name, VERIFICATION / name / "run"):
            assert not replay.output_allowed(target, VERIFICATION), target


def test_fresh_folder_inside_verification_is_allowed(replay):
    assert replay.output_allowed(VERIFICATION / "task" / "golden", VERIFICATION)
    assert not replay.output_allowed(VERIFICATION, VERIFICATION)
    assert not replay.output_allowed(Path("C:/elsewhere/golden"), VERIFICATION)
