"""``rewards.rebuild_totals`` (07 §A, §E key paths): replay a user's answer facts through the
same pure rules the answer transaction uses, and reset totals from the ledger.

The replay folds the facts in ``recorded_at`` order (the order the transaction saw them) with
in-memory state standing in for the ledger: which answers earned attempt XP (the repeat rule),
each day's capped XP under that day's first rule version, keys already earned (the once-per-
question +5), and the goal of each day. It yields the answer and goal keys the ledger should
hold; ``missing`` and ``extra`` compare them with the stored ones. Rewards outside answers
(session, corrections, streak freezes) are not replayed here. XP totals and levels are always
read from the ledger, the source of truth for XP (v2 §5.6); ``compare`` leaves them unwritten.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import AnswerRewardContext
from app.modules.gam.internal.engine.answer_rules import apply_cap, compute_answer_rewards
from app.modules.gam.internal.engine.levels import level_for
from app.modules.gam.internal.engine.rules import RuleSet, rules_for
from app.modules.gam.internal.models import RewardTransaction
from app.modules.gam.internal.repositories import ledger
from app.modules.gam.internal.repositories import state as repo

REASONS = ("answer_attempted", "answer_correct", "mistake_cleared", "daily_goal")


@dataclass(frozen=True)
class Rebuilt:
    keys: dict[str, int]  # replayed key -> amount
    stored: dict[str, int]  # the ledger's rows for the same reasons
    xp_total: int
    level: int
    missing: frozenset[str] = field(default=frozenset())  # replayed, not stored
    extra: frozenset[str] = field(default=frozenset())  # stored, not replayed


@dataclass
class _Day:
    rules: RuleSet
    goal_xp: int
    capped: int = 0
    total: int = 0
    goal: bool = False
    answers: int = 0


async def _day(session: AsyncSession, user: uuid.UUID, on: date, rules: RuleSet) -> _Day:
    row = await repo.day(session, user, on)
    return _Day(rules, row.goal_xp if row is not None else rules.daily_goal_default)


@dataclass(frozen=True)
class Folded:
    earned: dict[str, int]  # key -> amount
    days: dict[date, _Day]  # each answer day's count and capped XP (the rebuild audit)


async def fold(
    session: AsyncSession, user_id: uuid.UUID, contexts: Sequence[AnswerRewardContext]
) -> Folded:
    earned: dict[str, int] = {}
    attempted: dict[uuid.UUID, datetime] = {}  # answers that earned attempt XP
    days: dict[date, _Day] = {}
    for ctx in sorted(contexts, key=lambda c: (c.recorded_at, c.answer_id)):
        rules = await rules_for(session, ctx.effective_at)
        window = timedelta(hours=rules.limits.repeat_window_hours)
        repeat = any(n.answer_id in attempted and abs(attempted[n.answer_id] - ctx.effective_at) < window
                     for n in ctx.nearby if n.answer_id != ctx.answer_id)  # fmt: skip
        intents, _ = compute_answer_rewards(ctx, rules, repeat=repeat)
        on = ctx.effective_dhaka_date
        day = days.get(on) or days.setdefault(on, await _day(session, user_id, on, rules))
        day.answers += 1
        allowed = apply_cap(intents, day.capped, day.rules.limits.answer_xp_daily_cap)
        new = [i for i in allowed if i.key not in earned]  # the ledger keeps the first only
        for intent in new:
            earned[intent.key] = intent.amount
            day.capped += intent.amount if intent.capped else 0
            day.total += intent.amount
        if any(i.reason_code == "answer_attempted" for i in new):
            attempted[ctx.answer_id] = ctx.effective_at
        if not day.goal and day.total >= day.goal_xp:
            day.goal = True
            earned[reward_keys.daily_goal(on)] = rules.xp.daily_goal
            day.total += rules.xp.daily_goal
    return Folded(earned, days)


async def rebuild_totals(
    session: AsyncSession, user_id: uuid.UUID, contexts: Sequence[AnswerRewardContext],
    now: datetime, *, compare: bool = False,
) -> Rebuilt:  # fmt: skip
    keys = (await fold(session, user_id, contexts)).earned
    t = RewardTransaction
    rows = await session.execute(select(t.idempotency_key, t.amount).where(
        t.user_id == user_id, t.reason_code.in_(REASONS)))  # fmt: skip
    stored = {key: amount for key, amount in rows}  # noqa: C416
    xp = await ledger.sum_amount(session, user_id, "xp")
    if not compare:
        rules = await rules_for(session, now)
        totals = await repo.totals_for_update(session, user_id, rules.daily_goal_default)
        totals.xp_total, totals.level, totals.updated_at = xp, level_for(xp), now
    return Rebuilt(keys, stored, xp, level_for(xp), frozenset(keys.keys() - stored.keys()),
                   frozenset(stored.keys() - keys.keys()))  # fmt: skip
