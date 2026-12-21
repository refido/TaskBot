"""Write the operator API's OpenAPI documents to `docs/api/`.

- `openapi.json`: every optional API switch off (what an API started without them serves).
- `openapi-all-switches.json`: every switch in `src.api.http.switches` on; the GUI contract
  projection (`gui/src/drift.rs`) is built from it.

Run after an intended contract change: `uv run --locked python scripts/export_openapi.py`.
`tests/contract/test_api_openapi.py` fails while a committed copy differs from the code.
Building the documents needs no database, token or `.env`.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.api.http import create_app
from src.api.http.switches import all_switches_on
from src.controllers import ControllerContext

TARGET = ROOT / "docs" / "api" / "openapi.json"
ALL_SWITCHES_TARGET = ROOT / "docs" / "api" / "openapi-all-switches.json"


def _write(target: Path, environ: Mapping[str, str] | None) -> None:
    def no_database() -> ControllerContext:
        raise RuntimeError("Exporting the document must not touch the database.")

    document = create_app(no_database, token="t" * 32, environ=environ).openapi()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Wrote {target.relative_to(ROOT)} ({len(document['paths'])} paths)")


def main() -> None:
    _write(TARGET, None)
    _write(ALL_SWITCHES_TARGET, all_switches_on())


if __name__ == "__main__":
    main()
