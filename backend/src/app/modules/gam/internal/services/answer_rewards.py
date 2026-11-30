"""``record_answer_rewards`` (07 §C.6): rules → intents → cap → ledger → daily activity and goal
→ totals and level → streak, inside the caller's (savepoint) transaction.

Call exactly once per new answer: the answer row's unique key makes the normal path single,
and the repair job only runs when this savepoint rolled back. Ledger keys keep every XP row
single whatever happens; the day's ``answers_count`` relies on the once-per-answer call.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import AnswerRewardContext, RewardOutcome
from app.modules.gam.internal.engine.answer_rules import apply_cap, compute_answer_rewards
from app.modules.gam.internal.engine.rules import RuleSet, rules_for, rules_version
from app.modules.gam.internal.repositories import ledger
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services.day_credit import credit, goal_on, goal_view
from app.modules.gam.internal.services.grants import write
from app.modules.gam.internal.services.settlement import count_day


async def repeat_of(session: AsyncSession, ctx: AnswerRewardContext, rules: RuleSet) -> bool:
    """Another answer to the question within the window (either side) earned attempt XP."""
    window = timedelta(hours=rules.limits.repeat_window_hours)
    near = [n.answer_id for n in ctx.nearby
            if n.answer_id != ctx.answer_id and abs(n.effective_at - ctx.effective_at) < window]  # fmt: skip
    keys = {reward_keys.answer_attempted(a) for a in near}
    return bool(await ledger.existing_keys(session, ctx.user_id, keys))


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
    rows, reached = await credit(session, ctx.user_id, ctx.track_enrolment_id, day, totals, new,
                                 on=on, at=at, rules=rules)  # fmt: skip
    streak = await count_day(session, ctx.user_id, on, day.answers_count, day.exams_submitted,
                             at, rules)  # fmt: skip
    return RewardOutcome(
        sum(r.amount for r in rows), flags, streak, goal_view(day, on), goal_reached=reached
    )
