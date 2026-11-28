"""``record_answer_rewards`` against Postgres (07 §C.6.2, §C.6.3): the ledger, the 24 h repeat
rule, the daily cap, the daily goal, totals and levels, and the outbox."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import gam
from app.modules.gam.internal.engine.answer_rules import compute_answer_rewards
from app.modules.gam.internal.engine.rules import rules_for
from app.modules.gam.internal.models import DailyActivity, RewardRule, RewardTransaction, UserTotals
from app.modules.gam.internal.services.grants import write
from app.modules.nfr.internal.models import OutboxEvent
from tests.modules.gam.conftest import NOON, RULES_V1, Learner, reward

pytestmark = [pytest.mark.db]


async def _ledger(session: AsyncSession, learner: Learner) -> list[tuple[str, int]]:
    async with session.begin():
        rows = (await session.scalars(select(RewardTransaction)
                .where(RewardTransaction.user_id == learner.user)
                .order_by(RewardTransaction.recorded_at, RewardTransaction.reason_code))).all()  # fmt: skip
    return [(r.reason_code, r.amount) for r in rows]


async def test_seeded_rules_are_v1(session: AsyncSession) -> None:
    async with session.begin():
        row = await session.get(RewardRule, 1)
    assert row is not None
    assert row.rules == RULES_V1


async def test_correct_answer_writes_two_rows_and_an_event_each(
    session: AsyncSession, learner: Learner
) -> None:
    [out] = await reward(session, learner.answer())
    assert (out.xp_awarded, out.flags, out.goal_reached) == (5, frozenset(), False)
    assert (out.goal.xp, out.goal.goal_xp) == (5, 50)
    assert sorted(await _ledger(session, learner)) == [
        ("answer_attempted", 2),
        ("answer_correct", 3),
    ]
    async with session.begin():
        events = await session.scalar(select(func.count()).select_from(OutboxEvent)
                                      .where(OutboxEvent.event_type == "reward.granted",
                                             OutboxEvent.user_id == learner.user))  # fmt: skip
    assert events == 2


async def test_repeat_window_is_24_hours(session: AsyncSession, learner: Learner) -> None:
    first = learner.answer(is_correct=False)
    near = gam.NearbyAnswer(first.answer_id, first.effective_at)
    again = learner.answer(NOON + timedelta(hours=23, minutes=59), question_id=first.question_id,
                           nearby=(near,))  # fmt: skip
    late = learner.answer(NOON + timedelta(hours=24, minutes=1), question_id=first.question_id,
                          nearby=(near, gam.NearbyAnswer(again.answer_id, again.effective_at)))  # fmt: skip
    outs = await reward(session, first, again, late)
    assert [o.xp_awarded for o in outs] == [2, 0, 5]
    assert outs[1].flags == frozenset({"repeat_suppressed"})


async def test_cap_then_goal_and_level(session: AsyncSession, learner: Learner) -> None:
    outs = await reward(session, *[learner.answer() for _ in range(61)])
    # 60 answers x 5 = 300 reaches the cap; the 10th answer reached the goal of 50 (+10)
    assert [o.xp_awarded for o in outs[8:11]] == [5, 15, 5]
    assert outs[9].goal_reached
    assert outs[-1].xp_awarded == 0
    async with session.begin():
        day = (await session.scalars(select(DailyActivity)
               .where(DailyActivity.user_id == learner.user))).one()  # fmt: skip
        totals = await session.get(UserTotals, learner.user)
    assert (day.answers_count, day.xp_from_answers, day.xp_total) == (61, 300, 310)
    assert totals is not None
    assert (totals.xp_total, totals.level) == (310, 3)


async def test_ledger_keys_make_a_rerun_award_nothing(
    session: AsyncSession, learner: Learner
) -> None:
    answer = learner.answer(notebook_transition="cleared")
    await reward(session, answer)
    async with session.begin():
        intents, _ = compute_answer_rewards(answer, await rules_for(session, NOON), repeat=False)
        assert await write(session, learner.user, learner.enrolment, intents, on=answer.effective_dhaka_date,
                           recorded_at=NOON, rule_version=1) == []  # fmt: skip
    assert len(await _ledger(session, learner)) == 3
