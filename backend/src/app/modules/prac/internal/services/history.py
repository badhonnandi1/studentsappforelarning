"""The learner's history as composers see it: last attempt per question, open mistakes."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.prac.internal.repositories import attempts, mistakes
from app.shared.dhaka_date import dhaka_date


async def last_attempts(
    session: AsyncSession, user_id: uuid.UUID, question_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    return await attempts.last_attempts(session, user_id, question_ids)


async def open_mistakes(
    session: AsyncSession, user_id: uuid.UUID, subject_node_id: uuid.UUID | None, limit: int
) -> list[uuid.UUID]:
    """Question ids of open notebook entries, oldest first."""
    rows = await mistakes.list_open(session, user_id, subject_node_id, limit)
    return [r.question_id for r in rows]


async def answers_between(
    session: AsyncSession, user_id: uuid.UUID, start: datetime, end: datetime
) -> int:
    """The QUESTIONS quota recount after a Redis loss: answers whose effective Dhaka date falls
    in the half-open period ``[start, end)``."""
    last = dhaka_date(end - timedelta(microseconds=1))
    return await attempts.count_days(session, user_id, dhaka_date(start), last)
