"""``POST /v1/events:batch`` (07 §D.6; 14: User, T-write): client telemetry, 202."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, status

from app.core.clock import Clock, get_clock
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules.nfr.internal.schemas.telemetry import EventBatchIn, EventBatchOut
from app.modules.nfr.internal.services import telemetry

router = APIRouter(prefix="/v1", tags=["telemetry"])
Writer = Annotated[Actor, Depends(user_tier("write"))]


@router.post("/events:batch", response_model=EventBatchOut,
             status_code=status.HTTP_202_ACCEPTED)  # fmt: skip
async def post_events(
    body: EventBatchIn, actor: Writer, clock: Annotated[Clock, Depends(get_clock)]
) -> Any:
    return await telemetry.ingest(actor, body, clock.now())
