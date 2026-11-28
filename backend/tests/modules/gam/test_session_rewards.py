"""``record_session_completed`` (07 §B.4, §C.6): +10 for a session with at least 5 answers,
outside the answer cap (clock case 15), counted toward the daily goal, and single on a rerun."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import gam
from app.modules.gam.internal.models import DailyActivity, RewardTransaction
from tests.modules.gam.conftest import DAY, NOON, Learner, reward

pytestmark = [pytest.mark.db]


def done(learner: Learner, answers: int, session_id: object = None) -> gam.SessionRewardContext:
    return gam.SessionRewardContext(learner.user, learner.enrolment,
                                    session_id or uuid7(), answers, NOON)  # type: ignore[arg-type]  # fmt: skip


async def _complete(session: AsyncSession, ctx: gam.SessionRewardContext) -> gam.SessionReward:
    async with session.begin():
        return await gam.record_session_completed(session, ctx)


async def _day(session: AsyncSession, learner: Learner) -> DailyActivity:
    async with session.begin():
        row = await session.get(DailyActivity, (learner.user, DAY), populate_existing=True)
    assert row is not None
    return row


async def test_cap_reached_then_session_xp_still_awarded(
    session: AsyncSession, learner: Learner
) -> None:
    outcomes = await reward(session, *(learner.answer() for _ in range(61)))
    assert (sum(o.xp_awarded for o in outcomes), outcomes[-1].xp_awarded) == (310, 0)
    got = await _complete(session, done(learner, 61))
    day = await _day(session, learner)
    assert (got.xp_awarded, day.xp_from_answers, day.xp_total) == (10, 300, 320)
    assert (got.goal.xp, got.goal.reached, got.streak.today_counted) == (320, True, True)


async def test_the_session_reward_can_reach_the_goal(
    session: AsyncSession, learner: Learner
) -> None:
    await reward(session, *(learner.answer() for _ in range(8)))  # 40 XP
    got = await _complete(session, done(learner, 8))
    assert (got.xp_awarded, got.goal.xp, got.goal.reached) == (20, 60, True)


async def test_short_sessions_earn_nothing_and_a_rerun_is_single(
    session: AsyncSession, learner: Learner
) -> None:
    short = await _complete(session, done(learner, 4))
    assert (short.xp_awarded, short.goal.xp, short.streak.length) == (0, 0, 0)
    sid = uuid7()
    assert (await _complete(session, done(learner, 5, sid))).xp_awarded == 10
    assert (await _complete(session, done(learner, 5, sid))).xp_awarded == 0
    async with session.begin():
        rows = (await session.scalars(select(RewardTransaction.idempotency_key).where(
            RewardTransaction.user_id == learner.user))).all()  # fmt: skip
        xp = await gam.session_xp(session, learner.user, sid, [])
    assert (rows, xp, (await _day(session, learner)).xp_total) == (
        [gam.reward_keys.session_completed(sid)], 10, 10)  # fmt: skip


async def test_answers_xp_maps_each_answer(session: AsyncSession, learner: Learner) -> None:
    right, wrong = learner.answer(), learner.answer(is_correct=False)
    await reward(session, right, wrong)
    async with session.begin():
        got = await gam.answers_xp(
            session, learner.user, [right.answer_id, wrong.answer_id, uuid7()]
        )
    assert got == {right.answer_id: 5, wrong.answer_id: 2}
