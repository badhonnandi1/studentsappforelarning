"""``record_session_completed`` (07 §B.4, §C.6; v2 §5.2): +10 ``session_completed`` when a
practice session completes with at least ``session_min_answers`` answers.
``record_correction_rewards``: +3 ``key_correction`` for each answer a key correction made
correct (v2 §5.5), one user and enrolment at a time.

- The reward is outside the answer cap (case 15: the cap reached, then the session XP still
  lands). It adds to the day's XP, so it can reach the daily goal.
- The day is the Dhaka date of completion. Completing never counts the streak day; answers do.
- The correction reward is outside the answer cap, like the session reward, and lands on the
  Dhaka day of the rescoring, which is also its leaderboard period. It never touches the
  streak.
- On a savepoint failure PRAC enqueues ``gam.session_completed`` with the whole context; the
  key ``xp:session_completed:{session_id}`` and ``credit`` counting only new rows make a rerun
  award nothing twice.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr
from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import (
    CorrectionRewardContext,
    RewardIntent,
    SessionReward,
    SessionRewardContext,
)
from app.modules.gam.internal.engine.rules import rules_for
from app.modules.gam.internal.repositories import ledger
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services.day_credit import credit, goal_on, goal_view
from app.modules.gam.internal.services.grants import write
from app.modules.gam.internal.services.summary import get_streak
from app.modules.nfr.contracts.jobs import JobContext
from app.shared.dhaka_date import dhaka_date

KIND = "gam.session_completed"


async def record_session_completed(
    session: AsyncSession, ctx: SessionRewardContext
) -> SessionReward:
    at, on = ctx.completed_at, dhaka_date(ctx.completed_at)
    rules = await rules_for(session, at)
    totals = await repo.totals_for_update(session, ctx.user_id, rules.daily_goal_default)
    day = await repo.day_for_update(session, ctx.user_id, on, goal_on(totals, on), rules.version)
    intents = ([RewardIntent("session_completed", rules.xp.session_completed,
                             reward_keys.session_completed(ctx.session_id), "session",
                             ctx.session_id)]
               if ctx.answers >= rules.xp.session_min_answers else [])  # fmt: skip
    new = await write(session, ctx.user_id, ctx.track_enrolment_id, intents, on=on,
                      recorded_at=at, rule_version=rules.version)  # fmt: skip
    rows, _ = await credit(session, ctx.user_id, ctx.track_enrolment_id, day, totals, new,
                           on=on, at=at, rules=rules)  # fmt: skip
    return SessionReward(sum(r.amount for r in rows), await get_streak(session, ctx.user_id, at),
                         goal_view(day, on))  # fmt: skip


async def record_correction_rewards(
    session: AsyncSession, contexts: Sequence[CorrectionRewardContext]
) -> int:
    """The XP newly granted (0 on a repeat): +3 per answer, keyed once per answer and
    correction. The contexts share one user, enrolment and rescoring time, so the user's
    totals and day are locked and credited once for all of them."""
    if not contexts:
        return 0
    first = contexts[0]
    if any(
        (c.user_id, c.track_enrolment_id, c.rescored_at)
        != (first.user_id, first.track_enrolment_id, first.rescored_at)
        for c in contexts
    ):
        raise ValueError("correction rewards are recorded per user, enrolment and time")  # fmt: skip
    at, on = first.rescored_at, dhaka_date(first.rescored_at)
    rules = await rules_for(session, at)
    totals = await repo.totals_for_update(session, first.user_id, rules.daily_goal_default)
    day = await repo.day_for_update(session, first.user_id, on, goal_on(totals, on), rules.version)
    intents = [RewardIntent("key_correction", rules.xp.key_correction,
                            reward_keys.key_correction(c.answer_id, c.correction_id),
                            "answer", c.answer_id) for c in contexts]  # fmt: skip
    new = await write(session, first.user_id, first.track_enrolment_id, intents, on=on,
                      recorded_at=at, rule_version=rules.version)  # fmt: skip
    rows, _ = await credit(session, first.user_id, first.track_enrolment_id, day, totals, new,
                           on=on, at=at, rules=rules)  # fmt: skip
    return sum(r.amount for r in rows)


async def session_xp(
    session: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID,
    answer_ids: Collection[uuid.UUID],
) -> int:  # fmt: skip
    """XP the session earned by ledger keys: its answers' attempt and correct XP and the +10.
    The cleared +5 (keyed by question) and the daily goal (keyed by day) are not counted."""
    keys = {k for a in answer_ids
            for k in (reward_keys.answer_attempted(a), reward_keys.answer_correct(a))}  # fmt: skip
    return await ledger.sum_keys(
        session, user_id, keys | {reward_keys.session_completed(session_id)}
    )


async def answers_xp(
    session: AsyncSession, user_id: uuid.UUID, answer_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """Attempt and correct XP per answer, by ledger keys, in one read."""
    keys = {reward_keys.answer_attempted(a): a for a in answer_ids}
    keys |= {reward_keys.answer_correct(a): a for a in answer_ids}
    out: dict[uuid.UUID, int] = {}
    for key, amount in await ledger.amounts(session, user_id, keys):
        out[keys[key]] = out.get(keys[key], 0) + amount
    return out


async def enqueue(session: AsyncSession, ctx: SessionRewardContext, now: datetime) -> None:
    payload = {"user_id": str(ctx.user_id), "track_enrolment_id": str(ctx.track_enrolment_id),
               "session_id": str(ctx.session_id), "answers": ctx.answers,
               "completed_at": ctx.completed_at.isoformat()}  # fmt: skip
    await nfr.enqueue(session, KIND, payload, now=now, queue="gam",
                      dedupe_key=f"session:{ctx.user_id}:{ctx.session_id}")  # fmt: skip


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    await record_session_completed(ctx.session, SessionRewardContext(
        user_id=uuid.UUID(payload["user_id"]),
        track_enrolment_id=uuid.UUID(payload["track_enrolment_id"]),
        session_id=uuid.UUID(payload["session_id"]), answers=int(payload["answers"]),
        completed_at=datetime.fromisoformat(payload["completed_at"])))  # fmt: skip
