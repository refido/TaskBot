"""A killed settlement continues without a login and never sells or counts twice.

Opt-in like `test_recovery_lane_postgres.py`. Every kill ends a real process
(`tests/harness/settlement_crash.py`); the supervisor then finishes the work twice.
"""

from __future__ import annotations

import json
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_api_app_store_postgres import number
from test_recovery_lane_postgres import OPERATOR, Desk, desk  # noqa: F401 - fixture
from test_rekap_batch_fence_postgres import context  # noqa: F401 - fixture
from test_rekap_settlement_run_postgres import world  # noqa: F401 - fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from settlement_crash import STEPS

from src.controllers import run_execution
from src.controllers.context import PROJECT_ROOT
from src.controllers.rekap_settlement_effects import RekapSettlementEffects
from src.database.app_store import batch_store
from src.database.quota_delivery.rekap_settlement_store import read_record
from src.shared.rekap_settlement_projection import read_effects

CRASH = PROJECT_ROOT / "tests" / "harness" / "settlement_crash.py"
# The first step after which the quota is in the database, and the first one after which
# the journal no longer keeps the operator from being claimed.
QUOTA_FROM = "quota committed"
FREE_FROM = "journal row deleted"


def kill_at(desk: Desk, step: str, *, mode: str, sold: bool = True) -> None:  # noqa: F811
    sale = desk.world.report.sales[0]
    spec = {
        "step": step,
        "mode": mode,
        "customer": sale.number,
        "sold_at": sale.sold_at.isoformat() if sold else None,
        "report_run": desk.world.report.run_id,
        "reports": str(desk.world.root / "reports"),
    }
    ended = subprocess.run(
        [sys.executable, str(CRASH), json.dumps(spec)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    # The exit code that `TerminateProcess` got.
    assert ended.returncode == 15, f"{step}: {ended.stdout}{ended.stderr}"


def left_by_a_crash(desk: Desk) -> str:  # noqa: F811
    desk.world.start(2)
    with closing(desk.world.open()) as syncer:
        event = desk.world.attempt(syncer, 1, sold=True, deferred=False)
    desk.crash()
    return event


def state(desk: Desk, event: str) -> tuple[str, str]:  # noqa: F811
    with closing(desk.world.open()) as syncer:
        folder = syncer._require_journal().folder
    record = read_record(folder, event)
    assert record is not None
    return record.command.verdict, record.state.value


def test_a_settlement_killed_at_every_step_is_finished_once(desk: Desk) -> None:  # noqa: F811
    """B1: each restart is killed one step later, so every step is both a crash point and
    the state that the next process starts from."""
    event = left_by_a_crash(desk)
    steps = list(STEPS)
    config = desk.world.manager().config
    for step in steps:
        kill_at(desk, step, mode="settle" if step == steps[0] else "resume")
        sold = [(int(number(1)), 1)]
        delivered = steps.index(step) >= steps.index(QUOTA_FROM)
        assert desk.world.quota() == (sold if delivered else []), step
        free = steps.index(step) >= steps.index(FREE_FROM)
        assert (
            run_execution.journal_lease_free(config, "OPERATOR_1", OPERATOR) is free
        ), step
    assert state(desk, event) == ("sold", "resolved")

    following = desk.queue("following")
    taken: dict[UUID, tuple[str, ...]] = {}

    def child(run_ids: list[UUID]) -> None:
        taken.update(desk.take(run_ids))
        desk.stop.touch()

    desk.supervise(child)
    assert taken == {following: (number(2),)}
    for _ in range(2):
        assert state(desk, event) == ("sold", "complete")
        assert desk.world.quota() == [(int(number(1)), 1)]
        assert desk.world.holds() == {number(1): ("sold", True)}
        with desk.world.context.transaction() as cursor:
            batch = batch_store.get_batch(cursor, desk.world.batch_id)
        assert batch is not None and batch.status == "finished"
        assert batch.counts["outcomes"] == {"completed": 2}
        effects = read_effects(desk.world.report.folder)
        assert effects is not None
        assert {key: r.effective_status for key, r in effects.records.items()} == {
            event: "completed"
        }
        desk.supervise(child, turns=2)


@pytest.mark.parametrize(
    "step", ["decision stored", "published", "journal row deleted"]
)
def test_the_supervisor_finishes_a_killed_settlement(desk: Desk, step: str) -> None:  # noqa: F811
    """The same through the supervisor, from the first step of each stored state."""
    event = left_by_a_crash(desk)
    kill_at(desk, step, mode="settle")
    following = desk.queue("following")
    taken: dict[UUID, tuple[str, ...]] = {}

    def child(run_ids: list[UUID]) -> None:
        taken.update(desk.take(run_ids))
        desk.stop.touch()

    desk.supervise(child)
    assert taken == {following: (number(2),)}
    assert state(desk, event) == ("sold", "complete")
    assert desk.world.quota() == [(int(number(1)), 1)]


def test_a_hold_killed_before_its_publication_reaches_the_owner(desk: Desk) -> None:  # noqa: F811
    """The owner's answer is refused while the stored hold has effects to publish (F805).

    Finishing them needs no login, so the answer no longer waits for `rekap_reconcile`.
    """
    event = left_by_a_crash(desk)
    kill_at(desk, "decision stored", mode="settle", sold=False)
    assert state(desk, event) == ("unverified_hold", "decided")
    desk.supervise(lambda _: None, turns=2)
    assert state(desk, event) == ("unverified_hold", "published")
    assert desk.world.holds() == {number(1): ("unverified_hold", False)}
    key = desk.decide(event)
    desk.supervise(lambda _: None, turns=2)
    assert desk.job(key) == "succeeded"
    assert desk.world.quota() == []


def test_a_stop_during_a_resumed_settlement_loses_nothing(
    desk: Desk,  # noqa: F811
) -> None:
    """G3: the owner's Stop starts no run and leaves the recorded sale able to finish."""
    event = left_by_a_crash(desk)
    kill_at(desk, "published", mode="settle")
    desk.queue("following")
    real = RekapSettlementEffects.acknowledge

    def stopping(self: Any, event_id: str) -> None:
        desk.stop.touch()
        real(self, event_id)

    with desk.monkeypatch.context() as patch:
        patch.setattr(RekapSettlementEffects, "acknowledge", stopping)
        desk.supervise(lambda _: None)
    assert desk.children == []
    assert desk.world.quota() == [(int(number(1)), 1)]

    def take_and_stop(run_ids: list[UUID]) -> None:
        desk.take(run_ids)
        desk.stop.touch()

    desk.supervise(take_and_stop)
    assert len(desk.children) == 1
    assert state(desk, event) == ("sold", "complete")
    assert desk.world.quota() == [(int(number(1)), 1)]
