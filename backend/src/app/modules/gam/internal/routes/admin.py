"""GAM admin under ``/v1/admin/gam`` (07 §D.3, 14 §3): Staff, T-admin; POSTs need an
``Idempotency-Key`` (14: R) and are audited."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.modules import nfr
from app.modules.gam.internal.schemas.admin import (
    DecideIn,
    FlagOut,
    FlagsPage,
    JobOut,
    RebuildIn,
    RulesIn,
    RulesOut,
)
from app.modules.gam.internal.services import admin as service

router = APIRouter(prefix="/v1/admin/gam", tags=["admin"])
_review, _rules = staff_permission("gam.review"), staff_permission("gam.rules")
Reviewer = Annotated[Actor, Depends(_review)]
RulesStaff = Annotated[Actor, Depends(_rules)]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]


async def _reviewer_id(actor: Reviewer) -> uuid.UUID:
    return actor.user_id


async def _rules_id(actor: RulesStaff) -> uuid.UUID:
    return actor.user_id


DecideIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("gam.flag.decide", user=_reviewer_id))]
RulesIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("gam.rules.publish", user=_rules_id))]
RebuildIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("gam.boards.rebuild", user=_rules_id))]


@router.get("/flags", response_model=FlagsPage)
async def list_flags(_: Reviewer, session: Session, hidden: bool | None = None,
                     cursor: str | None = None,
                     limit: Annotated[Limit, Query()] = DEFAULT_LIMIT) -> Any:  # fmt: skip
    return await service.list_flags(session, hidden=hidden, cursor=cursor, limit=limit)


@router.post("/flags/{user_id}:decide", response_model=FlagOut)
async def decide(user_id: uuid.UUID, body: DecideIn, actor: Reviewer, session: Session,
                 clock: Now, idem: DecideIdem) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await service.decide(session, actor, user_id, hide=body.hide, reason=body.reason,
                               now=clock.now(), idem=idem)  # fmt: skip
    return JSONResponse(out)


@router.post("/rules", status_code=201, response_model=RulesOut)
async def publish_rules(body: RulesIn, actor: RulesStaff, session: Session, clock: Now,
                        idem: RulesIdem) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await service.publish_rules(session, actor, body.effective_from, body.rules,
                                      clock.now(), idem)  # fmt: skip
    return JSONResponse(out, status_code=201)


@router.post("/boards:rebuild", status_code=202, response_model=JobOut)
async def rebuild(body: RebuildIn, actor: RulesStaff, session: Session, clock: Now,
                  idem: RebuildIdem) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await service.request_rebuild(session, actor, period=body.period,
                                        period_key=body.period_key, track_id=body.track_id,
                                        now=clock.now(), idem=idem)  # fmt: skip
    return JSONResponse(out, status_code=202)
