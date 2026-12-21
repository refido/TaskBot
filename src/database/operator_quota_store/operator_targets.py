"""The database settings and the operator tables to write: `DatabaseConfig`, `OperatorTargets`.

Read from the environment (`DB_*` settings and the numbered operator accounts) and
resolved per operator. Moved word for word out of `operator_store.py` in Phase R8;
`OperatorDatabaseManager` and the database sync use them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.database.operator_quota_store._operator_sql import (
    normalize_table_name as _normalize_table_name,
)
from src.shared.environment import load_environment
from src.shared.privacy import register_private_values

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


_NUMBERED_TARGET_KEY_PATTERN = re.compile(
    r"^(?:NAME_OPERATORS|EMAIL|PIN|NIK)_(\d+)$|^OPERATOR_(\d+)_ID$"
)

_NUMBERED_ACCOUNT_KEY_PATTERN = re.compile(r"^(?:EMAIL|PIN|NIK)_(\d+)$")


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    host: str
    port: int
    name: str
    user: str
    password: str
    maintenance_name: str = "postgres"

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        load_env_file: bool = True,
    ) -> DatabaseConfig:
        source = load_environment(environ, load_env_file=load_env_file)
        missing = [
            key
            for key in ("DB_HOST", "DB_PORT", "DB_NAME", "DB_USER", "DB_PASSWORD")
            if not source.get(key, "").strip()
        ]
        if missing:
            raise ValueError(
                f"Missing database environment variables: {', '.join(missing)}"
            )

        try:
            port = int(source["DB_PORT"])
        except ValueError as exc:
            raise ValueError("DB_PORT must be a number.") from exc

        password = source["DB_PASSWORD"]
        register_private_values(password)
        return cls(
            host=source["DB_HOST"].strip(),
            port=port,
            name=source["DB_NAME"].strip(),
            user=source["DB_USER"].strip(),
            password=password,
            maintenance_name=source.get("DB_MAINTENANCE_NAME", "postgres").strip()
            or "postgres",
        )


@dataclass(frozen=True, slots=True)
class OperatorTarget:
    table_name: str
    operator_name: str
    aliases: tuple[str, ...] = ()
    operator_id: str = ""

    def matches(self, operator: str) -> bool:
        normalized = _normalize_key(operator)
        return any(
            _normalize_key(alias) == normalized
            for alias in (*self.aliases, self.operator_id)
            if alias
        )


@dataclass(frozen=True, slots=True)
class OperatorTargets:
    targets: tuple[OperatorTarget, ...]

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        load_env_file: bool = True,
    ) -> OperatorTargets:
        source = load_environment(environ, load_env_file=load_env_file)
        targets: list[OperatorTarget] = []
        configured_operator_ids: dict[str, str] = {}
        numbered_account_configured = any(
            _NUMBERED_ACCOUNT_KEY_PATTERN.fullmatch(key) and str(value).strip()
            for key, value in source.items()
        )
        use_legacy_account = not numbered_account_configured and any(
            source.get(key, "").strip() for key in ("EMAIL", "PIN", "NIK")
        )
        suffixes = _collect_operator_suffixes(source)
        if use_legacy_account:
            suffixes.add("1")

        for suffix in sorted(suffixes, key=lambda value: (int(value), value)):
            table_name = f"OPERATOR_{suffix}"
            legacy_target = use_legacy_account and int(suffix) == 1
            email_key = "EMAIL" if legacy_target else f"EMAIL_{suffix}"
            pin_key = "PIN" if legacy_target else f"PIN_{suffix}"
            nik_key = "NIK" if legacy_target else f"NIK_{suffix}"
            operator_id_key = (
                "OPERATOR_ID" if legacy_target else f"OPERATOR_{suffix}_ID"
            )
            target_keys = (
                f"NAME_OPERATORS_{suffix}",
                email_key,
                pin_key,
                nik_key,
                operator_id_key,
            )
            if not any(source.get(key, "").strip() for key in target_keys):
                continue

            operator_name = source.get(f"NAME_OPERATORS_{suffix}", "").strip()
            if not operator_name:
                raise ValueError(f"Missing NAME_OPERATORS_{suffix}.")

            operator_id = (
                source.get(operator_id_key, "").strip() or f"operator_{int(suffix):02d}"
            )
            normalized_operator_id = _normalize_key(operator_id)
            existing_table = configured_operator_ids.get(normalized_operator_id)
            if existing_table is not None:
                raise ValueError(
                    "Operator IDs must be unique; "
                    f"{existing_table} and {table_name} use the same ID."
                )
            configured_operator_ids[normalized_operator_id] = table_name

            aliases = _dedupe_nonempty(
                (
                    operator_id,
                    operator_name,
                    source.get(email_key, ""),
                    table_name,
                )
            )
            targets.append(
                OperatorTarget(
                    table_name=table_name,
                    operator_name=operator_name,
                    aliases=aliases,
                    operator_id=operator_id,
                )
            )

        if not targets:
            raise ValueError(
                "No operator targets configured. Define NAME_OPERATORS_<n> for "
                "at least one configured account."
            )

        return cls(tuple(targets))

    def resolve(
        self, operator: str, *, table_name: str | None = None
    ) -> OperatorTarget:
        if table_name:
            normalized_table = _normalize_table_name(table_name)
            for target in self.targets:
                if target.table_name == normalized_table:
                    return target
            raise ValueError(f"Unsupported operator table: {table_name}")

        for target in self.targets:
            if target.matches(operator):
                return target

        configured = ", ".join(
            f"{target.table_name}={target.operator_id}" for target in self.targets
        )
        raise ValueError(
            f"Report operator {operator!r} does not match configured operators: {configured}"
        )


def _collect_operator_suffixes(source: Mapping[str, str]) -> set[str]:
    suffixes: set[str] = set()
    for key in source:
        match = _NUMBERED_TARGET_KEY_PATTERN.fullmatch(key)
        if match is not None:
            suffixes.add(match.group(1) or match.group(2))
    return suffixes


def _normalize_key(value: str) -> str:
    return value.strip().lower()


def _dedupe_nonempty(values: Iterable[str]) -> tuple[str, ...]:
    deduped: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = value.strip()
        key = _normalize_key(normalized)
        if normalized and key not in seen:
            deduped.append(normalized)
            seen.add(key)
    return tuple(deduped)
