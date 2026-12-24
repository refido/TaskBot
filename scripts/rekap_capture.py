"""Owner-run read-only browser capture for Laporan Penjualan and Rekap Penjualan."""

import argparse
import os
import re
import sys
import warnings
from collections.abc import Callable
from datetime import date, datetime
from getpass import GetPassWarning, getpass
from pathlib import Path
from typing import NoReturn
from urllib.parse import parse_qsl, urlsplit

from playwright.sync_api import Error as BrowserError

from scripts.rekap_capture_browser import (
    TIMEOUT_MS,
    Capture,
    CaptureStop,
    StopReason,
)
from scripts.rekap_capture_privacy import WIB
from src.business_workflow.operator_run.rekap_matching import RekapError
from src.business_workflow.operator_run.rekap_reader import (
    API_ORIGIN_SETTING,
    configured_api_origin,
)
from src.shared.config import Config
from src.shared.logging_utils import logger
from src.shared.settings import AppSettings
from src.web_automation.browser_session.playwright_session import PlaywrightSession
from src.web_automation.pages.login_page import Login
from src.web_automation.pages.rekap_navigation import DASHBOARD


def capture_operator(
    config: Config,
    day: date | None,
    *,
    search: Callable[[], str] | None = None,
    api_host: str | None = None,
) -> Capture:
    """Use the existing login only. The normal runner bootstrap starts other services."""
    with PlaywrightSession(
        config,
        service_workers="block",
        accept_downloads=False,
        private_input=True,  # The customer number, the e-mail and the PIN.
    ) as session:
        page = session.require_page()
        context = page.context
        capture = Capture(page, config.url_application, api_host)
        for value in (config.email_user, config.pin_user, *config.nik):
            capture.scan.remember(value, private=True, source="configuration")
        try:
            page.goto(
                config.url_application, wait_until="domcontentloaded", timeout=8000
            )
            capture.check_login_origin()
            capture.signing_in = True
            Login(page).login(config.email_user, config.pin_user)
            page.wait_for_url(
                lambda url: (
                    capture.same_origin(url) and urlsplit(url).path == DASHBOARD
                ),
                wait_until="domcontentloaded",
                timeout=TIMEOUT_MS,
            )
            capture.enable_read_only()
            capture.run(day, search)
        except CaptureStop as error:
            capture.record_stop(
                error.reason,
                error.selector,
                click_failure_detail=error.click_failure_detail,
            )
        except BrowserError:
            capture.record_stop(StopReason.BROWSER_ERROR)
        cookies = context.cookies()
    capture.finish(cookies)
    return capture


def shop_target_allowed(value: str) -> bool:
    """Whether this is the plain HTTPS address of a shop, with nothing added to it."""
    url = urlsplit(value)
    return (
        url.scheme == "https"
        and bool(url.hostname)
        and url.username is None
        and url.password is None
        and not url.fragment
        and not parse_qsl(url.query, keep_blank_values=True)
    )


class CaptureArguments(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        self.exit(2, "Invalid capture arguments. Use --help.\n")


def hidden_nik() -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        value = getpass("Customer NIK (hidden): ")
    if re.fullmatch(r"[0-9]{16}", value) is None:
        raise CaptureStop(StopReason.INVALID_SEARCH)
    return value


def main() -> int:
    parser = CaptureArguments(description=__doc__)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD")
    parser.add_argument("--search", action="store_true")
    args = parser.parse_args()

    logger.disable("src")
    try:
        settings = AppSettings.from_env()
        # Settings can export dotenv values. Remove Playwright's debug options
        # after loading them so the driver cannot log unsanitized protocol data.
        for name in ("DEBUG", "DEBUG_FILE", "PWDEBUG"):
            os.environ.pop(name, None)
        selected = next(
            (
                account
                for account in settings.accounts
                if account.operator_id == args.operator
            ),
            None,
        )
        if (
            selected is None
            or not selected.email_user
            or not selected.pin_user
            or not shop_target_allowed(settings.url_application)
        ):
            print(
                "Capture requires a configured shop HTTPS URL and operator.",
                file=sys.stderr,
            )
            return 2
        try:
            _, api_netloc = configured_api_origin()
        except RekapError:
            print(
                f"Capture requires {API_ORIGIN_SETTING}, the shop's exact HTTPS API "
                "origin.",
                file=sys.stderr,
            )
            return 2
        root = Path(os.environ["LOCALAPPDATA"]) / "TaskBot" / "rekap-capture"
        capture = capture_operator(
            Config(settings.for_account(selected)),
            args.date,
            search=hidden_nik if args.search else None,
            api_host=urlsplit(f"https://{api_netloc}").hostname,
        )
        target = root / datetime.now(WIB).strftime("%Y%m%d_%H%M%S_%f")
        diagnostics: list[str] = []
        hits = capture.publish(target, diagnostics=diagnostics)
        if any(hits.values()):
            fields = {**hits, "stage": capture.stage, **capture.summary()}
            print(
                " ".join(f"{name}={value}" for name, value in fields.items()),
                file=sys.stderr,
            )
            for detail in diagnostics:
                print(f"leak_match {detail}", file=sys.stderr)
            return 3
        print(target)
        print(" ".join(f"{name}={count}" for name, count in capture.summary().items()))
        return int(capture.stopped)
    except KeyboardInterrupt, EOFError, GetPassWarning:
        print("Capture stopped.", file=sys.stderr)
        return 2
    except Exception:  # noqa: BLE001 - raw browser and configuration errors can include private values.
        print(
            "Capture failed before a safe result could be published.", file=sys.stderr
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
