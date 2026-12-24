"""The GUI's privacy mode against the real API and database.

`gui/src/features/privacy/real_api_tests.rs` draws a batch without a Windows window and reads
it over loopback HTTP. This module serves the API and checks that the mode, which belongs to the
GUI alone, left nothing behind.

Opt-in: `TASKBOT_QUOTA_TEST_DB` and `TASKBOT_GUI_TEST_PROGRAM`, the GUI's library test program.
Every value is synthetic.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_api_app_store_postgres import add_operator, number
from test_api_app_store_postgres import context as app_context  # noqa: F401 - fixture
from test_api_http import TOKEN, _Server

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "harness"))

from isolation import system_environment

from src.controllers import batches, settings
from src.controllers.context import ControllerContext

PROGRAM = "TASKBOT_GUI_TEST_PROGRAM"
TEST = "features::privacy::real_api_tests::the_mode_shows_only_what_the_real_api_allows"


def test_privacy_mode_shows_only_what_the_api_allows(
    app_context: ControllerContext,  # noqa: F811 - fixture
) -> None:
    value = os.getenv(PROGRAM)
    if not value:
        pytest.skip(f"Set {PROGRAM} to the GUI's library test program")
    add_operator(app_context)
    batches.create_batch(
        app_context,
        "operator_01",
        f"{number(1)},{number(2)}",
        idempotency_key="gui-privacy-1",
    )
    assert settings.get_settings(app_context).mask_nik, "the API masks by default"
    with _Server(app_context) as origin:
        done = subprocess.run(
            [
                str(Path(value).resolve(strict=True)),
                TEST,
                "--ignored",
                "--exact",
                "--nocapture",
            ],
            env={
                **system_environment(),
                "TASKBOT_GUI_REHEARSAL_ORIGIN": origin,
                "TASKBOT_GUI_REHEARSAL_TOKEN": TOKEN,
            },
            capture_output=True,
            check=False,
            encoding="utf-8",
            timeout=120,
        )
    text = done.stdout + done.stderr
    # `--exact` with a wrong name runs nothing and still ends with 0.
    assert (done.returncode, "test result: ok. 1 passed" in text) == (0, True), text
    assert number(1) not in text and number(2) not in text
    # Three changes, all made by the test itself as an API client: the mode made none.
    assert settings.get_settings(app_context).version == 4
