"""Bookmark folders, bookmarks and notes (01 §3.9): every query is scoped by ``user_id``."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime

from sqlalchemy import delete, exists, func, or_, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.prac.internal.models import (
    AttemptAnswer,
    Bookmark,
    BookmarkFolder,
    PracticeSession,
    QuestionNote,
    SessionItem,
)


async def seen(session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID) -> bool:
    """Whether the question was served to or answered by the user."""
    served = exists().where(SessionItem.question_id == question_id,
                            SessionItem.session_id == PracticeSession.id,
                            PracticeSession.user_id == user_id)  # fmt: skip
    answered = exists().where(AttemptAnswer.user_id == user_id,
                              AttemptAnswer.question_id == question_id)  # fmt: skip
    return bool(await session.scalar(select(or_(served, answered))))


async def lock_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Serialises one user's folder writes (the 50 limit, unique names)."""
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                          {"k": f"prac.folders:{user_id}"})  # fmt: skip


async def folders(session: AsyncSession, user_id: uuid.UUID) -> Sequence[BookmarkFolder]:
    f = BookmarkFolder
    stmt = select(f).where(f.user_id == user_id).order_by(f.sort, f.name)
    return (await session.scalars(stmt)).all()


async def folder(
    session: AsyncSession, user_id: uuid.UUID, folder_id: uuid.UUID, *, lock: bool = False
) -> BookmarkFolder | None:
    stmt = select(BookmarkFolder).where(BookmarkFolder.id == folder_id,
                                        BookmarkFolder.user_id == user_id)  # fmt: skip
    return await session.scalar(stmt.with_for_update() if lock else stmt)


async def folder_count(session: AsyncSession, user_id: uuid.UUID) -> int:
    stmt = select(func.count()).select_from(BookmarkFolder).where(BookmarkFolder.user_id == user_id)
    return int(await session.scalar(stmt) or 0)


async def name_taken(
    session: AsyncSession, user_id: uuid.UUID, name: str, but: uuid.UUID | None = None
) -> bool:
    f = BookmarkFolder
    stmt = select(f.id).where(f.user_id == user_id, f.name == name)
    if but is not None:
        stmt = stmt.where(f.id != but)
    return await session.scalar(stmt.limit(1)) is not None


async def add_bookmark(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID,
    folder_id: uuid.UUID | None, now: datetime,
) -> Bookmark:  # fmt: skip
    """Idempotent: a bookmark already in that folder (or unfiled) is returned as it is."""
    await session.execute(insert(Bookmark).values(user_id=user_id, question_id=question_id,
                                                  folder_id=folder_id, created_at=now)
                          .on_conflict_do_nothing())  # fmt: skip
    b = Bookmark
    folder_match = b.folder_id.is_(None) if folder_id is None else b.folder_id == folder_id
    stmt = select(b).where(b.user_id == user_id, b.question_id == question_id, folder_match)
    return (await session.execute(stmt)).scalar_one()


async def drop_bookmark(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID, folder_id: uuid.UUID | None
) -> None:
    b = Bookmark
    folder_match = b.folder_id.is_(None) if folder_id is None else b.folder_id == folder_id
    await session.execute(delete(b).where(b.user_id == user_id, b.question_id == question_id,
                                          folder_match))  # fmt: skip


async def bookmarks(
    session: AsyncSession, user_id: uuid.UUID, folder_id: uuid.UUID | None,
    after: tuple[datetime, uuid.UUID] | None, limit: int,
) -> Sequence[Bookmark]:  # fmt: skip
    """Newest first; every folder and the unfiled bucket when ``folder_id`` is None."""
    b = Bookmark
    stmt = select(b).where(b.user_id == user_id)
    if folder_id is not None:
        stmt = stmt.where(b.folder_id == folder_id)
    if after is not None:
        stmt = stmt.where(tuple_(b.created_at, b.id) < after)
    return (await session.scalars(stmt.order_by(b.created_at.desc(), b.id.desc())
                                  .limit(limit))).all()  # fmt: skip


async def save_note(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID, body: str, now: datetime
) -> QuestionNote:
    stmt = insert(QuestionNote).values(user_id=user_id, question_id=question_id, body=body,
                                       updated_at=now)  # fmt: skip
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["user_id", "question_id"], set_={"body": body, "updated_at": now}))  # fmt: skip
    n = QuestionNote
    saved = select(n).where(n.user_id == user_id, n.question_id == question_id)
    return (await session.execute(saved.execution_options(populate_existing=True))).scalar_one()


async def drop_note(session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID) -> None:
    await session.execute(delete(QuestionNote).where(QuestionNote.user_id == user_id,
                                                     QuestionNote.question_id == question_id))  # fmt: skip


async def notes_of(
    session: AsyncSession, user_id: uuid.UUID, question_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, str]:
    """One batched PK read for a session payload."""
    if not question_ids:
        return {}
    n = QuestionNote
    rows = await session.execute(select(n.question_id, n.body).where(
        n.user_id == user_id, n.question_id.in_(question_ids)))  # fmt: skip
    return dict(rows.all())
