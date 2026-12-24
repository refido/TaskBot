"""Stage and run the archived Phase 1 matrix without modifying the archive."""

import argparse
import importlib
import os
import re
import runpy
import shutil
import sqlite3
import sys
from contextlib import closing
from functools import partial
from pathlib import Path
from threading import Thread
from types import ModuleType
from typing import Any

# The Phase 1 archives re-recorded with the new import paths (DEC-070). Only
# their import lines differ from the archives recorded on 2026-11-23.
ARCHIVE = "acceptedgold-c3305501"
CRASH_ARCHIVE = "acceptedcrash-c3305501"
WORKER_ARCHIVE = "workers-f54735a0"
# The archives recorded on 2026-11-23, unchanged: the rollback and the
# comparison reference. Their scripts import the old paths, which only the
# removed old_path_aliases helper served, so rolling back means reverting both
# commits (`git revert 643cb93 2f662c8`), not only renaming the three above.
OLD_ARCHIVES = ("acceptedgold-37984ff0", "acceptedcrash-45a12f05", "workers-53009644")
# Read-only archives: a run's output folder must not be inside any of them.
PROTECTED = (
    ARCHIVE,
    CRASH_ARCHIVE,
    WORKER_ARCHIVE,
    *OLD_ARCHIVES,
    "acceptance-cb9407b8",
)
MANUAL_RECOVERY_CASES = {"remote_only", "after_begin"}
SCRIPTS = (
    "entry.py",
    "matrix.py",
    "series.py",
    "shop.py",
    "routes.py",
    "faults.py",
    "goldens.py",
    "verify-raw.py",
    "sample_memory.py",
)


def replace(root: Path, script: str, old: str, new: str) -> None:
    path = root / script
    data = path.read_text(encoding="utf-8")
    if data.count(old) != 1:
        raise RuntimeError(f"Unexpected archive anchor count in {script}")
    path.write_text(data.replace(old, new), encoding="utf-8")


def check_dotenv(root: Path) -> None:
    for parent in (root, *root.parents):
        for name in (".env", ".env.local", ".env.backup.prod"):
            path = parent / name
            if path.exists() or path.is_symlink():
                raise RuntimeError("Operational dotenv path present")


def stage_archive(root: Path, project: Path, archive: Path) -> None:
    check_dotenv(project)
    check_dotenv(archive / "reference")
    root.mkdir()
    for name in SCRIPTS:
        shutil.copyfile(archive / name, root / name)
    shutil.copyfile(Path(__file__).with_name("loopback.py"), root / "loopback.py")
    for label, source in (("current", project), ("reference", archive / "reference")):
        directory = root / label
        directory.mkdir()
        names = ["main.py", "nik_region_mapping.json"]
        if label == "reference":
            # The archived reference still imports the root module, removed in R10.
            names.append("nik_parser.py")
        for name in names:
            shutil.copyfile(source / name, directory / name)
        shutil.copytree(
            source / "src",
            directory / "src",
            ignore=shutil.ignore_patterns("__pycache__", ".env*"),
        )


# DEC-073 (K2b): a completed sale lands on the shop's receipt route, as on the
# real shop and in the tracked dummy shops. The staged archive shop answers the
# sale with a 303 to that route and a synthetic transaction ID; the unclear case
# stays on /submit. Both the reference and the current side run the same patch.
SALE_RECEIPT_ROUTE = "/merchant/app/sale/struk"
ARCHIVE_SHOP_GET = """    def do_GET(self):
        if self.path=="/": return self.page(HOME if self.who() else LOGIN)"""
ARCHIVE_SHOP_SALE = """            shop.receipts.append([op,name])
            return self.page(marker+'<h2>Dummy sale receipt</h2>'+button("home","KEMBALI KE HALAMAN UTAMA"))"""
ARCHIVE_PUZZLE_ROUTE = '        assert self.page.url==origin+"/submit"'


def patch_sale_receipt_route(root: Path, *, entry: bool = True) -> None:
    replace(
        root,
        "shop.py",
        ARCHIVE_SHOP_GET,
        ARCHIVE_SHOP_GET
        + f"""
        receipt=getattr(self.server,"receipt_ids",{{}}).get(self.who())
        if receipt and self.path=="{SALE_RECEIPT_ROUTE}?transactionId="+receipt:
            return self.page('<meta name="phase1-fixture" content="locally-submitted"><h2>Dummy sale receipt</h2>'+button("home","KEMBALI KE HALAMAN UTAMA"))""",
    )
    replace(
        root,
        "shop.py",
        ARCHIVE_SHOP_SALE,
        f"""            shop.receipts.append([op,name])
            receipt="fixture-sale-"+str(len(shop.receipts))
            if not hasattr(shop,"receipt_ids"): shop.receipt_ids={{}}
            shop.receipt_ids[op]=receipt
            self.send_response(303)
            self.send_header("Location","{SALE_RECEIPT_ROUTE}?transactionId="+receipt)
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length","0"); self.end_headers(); return""",
    )
    if entry:
        replace(
            root,
            "entry.py",
            ARCHIVE_PUZZLE_ROUTE,
            f"""        assert self.page.url==origin+"/submit" or self.page.url.startswith(origin+"{SALE_RECEIPT_ROUTE}?transactionId=fixture-sale-")""",
        )


def patch_archive(root: Path) -> None:
    # Adjust local paths and destination safeguards in the staged scripts.
    patch_shop_listener(root)
    patch_sale_receipt_route(root)
    replace(
        root,
        "entry.py",
        "shop=urlsplit(origin)",
        """sys.path.append(str(root))
from loopback import isolated_port
isolated_port(origin)
shop=urlsplit(origin)""",
    )
    replace(
        root,
        "series.py",
        "INSTANCE=ROOT.parents[1]",
        'INSTANCE=Path(os.environ["PHASE1_CLUSTER"])',
    )
    secret = next(
        line
        for line in (root / "series.py").read_text(encoding="utf-8").splitlines()
        if line.startswith("SECRET=")
    )
    replace(root, "series.py", secret, 'SECRET=os.environ.pop("PILOT_DB_PASSWORD")')
    replace(
        root,
        "series.py",
        'PREFIX="p1w_"+ROOT.name.rsplit("-",1)[1]+"_"',
        'PREFIX="taskbot_quota_test_"',
    )
    replace(
        root,
        "series.py",
        "not name.startswith(PREFIX)",
        'not __import__("re").fullmatch(r"taskbot_quota_test_[0-9a-f]{8,12}",name)',
    )
    replace(
        root,
        "series.py",
        "def mkdb(name,layout,queues):",
        """OWNED=[]
def mkdb(name,layout,queues):
    if not __import__("re").fullmatch(r"taskbot_quota_test_[0-9a-f]{8,12}",name):
        raise ValueError("unapproved DB")""",
    )
    create = """            c.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(name),sql.Identifier("taskbot_phase1_seed" if layout=="restored" else "template0")))"""
    replace(root, "series.py", create, create + "\n            OWNED.append(name)")

    replace(
        root,
        "entry.py",
        "sys.path.insert(0,str(source)); os.chdir(source)",
        "sys.path.insert(0,str(source)); scratch=Path.cwd().resolve()",
    )
    replace(
        root,
        "entry.py",
        "instance=root.parents[1]",
        'instance=Path(os.environ["PHASE1_CLUSTER"])',
    )
    replace(
        root,
        "entry.py",
        'os.environ["DB_NAME"].startswith("p1w_"+root.name.rsplit("-",1)[1]+"_")',
        '__import__("re").fullmatch(r"taskbot_quota_test_[0-9a-f]{8,12}",os.environ["DB_NAME"])',
    )
    replace(root, "entry.py", 'root/"local-private"', 'scratch/"local-private"')
    replace(root, "entry.py", 'root/"blocked-web.txt"', 'scratch/"blocked-web.txt"')
    replace(
        root,
        "entry.py",
        '"browser.safebrowsing.downloads.remote.enabled":False',
        '"browser.safebrowsing.downloads.remote.enabled":False,"network.proxy.failover_direct":False,"network.trr.mode":5,"media.peerconnection.enabled":False',
    )
    # Keep WebSockets unconnected. The archived browser can block in close().
    replace(
        root,
        "entry.py",
        '    ctx.route("**/*",local_only)',
        '    ctx.route("**/*",local_only)\n    ctx.route_web_socket("**/*",lambda _:None)',
    )
    replace(
        root,
        "entry.py",
        "main.datetime=Fixed",
        """main.datetime=Fixed
DBClock=operator_store.OperatorDatabaseManager
if hasattr(DBClock,"_record_delivered_outcome"):
    sys.modules[DBClock.__module__].datetime=Fixed
else:
    original_reset=DBClock.reset_monthly_quotas
    DBClock.reset_monthly_quotas=lambda self,reference_time=None: original_reset(self, reference_time or fixed)
""",
    )

    replace(
        root,
        "matrix.py",
        'old.relocate(work,folder/"reports")',
        'work.rename(folder/"reports")',
    )
    replace(
        root,
        "matrix.py",
        '    print("START"',
        '''    local=folder/"local"
    local.mkdir()
    temp=folder/"tmp"
    temp.mkdir()
    env.update(LOCALAPPDATA=str(local),APPDATA=str(local),USERPROFILE=str(local),TEMP=str(temp),TMP=str(temp),PHASE1_CLUSTER=str(old.INSTANCE))
    dump(folder/"origin.json",env["URL_APPLICATION"])
    dump(folder/"report-root.json",str(work))
    work.mkdir()
    print("START"''',
    )
    replace(root, "matrix.py", 'cwd=ROOT/"checkout"', "cwd=folder")
    replace(
        root,
        "matrix.py",
        '    ledger={"events"',
        '    dump(folder/"exit.json",code)\n    ledger={"events"',
    )
    replace(
        root,
        "matrix.py",
        'final=old.rows(dbname); dump(folder/"final-db.json",final)',
        'final=old.rows(dbname); dump(folder/"final-db.json",final)\n    if hasattr(old,"capture_extra"): old.capture_extra(folder,dbname)',
    )

    replace(
        root,
        "goldens.py",
        "import sys,threading,json,importlib.util",
        "import os,sys,threading,json,importlib.util",
    )
    for name in ("goldens.py", "verify-raw.py"):
        replace(
            root,
            name,
            'root.parent/"acceptance-cb9407b8"',
            'Path(os.environ["PHASE1_CLUSTER"])/"verification"/"acceptance-cb9407b8"',
        )
    replace(
        root,
        "verify-raw.py",
        'path=root/"local-private"/key/"pending.sqlite3"',
        'path=root/("pass-"+db.removeprefix(series.PREFIX))/"local-private"/key/"pending.sqlite3"',
    )
    replace(
        root,
        "verify-raw.py",
        "before=snapshot()",
        """scratch=root/("pass-"+db.removeprefix(series.PREFIX))
env.update(LOCALAPPDATA=str(scratch/"local"),APPDATA=str(scratch/"local"),USERPROFILE=str(scratch/"local"),TEMP=str(scratch/"tmp"),TMP=str(scratch/"tmp"),PHASE1_CLUSTER=str(series.INSTANCE),PLAYWRIGHT_BROWSERS_PATH=os.environ["PLAYWRIGHT_BROWSERS_PATH"])
before=snapshot()""",
    )
    replace(root, "verify-raw.py", 'cwd=root/"current"', "cwd=scratch")


def read_receipts(series: ModuleType, name: str, final: dict[str, Any]) -> None:
    with closing(series.db(name)) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT column_name,data_type,is_nullable,column_default,ordinal_position "
            "FROM information_schema.columns WHERE table_schema='public' "
            "AND table_name='taskbot_quota_receipts' ORDER BY ordinal_position"
        )
        columns = cur.fetchall()
        if columns:
            cur.execute(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conrelid='public.taskbot_quota_receipts'::regclass AND contype='p'"
            )
            (key,) = cur.fetchone()
            cur.execute("SELECT * FROM public.taskbot_quota_receipts ORDER BY event_id")
            final["taskbot_quota_receipts"] = {
                "columns": columns,
                "key": key,
                "rows": cur.fetchall(),
            }


def read_pending(root: Path) -> list[Any]:
    (pending,) = root.glob("*/pending.sqlite3")
    with closing(sqlite3.connect(pending.as_uri() + "?mode=ro", uri=True)) as conn:
        return conn.execute(
            "SELECT sequence,id,ready,source,payload FROM events ORDER BY sequence"
        ).fetchall()


def capture_extra(
    matrix: ModuleType, series: ModuleType, folder: Path, name: str
) -> None:
    final = matrix.read(folder / "final-db.json")
    read_receipts(series, name, final)
    matrix.dump(folder / "final-db.json", final)
    matrix.dump(folder / "journal.json", read_pending(folder / "local-private"))


def launch_crash_child(root: Path, stage: Path, env: dict[str, str]) -> int:
    from process_job import launch  # The isolated entry point adds the harness path.

    with (
        (stage / "process.log").open("wb") as log,
        launch(
            [sys.executable, "-I", "-B", str(root / "entry.py")],
            cwd=stage,
            env=env,
            log=log,
        ) as process,
    ):
        return process.wait(timeout=180)


def patch_manual_recovery(root: Path, script: str) -> None:
    # These replacements exercise deliberate Phase QR CLI changes in staged
    # files. The archive's independent shop, database and crash checks still run.
    replace(
        root,
        "entry.py",
        '        recover(json.loads(os.environ["Q_COMMAND"]))',
        """        command=json.loads(os.environ["Q_COMMAND"])
        if command[1]=="confirmed":
            from unittest.mock import patch
            def approve_fixture_receipt(prompt):
                expected=f"Record a sale for customer number ****{os.environ['NIK_1'][-4:]} at {command[3]}? [y/N] "
                if prompt != expected:
                    raise AssertionError("Expected explicit masked fixture receipt confirmation")
                return "y"
            with patch.object(sys.stdin,"isatty",return_value=True), patch("builtins.input",side_effect=approve_fixture_receipt):
                recover(command)
        else:
            recover(command)""",
    )
    replace(
        root,
        script,
        '["drain"])!=0 and state(name)==open_rows',
        '["drain"])==3 and state(name)==open_rows',
    )
    replace(root, script, 'folder/"list"/"output.log"', 'folder/"list"/"process.log"')
    replace(
        root,
        script,
        "assert event in listing and str(nik) not in listing",
        "assert event in listing and str(nik) in listing",
    )
    replace(
        root,
        script,
        '            assert run(name,step(folder,"resolve"),action)==0',
        """            assert run(name,step(folder,"resolve"),action)==0
            assert run(name,step(folder,"resolved-id"),["no-sale",event])==4
            diagnostic=(folder/"resolved-id"/"process.log").read_text(errors="replace")
            evidence="already settled for operator operator_01 according to its database receipt" if mode=="remote_only" else "was not found in the configured journals or database receipts"
            assert evidence in diagnostic""",
    )


def run_native_crashes(root: Path, verification: Path, case: str) -> None:
    script = "crashes.py"
    shutil.copyfile(verification / CRASH_ARCHIVE / script, root / script)
    if case in MANUAL_RECOVERY_CASES:
        patch_manual_recovery(root, script)
    replace(
        root,
        script,
        """    with (stage/"output.log").open("wb") as f:
        code=subprocess.run([sys.executable,"-I","-B",str(root/"entry.py")],cwd=root/"current",env=env,stdout=f,stderr=subprocess.STDOUT,timeout=180).returncode""",
        """    local=stage/"local"; local.mkdir()
    temp=stage/"tmp"; temp.mkdir()
    env.update(LOCALAPPDATA=str(local),APPDATA=str(local),USERPROFILE=str(local),TEMP=str(temp),TMP=str(temp),PHASE1_CLUSTER=str(db.INSTANCE))
    code=raw_run(stage,env)""",
    )
    replace(
        root,
        script,
        "    return code",
        """    (stage/"reports").mkdir(exist_ok=True)
    capture_crash(db,name,stage,shop,code)
    return code""",
    )
    replace(
        root,
        script,
        'file=root/"local-private"/key/"pending.sqlite3"',
        'file=folder/"recovery-journal"/key/"pending.sqlite3"',
    )
    replace(
        root,
        script,
        '    for mode in ("after_confirm","after_stage","before_commit","after_commit","remote_only","after_begin"):',
        "    pairs=[]\n    for trial in range(1,4):\n        mode=requested_case",
    )
    replace(
        root,
        script,
        "        folder=root/mode; folder.mkdir()",
        """        run_id=uuid.uuid4().hex[:10]
        folder=root/("pass-"+run_id); folder.mkdir()
        db.dump(folder/"origin.json",f"http://127.0.0.1:{shop.server_port}")
        db.dump(folder/"report-root.json",str(root/"output"))""",
    )
    replace(
        root,
        script,
        "        assert snapshot(name)==[2,0]",
        '        db.dump(folder/"initial-db.json",db.rows(name))\n        raw_start(folder,name,shop,str(nik))\n        assert snapshot(name)==[2,0]',
    )
    replace(
        root,
        script,
        '    print("PASS 6 abrupt process exits, recovery repeated, no duplicate sale or quota",flush=True)',
        '    print("PASS 3 archived abrupt-exit recovery cases",flush=True)',
    )
    replace(
        root,
        script,
        '        results.append(rec);db.dump(root/"crashes.json",results)',
        """        results.append(rec);db.dump(root/"crashes.json",results)
        pairs.append([trial,mode,run_id])
        db.dump(root/"paired.json",{"port":shop.server_port,"pairs":pairs})""",
    )

    def capture_crash(
        series: ModuleType, name: str, stage: Path, shop: Any, code: int
    ) -> None:
        final = series.rows(name)
        read_receipts(series, name, final)
        series.dump(stage / "database.json", final)
        series.dump(
            stage / "ledger.json", {"events": shop.events, "receipts": shop.receipts}
        )
        series.dump(
            stage / "journal.json", read_pending(stage.parent / "recovery-journal")
        )
        series.dump(stage / "exit.json", code)

    # The two mapped cases also keep raw files for the independent checker.
    from raw_witness import RawWitness, judge

    witnesses: list[RawWitness] = []

    def raw_start(folder: Path, name: str, shop: Any, customer: str) -> None:
        if case not in MANUAL_RECOVERY_CASES:
            witnesses.append(
                RawWitness(
                    folder / "raw",
                    series.INSTANCE,
                    name,
                    series.SECRET,
                    shop,
                    folder / "recovery-journal",
                    customers=[customer],
                    sold_in="shop",
                )
            )

    def raw_run(stage: Path, env: dict[str, str]) -> int:
        child = partial(launch_crash_child, root, stage, env)
        return witnesses[-1].step(stage.name, child) if witnesses else child()

    sys.path.insert(0, str(root))
    series = importlib.import_module("series")
    try:
        runpy.run_path(
            str(root / script),
            run_name="__main__",
            init_globals={
                "requested_case": case,
                "capture_crash": capture_crash,
                "raw_start": raw_start,
                "raw_run": raw_run,
            },
        )
        for witness in witnesses:
            judge(witness.folder)
    finally:
        for witness in witnesses:
            witness.close()
        drop_owned(series)


def run_pairs(root: Path, series: ModuleType, matrix: ModuleType) -> None:
    series.__dict__["capture_extra"] = lambda folder, name: capture_extra(
        matrix, series, folder, name
    )
    # Reuse the archive's clean-route and updates-route assertions.
    matrix.SETS.update(clean=["direct"], updates=["close"])
    with matrix.DummyShop() as shop:
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            pairs: list[list[Any]] = []
            for trial in range(1, 4):
                for case, external_case in (("direct", "clean"), ("close", "updates")):
                    result = matrix.one(shop, external_case, "current")
                    pairs.append([trial, case, result["id"]])
                    matrix.dump(
                        root / "paired.json", {"port": shop.server_port, "pairs": pairs}
                    )
        finally:
            shop.shutdown()
            thread.join()


def patch_route_cases(root: Path) -> None:
    # Keep the archived route and fault assertions. Add the two stop cases
    # from the archived whole-app series to the matrix's single-account driver.
    replace(
        root,
        "matrix.py",
        "    else:\n        assert shop.receipts==",
        """    elif case in ("unclear","stock"):
        expected_status = "error" if case == "unclear" else "skipped_out_of_stock"
        expected_events = [[OP,"login",""],[OP,"lookup",case]]
        if case == "unclear": expected_events.append([OP,"submit",case])
        assert shop.events == expected_events and not shop.receipts
        assert detail["jsonl"] == detail["csv"] == [[case,expected_status]]
        if case == "unclear":
            # An unconfirmed sale stops the operator for a receipt check (DEC-053,
            # F492): the event stays open and nothing is delivered to the database.
            assert code == 0 and detail["run"] == "failed"
            assert detail["outcome"]["status"] == "needs_review"
            assert items[0].get("error_label") == "sale_unconfirmed"
            assert csvrows == [{k: "" if v is None else str(v) for k,v in items[0].items()}]
            ((_,event_id,ready,_,payload),) = read(folder/"journal.json")
            record = json.loads(payload)
            assert uuid.UUID(event_id).version == 4 and ready == 0
            assert str(record["nik"]) == keys[0] and "status" not in record
            assert not read(folder/"final-db.json").get("taskbot_quota_receipts",{}).get("rows")
            assert lines(rr/"database"/"database_events.jsonl") == []
        else:
            assert code == 0 and detail["run"] == "completed_with_errors"
        assert detail["outcome"]["remaining_nik_count"] == int(case == "stock")
        assert detail["outcome"]["persistence_status"] == "successful"
        assert all(quota == 2 for quota in quotas.values())
    else:
        assert shop.receipts==""",
    )
    replace(
        root,
        "matrix.py",
        'if case in ("common","updates","clean"):',
        'if case in ("common","updates","clean","type_nib","consent_nib","both_nib","both_update"):',
    )


def run_scenario_pairs(
    root: Path, series: ModuleType, matrix: ModuleType, case: str
) -> None:
    series.__dict__["capture_extra"] = lambda folder, name: capture_extra(
        matrix, series, folder, name
    )
    for label, index in (("unclear", 4), ("stock", 5), ("later", 6)):
        matrix.KEYS[label] = series.number(index)
    matrix.SETS.setdefault(
        case, ["direct"] if case in {"month", "permanent"} else [case]
    )
    if case == "stock":
        matrix.SETS[case].append("later")
    external_case = case
    if case == "close":
        external_case = "updates"
        matrix.SETS[external_case] = [case]
    with matrix.DummyShop() as shop:
        thread = Thread(target=shop.serve_forever, daemon=True)
        thread.start()
        try:
            pairs = []
            for trial in range(1, 4):
                result = matrix.one(shop, external_case, "current")
                pairs.append([trial, case, result["id"]])
                matrix.dump(
                    root / "paired.json", {"port": shop.server_port, "pairs": pairs}
                )
        finally:
            shop.shutdown()
            thread.join()


def drop_owned(series: ModuleType) -> None:
    with closing(series.db("postgres")) as conn:
        conn.autocommit = True
        with conn.cursor() as cur:
            for name in series.OWNED:
                if not re.fullmatch(r"taskbot_quota_test_[0-9a-f]{8,12}", name):
                    raise RuntimeError("Unexpected cleanup name")
                cur.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
    print(f"Dropped {len(series.OWNED)} disposable databases", flush=True)


def patch_shop_listener(root: Path) -> None:
    replace(
        root,
        "shop.py",
        "from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer",
        "from http.server import BaseHTTPRequestHandler\nfrom loopback import LoopbackHTTPServer as ThreadingHTTPServer",
    )


def patch_worker_archive(root: Path, verification: Path) -> None:
    archive = verification / WORKER_ARCHIVE
    for name in ("shop.py", "observe.py", "verify-workers.py"):
        shutil.copyfile(archive / name, root / name)
    patch_shop_listener(root)
    # entry.py stays the patched gold-archive copy; only the shop is replaced.
    patch_sale_receipt_route(root, entry=False)
    replace(
        root,
        "entry.py",
        "    def local_only(route):",
        """    probe_url="http://192.0.2.1/taskbot-harness-probe"
    blocked_probe=False
    def local_only(route):
        nonlocal blocked_probe""",
    )
    replace(
        root,
        "entry.py",
        "            route.abort()",
        "            blocked_probe |= route.request.url == probe_url\n            route.abort()",
    )
    replace(
        root,
        "entry.py",
        "    return ctx",
        """    from playwright.sync_api import Error
    probe=ctx.new_page()
    try:
        probe.goto(probe_url,timeout=5000)
    except Error:
        if not blocked_probe: raise
    else:
        raise RuntimeError("Firefox accepted a non-loopback request")
    finally:
        probe.close()
    with (scratch/"browser-isolation.log").open("a",encoding="utf8") as log:
        log.write("Firefox route aborted the non-loopback probe\\n")
    return ctx""",
    )
    replace(
        root,
        "entry.py",
        "\nmain.main()",
        "\nfrom observe import instrument\ninstrument(main,root)\nmain.main()",
    )


def output_allowed(root: Path, verification: Path) -> bool:
    """Return True when `root` is below `verification` and outside every archive."""
    return (
        root != verification
        and root.is_relative_to(verification)
        and not any(root.is_relative_to(verification / name) for name in PROTECTED)
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=(
            "paired",
            "golden",
            "routes",
            "month",
            "persistence",
            "recovery",
            "workers",
            "postgres",
        ),
    )
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--case",
        choices=(
            "type_nib",
            "consent_nib",
            "both_nib",
            "close",
            "both_update",
            "unclear",
            "stock",
            "jsonl",
            "permanent",
            "db_once",
            "db_always",
            "after_confirm",
            "after_commit",
            "journal_order",
            "remote_only",
            "after_begin",
            "operator_01_first",
            "operator_02_first",
        ),
    )
    args = parser.parse_args()
    route_cases = {
        "type_nib",
        "consent_nib",
        "both_nib",
        "close",
        "both_update",
        "unclear",
        "stock",
    }
    persistence_cases = {"jsonl", "permanent", "db_once", "db_always"}
    mode_cases = {
        "routes": route_cases,
        "persistence": persistence_cases,
        "recovery": {"after_confirm", "after_commit", "journal_order"}
        | MANUAL_RECOVERY_CASES,
        "workers": {"operator_01_first", "operator_02_first"},
    }
    if args.mode in mode_cases and args.case not in mode_cases[args.mode]:
        parser.error("Select a case supported by the replay mode")
    if args.mode not in mode_cases and args.case is not None:
        parser.error("This replay mode selects its own cases")
    if os.name != "nt" or os.environ.get("PYTHON_DOTENV_DISABLED") != "1":
        parser.error("Run via replay_external.ps1 on the Windows Phase 1 test host")
    project = Path(__file__).resolve().parents[2]
    cluster = (Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "phase1-pg18").resolve(
        strict=True
    )
    verification = cluster / "verification"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    root = args.output.resolve()
    if not output_allowed(root, verification):
        parser.error("Choose a fresh output directory inside local verification")
    os.environ["PHASE1_CLUSTER"] = str(cluster)
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(
        cluster.parent.parent / "ms-playwright"
    )
    if args.mode == "postgres":
        sys.path.insert(0, str(Path(__file__).parent))
        importlib.import_module("postgres_contracts").run(root, cluster)
        return
    stage_archive(root, project, verification / ARCHIVE)
    patch_archive(root)
    if args.mode == "recovery":
        replace(
            root,
            "entry.py",
            'scratch/"local-private"',
            'scratch.parent/"recovery-journal"',
        )
        replace(
            root,
            "entry.py",
            "            os._exit(77)",
            "            main.logger.complete()\n            os._exit(77)",
        )
        if args.case != "journal_order":
            run_native_crashes(root, verification, args.case)
            return
        replace(
            root,
            "entry.py",
            '    if os.environ.get("Q_COMMAND"):',
            f"""    if os.environ.get("Q_ORDER_SETUP") == "1":
        sys.path.append({str(project / "tests" / "harness")!r})
        from recovery_seed import seed
        seed()
        sys.exit(0)
    if os.environ.get("Q_COMMAND"):""",
        )
        sys.path.insert(0, str(project / "tests" / "harness"))
        importlib.import_module("recovery_runner").archive_runs(
            root, cluster, args.case
        )
        print(
            "PASS journal_order: three seeded trials with database commit-order checks"
        )
        return
    if args.mode == "workers":
        patch_worker_archive(root, verification)
        sys.path.insert(0, str(project / "tests" / "harness"))
        importlib.import_module("worker_runner").archive_runs(root, cluster, args.case)
        return
    if args.mode == "routes":
        patch_route_cases(root)
        if args.case == "unclear":
            replace(
                root,
                "entry.py",
                'source=root/os.environ.get("Q_REVISION","current")',
                f"source=Path({str(project)!r})",
            )
    elif args.mode == "month":
        replace(
            root,
            "entry.py",
            "sys.path.insert(0,str(source)); scratch=Path.cwd().resolve()",
            f"""sys.path.insert(0,str(source)); scratch=Path.cwd().resolve()
sys.path.append({str(project / "tests" / "harness")!r})
from fixture_clock import set_wib
set_wib()""",
        )
        replace(
            root,
            "entry.py",
            'fixed=datetime.fromisoformat("2026-11-23T12:00:00+07:00")',
            'fixed=datetime.fromisoformat("2026-12-01T00:05:00+07:00")',
        )
        replace(
            root,
            "matrix.py",
            'if case in ("common","updates","clean"):',
            'if case in ("common","updates","clean","month"):',
        )
        replace(
            root,
            "matrix.py",
            'assert quotas[label]==2+int("close" not in steps)',
            'assert quotas[label]==(0 if case=="month" else 2)+int("close" not in steps)',
        )

    sys.path.insert(0, str(root))
    series = importlib.import_module("series")
    try:
        if args.mode == "golden":
            runpy.run_path(str(root / "goldens.py"), run_name="__main__")
            runpy.run_path(str(root / "verify-raw.py"), run_name="__main__")
        elif args.mode in mode_cases:
            run_scenario_pairs(
                root, series, importlib.import_module("matrix"), args.case
            )
        elif args.mode == "month":
            run_scenario_pairs(root, series, importlib.import_module("matrix"), "month")
        else:
            run_pairs(root, series, importlib.import_module("matrix"))
    finally:
        drop_owned(series)


if __name__ == "__main__":
    main()
