"""``reward_transactions``: insert-if-new by key, key lookups, sums and the history page."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import TableClause, column, func, select, table, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import RewardTransaction

T = RewardTransaction


def _partition(n: int) -> TableClause:
    """One hash partition of the ledger, for the per-partition rebuild scan."""
    cols = ("user_id", "id", "track_enrolment_id", "amount", "recorded_at", "kind")
    return table(f"reward_transactions_p{n:02d}", *(column(c) for c in cols), schema="rewards")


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


async def xp_page(
    session: AsyncSession, partition: int, starts: datetime | None, ends: datetime | None,
    after: tuple[datetime, uuid.UUID] | None, limit: int,
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID | None, int, datetime]]:  # fmt: skip
    """One hash partition's XP rows in ``(recorded_at, id)`` order: ``(user, id, enrolment,
    amount, recorded_at)``. The board rebuild streams these page by page."""
    c = _partition(partition).c
    stmt = select(c.user_id, c.id, c.track_enrolment_id, c.amount, c.recorded_at).where(
        c.kind == "xp"
    )
    if starts is not None:
        stmt = stmt.where(c.recorded_at >= starts)
    if ends is not None:
        stmt = stmt.where(c.recorded_at < ends)
    if after is not None:
        stmt = stmt.where(tuple_(c.recorded_at, c.id) > tuple_(*after))
    rows = await session.execute(stmt.order_by(c.recorded_at, c.id).limit(limit))
    return [(u, i, e, a, r) for u, i, e, a, r in rows]


async def has_xp_before(
    session: AsyncSession, user_ids: Collection[uuid.UUID], before: datetime
) -> bool:
    stmt = select(T.id).where(T.user_id.in_(set(user_ids)), T.kind == "xp", T.recorded_at < before)
    return (await session.scalar(stmt.limit(1))) is not None


async def xp_rows_of(
    session: AsyncSession, user_id: uuid.UUID, starts: datetime | None, ends: datetime | None
) -> list[tuple[uuid.UUID, uuid.UUID, uuid.UUID | None, int, datetime]]:
    """One user's XP rows in a period (one partition): ``xp_page``'s shape."""
    stmt = select(T.user_id, T.id, T.track_enrolment_id, T.amount, T.recorded_at).where(
        T.user_id == user_id, T.kind == "xp")  # fmt: skip
    if starts is not None:
        stmt = stmt.where(T.recorded_at >= starts)
    if ends is not None:
        stmt = stmt.where(T.recorded_at < ends)
    rows = await session.execute(stmt.order_by(T.recorded_at, T.id))
    return [(u, i, e, a, r) for u, i, e, a, r in rows]
