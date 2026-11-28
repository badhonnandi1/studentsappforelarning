"""``practice_sessions`` and ``session_items`` reads and writes (01 §4.9)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.prac.internal.models import PracticeSession, SessionItem


async def insert_new(
    session: AsyncSession, row: PracticeSession, items: Sequence[tuple[uuid.UUID, uuid.UUID]]
) -> bool:
    """Insert the session and its items; ``False`` when ``(user, client_session_id)`` exists."""
    values = {c.key: getattr(row, c.key) for c in PracticeSession.__table__.columns
              if getattr(row, c.key, None) is not None}  # fmt: skip
    stmt = (
        insert(PracticeSession)
        .values(values)
        .on_conflict_do_nothing(constraint="uq_practice_sessions_user_client")
        .returning(PracticeSession.id)
    )
    if (await session.execute(stmt)).scalar_one_or_none() is None:
        return False
    session.add_all(
        SessionItem(session_id=row.id, position=i, question_id=q, question_version_id=v)
        for i, (q, v) in enumerate(items, start=1)
    )
    await session.flush()
    return True


async def by_client(
    session: AsyncSession, user_id: uuid.UUID, client_session_id: uuid.UUID
) -> PracticeSession | None:
    stmt = select(PracticeSession).where(
        PracticeSession.user_id == user_id, PracticeSession.client_session_id == client_session_id
    )
    return await session.scalar(stmt)


async def get(
    session: AsyncSession, session_id: uuid.UUID, *, lock: bool = False
) -> PracticeSession | None:
    stmt = select(PracticeSession).where(PracticeSession.id == session_id)
    return await session.scalar(stmt.with_for_update() if lock else stmt)


async def items_of(session: AsyncSession, session_id: uuid.UUID) -> list[tuple[int, uuid.UUID]]:
    """``(position, question_version_id)`` in order."""
    stmt = (
        select(SessionItem.position, SessionItem.question_version_id)
        .where(SessionItem.session_id == session_id)
        .order_by(SessionItem.position)
    )
    return [(p, v) for p, v in (await session.execute(stmt)).all()]


async def item_for(
    session: AsyncSession, session_id: uuid.UUID, version_id: uuid.UUID
) -> SessionItem | None:
    stmt = select(SessionItem).where(SessionItem.session_id == session_id,
                                     SessionItem.question_version_id == version_id)  # fmt: skip
    return await session.scalar(stmt.limit(1))
