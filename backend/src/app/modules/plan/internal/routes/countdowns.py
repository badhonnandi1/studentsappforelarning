"""``GET /v1/countdowns`` (07 §D.5, 14 §3.12): T-read, the caller's own enrolments only."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules.plan.internal.schemas.planner import CountdownsOut
from app.modules.plan.internal.services import countdowns as service

router = APIRouter(prefix="/v1", tags=["planner"])
Reader = Annotated[Actor, Depends(user_tier("read"))]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Lang = Annotated[str | None, Header(alias="Accept-Language")]


@router.get("/countdowns", response_model=CountdownsOut)
async def countdowns(actor: Reader, session: Session, clock: Now,
                     accept_language: Lang = None) -> Any:  # fmt: skip
    lang = "en" if (accept_language or "").lower().startswith("en") else "bn"
    return await service.countdowns(session, actor.user_id, lang, clock.now())
