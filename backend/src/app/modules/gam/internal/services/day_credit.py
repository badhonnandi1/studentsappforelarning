"""Credit new ledger rows to the day and the totals (07 §C.6), shared by every XP path inside a
GAM transaction: the day's XP, the daily goal (+10 once, the first time the day reaches it),
then ``xp_total``, the level and the promoted goal.

Only rows the ledger accepted are counted, so a retried call credits nothing twice.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import GoalView, RewardIntent
from app.modules.gam.internal.engine.levels import level_for
from app.modules.gam.internal.engine.rules import RuleSet
from app.modules.gam.internal.models import DailyActivity, RewardTransaction, UserTotals
from app.modules.gam.internal.services.grants import write
from app.shared.dhaka_date import dhaka_date


def goal_on(totals: UserTotals, on: date) -> int:
    pending = totals.pending_goal_from is not None and on >= totals.pending_goal_from
    return totals.pending_goal_xp if pending and totals.pending_goal_xp else totals.daily_goal_xp


def promote_goal(totals: UserTotals, today: date) -> None:
    if totals.pending_goal_from is not None and today >= totals.pending_goal_from:
        totals.daily_goal_xp = totals.pending_goal_xp or totals.daily_goal_xp
        totals.pending_goal_xp = totals.pending_goal_from = None


async def credit(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID | None,
    day: DailyActivity, totals: UserTotals, new: Sequence[RewardTransaction], *, on: date,
    at: datetime, rules: RuleSet,
) -> tuple[list[RewardTransaction], bool]:  # fmt: skip
    """``(every new row including a goal row, whether the goal was reached now)``."""
    rows = list(new)
    day.xp_total += sum(r.amount for r in rows)
    reached = False
    if day.goal_reached_at is None and day.xp_total >= day.goal_xp:
        day.goal_reached_at, reached = at, True
        goal = RewardIntent("daily_goal", rules.xp.daily_goal, reward_keys.daily_goal(on),
                            "daily_goal", None)  # fmt: skip
        extra = await write(session, user_id, enrolment_id, [goal], on=on, recorded_at=at,
                            rule_version=rules.version)  # fmt: skip
        day.xp_total += sum(r.amount for r in extra)
        rows += extra
    totals.xp_total += sum(r.amount for r in rows)
    totals.level = level_for(totals.xp_total)
    promote_goal(totals, dhaka_date(at))
    totals.updated_at = at
    return rows, reached


def goal_view(day: DailyActivity, on: date) -> GoalView:
    return GoalView(on, day.xp_total, day.goal_xp, day.goal_reached_at is not None)
