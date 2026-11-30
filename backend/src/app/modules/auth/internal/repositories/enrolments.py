"""``identity.track_enrolments``: list, create, lock for update, active for a user."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import case, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.internal.models import TrackEnrolment

E = TrackEnrolment


async def for_user(session: AsyncSession, user_id: uuid.UUID) -> Sequence[TrackEnrolment]:
    """Active first, then newest first."""
    stmt = (
        select(E)
        .where(E.user_id == user_id)
        .order_by(case((E.status == "active", 0), else_=1), E.enrolled_at.desc(), E.id.desc())
    )
    return (await session.scalars(stmt)).all()


async def active_for_user(session: AsyncSession, user_id: uuid.UUID) -> Sequence[TrackEnrolment]:
    stmt = select(E).where(E.user_id == user_id, E.status == "active")
    return (await session.scalars(stmt.order_by(E.enrolled_at, E.id))).all()


async def has_active(
    session: AsyncSession, user_id: uuid.UUID, track_id: uuid.UUID, exam_year: int
) -> bool:
    stmt = select(
        exists().where(
            E.user_id == user_id,
            E.track_id == track_id,
            E.exam_year == exam_year,
            E.status == "active",
        )
    )
    return bool(await session.scalar(stmt))


async def lock_owned(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID
) -> TrackEnrolment | None:
    """Another user's enrolment reads as missing (404, not 403)."""
    stmt = (
        select(E)
        .where(E.id == enrolment_id, E.user_id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


def add(session: AsyncSession, row: TrackEnrolment) -> None:
    session.add(row)
