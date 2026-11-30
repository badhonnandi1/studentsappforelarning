"""``board_flags``, ``friend_links`` and ``leaderboard_snapshots`` for the boards."""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime
from typing import Any

from sqlalchemy import select, union_all
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import BoardFlag, FriendLink, LeaderboardSnapshot


async def hidden(
    session: AsyncSession, user_ids: Collection[uuid.UUID] | None = None
) -> set[uuid.UUID]:
    """Users hidden from boards pending review (all of them when ``user_ids`` is None)."""
    stmt = select(BoardFlag.user_id).where(BoardFlag.hidden_from_boards.is_(True))
    if user_ids is not None:
        if not user_ids:
            return set()
        stmt = stmt.where(BoardFlag.user_id.in_(set(user_ids)))
    return set((await session.scalars(stmt)).all())


async def friend_ids(session: AsyncSession, user_id: uuid.UUID) -> set[uuid.UUID]:
    live = FriendLink.removed_at.is_(None)
    stmt = union_all(
        select(FriendLink.user_b_id).where(FriendLink.user_a_id == user_id, live),
        select(FriendLink.user_a_id).where(FriendLink.user_b_id == user_id, live),
    )
    return set((await session.scalars(stmt)).all())


async def snapshot(
    session: AsyncSession, board: str, period_key: str
) -> list[dict[str, Any]] | None:
    row = await session.get(LeaderboardSnapshot, (board, period_key))
    return None if row is None else list(row.entries)


async def save_snapshot(
    session: AsyncSession, board: str, period_key: str, closed_at: datetime,
    entries: list[dict[str, Any]],
) -> bool:  # fmt: skip
    """Write once: a closed board never changes (C12). False when it already exists."""
    stmt = (insert(LeaderboardSnapshot)
            .values(board_key=board, period_key=period_key, closed_at=closed_at, entries=entries)
            .on_conflict_do_nothing().returning(LeaderboardSnapshot.board_key))  # fmt: skip
    return (await session.execute(stmt)).scalar_one_or_none() is not None
