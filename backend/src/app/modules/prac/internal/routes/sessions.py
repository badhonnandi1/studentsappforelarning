"""Practice sessions (07 §D.1, 14 §3).

- ``POST /v1/practice/sessions``: T-write. ``client_session_id`` is the idempotency key, so a
  replay returns the stored session with 201 again.
- ``GET /v1/practice/sessions/{id}``: owner only, T-read (the content tier).
- ``POST /v1/practice/sessions/{id}:complete``: owner only, T-write; the summary, stored, so a
  repeat returns it with 200.
- ``POST /v1/practice/sessions/{id}:abandon``: owner only, 204.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.lite_mode import lite_mode
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules.prac.internal.schemas.sessions import SessionOut, StartSessionIn
from app.modules.prac.internal.services import session_complete, session_start, session_view

router = APIRouter(prefix="/v1/practice", tags=["practice"])
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Reader = Annotated[Actor, Depends(user_tier("read"))]
Writer = Annotated[Actor, Depends(user_tier("write"))]
Lite = Annotated[bool, Depends(lite_mode)]


def _out(view: dict[str, Any]) -> Any:
    return jsonable_encoder(SessionOut.model_validate(view))


@router.post("/sessions", status_code=201, response_model=SessionOut)
async def start_session(
    body: StartSessionIn, actor: Writer, session: Session, clock: Now, lite: Lite
) -> Response:
    view = await session_start.start(session, actor, body, clock.now(), lite=lite or body.lite)
    return JSONResponse(_out(view), 201)


@router.get("/sessions/{session_id}", response_model=SessionOut)
async def get_session_view(
    session_id: uuid.UUID, actor: Reader, session: Session, lite: Lite
) -> Any:
    return _out(await session_view.get(session, actor, session_id, lite=lite))


@router.post("/sessions/{session_id}:abandon", status_code=204)
async def abandon_session(
    session_id: uuid.UUID, actor: Writer, session: Session, clock: Now
) -> Response:
    await session_view.abandon(session, actor, session_id, clock.now())
    return Response(status_code=204)


@router.post("/sessions/{session_id}:complete")
async def complete_session(
    session_id: uuid.UUID, actor: Writer, session: Session, clock: Now
) -> dict[str, Any]:
    return await session_complete.complete(session, actor, session_id, clock.now())
