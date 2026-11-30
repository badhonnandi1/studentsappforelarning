"""``POST /v1/admin/questions/{question_id}/media`` (06 §C.1 step 10): Staff, SSO with MFA.

Confirms a ``question_media`` upload (``GET /v1/uploads/question_media/presign``) into
``qbank.question_media``. Needs ``content.author`` over the question's node and an
``Idempotency-Key``. A replay returns the first answer, whose signed URL may have expired;
``GET /v1/admin/questions/{id}`` always signs afresh.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.security.actor import Actor
from app.core.security.deps import staff_permission
from app.core.storage import Storage, get_storage
from app.modules import nfr
from app.modules.cms.internal.schemas.media import MediaIn
from app.modules.cms.internal.services import media

router = APIRouter(prefix="/v1/admin", tags=["admin"])
Author = Annotated[Actor, Depends(staff_permission("content.author", any_scope=True))]


async def _author(actor: Author) -> uuid.UUID:
    return actor.user_id


MediaIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("cms.media.confirm", user=_author))]


@router.post("/questions/{question_id}/media", status_code=201)
async def confirm_media(
    question_id: uuid.UUID, body: MediaIn, actor: Author,
    session: Annotated[AsyncSession, Depends(get_session)],
    storage: Annotated[Storage, Depends(get_storage)],
    clock: Annotated[Clock, Depends(get_clock)], idem: MediaIdem,
) -> Response:  # fmt: skip
    if idem.replay is not None:
        return idem.replay
    out = await media.confirm(session, actor, question_id, body, storage, clock.now(), idem)
    return JSONResponse(out, status_code=201)
