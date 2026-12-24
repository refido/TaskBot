"""The owner's confirmation with a passphrase (parity I2, Parity Q14).

The API has it only when `TASKBOT_OWNER_ACTION_VERIFIER` holds a verifier, which
`src/api/owner_action_setup.py` makes. The two routes here start nothing: one opens a
challenge, the other closes it after a lost answer. The action routes of P10 and P11 take
the owner's answer in their body and use the parts below; without a verifier
`app.state.owner_actions` is None, and they must stay away too.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Annotated, cast, get_args

from fastapi import APIRouter, Depends, FastAPI, Header, Request

from src.api.http.auth import require_token
from src.api.http.errors import ERROR_RESPONSES
from src.api.http.models import (
    ErrorResponse,
    OwnerChallengeIn,
    OwnerChallengeOut,
    OwnerCloseIn,
    OwnerCloseOut,
    OwnerConfirmationIn,
)
from src.api.http.routes import NOT_FOUND, Context, IdempotencyKey, Responses
from src.controllers.owner_action import Confirmation, OwnerActions, Target
from src.database.app_store.maintenance_store import Client
from src.shared.owner_passphrase import VARIABLE, Verifier

LOCKED: Responses = {
    429: {
        "model": ErrorResponse,
        "description": "`owner_actions_locked`: five wrong passphrases within 15 minutes. "
        "Try again after `Retry-After` seconds.",
        "headers": {
            "Retry-After": {
                "description": "Seconds until the next try.",
                "schema": {"type": "integer", "minimum": 1},
            }
        },
    }
}
# For every route that takes an `OwnerConfirmationIn`.
OWNER_CHECK: Responses = {
    403: {
        "model": ErrorResponse,
        "description": "The confirmation failed and is used up: `wrong_passphrase`, "
        "`wrong_text`, `challenge_expired`, `challenge_reused`, `challenge_unknown` or "
        "`challenge_mismatch`. Nothing was started.",
    },
    **LOCKED,
}


def _owner_actions(request: Request) -> OwnerActions:
    return cast(OwnerActions, request.app.state.owner_actions)


def _client_label(
    x_taskbot_client: Annotated[
        str | None,
        Header(
            description="Which client asks, for the audit: `gui`, `cli` or `api`. "
            "Anything else counts as `api`."
        ),
    ] = None,
) -> Client:
    known: tuple[Client, ...] = get_args(Client.__value__)
    return next((label for label in known if label == x_taskbot_client), "api")


Owner = Annotated[OwnerActions, Depends(_owner_actions)]
ClientLabel = Annotated[Client, Depends(_client_label)]


def confirmation(body: OwnerConfirmationIn) -> Confirmation:
    return Confirmation(
        body.challenge_id,
        body.confirmation_text,
        body.owner_passphrase.get_secret_value(),
    )


router = APIRouter(
    prefix="/v1/owner-actions",
    tags=["owner actions"],
    dependencies=[Depends(require_token)],
    responses=ERROR_RESPONSES,
)


@router.post(
    "/challenges",
    status_code=201,
    summary="Ask the owner to confirm an action that signs in to the shop",
    description="Opens a challenge for one action, operator and day. It lasts two minutes, "
    "allows one try and replaces an open one for the same action. The action's own request "
    "then sends its ID, the typed text and the owner's passphrase. This request starts "
    "nothing.",
    responses={**NOT_FOUND, **LOCKED},
)
def create_challenge(
    body: OwnerChallengeIn, context: Context, owner: Owner
) -> OwnerChallengeOut:
    made = owner.challenge(context, Target(body.action, body.operator_id, body.day))
    return OwnerChallengeOut(
        challenge_id=made.challenge_id,
        confirmation_text=made.text,
        expires_at=made.expires_at,
    )


@router.post(
    "/challenges/{challenge_id}/close",
    summary="Find out whether a confirmed action started, after its answer was lost",
    description="Send the `Idempotency-Key` of the action's own request. This starts "
    "nothing and needs no passphrase. It also ends the challenge, so without a job the "
    "action cannot start any more, also when the first request arrives late. Sending the "
    "action again instead would start it if the first request never arrived.",
)
def close_challenge(
    challenge_id: uuid.UUID,
    body: OwnerCloseIn,
    context: Context,
    owner: Owner,
    idempotency_key: IdempotencyKey,
) -> OwnerCloseOut:
    job = owner.close(context, body.action, challenge_id, idempotency_key)
    return OwnerCloseOut(job_id=None if job is None else job.job_id)


def install(app: FastAPI, environ: Mapping[str, str]) -> bool:
    value = environ.get(VARIABLE, "").strip()
    app.state.owner_actions = OwnerActions(Verifier.parse(value)) if value else None
    if not value:
        return False
    app.include_router(router)
    return True
