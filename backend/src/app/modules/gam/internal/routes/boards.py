"""``GET /v1/leaderboards`` (07 §D.3, T-read): one board's top 100 and the viewer's rank ± 5.

A closed ``period_key`` reads the frozen snapshot. ``institution_name`` follows
``Accept-Language`` (``en``, else Bangla).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules.gam.internal.boards import read
from app.modules.gam.internal.schemas.boards import LeaderboardOut

router = APIRouter(tags=["rewards"])


@router.get("/v1/leaderboards", response_model=LeaderboardOut)
async def get_leaderboard(
    actor: Annotated[Actor, Depends(user_tier("read"))],
    session: Annotated[AsyncSession, Depends(get_session)],
    clock: Annotated[Clock, Depends(get_clock)],
    track_id: uuid.UUID,
    exam_year: Annotated[int, Query(ge=2025, le=2040)],
    period: Literal["weekly", "monthly", "all_time"] = "weekly",
    audience: Literal["national", "district", "institution", "friends"] = "national",
    period_key: Annotated[str | None, Query(max_length=10)] = None,
    accept_language: Annotated[str | None, Header()] = None,
) -> Any:
    lang = "en" if (accept_language or "").lower().startswith("en") else "bn"
    return await read.leaderboard(session, actor.user_id, period=period, track_id=track_id,
                                  exam_year=exam_year, audience=audience, period_key=period_key,
                                  now=clock.now(), lang=lang)  # fmt: skip
