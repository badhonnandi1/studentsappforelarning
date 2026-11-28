"""``friend_codes`` and ``friend_links`` (01 §3.13): one code per user, one row per pair."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import FriendCode, FriendLink

Pair = tuple[uuid.UUID, uuid.UUID]


def pair(x: uuid.UUID, y: uuid.UUID) -> Pair:
    """The stored order, ``user_a_id < user_b_id`` (PostgreSQL compares uuids bytewise)."""
    return (x, y) if x.bytes < y.bytes else (y, x)


async def lock_users(session: AsyncSession, *user_ids: uuid.UUID) -> None:
    """Serialise link changes per user, in a fixed order (the 200-friend cap holds)."""
    for u in sorted(user_ids, key=lambda u: u.bytes):
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                              {"k": f"gam.friends:{u}"})  # fmt: skip


async def code_of(session: AsyncSession, user_id: uuid.UUID) -> FriendCode | None:
    return await session.get(FriendCode, user_id, populate_existing=True)


async def owner_of(session: AsyncSession, code: str) -> uuid.UUID | None:
    return await session.scalar(select(FriendCode.user_id).where(FriendCode.code == code))


async def insert_code(session: AsyncSession, user_id: uuid.UUID, code: str, now: datetime) -> bool:
    """False on any conflict: the user already has a code, or the code is taken."""
    stmt = (insert(FriendCode).values(user_id=user_id, code=code, rotated_at=now)
            .on_conflict_do_nothing().returning(FriendCode.user_id))  # fmt: skip
    return (await session.execute(stmt)).scalar_one_or_none() is not None


async def set_code(session: AsyncSession, user_id: uuid.UUID, code: str, now: datetime) -> None:
    await session.execute(update(FriendCode).where(FriendCode.user_id == user_id)
                          .values(code=code, rotated_at=now))  # fmt: skip


async def live(session: AsyncSession, a: uuid.UUID, b: uuid.UUID) -> bool:
    low, high = pair(a, b)
    stmt = select(FriendLink.user_a_id).where(FriendLink.user_a_id == low,
                                              FriendLink.user_b_id == high,
                                              FriendLink.removed_at.is_(None))  # fmt: skip
    return (await session.scalar(stmt)) is not None


async def link(session: AsyncSession, a: uuid.UUID, b: uuid.UUID, now: datetime) -> datetime:
    """Create the pair, or revive a removed one; the link's ``since``."""
    low, high = pair(a, b)
    stmt = (insert(FriendLink).values(user_a_id=low, user_b_id=high, created_at=now)
            .on_conflict_do_update(index_elements=[FriendLink.user_a_id, FriendLink.user_b_id],
                                   set_={"created_at": now, "removed_at": None})
            .returning(FriendLink.created_at))  # fmt: skip
    return (await session.execute(stmt)).scalar_one()


async def unlink(session: AsyncSession, a: uuid.UUID, b: uuid.UUID, now: datetime) -> bool:
    low, high = pair(a, b)
    done = await session.execute(update(FriendLink)
                                 .where(FriendLink.user_a_id == low, FriendLink.user_b_id == high,
                                        FriendLink.removed_at.is_(None))
                                 .values(removed_at=now))  # fmt: skip
    return bool(getattr(done, "rowcount", 0))


async def count(session: AsyncSession, user_id: uuid.UUID) -> int:
    stmt = select(func.count()).select_from(FriendLink).where(
        or_(FriendLink.user_a_id == user_id, FriendLink.user_b_id == user_id),
        FriendLink.removed_at.is_(None))  # fmt: skip
    return int(await session.scalar(stmt) or 0)


async def friends(session: AsyncSession, user_id: uuid.UUID) -> list[tuple[uuid.UUID, datetime]]:
    """Live friends, newest link first: ``(friend_id, since)``."""
    stmt = (select(FriendLink.user_a_id, FriendLink.user_b_id, FriendLink.created_at)
            .where(or_(FriendLink.user_a_id == user_id, FriendLink.user_b_id == user_id),
                   FriendLink.removed_at.is_(None))
            .order_by(FriendLink.created_at.desc()))  # fmt: skip
    return [(b if a == user_id else a, at) for a, b, at in await session.execute(stmt)]
