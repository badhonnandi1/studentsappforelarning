"""``reward_transactions``: insert-if-new by key, key lookups, sums and the history page."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import RewardTransaction

T = RewardTransaction


async def insert_new(session: AsyncSession, rows: Sequence[dict[str, Any]]) -> list[T]:
    """Insert each row unless its ``(user_id, idempotency_key)`` exists; return the new ones."""
    if not rows:
        return []
    stmt = (insert(T).values(list(rows))
            .on_conflict_do_nothing(index_elements=[T.user_id, T.idempotency_key])
            .returning(T))  # fmt: skip
    return list((await session.scalars(stmt)).all())


async def existing_keys(
    session: AsyncSession, user_id: uuid.UUID, keys: Collection[str]
) -> set[str]:
    if not keys:
        return set()
    found = await session.scalars(select(T.idempotency_key)
                                  .where(T.user_id == user_id, T.idempotency_key.in_(keys)))  # fmt: skip
    return set(found)


async def sum_amount(session: AsyncSession, user_id: uuid.UUID, kind: str) -> int:
    total = await session.scalar(select(func.coalesce(func.sum(T.amount), 0))
                                 .where(T.user_id == user_id, T.kind == kind))  # fmt: skip
    return int(total or 0)


async def page(
    session: AsyncSession, user_id: uuid.UUID, *, kind: str | None,
    before: tuple[datetime, uuid.UUID] | None, limit: int,
) -> list[T]:  # fmt: skip
    """Newest first by ``(recorded_at, id)``; ``before`` is the keyset cursor."""
    stmt = select(T).where(T.user_id == user_id)
    if kind is not None:
        stmt = stmt.where(T.kind == kind)
    if before is not None:
        stmt = stmt.where(tuple_(T.recorded_at, T.id) < before)
    stmt = stmt.order_by(T.recorded_at.desc(), T.id.desc()).limit(limit)
    return list((await session.scalars(stmt)).all())


async def sum_keys(session: AsyncSession, user_id: uuid.UUID, keys: Collection[str]) -> int:
    if not keys:
        return 0
    total = await session.scalar(select(func.coalesce(func.sum(T.amount), 0))
                                 .where(T.user_id == user_id, T.idempotency_key.in_(keys)))  # fmt: skip
    return int(total or 0)


async def amounts(
    session: AsyncSession, user_id: uuid.UUID, keys: Collection[str]
) -> list[tuple[str, int]]:
    if not keys:
        return []
    rows = await session.execute(select(T.idempotency_key, T.amount)
                                 .where(T.user_id == user_id, T.idempotency_key.in_(keys)))  # fmt: skip
    return [(key, amount) for key, amount in rows]
