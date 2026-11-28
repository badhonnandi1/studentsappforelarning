"""Derived state rows, each locked before it changes (07 §C.6.2–§C.6.4).

Lock order in one transaction: ``user_totals`` → ``daily_activity`` → ``streak_state``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.internal.models import DailyActivity, StreakDay, StreakState, UserTotals


async def totals_for_update(
    session: AsyncSession, user_id: uuid.UUID, default_goal: int
) -> UserTotals:
    await session.execute(insert(UserTotals).values(user_id=user_id, daily_goal_xp=default_goal)
                          .on_conflict_do_nothing(index_elements=[UserTotals.user_id]))  # fmt: skip
    row = await session.scalar(select(UserTotals).where(UserTotals.user_id == user_id)
                               .with_for_update().execution_options(populate_existing=True))  # fmt: skip
    if row is None:
        raise RuntimeError("user_totals row vanished")
    return row


async def totals(session: AsyncSession, user_id: uuid.UUID) -> UserTotals | None:
    return await session.get(UserTotals, user_id, populate_existing=True)


async def day_for_update(
    session: AsyncSession, user_id: uuid.UUID, day: date, goal_xp: int, rule_version: int
) -> DailyActivity:
    """Insert-if-missing then ``SELECT … FOR UPDATE`` (R-19: no RETURNING of old values)."""
    await session.execute(insert(DailyActivity).values(user_id=user_id, dhaka_date=day,
                                                       goal_xp=goal_xp, rule_version=rule_version)
                          .on_conflict_do_nothing())  # fmt: skip
    row = await session.scalar(select(DailyActivity)
                               .where(DailyActivity.user_id == user_id, DailyActivity.dhaka_date == day)
                               .with_for_update().execution_options(populate_existing=True))  # fmt: skip
    if row is None:
        raise RuntimeError("daily_activity row vanished")
    return row


async def day(session: AsyncSession, user_id: uuid.UUID, on: date) -> DailyActivity | None:
    return await session.get(DailyActivity, (user_id, on), populate_existing=True)


async def streak_for_update(
    session: AsyncSession, user_id: uuid.UUID, first_day: date | None = None
) -> StreakState | None:
    """Lock the user's streak row; with ``first_day``, create it first (settled through the
    day before) when the user has none."""
    if first_day is not None:
        await session.execute(insert(StreakState)
                              .values(user_id=user_id, last_settled_date=first_day - timedelta(days=1))
                              .on_conflict_do_nothing())  # fmt: skip
    return await session.scalar(select(StreakState).where(StreakState.user_id == user_id)
                                .with_for_update().execution_options(populate_existing=True))  # fmt: skip


async def streak(session: AsyncSession, user_id: uuid.UUID) -> StreakState | None:
    return await session.get(StreakState, user_id, populate_existing=True)


async def counted_days(session: AsyncSession, user_id: uuid.UUID, after: date) -> set[date]:
    found = await session.scalars(select(StreakDay.dhaka_date).where(
        StreakDay.user_id == user_id, StreakDay.dhaka_date > after, StreakDay.status == "counted"))  # fmt: skip
    return set(found)


async def mark_counted(session: AsyncSession, user_id: uuid.UUID, on: date) -> bool:
    stmt = (insert(StreakDay).values(user_id=user_id, dhaka_date=on, status="counted")
            .on_conflict_do_nothing().returning(StreakDay.dhaka_date))  # fmt: skip
    return (await session.scalar(stmt)) is not None


async def record_settled(
    session: AsyncSession, user_id: uuid.UUID, days: Iterable[tuple[date, str]], now: datetime
) -> None:
    """Counted days get ``settled_at``; frozen and missed days get their row."""
    for on, status in days:
        if status == "counted":
            await session.execute(update(StreakDay)
                                  .where(StreakDay.user_id == user_id, StreakDay.dhaka_date == on)
                                  .values(settled_at=now))  # fmt: skip
        else:
            await session.execute(insert(StreakDay)
                                  .values(user_id=user_id, dhaka_date=on, status=status, settled_at=now)
                                  .on_conflict_do_nothing())  # fmt: skip


async def to_settle(
    session: AsyncSession, before: date, after: uuid.UUID | None, limit: int
) -> list[uuid.UUID]:
    """Users the 06:00 job settles: not settled through ``before - 1`` and with a run or a
    counted unsettled day (served by ``ix_streak_state_to_settle``)."""
    s = StreakState
    stmt = select(s.user_id).where(
        s.last_settled_date < before - timedelta(days=1),
        (s.current_length > 0) | (s.last_counted_date > s.last_settled_date),
    )
    if after is not None:
        stmt = stmt.where(s.user_id > after)
    return list((await session.scalars(stmt.order_by(s.user_id).limit(limit))).all())  # fmt: skip


async def at_risk(
    session: AsyncSession, user_ids: Sequence[uuid.UUID], day: date
) -> dict[uuid.UUID, int]:
    """Of ``user_ids``, those with a running streak and nothing counted on ``day``: their
    current length."""
    s = StreakState
    rows = await session.execute(select(s.user_id, s.current_length).where(
        s.user_id.in_(user_ids), s.current_length > 0,
        s.last_counted_date.is_(None) | (s.last_counted_date < day)))  # fmt: skip
    return dict(rows.all())
