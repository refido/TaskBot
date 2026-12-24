"""Commands of the terminal API client (parity P1, G01): `run`.

Each command maps to one operator API operation with the same filters and paging; the
table is in `docs/guides/taskbot-api-cli.md`. The client never takes the token, an email,
a PIN or a customer number on the command line: the token comes from `TASKBOT_API_TOKEN`
or a hidden prompt, credentials from hidden prompts, and customer numbers from a file or
stdin. Output masks every 16-digit number unless `--show-numbers` is given; `recovery
reveal` prints the one number the rate-limited reveal route returns and nothing else.

Writes print a review on stderr and need `--yes` or an interactive yes.

Exit codes: 0 success; 2 usage, a local refusal or a declined confirmation (nothing was
sent); 3 refused by the API (4xx, or a redirect); 4 unavailable (5xx, no connection, or
no reply to a read); 5 ambiguous write (sent, no reply).
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, TextIO

from src.api.terminal_client import (
    ApiClient,
    InvalidRequestError,
    NoReplyError,
    OriginError,
    RedirectRefusedError,
    ReplayStore,
    Reply,
    Transport,
    UnavailableError,
    default_state_directory,
    encode_body,
    new_idempotency_key,
    parse_origin,
    request_digest,
    segment,
)
from src.shared.wait_times import WAIT_FIELDS, WAIT_TIMES

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_REFUSED = 3
EXIT_UNAVAILABLE = 4
EXIT_AMBIGUOUS = 5
DEFAULT_PORT = 8765

SETTINGS_FIELDS = (
    "url_application",
    "headless",
    "mask_nik",
    "max_concurrent_accounts",
    "customer_update_min_interval_seconds",
    "customer_update_jitter_seconds",
    "max_batch_size",
    "batch_retention_days",
    "max_attempts",
    "database_queue_enabled",
    *WAIT_FIELDS,
)
_FULL_NUMBER = re.compile(r"(?<!\d)(\d{6})\d{4}(\d{6})(?!\d)")
_QUOTED_VALUE = re.compile(r"(invalid [\w ]*?: )'[^']*'")
_ENTRY_SEPARATORS = re.compile(r"[,\r\n]+")
_VISIBLE_ASCII = re.compile(r"[!-~]+")  # visible ASCII, 0x21-0x7E


@dataclass(frozen=True, slots=True)
class Console:
    stdout: TextIO
    stderr: TextIO
    stdin: TextIO
    prompt_secret: Callable[[str], str]
    confirm: Callable[[str], bool]


class _MalformedReplyError(Exception):
    """A reply the client cannot read."""


class UsageError(Exception):
    """A usage problem or a local refusal; nothing was sent."""


class _Exit(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


def mask_numbers(value: Any) -> Any:
    """Mask every 16-digit number in strings, keys and nested values."""
    if isinstance(value, str):
        return _FULL_NUMBER.sub(r"\1****\2", value)
    if isinstance(value, dict):
        return {mask_numbers(key): mask_numbers(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [mask_numbers(item) for item in value]
    return value


def _safe_usage(message: str) -> str:
    """argparse echoes rejected values; a rejected value may be a number or a secret."""
    if "unrecognized arguments" in message:
        return "unrecognized arguments (values not shown)"
    return str(mask_numbers(_QUOTED_VALUE.sub(r"\1<not shown>", message)))


class _Parser(argparse.ArgumentParser):
    console: Console

    def __init__(self, **kwargs: Any) -> None:
        # An ambiguous abbreviation error echoes the typed option and its value (F551).
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(**kwargs)

    def error(self, message: str) -> NoReturn:
        raise UsageError(f"{self.prog}: {_safe_usage(message)}")

    def exit(self, status: int = 0, message: str | None = None) -> NoReturn:
        if message:
            self.console.stderr.write(message)
        raise _Exit(status)

    def _print_message(self, message: str, file: Any = None) -> None:
        if message:
            self.console.stdout.write(message)


@dataclass
class _Session:
    console: Console
    client: ApiClient
    state_directory: Callable[[], Path]
    assume_yes: bool
    show_numbers: bool
    table: bool
    stdin_used: bool = False

    def say(self, text: str) -> None:
        self.console.stderr.write(str(mask_numbers(text)) + "\n")

    def emit(self, value: Any, *, compact: bool = False) -> None:
        shown = value if self.show_numbers else mask_numbers(value)
        if compact:
            text = json.dumps(shown, ensure_ascii=False, separators=(",", ":"))
        elif self.table:
            text = _table(shown)
        else:
            text = json.dumps(shown, ensure_ascii=False, indent=2)
        self.console.stdout.write(text + "\n")


class _Traced:
    """`--verbose`: one stderr line per request with the method, path and status."""

    def __init__(self, inner: Transport, stderr: TextIO) -> None:
        self._inner = inner
        self._stderr = stderr

    def send(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes | None
    ) -> Reply:
        reply = self._inner.send(method, path, headers, body)
        self._stderr.write(f"{method} {mask_numbers(path)} -> {reply.status}\n")
        return reply


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _table(value: Any) -> str:
    if isinstance(value, dict):
        width = max((len(str(key)) for key in value), default=0)
        return "\n".join(
            f"{key:<{width}}  {_cell(item)}" for key, item in value.items()
        )
    if (
        isinstance(value, list)
        and value
        and all(isinstance(row, dict) for row in value)
    ):
        columns: list[str] = []
        for row in value:
            columns.extend(key for key in row if key not in columns)
        rows = [columns] + [[_cell(row.get(name)) for name in columns] for row in value]
        widths = [
            max(len(line[index]) for line in rows) for index in range(len(columns))
        ]
        return "\n".join(
            "  ".join(
                text.ljust(widths[index]) for index, text in enumerate(line)
            ).rstrip()
            for line in rows
        )
    return json.dumps(value, ensure_ascii=False, indent=2)


# --- Requests -----------------------------------------------------------------------------


def _exchange(
    session: _Session,
    method: str,
    path: str,
    *,
    query: Mapping[str, object] | None = None,
    body: bytes | None = None,
    headers: Mapping[str, str] | None = None,
    write: bool = False,
    key: str | None = None,
) -> Reply:
    try:
        return session.client.call(
            method, path, query=query, body=body, headers=headers
        )
    except InvalidRequestError:
        session.say("The request could not be built; nothing sent.")
        raise UsageError("The request was refused locally.") from None
    except RedirectRefusedError:
        session.say("The API answered with a redirect; the client does not follow it.")
        raise _Exit(EXIT_REFUSED) from None
    except UnavailableError:
        session.say("The API is not reachable. Is the backend running?")
        raise _Exit(EXIT_UNAVAILABLE) from None
    except NoReplyError:
        if not write:
            session.say("The API sent no reply.")
            raise _Exit(EXIT_UNAVAILABLE) from None
        advice = (
            f"Resend the same command with --replay-key {key}."
            if key
            else "Check the current state before trying again."
        )
        session.say(f"No reply arrived; the request may have been applied. {advice}")
        raise _Exit(EXIT_AMBIGUOUS) from None


def _failure(session: _Session, reply: Reply) -> int:
    payload: Any = None
    try:
        payload = reply.json()
    except ValueError:
        payload = None
    detail = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(detail, dict):
        session.say(
            f"HTTP {reply.status} {detail.get('code')}: {detail.get('message')}"
        )
        for item in detail.get("items") or []:
            session.say(f"  {_cell(item)}")
    else:
        session.say(f"HTTP {reply.status}")
    retry = reply.header("Retry-After")
    if retry:
        session.say(f"Retry after {retry} seconds.")
    return EXIT_UNAVAILABLE if reply.status >= 500 else EXIT_REFUSED


def _finish(session: _Session, reply: Reply) -> int:
    if 200 <= reply.status < 300:
        if reply.body:
            session.emit(reply.json())
        else:
            session.say(f"HTTP {reply.status}: done.")
        return EXIT_OK
    return _failure(session, reply)


def _read(
    session: _Session,
    method: str,
    path: str,
    *,
    query: Mapping[str, object] | None = None,
    body: bytes | None = None,
) -> int:
    return _finish(session, _exchange(session, method, path, query=query, body=body))


def _approve(session: _Session, review: Sequence[str]) -> None:
    session.say("Review:")
    for line in review:
        session.say(f"  {line}")
    if session.assume_yes:
        return
    if session.stdin_used:
        raise UsageError("Input came from stdin, so confirm with --yes; nothing sent.")
    if not session.console.confirm("Send this request? [y/N] "):
        session.say("Not confirmed; nothing sent.")
        raise _Exit(EXIT_USAGE)


def _write(
    session: _Session,
    method: str,
    path: str,
    review: Sequence[str],
    *,
    payload: object = None,
    headers: Mapping[str, str] | None = None,
) -> int:
    _approve(session, review)
    body = None if payload is None else encode_body(payload)
    reply = _exchange(session, method, path, body=body, headers=headers, write=True)
    return _finish(session, reply)


def _idempotent(
    session: _Session,
    args: argparse.Namespace,
    path: str,
    payload: object,
    review: Sequence[str],
) -> int:
    body = encode_body(payload)
    digest = request_digest("POST", path, body)
    store = ReplayStore(session.state_directory())
    replay: str | None = args.replay_key
    if replay is not None:
        recorded = store.lookup(replay)
        if recorded is None:
            raise UsageError("No local record holds this replay key; nothing sent.")
        if recorded != digest:
            raise UsageError(
                "The replay key belongs to a different request; nothing sent."
            )
        key = replay
    else:
        key = new_idempotency_key()
    _approve(session, [*review, f"Idempotency-Key: {key}"])
    if replay is None:
        store.remember(key, digest)
    session.say(f"Idempotency-Key: {key}")
    reply = _exchange(
        session,
        "POST",
        path,
        body=body,
        headers={"Idempotency-Key": key},
        write=True,
        key=key,
    )
    return _finish(session, reply)


def _read_entries(session: _Session, source: str, label: str) -> list[str]:
    if source == "-":
        if session.stdin_used:
            raise UsageError("Only one input can come from stdin.")
        session.stdin_used = True
        text = session.console.stdin.read()
    else:
        try:
            text = Path(source).read_text(encoding="utf-8-sig")
        except OSError, UnicodeError, ValueError:
            raise UsageError(f"Cannot read the input file for {label}.") from None
    entries = [entry.strip() for entry in _ENTRY_SEPARATORS.split(text)]
    entries = [entry for entry in entries if entry]
    if not entries:
        raise UsageError(f"The input for {label} has no entries.")
    return entries


def _outside_sales(text: str) -> dict[str, object]:
    parts = text.split(",")
    if (
        len(parts) != 3
        or not all(part.strip().isdigit() for part in parts[:2])
        or parts[2].strip() not in {"open", "closed"}
    ):
        raise UsageError("Outside sales take INSIDE,OUTSIDE,open|closed.")
    return {
        "inside": int(parts[0]),
        "outside": int(parts[1]),
        "closed": parts[2].strip() == "closed",
    }


def _pair(text: str, what: str) -> tuple[str, str]:
    operator, separator, value = text.partition("=")
    if not separator or not operator or not value:
        raise UsageError(f"{what} takes OPERATOR=VALUE.")
    return operator, value


def _given(args: argparse.Namespace, *names: str) -> dict[str, object]:
    return {
        name: getattr(args, name) for name in names if getattr(args, name) is not None
    }


# --- Settings -----------------------------------------------------------------------------


def _parse_change(text: str) -> tuple[str, object]:
    name, separator, raw = text.partition("=")
    if not separator or name not in SETTINGS_FIELDS:
        raise UsageError(
            "Changes take FIELD=VALUE with FIELD one of: " + ", ".join(SETTINGS_FIELDS)
        )
    try:
        value: object = json.loads(raw)
    except ValueError:
        value = raw
    return name, value


def _default_wait(name: str, value: object) -> str | None:
    """What the API saves instead of an invalid wait time, or None for any other value."""
    for wait in WAIT_TIMES:
        if wait.field == name and wait.problem(value) is not None:
            return (
                f"{wait.default_seconds:g} (the default, because the value given is not a "
                f"number from {wait.default_seconds:g} to {wait.maximum_seconds:g})"
            )
    return None


def _settings_get(session: _Session, _: argparse.Namespace) -> int:
    return _read(session, "GET", "/v1/settings")


def _settings_history(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", "/v1/settings/history", query=_given(args, "limit"))


def _settings_set(session: _Session, args: argparse.Namespace) -> int:
    changes = dict(_parse_change(text) for text in args.changes)
    current = _exchange(session, "GET", "/v1/settings")
    if current.status != 200:
        return _failure(session, current)
    state = current.json()
    if not isinstance(state, dict):
        raise _MalformedReplyError
    etag = current.header("ETag") or f'"{state["version"]}"'
    changed = {
        name: value
        for name, value in changes.items()
        if state.get(name) != value or type(state.get(name)) is not type(value)
    }
    review = [
        f"{name}: {json.dumps(state.get(name))} -> "
        + (_default_wait(name, value) or json.dumps(value))
        for name, value in changed.items()
    ]
    if not review:
        raise UsageError("The settings already have these values; nothing sent.")
    review.append(f"If-Match: {etag}")
    _approve(session, review)
    reply = _exchange(
        session,
        "PATCH",
        "/v1/settings",
        body=encode_body(changed),
        headers={"If-Match": etag},
        write=True,
    )
    if reply.status != 412:
        return _finish(session, reply)
    _failure(session, reply)
    session.say(
        "The settings changed meanwhile; nothing was saved. The current server state "
        "follows. Run the command again to change it."
    )
    latest = _exchange(session, "GET", "/v1/settings")
    if latest.status == 200:
        session.emit(latest.json())
    return EXIT_REFUSED


# --- Operators ----------------------------------------------------------------------------


def _operator_path(operator_id: str, *rest: str) -> str:
    return "/".join(["/v1/operators", segment(operator_id), *rest])


def _secret(session: _Session, label: str) -> str:
    value = session.console.prompt_secret(label).strip()
    if not value:
        raise UsageError(f"{label.rstrip(': ')} is empty; nothing sent.")
    return value


def _operators_list(session: _Session, _: argparse.Namespace) -> int:
    return _read(session, "GET", "/v1/operators")


def _operators_get(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", _operator_path(args.operator_id))


def _operators_create(session: _Session, args: argparse.Namespace) -> int:
    payload: dict[str, object] = {
        "operator_id": args.operator_id,
        "display_name": args.name,
    }
    if args.table is not None:
        payload["legacy_table"] = args.table
    payload["active"] = not args.inactive
    review = [f"Create operator {json.dumps(dict(payload))}"]
    if args.with_credentials:
        payload["email"] = _secret(session, "Operator email: ")
        payload["pin"] = _secret(session, "Operator PIN: ")
        review.append("With email and PIN (hidden).")
    return _write(session, "POST", "/v1/operators", review, payload=payload)


def _operators_edit(session: _Session, args: argparse.Namespace) -> int:
    payload: dict[str, object] = {}
    if args.name is not None:
        payload["display_name"] = args.name
    if args.table is not None:
        payload["legacy_table"] = args.table
    if args.active is not None:
        payload["active"] = args.active == "true"
    if not payload:
        raise UsageError("Give at least one of --name, --table or --active.")
    review = [f"Change operator {args.operator_id}: {json.dumps(payload)}"]
    return _write(
        session, "PATCH", _operator_path(args.operator_id), review, payload=payload
    )


def _operators_remove(session: _Session, args: argparse.Namespace) -> int:
    review = [
        (
            f"Delete operator {args.operator_id}. An operator with batches or runs "
            "is deactivated instead."
        )
    ]
    return _write(session, "DELETE", _operator_path(args.operator_id), review)


def _operators_set_credentials(session: _Session, args: argparse.Namespace) -> int:
    payload = {
        "email": _secret(session, "Operator email: "),
        "pin": _secret(session, "Operator PIN: "),
    }
    review = [
        f"Set the email and PIN of operator {args.operator_id} (values hidden).",
        "Runs that start afterwards log in to the configured shop with them.",
    ]
    path = _operator_path(args.operator_id, "credentials")
    return _write(session, "PUT", path, review, payload=payload)


# --- Customer views -----------------------------------------------------------------------


def _customers_preview(session: _Session, args: argparse.Namespace) -> int:
    query: dict[str, object] = _given(args, "limit")
    if args.first_processing_day:
        query["first_processing_day"] = True
    path = _operator_path(args.operator_id, "queue-preview")
    return _read(session, "GET", path, query=query)


def _customers_anomalies(session: _Session, args: argparse.Namespace) -> int:
    path = _operator_path(args.operator_id, "anomalies")
    return _read(session, "GET", path, query=_given(args, "limit", "offset"))


def _customers_return(session: _Session, args: argparse.Namespace) -> int:
    path = _operator_path(args.operator_id, "anomalies", segment(args.review_id))
    review = [
        f"Return the customer of review {args.review_id} to the queue.",
        "The three-month count starts again with the next full month.",
    ]
    return _write(
        session,
        "POST",
        f"{path}/return",
        review,
        payload={"decision": "return_to_queue", "source": "cli"},
        headers={"If-Match": f'"{args.fingerprint}"'},
    )


def _customers_daily(session: _Session, args: argparse.Namespace) -> int:
    path = _operator_path(args.operator_id, "daily")
    return _read(session, "GET", path, query=_given(args, "day", "limit", "offset"))


_SEARCH_FIELDS = (
    ("operator_ids", "operator"),
    ("area", "area"),
    ("statuses", "status"),
    ("exclude_statuses", "exclude_status"),
    ("status_codes", "status_code"),
    ("quota_min", "quota_min"),
    ("quota_max", "quota_max"),
    ("max_quota_min", "max_quota_min"),
    ("max_quota_max", "max_quota_max"),
    ("updated_from", "updated_from"),
    ("updated_to", "updated_to"),
    ("sort", "sort"),
    ("limit", "limit"),
    ("offset", "offset"),
)


def _customers_search(session: _Session, args: argparse.Namespace) -> int:
    payload: dict[str, object] = {
        name: getattr(args, option)
        for name, option in _SEARCH_FIELDS
        if getattr(args, option) is not None
    }
    if args.numbers is not None:
        payload["customer_numbers"] = _read_entries(session, args.numbers, "--numbers")
    return _read(session, "POST", "/v1/customers/search", body=encode_body(payload))


def _customers_counts(session: _Session, _: argparse.Namespace) -> int:
    return _read(session, "GET", "/v1/customers/status-counts")


# --- DB2 customer-selection preview (parity P9, Parity Q21) --------------------------------
# Present only when the API runs with TASKBOT_API_DB2_PREVIEW=1; otherwise it answers 404.

_DB2_OFF = (
    "The DB2 preview is off on this API. Set TASKBOT_API_DB2_PREVIEW=1 for the "
    "backend and restart it."
)


def _db2_send(
    session: _Session,
    method: str,
    path: str,
    *,
    query: Mapping[str, object] | None = None,
    body: bytes | None = None,
) -> int:
    reply = _exchange(session, method, path, query=query, body=body)
    code = _finish(session, reply)
    # A missing route answers `not_found`; a missing operator or comparison has its own code.
    if reply.status == 404 and _error_code(reply) == "not_found":
        session.say(_DB2_OFF)
    return code


def _error_code(reply: Reply) -> object:
    try:
        payload = reply.json()
    except ValueError:
        return None
    detail = payload.get("error") if isinstance(payload, dict) else None
    return detail.get("code") if isinstance(detail, dict) else None


def _db2_inputs(args: argparse.Namespace) -> dict[str, object]:
    """The CLI's argument rule: outside inputs are required outside and refused inside."""
    outside = _given(args, "inside_sales", "outside_sales", "outside_state")
    if args.area == "outside" and len(outside) != 3:
        raise UsageError(
            "The outside area needs --inside-sales, --outside-sales and --outside-state."
        )
    if args.area == "inside" and outside:
        raise UsageError(
            "Monthly sales and outside state apply only to --area outside."
        )
    payload: dict[str, object] = {"area": args.area, **outside}
    if args.first_processing_day:
        payload["first_processing_day"] = True
    return payload


def _db2_preview(session: _Session, args: argparse.Namespace) -> int:
    query = _db2_inputs(args) | _given(args, "limit", "offset")
    return _db2_send(
        session, "GET", _operator_path(args.operator_id, "db2-preview"), query=query
    )


def _db2_manual(session: _Session, args: argparse.Namespace) -> int:
    entries = _read_entries(session, args.numbers, "--numbers")
    payload = _db2_inputs(args) | {"customer_numbers": ",".join(entries)}
    path = _operator_path(args.operator_id, "db2-preview", "manual-comparison")
    return _db2_send(session, "POST", path, body=encode_body(payload))


def _db2_day_open(session: _Session, args: argparse.Namespace) -> int:
    path = _operator_path(args.operator_id, "db2-preview", "day-comparisons")
    return _db2_send(session, "POST", path, body=encode_body(_db2_inputs(args)))


def _db2_day_close(session: _Session, args: argparse.Namespace) -> int:
    path = f"/v1/db2-preview/day-comparisons/{segment(args.comparison_id)}/close"
    closing = _given(args, "inside_sales", "outside_sales", "outside_state")
    return _db2_send(session, "POST", path, body=encode_body(closing))


def _db2_day_discard(session: _Session, args: argparse.Namespace) -> int:
    path = f"/v1/db2-preview/day-comparisons/{segment(args.comparison_id)}"
    return _db2_send(session, "DELETE", path)


# --- Deduplication ------------------------------------------------------------------------


def _dedupe_preview(session: _Session, args: argparse.Namespace) -> int:
    query = _given(args, "limit", "offset")
    if args.snapshot is not None:
        query["snapshot_id"] = args.snapshot
    return _read(session, "GET", "/v1/deduplication/preview", query=query)


def _dedupe_prepare(session: _Session, args: argparse.Namespace) -> int:
    if not args.operator_approved:
        raise UsageError(
            "Confirm with --operator-approved that the affected operator approved "
            "every selected pair."
        )
    payload = {
        "snapshot_id": args.snapshot,
        "selections": [
            {"pair_id": pair, "operator_approved": True} for pair in args.pair
        ],
    }
    review = [
        f"Plan deletions for {len(args.pair)} pair(s) of snapshot {args.snapshot}:",
        *(f"  pair {pair}" for pair in args.pair),
        "Planning deletes nothing; the plan expires after ten minutes.",
    ]
    return _idempotent(session, args, "/v1/deduplication/plans", payload, review)


def _dedupe_confirm(session: _Session, args: argparse.Namespace) -> int:
    if not (args.owner_confirmed and args.no_cli_active):
        raise UsageError(
            "Confirm with --owner-confirmed and --no-cli-active (no CLI run is "
            "active, and it stays stopped until the job finishes)."
        )
    payload = {"owner_confirmed": True, "no_cli_active": True}
    path = f"/v1/deduplication/plans/{segment(args.plan_id)}/confirm"
    review = [
        f"Queue deduplication plan {args.plan_id}. The worker deletes the planned rows.",
        "Keep the CLI stopped until the job finishes.",
    ]
    return _idempotent(session, args, path, payload, review)


def _dedupe_job(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", f"/v1/deduplication/jobs/{segment(args.job_id)}")


def _dedupe_cancel(session: _Session, args: argparse.Namespace) -> int:
    path = f"/v1/deduplication/jobs/{segment(args.job_id)}/cancel"
    return _write(
        session, "POST", path, [f"Cancel queued deduplication job {args.job_id}."]
    )


# --- Batches ------------------------------------------------------------------------------


def _batches_create(session: _Session, args: argparse.Namespace) -> int:
    entries = _read_entries(session, args.input, "--input")
    payload = {"customer_numbers": ",".join(entries)}
    review = [
        (
            f"Submit a batch for operator {args.operator_id}: {len(entries)} "
            "entries (numbers not shown)."
        )
    ]
    path = _operator_path(args.operator_id, "batches")
    return _idempotent(session, args, path, payload, review)


def _batches_list(session: _Session, args: argparse.Namespace) -> int:
    query = _given(args, "status", "limit", "offset")
    if args.operator is not None:
        query = {"operator_id": args.operator, **query}
    return _read(session, "GET", "/v1/batches", query=query)


def _batches_get(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", f"/v1/batches/{segment(args.batch_id)}")


def _batches_items(session: _Session, args: argparse.Namespace) -> int:
    path = f"/v1/batches/{segment(args.batch_id)}/items"
    query = _given(args, "state", "skip_reason", "limit", "offset")
    return _read(session, "GET", path, query=query)


def _batches_delete(session: _Session, args: argparse.Namespace) -> int:
    path = f"/v1/batches/{segment(args.batch_id)}"
    return _write(session, "DELETE", path, [f"Delete batch {args.batch_id}."])


# --- Runs ---------------------------------------------------------------------------------

_SHOP_WARNING = "The worker acts on the configured shop and database."


def _runs_start(session: _Session, args: argparse.Namespace) -> int:
    payload: dict[str, object] = _given(args, "source", "batch_id", "area", "max_items")
    if args.outside_sales is not None:
        payload["outside_sales"] = _outside_sales(args.outside_sales)
    if args.first_processing_day:
        payload["first_processing_day"] = True
    review = [f"Queue a run for operator {args.operator_id}: {json.dumps(payload)}"]
    path = _operator_path(args.operator_id, "runs")
    return _idempotent(session, args, path, payload, [*review, _SHOP_WARNING])


def _runs_start_all(session: _Session, args: argparse.Namespace) -> int:
    payload: dict[str, object] = {}
    if args.operator:
        payload["operator_ids"] = list(args.operator)
    numbers: dict[str, str] = {}
    counts: list[str] = []
    for text in args.input or []:
        operator, source = _pair(text, "--input")
        if operator in numbers:
            raise UsageError(f"--input names {operator} twice.")
        entries = _read_entries(session, source, operator)
        numbers[operator] = ",".join(entries)
        counts.append(f"{operator}: {len(entries)} entries (numbers not shown)")
    if numbers:
        payload["customer_numbers"] = numbers
    batches: dict[str, str] = {}
    for text in args.batch or []:
        operator, batch_id = _pair(text, "--batch")
        if operator in batches:
            raise UsageError(f"--batch names {operator} twice.")
        batches[operator] = batch_id
    if batches:
        payload["batch_ids"] = batches
    outside: dict[str, object] = {}
    for text in args.outside or []:
        operator, value = _pair(text, "--outside")
        outside[operator] = _outside_sales(value)
    if outside:
        payload["outside_sales"] = outside
    payload.update(_given(args, "area", "max_items"))
    if args.first_processing_day:
        payload["first_processing_day"] = True
    shown = {key: value for key, value in payload.items() if key != "customer_numbers"}
    review = [f"Queue runs: {json.dumps(shown)}", *counts, _SHOP_WARNING]
    return _idempotent(session, args, "/v1/runs", payload, review)


def _run_path(run_id: str, *rest: str) -> str:
    return "/".join(["/v1/runs", segment(run_id), *rest])


def _runs_list(session: _Session, args: argparse.Namespace) -> int:
    query = _given(args, "status", "limit", "offset")
    if args.operator is not None:
        query = {"operator_id": args.operator, **query}
    return _read(session, "GET", "/v1/runs", query=query)


def _runs_holds(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", "/v1/rekap-holds", query=_given(args, "limit"))


def _runs_worker(session: _Session, _: argparse.Namespace) -> int:
    return _read(session, "GET", "/v1/worker")


def _runs_evidence(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", "/v1/run-evidence", query=_given(args, "day"))


def _runs_get(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", _run_path(args.run_id))


def _runs_items(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", _run_path(args.run_id, "items"))


def _runs_totals(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", _run_path(args.run_id, "totals"))


def _conditional(
    session: _Session, args: argparse.Namespace, path: str, query: dict[str, object]
) -> int:
    """Summary reads: `--if-none-match` for one check, `--watch N` to poll N times and
    print each new representation once, reusing the last one on 304."""
    etag: str | None = args.if_none_match
    polls = args.watch or 1
    for index in range(polls):
        if index:
            time.sleep(args.interval)
        headers = {"If-None-Match": etag} if etag else None
        reply = _exchange(session, "GET", path, query=query, headers=headers)
        if reply.status == 304:
            if args.watch is None:
                session.emit({"not_modified": True, "etag": reply.header("ETag")})
            continue
        if reply.status != 200:
            return _failure(session, reply)
        etag = reply.header("ETag")
        session.emit(reply.json(), compact=args.watch is not None)
    return EXIT_OK


def _runs_summary(session: _Session, args: argparse.Namespace) -> int:
    return _conditional(session, args, _run_path(args.run_id, "summary"), {})


def _runs_group(session: _Session, args: argparse.Namespace) -> int:
    query: dict[str, object] = {"group": args.group, **_given(args, "limit", "offset")}
    path = _run_path(args.run_id, "summary", "customers")
    return _conditional(session, args, path, query)


def _runs_cancel(session: _Session, args: argparse.Namespace) -> int:
    review = [f"Cancel queued run {args.run_id}. A running run is not stopped."]
    return _write(session, "POST", _run_path(args.run_id, "cancel"), review)


# --- Recovery -----------------------------------------------------------------------------


def _event_path(event_id: str, *rest: str) -> str:
    return "/".join(["/v1/recovery/events", segment(event_id), *rest])


def _recovery_list(session: _Session, _: argparse.Namespace) -> int:
    return _read(session, "GET", "/v1/recovery/events")


def _recovery_show(session: _Session, args: argparse.Namespace) -> int:
    return _read(session, "GET", _event_path(args.event_id))


def _recovery_reveal(session: _Session, args: argparse.Namespace) -> int:
    reply = _exchange(session, "GET", _event_path(args.event_id, "customer-number"))
    if reply.status != 200:
        return _failure(session, reply)
    payload = reply.json()
    number = payload.get("customer_number") if isinstance(payload, dict) else None
    if not (isinstance(payload, dict) and payload.get("available") and number):
        session.say("No customer number is available for this event.")
        return EXIT_REFUSED
    session.console.stdout.write(f"{number}\n")
    return EXIT_OK


def _standalone_read(session: _Session, path: str, query: dict[str, object]) -> int:
    reply = _exchange(session, "GET", path, query=query)
    if reply.status == 404:
        try:
            payload: Any = reply.json()
        except ValueError:
            payload = None
        error = payload.get("error") if isinstance(payload, dict) else None
        code = error.get("code") if isinstance(error, dict) else None
        if code == "not_found":
            session.say(
                "The standalone run history is off on this backend "
                "(TASKBOT_API_STANDALONE_RUNS is 0 or unset in its .env)."
            )
            return EXIT_REFUSED
    return _finish(session, reply)


def _standalone_list(session: _Session, args: argparse.Namespace) -> int:
    query = _given(args, "days", "status", "limit", "offset")
    return _standalone_read(session, "/v1/standalone-runs", query)


def _standalone_get(session: _Session, args: argparse.Namespace) -> int:
    path = "/v1/standalone-runs/" + segment(args.report_run_id)
    return _standalone_read(session, path, {})


# --- Parser -------------------------------------------------------------------------------

Handler = Callable[[_Session, argparse.Namespace], int]


def _positive(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError("expected a whole number of at least 1")
    return int(text)


def _count(text: str) -> int:
    if not text.isdigit():
        raise argparse.ArgumentTypeError("expected a whole number")
    return int(text)


def _seconds(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("expected seconds") from None
    if not 0 <= value <= 3600:
        raise argparse.ArgumentTypeError("expected 0 to 3600 seconds")
    return value


def build_parser(console: Console) -> argparse.ArgumentParser:
    class Bound(_Parser):
        pass

    # Subparsers are made with type(parent), so they write to the same console.
    Bound.console = console
    root = Bound(
        color=False,
        prog="taskbot_api",
        description="Use the TaskBot operator API from a terminal.",
        epilog="The token comes from TASKBOT_API_TOKEN or a hidden prompt.",
    )
    root.add_argument(
        "--origin",
        help="API origin, a literal loopback address such as http://127.0.0.1:8765 "
        "(default: port TASKBOT_API_PORT on 127.0.0.1).",
    )
    root.add_argument("--yes", action="store_true", help="Send writes without asking.")
    root.add_argument(
        "--format", choices=("json", "table"), default="json", help="Output format."
    )
    root.add_argument(
        "--show-numbers",
        action="store_true",
        help="Print customer numbers as the API returns them (masked by default).",
    )
    root.add_argument(
        "--verbose", action="store_true", help="Print each request line on stderr."
    )
    groups = root.add_subparsers(dest="group", required=True, metavar="GROUP")

    def group(name: str, help_text: str) -> argparse._SubParsersAction[Bound]:
        parser = groups.add_parser(name, help=help_text)
        return parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    def command(
        actions: argparse._SubParsersAction[Bound],
        name: str,
        handler: Handler,
        help_text: str,
    ) -> Bound:
        parser = actions.add_parser(name, help=help_text, description=help_text)
        parser.set_defaults(handler=handler)
        return parser

    def paging(parser: argparse.ArgumentParser, *, offset: bool = True) -> None:
        parser.add_argument("--limit", type=_positive)
        if offset:
            parser.add_argument("--offset", type=_count)

    def replay(parser: argparse.ArgumentParser) -> None:
        parser.add_argument(
            "--replay-key",
            help="Resend an earlier request with its key; refused unless the body matches.",
        )

    health = groups.add_parser("health", help="GET /v1/health (no token).")
    health.set_defaults(handler=lambda session, _: _read(session, "GET", "/v1/health"))

    settings = group("settings", "Runtime settings.")
    command(settings, "get", _settings_get, "Read settings.")
    paging(
        command(settings, "history", _settings_history, "Recent settings changes."),
        offset=False,
    )
    change = command(
        settings, "set", _settings_set, "Change settings with If-Match (FIELD=VALUE)."
    )
    change.add_argument("changes", nargs="+", metavar="FIELD=VALUE")

    operators = group("operators", "Operator registry and credentials.")
    command(operators, "list", _operators_list, "List operators.")
    command(operators, "get", _operators_get, "Read an operator.").add_argument(
        "operator_id"
    )
    create = command(operators, "create", _operators_create, "Create an operator.")
    create.add_argument("operator_id")
    create.add_argument("--name", required=True)
    create.add_argument("--table", help="OPERATOR_<n>; omit to take the next free one.")
    create.add_argument("--inactive", action="store_true")
    create.add_argument(
        "--with-credentials",
        action="store_true",
        help="Ask for the email and PIN with hidden prompts.",
    )
    edit = command(operators, "edit", _operators_edit, "Change an operator.")
    edit.add_argument("operator_id")
    edit.add_argument("--name")
    edit.add_argument("--table")
    edit.add_argument("--active", choices=("true", "false"))
    command(
        operators, "remove", _operators_remove, "Delete or deactivate an operator."
    ).add_argument("operator_id")
    command(
        operators,
        "set-credentials",
        _operators_set_credentials,
        "Set the email and PIN (hidden prompts).",
    ).add_argument("operator_id")

    batches = group("batches", "Customer batches.")
    batch = command(batches, "create", _batches_create, "Submit a customer list.")
    batch.add_argument("operator_id")
    batch.add_argument(
        "--input",
        required=True,
        metavar="FILE",
        help="File with customer numbers separated by commas or lines, or - for stdin.",
    )
    replay(batch)
    listing = command(batches, "list", _batches_list, "List batches.")
    listing.add_argument("--operator")
    listing.add_argument("--status", choices=("open", "finished", "expired"))
    paging(listing)
    command(batches, "get", _batches_get, "Read a batch.").add_argument("batch_id")
    items = command(batches, "items", _batches_items, "A batch's items.")
    items.add_argument("batch_id")
    items.add_argument("--state", choices=("pending", "in_run", "done", "skipped"))
    items.add_argument(
        "--skip-reason",
        choices=(
            "invalid_format",
            "empty",
            "duplicate_in_batch",
            "already_in_database",
            "already_queued",
        ),
    )
    paging(items)
    command(batches, "delete", _batches_delete, "Delete a batch.").add_argument(
        "batch_id"
    )

    runs = group("runs", "Runs.")
    start = command(runs, "start", _runs_start, "Queue a run for one operator.")
    start.add_argument("operator_id")
    start.add_argument("--source", choices=("batch", "database_queue"))
    start.add_argument("--batch-id")
    start.add_argument("--max-items", type=_positive)
    start.add_argument("--first-processing-day", action="store_true")
    start.add_argument("--area", choices=("inside", "outside"))
    start.add_argument("--outside-sales", metavar="INSIDE,OUTSIDE,open|closed")
    replay(start)
    every = command(runs, "start-all", _runs_start_all, "Queue runs across operators.")
    every.add_argument("--operator", action="append", metavar="OPERATOR")
    every.add_argument(
        "--input",
        action="append",
        metavar="OPERATOR=FILE",
        help="Inline customer numbers for one operator from a file, or - for stdin.",
    )
    every.add_argument(
        "--batch",
        action="append",
        metavar="OPERATOR=BATCH_ID",
        help="Run this open batch for one operator. Repeat it for more operators.",
    )
    every.add_argument(
        "--outside", action="append", metavar="OPERATOR=INSIDE,OUTSIDE,open|closed"
    )
    every.add_argument("--area", choices=("inside", "outside"))
    every.add_argument("--first-processing-day", action="store_true")
    every.add_argument("--max-items", type=_positive)
    replay(every)
    command(
        runs, "holds", _runs_holds, "Open Rekap holds that need action (read-only)."
    ).add_argument("--limit", type=_positive)
    command(runs, "worker", _runs_worker, "Whether a worker supervisor holds its lock.")
    command(
        runs, "evidence", _runs_evidence, "One WIB day's run evidence (read-only)."
    ).add_argument("--day", metavar="YYYY-MM-DD", help="Default: today in WIB.")
    run_list = command(runs, "list", _runs_list, "List runs.")
    run_list.add_argument("--operator")
    run_list.add_argument("--status")
    paging(run_list)
    for name, handler, text in (
        ("get", _runs_get, "Read a run."),
        ("items", _runs_items, "The run's report rows."),
        ("totals", _runs_totals, "The run's totals."),
    ):
        command(runs, name, handler, text).add_argument("run_id")
    for name, handler, text in (
        ("summary", _runs_summary, "The latest run summary."),
        ("group", _runs_group, "Page through one summary customer group."),
    ):
        conditional = command(runs, name, handler, text)
        conditional.add_argument("run_id")
        if name == "group":
            conditional.add_argument("group")
            paging(conditional)
        conditional.add_argument("--if-none-match", metavar="ETAG")
        conditional.add_argument("--watch", type=_positive, metavar="POLLS")
        conditional.add_argument("--interval", type=_seconds, default=5.0)
    command(runs, "cancel", _runs_cancel, "Cancel a queued run.").add_argument("run_id")

    customers = group("customers", "Customer views and the owner's return.")
    preview = command(customers, "preview", _customers_preview, "Queue preview.")
    preview.add_argument("operator_id")
    preview.add_argument("--first-processing-day", action="store_true")
    paging(preview, offset=False)
    daily = command(customers, "daily", _customers_daily, "Records updated on a day.")
    daily.add_argument("operator_id")
    daily.add_argument("--day", metavar="YYYY-MM-DD")
    paging(daily)
    anomalies = command(
        customers,
        "anomalies",
        _customers_anomalies,
        "Customers held back by the three-month rule.",
    )
    anomalies.add_argument("operator_id")
    paging(anomalies)
    give_back = command(
        customers,
        "return",
        _customers_return,
        "Return one customer to the queue after the owner's review.",
    )
    give_back.add_argument("operator_id")
    give_back.add_argument("review_id", help="review_id from `customers anomalies`.")
    give_back.add_argument(
        "--fingerprint", required=True, help="fingerprint of the row you reviewed."
    )
    search = command(customers, "search", _customers_search, "Search records.")
    search.add_argument("--operator", action="append")
    search.add_argument("--area", choices=("all", "inside", "outside"))
    search.add_argument("--status", action="append")
    search.add_argument("--exclude-status", action="append")
    search.add_argument("--status-code", action="append", type=int)
    for bound in ("quota-min", "quota-max", "max-quota-min", "max-quota-max"):
        search.add_argument(f"--{bound}", type=int)
    search.add_argument("--updated-from", metavar="YYYY-MM-DD")
    search.add_argument("--updated-to", metavar="YYYY-MM-DD")
    search.add_argument(
        "--sort", choices=("updated_newest", "updated_oldest", "max_quota_asc")
    )
    paging(search)
    search.add_argument(
        "--numbers", metavar="FILE", help="File with customer numbers, or - for stdin."
    )
    command(customers, "counts", _customers_counts, "Status counts.")

    def db2_inputs(parser: argparse.ArgumentParser, *, area: bool) -> None:
        if area:
            parser.add_argument(
                "--area", choices=("inside", "outside"), default="inside"
            )
            parser.add_argument("--first-processing-day", action="store_true")
        parser.add_argument("--inside-sales", type=_count)
        parser.add_argument("--outside-sales", type=_count)
        parser.add_argument("--outside-state", choices=("open", "closed"))

    db2 = command(
        customers,
        "db2",
        _db2_preview,
        "DB2 selection preview, both areas (needs the switch).",
    )
    db2.add_argument("operator_id")
    db2_inputs(db2, area=True)
    paging(db2)
    db2_manual = command(
        customers,
        "db2-manual",
        _db2_manual,
        "Compare a list from a file or stdin with the DB2 preview (counts only).",
    )
    db2_manual.add_argument("operator_id")
    db2_manual.add_argument(
        "--numbers",
        required=True,
        metavar="FILE",
        help="File with customer numbers, or - for stdin.",
    )
    db2_inputs(db2_manual, area=True)
    db2_open = command(
        customers, "db2-day-open", _db2_day_open, "Open a same-day comparison."
    )
    db2_open.add_argument("operator_id")
    db2_inputs(db2_open, area=True)
    db2_close = command(
        customers,
        "db2-day-close",
        _db2_day_close,
        "Close a comparison after the final sync (closing outside inputs for the outside area).",
    )
    db2_close.add_argument("comparison_id")
    db2_inputs(db2_close, area=False)
    command(
        customers, "db2-day-discard", _db2_day_discard, "Discard an open comparison."
    ).add_argument("comparison_id")

    dedupe = group("dedupe", "Deduplication review and jobs.")
    dedupe_preview = command(dedupe, "preview", _dedupe_preview, "Preview pairs.")
    paging(dedupe_preview)
    dedupe_preview.add_argument("--snapshot", metavar="SNAPSHOT_ID")
    prepare = command(dedupe, "prepare", _dedupe_prepare, "Plan approved deletions.")
    prepare.add_argument("--snapshot", required=True, metavar="SNAPSHOT_ID")
    prepare.add_argument("--pair", required=True, action="append", metavar="PAIR_ID")
    prepare.add_argument("--operator-approved", action="store_true")
    replay(prepare)
    confirm = command(dedupe, "confirm", _dedupe_confirm, "Confirm and queue a plan.")
    confirm.add_argument("plan_id")
    confirm.add_argument("--owner-confirmed", action="store_true")
    confirm.add_argument("--no-cli-active", action="store_true")
    replay(confirm)
    command(dedupe, "job", _dedupe_job, "Read job status.").add_argument("job_id")
    command(dedupe, "cancel", _dedupe_cancel, "Cancel a queued job.").add_argument(
        "job_id"
    )

    recovery = group("recovery", "Read-only recovery review.")
    command(recovery, "list", _recovery_list, "Outstanding events.")
    command(recovery, "show", _recovery_show, "One event.").add_argument("event_id")
    command(
        recovery, "reveal", _recovery_reveal, "Reveal one event's customer number."
    ).add_argument("event_id")
    standalone = group(
        "standalone-runs",
        "Read-only history of runs started outside the API (needs the backend switch).",
    )
    standalone_list = command(
        standalone, "list", _standalone_list, "Counts only, newest first."
    )
    standalone_list.add_argument("--days", type=_positive, help="1 to 92, default 7.")
    standalone_list.add_argument(
        "--status",
        choices=(
            "running",
            "completed",
            "completed_with_errors",
            "failed",
            "unknown",
            "unreadable",
        ),
    )
    paging(standalone_list)
    command(
        standalone, "get", _standalone_get, "One run's totals per operator."
    ).add_argument("report_run_id")
    return root


def default_origin(environ: Mapping[str, str]) -> str:
    raw = environ.get("TASKBOT_API_PORT", "").strip() or str(DEFAULT_PORT)
    if not raw.isdigit() or not 1 <= int(raw) <= 65535:
        raise UsageError("TASKBOT_API_PORT must be a port number.")
    return f"http://127.0.0.1:{int(raw)}"


def run(
    argv: Sequence[str],
    *,
    environ: Mapping[str, str],
    console: Console,
    transport_factory: Callable[[str], Transport],
    state_directory: Path | None = None,
) -> int:
    """Parse `argv`, run one command and return its exit code."""
    try:
        args = build_parser(console).parse_args(list(argv))
        origin = (
            parse_origin(args.origin)
            if args.origin is not None
            else default_origin(environ)
        )
    except _Exit as exc:
        return exc.code
    except (UsageError, OriginError) as exc:
        console.stderr.write(f"{exc}\n")
        return EXIT_USAGE

    def token() -> str:
        value = environ.get("TASKBOT_API_TOKEN", "").strip()
        if not value:
            value = console.prompt_secret("API token: ").strip()
        if not value:
            raise UsageError("No API token: set TASKBOT_API_TOKEN or enter it.")
        if _VISIBLE_ASCII.fullmatch(value) is None:
            raise UsageError("The API token has characters that cannot be sent.")
        return value

    transport = transport_factory(origin)
    if args.verbose:
        transport = _Traced(transport, console.stderr)
    session = _Session(
        console=console,
        client=ApiClient(transport, token),
        state_directory=lambda: state_directory or default_state_directory(environ),
        assume_yes=args.yes,
        show_numbers=args.show_numbers,
        table=args.format == "table",
    )
    handler: Handler = args.handler
    try:
        return handler(session, args)
    except UsageError as exc:
        session.say(str(exc))
        return EXIT_USAGE
    except _Exit as exc:
        return exc.code
    except _MalformedReplyError, KeyError, ValueError:
        session.say("The API reply was not valid JSON of the expected shape.")
        return EXIT_UNAVAILABLE
    except OSError:
        session.say("A local file could not be read or written; nothing more was sent.")
        return EXIT_USAGE
