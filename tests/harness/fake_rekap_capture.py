"""A stand-in for the browser of a Rekap capture inside the worker's own `--login` process.

It is loaded like `fake_session_exporter`, and only replaces `capture_operator`. The
process, its command line, the database check, the rule for the shop's address, the check
for leaks and the files are the real ones. No browser opens and nothing leaves this PC.

`TASKBOT_TEST_CAPTURE` says how the capture goes. `TASKBOT_TEST_LOGINS` is a file that gets
one line per login, with the searched number, so a test can compare it.

As `real browser` it replaces nothing of the capture. It only lets it use a shop on this PC,
which has no HTTPS, and no other shop.
"""

import importlib.util
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path
from unittest.mock import MagicMock
from urllib.parse import urlsplit

from fake_session_exporter import SECRET, lease_is_free

ROOT = Path(__file__).resolve().parents[2]


A_NUMBER = 9900000000000001
# What a broken capture may count. Its process must not even write it down.
WRONG_COUNTS = {
    "counts a number": {"pages": A_NUMBER},
    "counts a name": {SECRET: 1},
    "names a customer as the reason": {"stopped_reason": SECRET},
}
HONEST = {
    "pages": 2,
    "requests": 0,
    "blocked_non_get": 0,
    "incomplete": 0,
    "stopped_reason": "none",
    "click_failure_detail": None,
    "search_rows": None,
}
# A process that wrote its result itself: its exit code, its leaks and its counts.
LIES = {
    "hides a leak": (0, {"raw_values": 1}, {}),
    "claims a leak": (24, {}, {}),
    "tells a number": (0, {}, {"requests": A_NUMBER}),
    "tells a name": (0, {}, {SECRET: 1}),
    "tells a search": (0, {}, {"search_rows": 1}),
}


def told_in_public(number):
    """Where another program could read the number: the command line and the environment."""
    return [text for text in (*sys.orig_argv, *os.environ.values()) if number in text]


def capture_operator(config, day, *, search=None, api_host=None):
    from scripts.rekap_capture_browser import Capture, StopReason
    from src.shared.logging_utils import logger

    mode = os.environ["TASKBOT_TEST_CAPTURE"]
    temporary = Path(os.environ["TEMP"])
    # As with the real browser: its profile is there before anybody asks for the number.
    profile = temporary / "playwright_firefoxdev_profile-fake"
    profile.mkdir()
    number = None if search is None else search()
    login = {
        "kind": "capture",
        "operator": config.operator_id,
        "account": [config.email_user, config.pin_user, config.url_application],
        "day": None if day is None else day.isoformat(),
        "search": number,
        "public": [] if number is None else told_in_public(number),
        "api_host": api_host,
        "headless": config.headless,
        "lease_free": lease_is_free(),
        "temporary": temporary.parent.parent.name == "rekap-capture-jobs",
        "environment": sorted(set(os.environ) & {"DEBUG", "TASKBOT_API_TOKEN"}),
    }
    (profile / "cache").write_text(SECRET + str(number))
    print(SECRET, number, flush=True)
    print(SECRET, number, file=sys.stderr, flush=True)
    logger.warning(SECRET)
    if mode in ("hang", "browser stays"):
        held = "import sys, time; open(sys.argv[1], 'w'); f = open(sys.argv[1]); "
        subprocess.Popen(
            [sys.executable, "-c", held + "time.sleep(300)", str(temporary / "in use")]
        )
        while not (temporary / "in use").exists():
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
    capture = Capture(MagicMock(), config.url_application, api_host)
    capture.scan.remember(SECRET, private=True, source="dom_text")
    if number is not None:
        capture.scan.remember(number, private=True, source="search_input")
        capture.measurements["search"] = {"rows_before": 3, "result_rows": 1}
    capture.stage = "complete"
    capture.visited = [{"stage": "dashboard"}, {"stage": "report"}]
    if mode == "leak":
        capture.visited.append({"stage": SECRET})
    if mode == "incomplete":
        capture.stopped_reason = StopReason.SELECTOR_NOT_FOUND
    if mode in WRONG_COUNTS:
        summary = {**capture.summary(), **WRONG_COUNTS[mode]}
        capture.summary = lambda: summary
    if mode in LIES:
        code, hits, counts = LIES[mode]
        folder = temporary.parent
        assert not any(capture.publish(folder / "capture").values())
        counts = {**HONEST, **counts}
        (folder / "result.json").write_text(
            json.dumps({"counts": counts, "leak_hits": hits})
        )
        os._exit(code)
    return capture


def on_this_pc(address):
    return urlsplit(address).hostname == "127.0.0.1"


def offered(name):
    """The real script beside this one, except for the browser or for the shop's address."""
    if name not in {"capture_operator", "shop_target_allowed"}:
        raise AttributeError(name)
    real_browser = os.environ["TASKBOT_TEST_CAPTURE"] == "real browser"
    if (name == "capture_operator") != real_browser:
        return on_this_pc if real_browser else capture_operator
    spec = importlib.util.spec_from_file_location(
        "the_real_capture", ROOT / "scripts" / "rekap_capture.py"
    )
    real = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(real)
    return getattr(real, name)


if "TASKBOT_TEST_CAPTURE" in os.environ and "--login" in sys.orig_argv:
    fake = types.ModuleType("scripts.rekap_capture")
    vars(fake).update(__getattr__=offered)
    sys.modules[fake.__name__] = fake
