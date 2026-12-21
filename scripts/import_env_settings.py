"""Copy the current `.env` settings, operators and credentials into the database, once.

    uv run --locked python scripts/import_env_settings.py [PATH] [--include-customer-lists]

Run by the owner on their own machine after `db_query/migrations/004-taskbot-app.sql`. It connects
with the writer login (`DB_USER`) and needs `TASKBOT_SECRET_KEY`. It prints counts only.
Running it again updates names and credentials and adds no duplicate batch for an
unchanged `NIK_n` list. Afterwards `.env` needs only the bootstrap values (operator API
plan); the CLI keeps reading its own `.env` as before.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.controllers import ControllerContext
from src.controllers.env_import import import_environment
from src.database.app_store.connection import AppDatabase
from src.database.operator_quota_store.operator_targets import DatabaseConfig
from src.shared.credential_cipher import CredentialCipher
from src.shared.environment import load_environment


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "env_file",
        nargs="?",
        type=Path,
        help="The dotenv file to import (default: .env in the project root).",
    )
    parser.add_argument(
        "--env-file",
        dest="env_file_option",
        type=Path,
        help="Same as the positional path.",
    )
    parser.add_argument(
        "--include-customer-lists",
        action="store_true",
        help="Also turn each NIK_n list into a batch.",
    )
    args = parser.parse_args(argv)
    if args.env_file and args.env_file_option and args.env_file != args.env_file_option:
        parser.error("Give the dotenv file once, as a path or with --env-file.")
    env_file = args.env_file or args.env_file_option or ROOT / ".env"
    if not env_file.is_file():
        parser.error(f"No such file: {env_file}")
    source = dict(load_environment(dotenv_path=env_file))
    database = AppDatabase.for_writer(
        DatabaseConfig.from_env(source, load_env_file=False)
    )
    context = ControllerContext(
        database=database, cipher=CredentialCipher.from_env(source, load_env_file=False)
    )
    summary = import_environment(
        context, source, include_customer_lists=args.include_customer_lists
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
