"""The owner's manual correction of an unverified sale: report correction and timing.

W16 (DEC-062, DEC-063, DEC-064, re-baseline RB5–RB7 in the manual correction plan). The
report files are real files in a temporary folder; every customer number is synthetic.
"""

from __future__ import annotations

import json
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from settlement_run import Run, Sale, write_run

from src.database.quota_delivery import manual_correction
from src.database.quota_delivery.manual_correction import (
    CorrectionRefused,
    ReportCorrection,
    not_before,
)
from src.shared import rekap_settlement_projection as projection
from src.shared.rekap_settlement_projection import (
    ARTIFACT,
    REASON_CODES,
    SettlementConflictError,
    SettlementEffect,
    corrections_visible,
    effective_outcome,
    read_effects,
    read_settlement_summary,
    record_effect,
)
from src.shared.transaction_outcome import SALE_UNCONFIRMED

NUMBER = "9999000000000101"
OTHER = "9999000000000102"
NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture(autouse=True)
def switches_off(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (projection.SWITCH, projection.MANUAL_SWITCH):
        monkeypatch.delenv(name, raising=False)


def _run(tmp_path: Path, *sales: Sale) -> Run:
    run = Run(tmp_path / "reports", NOW - timedelta(hours=3))
    run.sales.extend(sales)
    return write_run(run)


def _sale(run_start: datetime, minute: int = 0, number: str = NUMBER) -> Sale:
    return Sale(
        number, run_start + timedelta(minutes=minute), event_id=str(uuid.uuid4())
    )


def _payload(sale: Sale) -> dict[str, Any]:
    return {
        "nik": sale.number,
        "operator_id": "operator_01",
        "started_at": sale.started_at,
    }


# --- Projection vocabulary and visibility -------------------------------------------------


def test_owner_reasons_are_their_own_set_beside_p1s() -> None:
    assert len(REASON_CODES) == 30
    assert projection.OWNER_REASON_CODES == frozenset({"owner_no_sale", "owner_sale"})
    assert not projection.OWNER_REASON_CODES & REASON_CODES
    effect = SettlementEffect(
        event_id=str(uuid.uuid4()),
        item_started_at="2026-12-21T09:00:00+07:00",
        outcome="not_sold",
        reason="owner_no_sale",
        rule_version="owner/1",
    )
    assert effect.reason == "owner_no_sale"
    with pytest.raises(ValueError, match="reason"):
        SettlementEffect(
            event_id=effect.event_id,
            item_started_at=effect.item_started_at,
            outcome="not_sold",
            reason="owner_typed_text",
            rule_version="owner/1",
        )


def test_an_owner_no_sale_has_its_own_label_and_others_keep_theirs() -> None:
    owner = effective_outcome("error", SALE_UNCONFIRMED, "not_sold", "owner_no_sale")
    assert (owner.status, owner.error_label, owner.held) == (
        "no_sale",
        "owner_no_sale",
        False,
    )
    automatic = effective_outcome(
        "error", SALE_UNCONFIRMED, "not_sold", "no_sale_rule_met"
    )
    assert automatic.error_label == "rekap_no_sale"
    assert effective_outcome("error", SALE_UNCONFIRMED, "not_sold").error_label == (
        "rekap_no_sale"
    )
    sold = effective_outcome("error", SALE_UNCONFIRMED, "sold", "owner_sale")
    assert (sold.status, sold.error_label) == ("completed", "")


@pytest.mark.parametrize(
    ("settlement", "manual", "visible"),
    [("0", "0", False), ("1", "0", True), ("0", "1", True), ("1", "1", True)],
)
def test_corrections_are_visible_with_either_switch(
    monkeypatch: pytest.MonkeyPatch, settlement: str, manual: str, visible: bool
) -> None:
    monkeypatch.setenv(projection.SWITCH, settlement)
    monkeypatch.setenv(projection.MANUAL_SWITCH, manual)
    assert corrections_visible() is visible
    assert projection.settlement_enabled() is (settlement == "1")
    assert projection.manual_correction_enabled() is (manual == "1")


def test_a_manual_correction_shows_in_the_summary_without_automatic_settlement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sale = _sale(NOW - timedelta(hours=3))
    run = _run(tmp_path, sale)
    correction = ReportCorrection.prepare(
        Path(run.source), "operator_01", sale.event_id or "", _payload(sale), "no_sale"
    )
    assert correction.apply() is True
    snapshot = json.loads((run.folder / "summary.json").read_text(encoding="utf-8"))
    assert read_settlement_summary(run.folder, snapshot) is None
    monkeypatch.setenv(projection.MANUAL_SWITCH, "1")
    block = read_settlement_summary(run.folder, snapshot)
    assert block is not None
    assert block["publication"] == "complete"
    assert block["effective_counts"] == {"completed": 0, "error": 0, "no_sale": 1}
    assert block["reason_counts"] == {"owner_no_sale": 1}
    assert block["held"] == 0


# --- The 60-minute rule (Manual correction Q4) --------------------------------------------


def test_no_sale_waits_sixty_minutes_after_the_latest_known_finish() -> None:
    start = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
    assert not_before(start, ()) == start + timedelta(minutes=60)
    finish = start + timedelta(seconds=40)
    assert not_before(start, (None, finish)) == finish + timedelta(minutes=60)
    later = start + timedelta(minutes=5)
    assert not_before(start, (finish, later)) == later + timedelta(minutes=60)
    # A finish before the start is not trusted; the start decides.
    assert not_before(start, (start - timedelta(hours=1),)) == start + timedelta(
        minutes=60
    )


def test_a_recent_no_sale_is_refused_before_anything_is_written(
    tmp_path: Path,
) -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    run = Run(tmp_path / "reports", now - timedelta(minutes=30))
    sale = _sale(run.started)
    run.sales.append(sale)
    write_run(run)
    with pytest.raises(CorrectionRefused) as refused:
        ReportCorrection.prepare(
            Path(run.source),
            "operator_01",
            sale.event_id or "",
            _payload(sale),
            "no_sale",
        )
    assert refused.value.code == "too_recent"
    assert "60 minutes" in str(refused.value)
    assert not (run.folder / ARTIFACT).exists()
    # A verified sale has no waiting time.
    sold = ReportCorrection.prepare(
        Path(run.source), "operator_01", sale.event_id or "", _payload(sale), "sale"
    )
    assert sold.report == "found"


def test_a_missing_start_time_is_never_cleared(tmp_path: Path) -> None:
    sale = _sale(NOW - timedelta(hours=3))
    run = _run(tmp_path, sale)
    payload = {**_payload(sale), "started_at": None}
    with pytest.raises(CorrectionRefused) as refused:
        ReportCorrection.prepare(
            Path(run.source), "operator_01", sale.event_id or "", payload, "no_sale"
        )
    assert refused.value.code == "start_time_missing"


# --- The report correction (RB5) ----------------------------------------------------------


def test_the_report_row_is_corrected_once_and_replays_change_nothing(
    tmp_path: Path,
) -> None:
    start = NOW - timedelta(hours=3)
    sale, other = _sale(start), _sale(start, minute=1, number=OTHER)
    run = _run(tmp_path, sale, other)
    before = (run.folder / "items.jsonl").read_bytes()
    correction = ReportCorrection.prepare(
        Path(run.source), "operator_01", sale.event_id or "", _payload(sale), "no_sale"
    )
    assert correction.report == "found"
    assert correction.apply() is True
    stored = read_effects(run.folder)
    assert stored is not None
    record = stored.records[sale.event_id or ""]
    assert (
        record.effect.outcome,
        record.effect.reason,
        record.effect.rule_version,
    ) == (
        "not_sold",
        "owner_no_sale",
        "owner/1",
    )
    assert (record.effective_status, record.effective_error_label) == (
        "no_sale",
        "owner_no_sale",
    )
    summary = json.loads((run.folder / "summary.json").read_text(encoding="utf-8"))
    assert summary["rekap_settlement"]["revision"] == 1
    assert summary["rekap_settlement"]["held"] == 1  # the other sale stays held
    # The original rows are never rewritten.
    assert (run.folder / "items.jsonl").read_bytes() == before
    artifact = (run.folder / ARTIFACT).read_bytes()
    assert NUMBER.encode() not in artifact and NUMBER[-4:].encode() not in artifact
    again = ReportCorrection.prepare(
        Path(run.source), "operator_01", sale.event_id or "", _payload(sale), "no_sale"
    )
    assert again.report == "already_corrected"
    assert again.apply() is False
    assert read_effects(run.folder) == stored


def test_a_sale_corrects_the_row_to_completed(tmp_path: Path) -> None:
    sale = _sale(NOW - timedelta(hours=3))
    run = _run(tmp_path, sale)
    correction = ReportCorrection.prepare(
        Path(run.source), "operator_01", sale.event_id or "", _payload(sale), "sale"
    )
    assert correction.apply() is True
    stored = read_effects(run.folder)
    assert stored is not None
    record = stored.records[sale.event_id or ""]
    assert (record.effect.outcome, record.effect.reason) == ("sold", "owner_sale")
    assert record.effective_status == "completed"


def test_a_held_automatic_record_is_replaced_by_the_owners_decision(
    tmp_path: Path,
) -> None:
    sale = _sale(NOW - timedelta(hours=3))
    run = _run(tmp_path, sale)
    hold = SettlementEffect(
        event_id=sale.event_id or "",
        item_started_at=sale.started_at,
        outcome="unverified_hold",
        reason="count_evidence_missing",
        rule_version="pilot6-2026-12-15",
    )
    record_effect(run.folder, hold, "error", SALE_UNCONFIRMED)
    correction = ReportCorrection.prepare(
        Path(run.source), "operator_01", sale.event_id or "", _payload(sale), "no_sale"
    )
    assert correction.report == "found"
    assert correction.apply() is True
    stored = read_effects(run.folder)
    assert stored is not None
    assert stored.records[sale.event_id or ""].effect.reason == "owner_no_sale"


def test_a_different_final_decision_is_refused_before_anything_changes(
    tmp_path: Path,
) -> None:
    sale = _sale(NOW - timedelta(hours=3))
    run = _run(tmp_path, sale)
    sold = SettlementEffect(
        event_id=sale.event_id or "",
        item_started_at=sale.started_at,
        outcome="sold",
        reason="exact_detail_match",
        rule_version="pilot6-2026-12-15",
    )
    record_effect(run.folder, sold, "error", SALE_UNCONFIRMED)
    before = (run.folder / ARTIFACT).read_bytes()
    with pytest.raises(CorrectionRefused) as refused:
        ReportCorrection.prepare(
            Path(run.source),
            "operator_01",
            sale.event_id or "",
            _payload(sale),
            "no_sale",
        )
    assert refused.value.code == "already_settled"
    assert (run.folder / ARTIFACT).read_bytes() == before


@pytest.mark.parametrize("layout", ["missing", "ambiguous", "not_unconfirmed"])
def test_the_report_is_left_alone_unless_exactly_one_unconfirmed_row_matches(
    tmp_path: Path, layout: str
) -> None:
    start = NOW - timedelta(hours=3)
    sale = _sale(start)
    if layout == "missing":
        run = _run(tmp_path)
    elif layout == "ambiguous":
        twin = Sale(OTHER, sale.started, event_id=str(uuid.uuid4()))
        run = _run(tmp_path, sale, twin)
    else:
        sale.confirmed = True
        run = _run(tmp_path, sale)
    correction = ReportCorrection.prepare(
        Path(run.source), "operator_01", sale.event_id or "", _payload(sale), "no_sale"
    )
    assert correction.report == layout
    assert correction.apply() is False
    assert not (run.folder / ARTIFACT).exists()


def test_a_report_outside_the_run_layout_is_not_corrected(tmp_path: Path) -> None:
    sale = _sale(NOW - timedelta(hours=3))
    run = _run(tmp_path, sale)
    stray = tmp_path / "elsewhere" / "items.jsonl"
    stray.parent.mkdir()
    stray.write_bytes((run.folder / "items.jsonl").read_bytes())
    correction = ReportCorrection.prepare(
        stray, "operator_01", sale.event_id or "", _payload(sale), "no_sale"
    )
    assert correction.report == "missing"
    # Another operator's folder is not this operator's report either.
    other = ReportCorrection.prepare(
        Path(run.source), "operator_02", sale.event_id or "", _payload(sale), "no_sale"
    )
    assert other.report == "missing"


def test_a_conflicting_row_decision_for_another_event_is_refused(
    tmp_path: Path,
) -> None:
    sale = _sale(NOW - timedelta(hours=3))
    run = _run(tmp_path, sale)
    first = ReportCorrection.prepare(
        Path(run.source), "operator_01", sale.event_id or "", _payload(sale), "no_sale"
    )
    assert first.apply() is True
    stranger = str(uuid.uuid4())
    with pytest.raises(CorrectionRefused) as refused:
        ReportCorrection.prepare(
            Path(run.source), "operator_01", stranger, _payload(sale), "no_sale"
        )
    assert refused.value.code == "report_row_ambiguous"


def test_only_exactly_one_turns_the_manual_switch_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert manual_correction.enabled() is False
    monkeypatch.setenv(projection.MANUAL_SWITCH, "1")
    assert manual_correction.enabled() is True
    # The API refuses to start with any other value (see the route tests); every
    # other reader treats it as off, which keeps today's behavior.
    for value in ("true", "yes", "2", " 0 "):
        monkeypatch.setenv(projection.MANUAL_SWITCH, value)
        assert manual_correction.enabled() is False


def test_a_conflicting_artifact_is_reported_as_a_settlement_conflict(
    tmp_path: Path,
) -> None:
    sale = _sale(NOW - timedelta(hours=3))
    run = _run(tmp_path, sale)
    (run.folder / ARTIFACT).write_text("{not json", encoding="utf-8")
    with pytest.raises(SettlementConflictError):
        record_effect(
            run.folder,
            SettlementEffect(
                event_id=sale.event_id or "",
                item_started_at=sale.started_at,
                outcome="not_sold",
                reason="owner_no_sale",
                rule_version="owner/1",
            ),
            "error",
            SALE_UNCONFIRMED,
        )
    with pytest.raises(CorrectionRefused) as refused:
        ReportCorrection.prepare(
            Path(run.source),
            "operator_01",
            sale.event_id or "",
            _payload(sale),
            "no_sale",
        )
    assert refused.value.code == "report_unreadable"
