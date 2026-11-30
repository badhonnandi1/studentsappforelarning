"""Admin question search and bulk edit under ``/v1/admin`` (06 §D.2): Staff, SSO with MFA."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.modules import nfr
from app.modules.cms.internal.schemas.search import BulkIn, SearchParams
from app.modules.cms.internal.services import bulk, search

router = APIRouter(prefix="/v1/admin", tags=["admin"])
Reader = Annotated[Actor, Depends(staff_permission("content.read", any_scope=True))]
Author = Annotated[Actor, Depends(staff_permission("content.author", any_scope=True))]
Session = Annotated[AsyncSession, Depends(get_session)]


async def _author(actor: Author) -> uuid.UUID:
    return actor.user_id


BulkIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.question.bulk", user=_author))]


@router.get("/questions")
async def search_questions(
    params: Annotated[SearchParams, Query()], actor: Reader, session: Session
) -> dict[str, Any]:
    return await search.search(session, actor, params)


@router.post("/questions:bulk")
async def bulk_edit(
    body: BulkIn, actor: Author, session: Session,
    clock: Annotated[Clock, Depends(get_clock)], idem: BulkIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await bulk.run(session, actor, body, clock.now(), idem))
