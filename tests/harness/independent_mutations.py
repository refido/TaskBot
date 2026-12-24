"""Prove that `independent_check.py` notices real faults, not only edited evidence.

Each fault goes into its own copy of the product, inside the run's folder. The same case of
`independent_replay.py` then runs with that copy, and its verdict must name the expected
claim. The tracked files are never changed. One run without a fault must pass.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from isolation import PROJECT, check_dotenv

JOURNAL = "src/database/quota_delivery/quota_journal.py"
RECOVERY = "src/database/quota_delivery/recover_quota.py"
STORE = "src/database/operator_quota_store/operator_store.py"
SALES = "src/business_workflow/customer_transaction/transaction_processor.py"
PARALLEL = 6
NEXT_EVENT = "WHERE ready IN (1, 2) ORDER BY sequence LIMIT 1"
ACKNOWLEDGE = """        deliver(row["id"], row["source"], json.loads(row["payload"]))
        # deliver returns only after PostgreSQL commits the receipt and quota.
        with self._db:
            self._db.execute("DELETE FROM events WHERE id=?", (row["id"],))
"""
DRAIN = """        while row := self._db.execute(
            "SELECT id, source, payload FROM events WHERE ready IN (1, 2) ORDER BY sequence LIMIT 1"
        ).fetchone():
            self._deliver_row(row, deliver)
"""


@dataclass(frozen=True)
class Fault:
    what: str
    file: str
    old: str
    new: str
    claim: str
    case: str = "seeded"


FAULTS: Mapping[str, Fault] = {
    "reversed_journal": Fault(
        "new events get a lower place than the older ones",
        JOURNAL,
        '"INSERT INTO events(id, ready, source, payload) VALUES (?, 0, ?, ?)"',
        '"INSERT INTO events(sequence, id, ready, source, payload) VALUES '
        '((SELECT coalesce(min(sequence), 100) - 1 FROM events), ?, 0, ?, ?)"',
        "journal_follows_sales",
    ),
    "newest_first": Fault(
        "the newest event is delivered first",
        JOURNAL,
        NEXT_EVENT,
        "WHERE ready IN (1, 2) ORDER BY sequence DESC LIMIT 1",
        "delivery_follows_journal",
    ),
    "by_number": Fault(
        "events are delivered by customer number",
        JOURNAL,
        NEXT_EVENT,
        "WHERE ready IN (1, 2) ORDER BY json_extract(payload, '$.nik') LIMIT 1",
        "delivery_follows_journal",
    ),
    "overtaking": Fault(
        "a refused event is skipped and the next one is delivered",
        JOURNAL,
        DRAIN,
        """        from contextlib import suppress
        for row in self._db.execute(
            "SELECT id, source, payload FROM events WHERE ready IN (1, 2) ORDER BY sequence"
        ).fetchall():
            with suppress(Exception):
                self._deliver_row(row, deliver)
""",
        "delivery_follows_journal",
    ),
    "wrong_time": Fault(
        "a receipt gets a time that differs by one microsecond",
        STORE,
        'receipt_time = datetime.fromisoformat(payload["finished_at"])',
        'receipt_time = datetime.fromisoformat(payload["finished_at"]).replace(microsecond=1)',
        "receipt_matches_journal",
    ),
    "split_commit": Fault(
        "the receipt is committed before the quota",
        STORE,
        "        result = self.upsert_record(\n",
        "        cursor.connection.commit()\n        result = self.upsert_record(\n",
        "one_quota_step_per_receipt",
    ),
    "double_count": Fault(
        "one sale counts as two",
        STORE,
        "                record.kuota_delta,\n                record.kuota_delta,\n",
        "                record.kuota_delta * 2,\n                record.kuota_delta * 2,\n",
        "one_quota_step_per_receipt",
    ),
    "early_acknowledgement": Fault(
        "the journal forgets an event before PostgreSQL has it",
        JOURNAL,
        ACKNOWLEDGE,
        """        with self._db:
            self._db.execute("DELETE FROM events WHERE id=?", (row["id"],))
        deliver(row["id"], row["source"], json.loads(row["payload"]))
""",
        "nothing_lost_or_left",
    ),
    "counted_again": Fault(
        "a delivery that PostgreSQL already has counts again",
        STORE,
        """                    raise ValueError("Quota receipt does not match this delivery")
                return None
""",
        """                    raise ValueError("Quota receipt does not match this delivery")
""",
        "replay_changes_nothing",
    ),
    "recovery_visits_shop": Fault(
        "a recovery opens the shop",
        RECOVERY,
        "    syncer.finish_delivery()\n",
        "    import urllib.request\n"
        '    urllib.request.urlopen(os.environ["URL_APPLICATION"]).read()\n'
        "    syncer.finish_delivery()\n",
        "no_second_sale",
    ),
    "sold_twice": Fault(
        "the first customer comes back and TaskBot has forgotten the confirmed sale",
        SALES,
        "for nik in self.config.nik:",
        "for nik in (*self.config.nik, self.config.nik[0]):\n"
        "            self._confirmed_success_niks.clear()",
        "no_second_sale",
        "sold",
    ),
    "no_sale_time": Fault(
        "a sale does not become the customer's last sale",
        STORE,
        "last_transaction_time = event_time if record.kuota_delta > 0 else None",
        "last_transaction_time = None",
        "final_state",
    ),
}


def copy_product(target: Path, fault: Fault | None) -> None:
    target.mkdir()
    for name in ("main.py", "nik_region_mapping.json"):
        shutil.copyfile(PROJECT / name, target / name)
    for name in ("src", "tests/harness"):
        shutil.copytree(
            PROJECT / name,
            target / name,
            ignore=shutil.ignore_patterns("__pycache__", ".env*"),
        )
    if fault is not None:
        path = target / fault.file
        text = path.read_text(encoding="utf-8")
        if text.count(fault.old) != 1:
            raise RuntimeError(f"Expected one place for this fault: {fault.what}")
        path.write_text(text.replace(fault.old, fault.new), encoding="utf-8")


def attempt(folder: Path, name: str, fault: Fault | None, case: str) -> list[str]:
    """Run one copy and return the claims that its verdict calls broken."""
    root = folder / name
    root.mkdir()
    copy_product(root / "product", fault)
    script = root / "product" / "tests" / "harness" / "independent_replay.py"
    with (root / "run.log").open("wb") as log:
        code = subprocess.run(
            [sys.executable, "-B", str(script), case, str(root / "run")],
            stdout=log,
            stderr=subprocess.STDOUT,
            timeout=300,
            check=False,
        ).returncode
    judged = root / "run" / "raw" / "verdict.json"
    if not judged.is_file():
        raise RuntimeError(f"{name}: no verdict, so no proof. See {root / 'run.log'}")
    verdict = json.loads(judged.read_text(encoding="utf-8"))
    broken = [claim["claim"] for claim in verdict["claims"] if not claim["holds"]]
    if bool(broken) != (code != 0):
        raise RuntimeError(f"{name}: exit {code} does not fit the verdict {broken}")
    return broken


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    artifact = parser.parse_args().artifact.resolve()
    if os.name != "nt" or os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        parser.error("Run via the isolated harness launcher")
    check_dotenv(PROJECT)
    cluster = Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "phase1-pg18"
    if not artifact.is_relative_to(cluster.resolve(strict=True) / "verification"):
        parser.error("Use a fresh path within local verification")
    artifact.mkdir()
    with ThreadPoolExecutor(PARALLEL) as pool:
        jobs = {
            name: pool.submit(attempt, artifact, name, fault, fault.case)
            for name, fault in FAULTS.items()
        }
        jobs["no_fault"] = pool.submit(attempt, artifact, "no_fault", None, "seeded")
    results, missed = {}, []
    for name, job in jobs.items():
        broken = job.result()
        expected = FAULTS[name].claim if name in FAULTS else None
        caught = expected in broken if expected else not broken
        results[name] = {"expected": expected, "broken": broken, "caught": caught}
        print(f"{'PASS' if caught else 'MISSED'} {name}: {broken}", flush=True)
        if not caught:
            missed.append(name)
    (artifact / "faults.json").write_text(
        json.dumps(results, indent=2) + "\n", encoding="utf-8"
    )
    if missed:
        raise SystemExit(f"The checker missed: {', '.join(missed)}")


if __name__ == "__main__":
    main()
