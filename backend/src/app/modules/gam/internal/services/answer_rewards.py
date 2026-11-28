"""``record_answer_rewards`` (07 §C.6): rules → intents → cap → ledger → daily activity and goal
→ totals and level → streak, inside the caller's (savepoint) transaction.

Call exactly once per new answer: the answer row's unique key makes the normal path single,
and the repair job only runs when this savepoint rolled back. Ledger keys keep every XP row
single whatever happens; the day's ``answers_count`` relies on the once-per-answer call.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import (
    AnswerRewardContext,
    GoalView,
    RewardIntent,
    RewardOutcome,
)
from app.modules.gam.internal.engine.answer_rules import apply_cap, compute_answer_rewards
from app.modules.gam.internal.engine.levels import level_for
from app.modules.gam.internal.engine.rules import RuleSet, rules_for, rules_version
from app.modules.gam.internal.models import UserTotals
from app.modules.gam.internal.repositories import ledger
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services.grants import write
from app.modules.gam.internal.services.settlement import count_day
from app.shared.dhaka_date import dhaka_date


async def repeat_of(session: AsyncSession, ctx: AnswerRewardContext, rules: RuleSet) -> bool:
    """Another answer to the question within the window (either side) earned attempt XP."""
    window = timedelta(hours=rules.limits.repeat_window_hours)
    near = [n.answer_id for n in ctx.nearby
            if n.answer_id != ctx.answer_id and abs(n.effective_at - ctx.effective_at) < window]  # fmt: skip
    keys = {reward_keys.answer_attempted(a) for a in near}
    return bool(await ledger.existing_keys(session, ctx.user_id, keys))


def goal_on(totals: UserTotals, on: date) -> int:
    pending = totals.pending_goal_from is not None and on >= totals.pending_goal_from
    return totals.pending_goal_xp if pending and totals.pending_goal_xp else totals.daily_goal_xp


def promote_goal(totals: UserTotals, today: date) -> None:
    if totals.pending_goal_from is not None and today >= totals.pending_goal_from:
        totals.daily_goal_xp = totals.pending_goal_xp or totals.daily_goal_xp
        totals.pending_goal_xp = totals.pending_goal_from = None


async def record_answer_rewards(session: AsyncSession, ctx: AnswerRewardContext) -> RewardOutcome:
    rules = await rules_for(session, ctx.effective_at)
    intents, flags = compute_answer_rewards(ctx, rules, repeat=await repeat_of(session, ctx, rules))
    on, at = ctx.effective_dhaka_date, ctx.recorded_at
    totals = await repo.totals_for_update(session, ctx.user_id, rules.daily_goal_default)
    day = await repo.day_for_update(session, ctx.user_id, on, goal_on(totals, on), rules.version)
    day_rules = (
        rules
        if day.rule_version == rules.version
        else await rules_version(session, day.rule_version)
    )
    allowed = apply_cap(intents, day.xp_from_answers, day_rules.limits.answer_xp_daily_cap)
    new = await write(session, ctx.user_id, ctx.track_enrolment_id, allowed, on=on,
                      recorded_at=at, rule_version=rules.version)  # fmt: skip
    capped = {i.key for i in allowed if i.capped}
    day.xp_from_answers += sum(r.amount for r in new if r.idempotency_key in capped)
    day.answers_count += 1
    day.xp_total += sum(r.amount for r in new)
    reached = False
    if day.goal_reached_at is None and day.xp_total >= day.goal_xp:
        day.goal_reached_at, reached = at, True
        goal = RewardIntent("daily_goal", rules.xp.daily_goal, reward_keys.daily_goal(on),
                            "daily_goal", None)  # fmt: skip
        new += await write(session, ctx.user_id, ctx.track_enrolment_id, [goal], on=on,
                           recorded_at=at, rule_version=rules.version)  # fmt: skip
        day.xp_total += sum(r.amount for r in new if r.reason_code == "daily_goal")
    gained = sum(r.amount for r in new)
    totals.xp_total += gained
    totals.level = level_for(totals.xp_total)
    promote_goal(totals, dhaka_date(at))
    totals.updated_at = at
    streak = await count_day(session, ctx.user_id, on, day.answers_count, day.exams_submitted,
                             at, rules)  # fmt: skip
    return RewardOutcome(gained, flags, streak,
                         GoalView(on, day.xp_total, day.goal_xp, day.goal_reached_at is not None),
                         goal_reached=reached)  # fmt: skip
