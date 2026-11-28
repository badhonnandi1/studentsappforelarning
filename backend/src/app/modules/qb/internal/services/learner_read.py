"""Papers, concept notes and primary nodes for learners (PRAC), in the caller's session."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.qb.contracts.learner import ConceptNoteDTO, PaperDTO, PaperItemDTO, PaperListing
from app.modules.qb.internal.models import ConceptNote, Paper, PaperItem, PaperTrack
from app.modules.qb.internal.repositories import papers as repo
from app.modules.qb.internal.repositories import versions_read


async def get_paper(session: AsyncSession, paper_id: uuid.UUID) -> PaperDTO | None:
    """Any status; callers decide what a learner may see (published only)."""
    paper = await repo.get(session, paper_id)
    if paper is None:
        return None
    items = [PaperItemDTO.model_validate(i) for i in await repo.items_of(session, paper_id)]
    base = {f: getattr(paper, f) for f in PaperDTO.model_fields if f not in {"items", "track_ids"}}
    return PaperDTO.model_validate({**base, "items": items,
                                    "track_ids": await repo.tracks_of(session, paper_id)})  # fmt: skip


async def get_concept_note(session: AsyncSession, note_id: uuid.UUID) -> ConceptNoteDTO | None:
    note = await repo.get_note(session, note_id)
    return None if note is None else ConceptNoteDTO.model_validate(note)


async def concept_note_for(session: AsyncSession, node_id: uuid.UUID) -> ConceptNoteDTO | None:
    """The node's first published platform concept note (the lesson's concept card, QB-04)."""
    stmt = (
        select(ConceptNote)
        .where(ConceptNote.node_id == node_id, ConceptNote.status == "published",
               ConceptNote.kind == "concept", ConceptNote.tenant_id.is_(None))
        .order_by(ConceptNote.id)
        .limit(1)
    )  # fmt: skip
    note = await session.scalar(stmt)
    return None if note is None else ConceptNoteDTO.model_validate(note)


async def get_primary_nodes(
    session: AsyncSession, question_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """Question id → its primary node (questions with no node map are left out)."""
    return await versions_read.primary_nodes(session, question_ids)


async def list_papers(
    session: AsyncSession, *, track_id: uuid.UUID | None = None, board: str | None = None,
    year: int | None = None, unit: str | None = None,
    after: tuple[int, uuid.UUID] | None = None, limit: int = 20,
) -> list[PaperListing]:  # fmt: skip
    """Published platform papers, newest year first then id; a paper with no tracks is open to
    every track. ``after`` is the last row's ``(year, id)``."""
    p = Paper
    count = (select(func.count()).select_from(PaperItem).where(PaperItem.paper_id == p.id)
             .scalar_subquery())  # fmt: skip
    stmt = select(p, count).where(p.status == "published", p.tenant_id.is_(None))
    if track_id is not None:
        tracked = select(PaperTrack.paper_id).where(PaperTrack.paper_id == p.id)
        stmt = stmt.where(
            or_(~exists(tracked), exists(tracked.where(PaperTrack.track_id == track_id)))
        )
    for column, value in ((p.board_code, board), (p.year, year), (p.unit, unit)):
        if value is not None:
            stmt = stmt.where(column == value)
    if after is not None:
        stmt = stmt.where(or_(p.year < after[0], and_(p.year == after[0], p.id < after[1])))
    rows = await session.execute(stmt.order_by(p.year.desc(), p.id.desc()).limit(limit))
    fields = set(PaperListing.model_fields) - {"question_count"}
    return [PaperListing.model_validate({**{f: getattr(paper, f) for f in fields},
                                         "question_count": n}) for paper, n in rows]  # fmt: skip
