"""``rewards.board_flags`` (01 §3.13): one row per flagged learner."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import BoardFlag


async def get(session: AsyncSession, user_id: uuid.UUID, *, lock: bool = False) -> BoardFlag | None:
    stmt = select(BoardFlag).where(BoardFlag.user_id == user_id).execution_options(
        populate_existing=True)  # fmt: skip
    return await session.scalar(stmt.with_for_update() if lock else stmt)


async def locked(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> BoardFlag:
    """The row, created when missing, locked for this transaction."""
    await session.execute(insert(BoardFlag).values(user_id=user_id, updated_at=now)
                          .on_conflict_do_nothing())  # fmt: skip
    row = await get(session, user_id, lock=True)
    if row is None:
        raise RuntimeError("the board flag row is missing")
    return row


async def page(
    session: AsyncSession, *, hidden: bool | None, after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[BoardFlag]:  # fmt: skip
    """Most recently flagged first, keyset on ``(last_flag_at, user_id)``."""
    stmt = select(BoardFlag).where(BoardFlag.last_flag_at.is_not(None))
    if hidden is not None:
        stmt = stmt.where(BoardFlag.hidden_from_boards.is_(hidden))
    if after is not None:
        stmt = stmt.where(tuple_(BoardFlag.last_flag_at, BoardFlag.user_id) < tuple_(*after))
    stmt = stmt.order_by(BoardFlag.last_flag_at.desc(), BoardFlag.user_id.desc()).limit(limit)
    return list((await session.scalars(stmt)).all())
