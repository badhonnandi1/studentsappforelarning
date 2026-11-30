"""``mistake_entries`` (01 §3.9): the notebook projection, one row per (user, question)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.prac.internal.models import MistakeEntry


async def lock_pair(session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID) -> None:
    """Serialise recomputes of one (user, question) even before its row exists (R2): a correct
    answer creates no row, so a row lock alone would let it race a concurrent wrong one."""
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                          {"k": f"prac.notebook:{user_id}:{question_id}"})  # fmt: skip


async def get(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID
) -> MistakeEntry | None:
    stmt = select(MistakeEntry).where(MistakeEntry.user_id == user_id,
                                      MistakeEntry.question_id == question_id)  # fmt: skip
    return await session.scalar(stmt.with_for_update().execution_options(populate_existing=True))


async def upsert(session: AsyncSession, values: dict[str, Any]) -> None:
    stmt = insert(MistakeEntry).values(values)
    keep = {k: stmt.excluded[k] for k in values if k not in ("user_id", "question_id")}
    await session.execute(stmt.on_conflict_do_update(index_elements=["user_id", "question_id"],
                                                     set_=keep))  # fmt: skip


async def list_open(
    session: AsyncSession, user_id: uuid.UUID, subject_node_id: uuid.UUID | None, limit: int
) -> Sequence[MistakeEntry]:
    """Oldest first: the entries that have waited longest for review."""
    stmt = select(MistakeEntry).where(MistakeEntry.user_id == user_id,
                                      MistakeEntry.status == "open")  # fmt: skip
    if subject_node_id is not None:
        stmt = stmt.where(MistakeEntry.subject_node_id == subject_node_id)
    return (await session.scalars(stmt.order_by(MistakeEntry.last_answer_at).limit(limit))).all()


async def for_user(session: AsyncSession, user_id: uuid.UUID) -> Sequence[MistakeEntry]:
    return (
        await session.scalars(select(MistakeEntry).where(MistakeEntry.user_id == user_id))
    ).all()


async def open_counts(session: AsyncSession, user_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """Open entries per subject node."""
    m = MistakeEntry
    rows = await session.execute(select(m.subject_node_id, func.count()).where(
        m.user_id == user_id, m.status == "open").group_by(m.subject_node_id))  # fmt: skip
    return {subject: count for subject, count in rows}  # noqa: C416


async def page_open(
    session: AsyncSession, user_id: uuid.UUID, subject_node_id: uuid.UUID | None,
    after: tuple[datetime, uuid.UUID] | None, limit: int,
) -> Sequence[MistakeEntry]:  # fmt: skip
    """``GET /v1/practice/mistakes``: oldest first, keyset on ``(last_answer_at, question_id)``."""
    m = MistakeEntry
    stmt = select(m).where(m.user_id == user_id, m.status == "open")
    if subject_node_id is not None:
        stmt = stmt.where(m.subject_node_id == subject_node_id)
    if after is not None:
        stmt = stmt.where(tuple_(m.last_answer_at, m.question_id) > after)
    return (await session.scalars(stmt.order_by(m.last_answer_at, m.question_id)
                                  .limit(limit))).all()  # fmt: skip
