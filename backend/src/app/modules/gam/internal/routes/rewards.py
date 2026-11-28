"""Rewards (07 §D.1): ``GET /v1/rewards/summary``, ``PUT /v1/rewards/daily-goal`` and
``GET /v1/rewards/history``, for the signed-in learner."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules.gam.internal.schemas.rewards import (
    DailyGoalIn,
    DailyGoalOut,
    HistoryOut,
    SummaryOut,
)
from app.modules.gam.internal.services import summary as service

router = APIRouter(prefix="/v1/rewards", tags=["rewards"])
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]


@router.get("/summary", response_model=SummaryOut)
async def get_summary(actor: Annotated[Actor, Depends(user_tier("read"))], session: Session,
                      clock: Now) -> Any:  # fmt: skip
    return await service.summary(session, actor, clock.now())


@router.put("/daily-goal", response_model=DailyGoalOut)
async def put_daily_goal(body: DailyGoalIn, actor: Annotated[Actor, Depends(user_tier("write"))],
                         session: Session, clock: Now) -> Any:  # fmt: skip
    return await service.set_daily_goal(session, actor, body.goal_xp, clock.now())


@router.get("/history", response_model=HistoryOut)
async def get_history(
    actor: Annotated[Actor, Depends(user_tier("read"))], session: Session,
    kind: Annotated[Literal["xp", "freeze", "badge", "coins"] | None, Query()] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None, limit: Limit = DEFAULT_LIMIT,
) -> Any:  # fmt: skip
    return await service.history(session, actor, kind, cursor, limit)
