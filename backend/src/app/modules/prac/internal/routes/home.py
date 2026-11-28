"""Home, papers and concept notes (07 §D.1, 14 §3), all T-read for a signed-in learner.

- ``GET /v1/home``: path, "tomorrow" card, open mistakes, countdown, rewards card.
- ``GET /v1/papers`` and ``GET /v1/papers/{id}``: published papers; questions only through a
  ``past_paper`` session.
- ``GET /v1/concept-notes/{id}``: 403 without access to the note's node.

Titles follow ``Accept-Language`` (``en``, else Bangla), as in the catalogue.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import Clock, get_clock
from app.core.db import get_session
from app.core.pagination import DEFAULT_LIMIT, Limit
from app.core.security.actor import Actor
from app.core.security.deps import user_tier
from app.modules.prac.internal.schemas.home import ConceptNoteOut, HomeOut, PaperDetail, PapersOut
from app.modules.prac.internal.services import home, papers

router = APIRouter(tags=["practice"])
Session = Annotated[AsyncSession, Depends(get_session)]
Now = Annotated[Clock, Depends(get_clock)]
Reader = Annotated[Actor, Depends(user_tier("read"))]
Lang = Annotated[str | None, Header(alias="Accept-Language")]


def _lang(value: str | None) -> str:
    return "en" if (value or "").lower().startswith("en") else "bn"


@router.get("/v1/home", response_model=HomeOut)
async def get_home(
    actor: Reader, session: Session, clock: Now, enrolment_id: uuid.UUID | None = None
) -> Any:
    return await home.home(session, actor, enrolment_id, clock.now())


@router.get("/v1/papers", response_model=PapersOut)
async def list_papers(
    _: Reader, session: Session, lang: Lang = None, board: str | None = None,
    year: Annotated[int | None, Query(ge=1990, le=2100)] = None, unit: str | None = None,
    track_id: uuid.UUID | None = None, cursor: str | None = None, limit: Limit = DEFAULT_LIMIT,
) -> Any:  # fmt: skip
    return await papers.browse(session, lang=_lang(lang), cursor=cursor, limit=limit,
                               board=board, year=year, unit=unit, track_id=track_id)  # fmt: skip


@router.get("/v1/papers/{paper_id}", response_model=PaperDetail)
async def get_paper(paper_id: uuid.UUID, _: Reader, session: Session, lang: Lang = None) -> Any:
    return await papers.detail(session, paper_id, lang=_lang(lang))


@router.get("/v1/concept-notes/{note_id}", response_model=ConceptNoteOut)
async def get_concept_note(
    note_id: uuid.UUID, actor: Reader, session: Session, clock: Now, lang: Lang = None
) -> Any:
    return await papers.concept_note(session, actor, note_id, clock.now(), lang=_lang(lang))
