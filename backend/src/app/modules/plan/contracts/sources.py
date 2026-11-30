"""What PLAN reads from other modules through loaders they register at startup (R-03: AUTH and
PRAC import PLAN, so PLAN cannot import them back)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class EnrolmentRef:
    id: uuid.UUID
    track_id: uuid.UUID
    exam_year: int


class EnrolmentLoader(Protocol):
    """A user's active enrolments, oldest first (AUTH)."""

    async def __call__(self, session: AsyncSession, user_id: uuid.UUID) -> list[EnrolmentRef]: ...


class AnswerHours(Protocol):
    """``(user_id, hour)`` per user who answered on or after ``since`` (a Dhaka date): the most
    common Dhaka hour of their answers, in user id order after ``after`` (PRAC)."""

    async def __call__(
        self, session: AsyncSession, since: date, after: uuid.UUID | None, limit: int
    ) -> list[tuple[uuid.UUID, int]]: ...
