"""What a replayed answer shows (07 §C.4 step 1): the attempt and correct XP that answer earned,
read back by its ledger keys (unique index lookups), with today's streak and the answer day's
goal. The +5 for a cleared mistake is keyed by question, so a replay cannot tell which answer
earned it and leaves it out."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import GoalView, RewardOutcome
from app.modules.gam.internal.engine.rules import rules_for
from app.modules.gam.internal.models import RewardTransaction
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services.summary import get_streak


async def answer_outcome(
    session: AsyncSession, user_id: uuid.UUID, answer_id: uuid.UUID, on: date, now: datetime
) -> RewardOutcome:
    t = RewardTransaction
    keys = [reward_keys.answer_attempted(answer_id), reward_keys.answer_correct(answer_id)]
    xp = await session.scalar(select(func.coalesce(func.sum(t.amount), 0)).where(
        t.user_id == user_id, t.idempotency_key.in_(keys)))  # fmt: skip
    day = await repo.day(session, user_id, on)
    if day is None:
        default = (await rules_for(session, now)).daily_goal_default
        goal = GoalView(on, 0, default, reached=False)
    else:
        goal = GoalView(on, day.xp_total, day.goal_xp, day.goal_reached_at is not None)
    return RewardOutcome(int(xp or 0), frozenset(), await get_streak(session, user_id, now),
                         goal, goal_reached=False)  # fmt: skip
