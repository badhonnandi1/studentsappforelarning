"""Papers with their pinned items and tracks, and concept notes."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.qb.internal.models import ConceptNote, Paper, PaperItem, PaperTrack


async def get(session: AsyncSession, paper_id: uuid.UUID, *, lock: bool = False) -> Paper | None:
    return await session.get(Paper, paper_id, with_for_update=lock)


async def items_of(session: AsyncSession, paper_id: uuid.UUID) -> list[PaperItem]:
    stmt = select(PaperItem).where(PaperItem.paper_id == paper_id).order_by(PaperItem.position)
    return list((await session.scalars(stmt)).all())


async def tracks_of(session: AsyncSession, paper_id: uuid.UUID) -> list[uuid.UUID]:
    stmt = select(PaperTrack.track_id).where(PaperTrack.paper_id == paper_id)
    return sorted((await session.scalars(stmt)).all())


async def replace_items(
    session: AsyncSession, paper_id: uuid.UUID, items: Sequence[PaperItem]
) -> None:
    await session.execute(delete(PaperItem).where(PaperItem.paper_id == paper_id))
    session.add_all(items)


async def replace_tracks(
    session: AsyncSession, paper_id: uuid.UUID, track_ids: Sequence[uuid.UUID]
) -> None:
    await session.execute(delete(PaperTrack).where(PaperTrack.paper_id == paper_id))
    session.add_all(PaperTrack(paper_id=paper_id, track_id=t) for t in dict.fromkeys(track_ids))


async def get_note(
    session: AsyncSession, note_id: uuid.UUID, *, lock: bool = False
) -> ConceptNote | None:
    return await session.get(ConceptNote, note_id, with_for_update=lock)
