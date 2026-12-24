"""A stand-in for the shop login inside the worker's own `--login` process.

A test writes a `sitecustomize.py` that imports this, and puts both on `PYTHONPATH`, so
Python loads it at its start. It only replaces the exporter: the process, its command line,
the database check, the lease and the exit code are the real ones. No browser opens and
nothing leaves this PC.

`TASKBOT_TEST_EXPORT` says how the login goes, and `TASKBOT_TEST_LOGINS` is a file that gets
one line per login. With `TASKBOT_TEST_PAUSE`, a folder, the process stops right after its
first look at the settings until the test has made `go` there.
"""

import json
import os
import sqlite3
import subprocess
import sys
import time
import types
from pathlib import Path

SECRET = "sentinel-session-secret"
FILES = (
    "cookies_enriched.json",
    "cookies_playwright.json",
    "cookies_cdp.json",
    "cookies_sqlite.json",
    "storage_state.json",
    "web_storage.json",
    "network_xhr.json",
)


def lease_is_free() -> bool:
    """Whether another program could sign in as the operator right now."""
    root = Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "quota-recovery"
    for path in root.glob("*/owner.sqlite3"):
        lease = sqlite3.connect(path, timeout=0)
        try:
            lease.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            return False
        finally:
            lease.close()
    return True


def export_account_session(config, output_dir):
    from src.shared.logging_utils import logger

    mode = os.environ["TASKBOT_TEST_EXPORT"]
    folder = Path(output_dir) / config.operator_id.replace("_", "-")
    login = {
        "operator": config.operator_id,
        "account": [config.email_user, config.pin_user, config.url_application],
        "headless": config.headless,
        "lease_free": lease_is_free(),
        "temporary": Path(os.environ["TEMP"]).parent == Path(output_dir),
        "environment": sorted(set(os.environ) & {"DEBUG", "TASKBOT_API_TOKEN"}),
    }
    (folder / "profile").mkdir(parents=True)
    (folder / "profile" / "Cookies").write_text(SECRET)
    (folder / "cookies_enriched.json").write_text(SECRET)
    print(SECRET, flush=True)
    print(SECRET, file=sys.stderr, flush=True)
    logger.warning(SECRET)
    if mode in ("hang", "browser stays"):
        # Like a browser: another process, with a file of the profile open.
        held = "import sys, time; open(sys.argv[1], 'w'); f = open(sys.argv[1]); "
        subprocess.Popen(
            [
                sys.executable,
                "-c",
                held + "time.sleep(300)",
                str(folder / "profile" / "in use"),
            ]
        )
        while not (folder / "profile" / "in use").exists():
            time.sleep(0.02)
    with open(os.environ["TASKBOT_TEST_LOGINS"], "a", encoding="utf-8") as stream:
        stream.write(json.dumps(login) + "\n")
    if mode == "hang":
        time.sleep(300)
    if mode == "crash":
        os._exit(77)
    if mode == "fail":
        raise RuntimeError(SECRET)
    if mode == "no browser":
        raise RuntimeError(f"Executable doesn't exist at {SECRET}")
    for name in FILES:
        (folder / name).write_text(SECRET)
    summary = {
        "local_storage_item_count": 2,
        "session_storage_item_count": 1,
        "storage_state_origin_count": 1,
        "page_title": SECRET,
    }
    (folder / "session_summary.json").write_text(json.dumps(summary))
    return types.SimpleNamespace(artifact_dir=folder, cookie_count=3, xhr_count=4)


def pause_after_the_first_look(folder):
    from src.database.app_store import settings_store

    read = settings_store.read_settings

    def paused(cursor):
        settings = read(cursor)
        settings_store.read_settings = read
        (folder / "looked").touch()
        while not (folder / "go").exists():
            time.sleep(0.02)
        return settings

    settings_store.read_settings = paused


def offered(name):
    """The process imports the exporter before it reads anything, so a test can step in."""
    if name != "export_account_session":
        raise AttributeError(name)
    if "TASKBOT_TEST_PAUSE" in os.environ:
        pause_after_the_first_look(Path(os.environ["TASKBOT_TEST_PAUSE"]))
    return export_account_session


if "TASKBOT_TEST_EXPORT" in os.environ and "--login" in sys.orig_argv:
    fake = types.ModuleType("src.infrastructure.sessions.export_service")
    vars(fake).update(__getattr__=offered, SessionArtifacts=types.SimpleNamespace)
    sys.modules[fake.__name__] = fake
