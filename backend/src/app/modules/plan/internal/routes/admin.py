"""PLAN admin (07 §D.5, 14 §3): ``POST /v1/admin/templates`` and
``PATCH /v1/admin/templates/{code}``. Staff ``plan.templates``, T-admin; both need an
``Idempotency-Key`` (14: R) and are audited."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.modules import nfr
from app.modules.plan.internal.schemas.planner import (
    CODE_PATTERN,
    TemplateIn,
    TemplateOut,
    TemplatePatch,
)
from app.modules.plan.internal.services import admin_templates as service

router = APIRouter(prefix="/v1/admin/templates", tags=["admin"])
Editor = Annotated[Actor, Depends(staff_permission("plan.templates"))]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]


async def _editor_id(actor: Editor) -> uuid.UUID:
    return actor.user_id


CreateIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("plan.template.create", user=_editor_id))]
UpdateIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("plan.template.update", user=_editor_id))]


@router.post("", status_code=201, response_model=TemplateOut)
async def create(body: TemplateIn, actor: Editor, session: Session, clock: Now,
                 idem: CreateIdem) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await service.create(session, actor, body.model_dump(), clock.now(), idem)
    return JSONResponse(out, status_code=201)


@router.patch("/{code}", response_model=TemplateOut)
async def update(body: TemplatePatch, actor: Editor, session: Session, clock: Now,
                 idem: UpdateIdem,
                 code: Annotated[str, Path(pattern=CODE_PATTERN, max_length=80)]) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await service.update(session, actor, code, body.model_dump(), clock.now(), idem)
    return JSONResponse(out)
