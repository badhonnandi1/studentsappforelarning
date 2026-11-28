"""Papers, concept notes and primary nodes for learners (PRAC), in the caller's session."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.qb.contracts.learner import ConceptNoteDTO, PaperDTO, PaperItemDTO
from app.modules.qb.internal.models import ConceptNote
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
