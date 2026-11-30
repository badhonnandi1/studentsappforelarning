"""``/v1/me/enrolments`` (06 §D.1, 14 §3.2): User; ``Idempotency-Key`` optional on POST."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules import nfr
from app.modules.auth.internal.schemas.enrolments import (
    EnrolmentIn,
    EnrolmentOut,
    EnrolmentPatch,
    EnrolmentsOut,
)
from app.modules.auth.internal.services import enrolments as service

router = APIRouter(prefix="/v1/me", tags=["me"])
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Reader = Annotated[Actor, Depends(user_tier("read"))]
Writer = Annotated[Actor, Depends(user_tier("write"))]


async def writer_id(actor: Writer) -> uuid.UUID:
    return actor.user_id


EnrolIdem = Annotated[
    nfr.Idem, Depends(nfr.idempotent("auth.enrolment.create", user=writer_id, required=False))
]


@router.get("/enrolments", response_model=EnrolmentsOut)
async def list_enrolments(actor: Reader, session: Session) -> EnrolmentsOut:
    return await service.list_enrolments(session, actor)


@router.post("/enrolments", status_code=201, response_model=EnrolmentOut)
async def enrol(
    body: EnrolmentIn, actor: Writer, session: Session, clock: Now, idem: EnrolIdem
) -> Any:
    if idem.replay is not None:
        return idem.replay
    out = await service.enrol(session, actor, body, clock.now(), idem)
    return JSONResponse(out, status_code=201)


@router.patch("/enrolments/{enrolment_id}", response_model=EnrolmentOut)
async def update_enrolment(
    enrolment_id: uuid.UUID, body: EnrolmentPatch, actor: Writer, session: Session, clock: Now
) -> EnrolmentOut:
    return await service.update(session, actor, enrolment_id, body, clock.now())
