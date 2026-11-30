"""R3 and R4 (07 §E): parallel answers across the daily cap award exactly 300 answer XP for the
day, and the daily goal +10 exactly once, starting from no rows at all."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.db import make_sessionmaker
from app.modules import gam
from app.modules.gam.internal.models import DailyActivity, RewardTransaction, UserTotals
from tests.modules.gam.conftest import DAY, NOON, ctx
from tests.support.users import make_user

pytestmark = pytest.mark.concurrency


async def test_parallel_answers_respect_the_cap_and_the_goal(committed_engine: AsyncEngine) -> None:
    sessions = make_sessionmaker(committed_engine)
    async with sessions() as session, session.begin():
        user = (await make_user(session)).id

    async def one() -> int:
        async with sessions() as session, session.begin():
            got = await gam.record_answer_rewards(session, ctx(user=user, at=NOON))
            return got.xp_awarded

    awarded = await asyncio.gather(*(one() for _ in range(70)))  # 70 x 5 = 350 > the 300 cap
    async with sessions() as session:
        goal = await session.scalar(select(func.count()).where(
            RewardTransaction.user_id == user, RewardTransaction.reason_code == "daily_goal"))  # fmt: skip
        day = await session.get(DailyActivity, (user, DAY))
        totals = await session.get(UserTotals, user)
    assert day is not None
    assert totals is not None
    assert (goal, day.xp_from_answers, day.answers_count) == (1, 300, 70)
    assert sum(awarded) == totals.xp_total == day.xp_total == 310
