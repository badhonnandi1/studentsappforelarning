"""``notify.notifications``: insert, the inbox page, unread count, mark read."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import func, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.modules.plan.internal.models import Notification as Notice


def _live(user_id: uuid.UUID, now: datetime) -> list[ColumnElement[bool]]:
    return [Notice.user_id == user_id, or_(Notice.expires_at.is_(None), Notice.expires_at > now)]


async def lock(
    session: AsyncSession, notification_id: uuid.UUID, created_on: date
) -> Notice | None:
    stmt = (select(Notice).where(Notice.id == notification_id, Notice.created_on == created_on)
            .with_for_update().execution_options(populate_existing=True))  # fmt: skip
    return await session.scalar(stmt)


async def page(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, *, unread_only: bool,
    after: tuple[datetime, uuid.UUID] | None, limit: int,
) -> list[Notice]:  # fmt: skip
    stmt = select(Notice).where(*_live(user_id, now))
    if unread_only:
        stmt = stmt.where(Notice.read_at.is_(None))
    if after is not None:
        stmt = stmt.where(tuple_(Notice.created_at, Notice.id) < tuple_(*after))
    stmt = stmt.order_by(Notice.created_at.desc(), Notice.id.desc()).limit(limit)
    return list((await session.scalars(stmt)).all())


async def unread_count(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    stmt = (
        select(func.count())
        .select_from(Notice)
        .where(*_live(user_id, now), Notice.read_at.is_(None))
    )
    return int(await session.scalar(stmt) or 0)


async def mark_read(
    session: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID] | None, now: datetime
) -> int:
    """``ids`` None marks every unread notice. Another user's ids match nothing."""
    stmt = (
        update(Notice)
        .where(Notice.user_id == user_id, Notice.read_at.is_(None))
        .values(read_at=now)
    )
    if ids is not None:
        stmt = stmt.where(Notice.id.in_(ids))
    result = await session.execute(stmt.execution_options(synchronize_session=False))
    return int(getattr(result, "rowcount", 0) or 0)
