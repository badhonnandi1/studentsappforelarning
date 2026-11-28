"""Progress (07 §D.1): ``GET /v1/progress/dashboard`` and ``GET /v1/progress/weak-areas``,
owner only (T-read)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules.anl.internal.schemas.progress import DashboardOut, WeakAreasOut
from app.modules.anl.internal.services import dashboard as service

router = APIRouter(prefix="/v1/progress", tags=["progress"])
Session = Annotated[AsyncSession, Depends(get_session)]
Reader = Annotated[Actor, Depends(user_tier("read"))]


@router.get("/dashboard", response_model=DashboardOut)
async def get_dashboard(
    enrolment_id: uuid.UUID,
    actor: Reader,
    session: Session,
    clock: Annotated[Clock, Depends(get_clock)],
) -> Any:
    return await service.dashboard(session, actor, enrolment_id, clock.now())


@router.get("/weak-areas", response_model=WeakAreasOut)
async def get_weak_areas(
    enrolment_id: uuid.UUID,
    actor: Reader,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> Any:
    return await service.weak_areas(session, actor, enrolment_id, limit)
