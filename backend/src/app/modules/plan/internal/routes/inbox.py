"""PLAN user routes (07 §D.5, 14 §3.12): the inbox, push tokens and preferences.

Reads are T-read and writes T-write. ``POST /v1/push-tokens`` takes an optional
``Idempotency-Key`` (14: O). Another user's notice or token is never touched: mark-read
matches only the caller's rows, and deleting another user's token is 404.
"""

from __future__ import annotations

import uuid
from datetime import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules import nfr
from app.modules.plan.internal.schemas.inbox import (
    MarkReadIn,
    NotificationsPage,
    PreferencesIO,
    PushTokenIn,
    PushTokenOut,
)
from app.modules.plan.internal.services import inbox, preferences, tokens

router = APIRouter(prefix="/v1", tags=["notifications"])
_reader, _writer = user_tier("read"), user_tier("write")
Reader = Annotated[Actor, Depends(_reader)]
Writer = Annotated[Actor, Depends(_writer)]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Lang = Annotated[str | None, Header(alias="Accept-Language")]


async def _writer_id(actor: Writer) -> uuid.UUID:
    return actor.user_id


TokenIdem = Annotated[
    nfr.Idem, Depends(nfr.idempotent("plan.push_token.add", user=_writer_id, required=False))
]


def _lang(value: str | None) -> str:
    return "en" if (value or "").lower().startswith("en") else "bn"


@router.get("/notifications", response_model=NotificationsPage)
async def notifications(actor: Reader, session: Session, clock: Now, cursor: str | None = None,
                        unread_only: bool = False, limit: Annotated[Limit, Query()] = DEFAULT_LIMIT,
                        accept_language: Lang = None) -> Any:  # fmt: skip
    return await inbox.listing(session, actor.user_id, clock.now(), unread_only=unread_only,
                               cursor=cursor, limit=limit, lang=_lang(accept_language))  # fmt: skip


@router.post("/notifications:mark-read", status_code=204)
async def mark_read(body: MarkReadIn, actor: Writer, session: Session, clock: Now) -> Response:
    await inbox.mark_read(session, actor.user_id, None if body.all else body.ids, clock.now())
    return Response(status_code=204)


@router.post("/push-tokens", status_code=201, response_model=PushTokenOut)
async def add_token(body: PushTokenIn, actor: Writer, session: Session, clock: Now,
                    idem: TokenIdem) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await tokens.register(session, actor.user_id, body.token, body.device_session_id,
                                clock.now(), idem)  # fmt: skip
    return JSONResponse(out, status_code=201)


@router.delete("/push-tokens/{token_id}", status_code=204)
async def remove_token(token_id: uuid.UUID, actor: Writer, session: Session) -> Response:
    await tokens.remove(session, actor.user_id, token_id)
    return Response(status_code=204)


@router.get("/notification-preferences", response_model=PreferencesIO)
async def get_preferences(actor: Reader, session: Session) -> Any:
    return await preferences.read(session, actor.user_id)


def _time(value: str | None) -> time | None:
    return None if value is None else time.fromisoformat(value)


@router.put("/notification-preferences", response_model=PreferencesIO)
async def put_preferences(body: PreferencesIO, actor: Writer, session: Session, clock: Now) -> Any:
    start, end = _time(body.quiet_start), _time(body.quiet_end)
    quiet = None if start is None or end is None else (start, end)
    return await preferences.update(session, actor.user_id, push_enabled=body.push_enabled,
                                    quiet=quiet, categories=body.categories.model_dump(),
                                    now=clock.now())  # fmt: skip
