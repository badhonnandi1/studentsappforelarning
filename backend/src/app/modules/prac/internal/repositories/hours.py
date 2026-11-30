"""The answer-hours provider PLAN's nightly study-hour job reads (registered at startup)."""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Integer, cast, extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.prac.internal.models import AttemptAnswer

DHAKA_HOUR = cast(extract("hour", func.timezone("Asia/Dhaka", AttemptAnswer.effective_at)), Integer)


async def study_hours(
    session: AsyncSession, since: date, after: uuid.UUID | None, limit: int
) -> list[tuple[uuid.UUID, int]]:
    """The mode of the Dhaka answer hour per user since ``since`` (ties: the earlier hour),
    in user id order; served by ``ix_attempt_answers_user_day``."""
    a = AttemptAnswer
    stmt = (select(a.user_id, func.mode().within_group(DHAKA_HOUR))
            .where(a.effective_dhaka_date >= since).group_by(a.user_id)
            .order_by(a.user_id).limit(limit))  # fmt: skip
    if after is not None:
        stmt = stmt.where(a.user_id > after)
    return [(u, int(h)) for u, h in (await session.execute(stmt)).all()]
