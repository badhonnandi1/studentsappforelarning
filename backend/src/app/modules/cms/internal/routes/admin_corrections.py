"""Error-report resolution and correction status under ``/v1/admin`` (07 §D.6). The routes
take any grant of the permission; the service checks the subject scope."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.modules import nfr
from app.modules.cms.internal.schemas.corrections import CorrectionOut, ResolvedOut, ResolveIn
from app.modules.cms.internal.services import corrections

router = APIRouter(prefix="/v1/admin", tags=["admin"])
Reader = Annotated[Actor, Depends(staff_permission("content.read", any_scope=True))]
Triager = Annotated[Actor, Depends(staff_permission("content.triage", any_scope=True))]
Now = Annotated[Clock, Depends(get_clock)]
Session = Annotated[AsyncSession, Depends(get_session)]


async def _triager(actor: Triager) -> uuid.UUID:
    return actor.user_id


ResolveIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.error_report.resolve",
                                                         user=_triager))]  # fmt: skip


@router.post("/error-reports/{report_id}:resolve", response_model=ResolvedOut)
async def resolve_error_report(
    report_id: uuid.UUID, body: ResolveIn, actor: Triager, session: Session, clock: Now,
    idem: ResolveIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await corrections.resolve(session, actor, report_id, body, clock.now(),
                                                  idem))  # fmt: skip


@router.get("/corrections/{correction_id}", response_model=CorrectionOut)
async def get_correction(correction_id: uuid.UUID, actor: Reader, session: Session) -> Any:
    return await corrections.get(session, actor, correction_id)
