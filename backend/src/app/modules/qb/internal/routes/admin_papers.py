"""Papers and concept notes under ``/v1/admin`` (06 §D.2, 14 §3.5): Staff ``content.author``.

POSTs need an ``Idempotency-Key``. The question admin routes live in CMS (step 6), because
they also write workflow events and drafts, which ``qb`` may not depend on.
"""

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
from app.modules.qb.internal.schemas.papers import NoteIn, NotePatch, PaperIn, PaperPatch
from app.modules.qb.internal.services import notes, papers

router = APIRouter(prefix="/v1/admin", tags=["admin"])
Author = Annotated[Actor, Depends(staff_permission("content.author"))]
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]


async def author_id(actor: Author) -> uuid.UUID:
    return actor.user_id


PaperIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("qb.paper.create", user=author_id))]
NoteIdem = Annotated[nfr.Idem, Depends(nfr.idempotent("qb.concept_note.create", user=author_id))]


@router.post("/papers", status_code=201)
async def create_paper(
    body: PaperIn, actor: Author, session: Session, clock: Now, idem: PaperIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await papers.create_paper(session, actor, body, clock.now(), idem), 201)


@router.patch("/papers/{paper_id}")
async def update_paper(
    paper_id: uuid.UUID, body: PaperPatch, actor: Author, session: Session, clock: Now
) -> dict[str, Any]:
    return await papers.update_paper(session, actor, paper_id, body, clock.now())


@router.post("/concept-notes", status_code=201)
async def create_note(
    body: NoteIn, actor: Author, session: Session, clock: Now, idem: NoteIdem
) -> Response:
    if idem.replay is not None:
        return idem.replay
    return JSONResponse(await notes.create_note(session, actor, body, clock.now(), idem), 201)


@router.patch("/concept-notes/{note_id}")
async def update_note(
    note_id: uuid.UUID, body: NotePatch, actor: Author, session: Session, clock: Now
) -> dict[str, Any]:
    return await notes.update_note(session, actor, note_id, body, clock.now())
