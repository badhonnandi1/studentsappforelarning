"""Complete a practice session (07 §B.4, §D.1 ``:complete``) in one transaction.

Lock the session row; compute the summary from its answers; set ``completed``; reward
``session_completed`` inside a GAM savepoint (a failure enqueues ``gam.session_completed`` and
the summary says ``reward_pending``); publish ``session.completed``. The summary is stored, so
completing again returns it unchanged (200). An abandoned session is 409 ``session_not_open``.

- ``correct`` and ``wrong`` count the answers; ``skipped`` is every other item, except written
  answers still waiting for self-marking.
- ``score`` is the percentage of items answered correctly. ``marks`` (the sum of marks, after
  negative marking) is shown in Test mode and under negative marking; ``negative_loss`` (the
  marks lost to wrong answers) only under negative marking.
- ``xp_earned`` is the session's XP by ledger keys (its answers and the +10).
- Test mode reveals every answer's result here.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

import structlog
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError
from app.core.security.actor import Actor
from app.modules import gam, nfr
from app.modules.prac.contracts.events import SESSION_COMPLETED, SessionCompleted
from app.modules.prac.internal.models import AttemptAnswer, PracticeSession
from app.modules.prac.internal.repositories import attempts
from app.modules.prac.internal.services import answer_result, tomorrow
from app.modules.prac.internal.services.session_view import owned
from app.shared.dhaka_date import dhaka_date

log = structlog.get_logger(__name__)
JSON = TypeAdapter(dict[str, Any])


async def _reward(
    session: AsyncSession, ctx: gam.SessionRewardContext, now: datetime
) -> gam.SessionReward | None:
    try:
        async with session.begin_nested():
            return await gam.record_session_completed(session, ctx)
    except Exception:
        log.exception("session_reward_savepoint_failed", session_id=str(ctx.session_id))
        await gam.enqueue_session_reward(session, ctx, now)
        return None


def _counts(row: PracticeSession, answers: list[AttemptAnswer]) -> dict[str, Any]:
    correct = sum(1 for a in answers if a.is_correct is True)
    wrong = sum(1 for a in answers if a.is_correct is False)
    pending = sum(1 for a in answers if a.is_correct is None and a.context == "written_self")
    out: dict[str, Any] = {
        "score": round(100 * correct / row.item_count) if row.item_count else 0,
        "correct": correct, "wrong": wrong,
        "skipped": max(0, row.item_count - correct - wrong - pending)}  # fmt: skip
    marks = sum((a.marks_awarded for a in answers), Decimal(0))
    if row.mode == "test" or row.negative_marking:
        out["marks"] = str(marks)
    if row.negative_marking:
        out["negative_loss"] = str(-sum((a.marks_awarded for a in answers if a.marks_awarded < 0),
                                        Decimal(0)))  # fmt: skip
    return out


async def _progress(
    session: AsyncSession, actor: Actor, row: PracticeSession, reward: gam.SessionReward | None,
    now: datetime,
) -> dict[str, Any]:  # fmt: skip
    if reward is None:
        small = gam.summary_small(await gam.get_summary(session, actor.user_id, now))
        s, g = small["streak"], small["goal"]
        streak = {"length": s["length"], "counted_today": s["today_counted"]}
        goal = {"xp": g["xp"], "target": g["goal_xp"], "reached": g["reached"]}
    else:
        streak = {"length": reward.streak.length, "counted_today": reward.streak.today_counted}
        goal = {"xp": reward.goal.xp, "target": reward.goal.goal_xp, "reached": reward.goal.reached}
    card = await tomorrow.for_session(session, actor.user_id, row, now)
    return {
        "streak": streak,
        "goal": goal,
        "next": {"kind": card["kind"], "node_id": card["node_id"]},
    }


async def complete(
    session: AsyncSession, actor: Actor, session_id: uuid.UUID, now: datetime
) -> dict[str, Any]:
    async with session.begin():
        row = await owned(session, actor, session_id, lock=True)
        if row.status == "completed" and row.summary is not None:
            return row.summary
        if row.status != "open":
            raise ConflictError("The session is not open", code="session_not_open")
        answers = list(await attempts.in_session(session, actor.user_id, row.id))
        ctx = gam.SessionRewardContext(actor.user_id, row.track_enrolment_id, row.id,
                                       len(answers), now)  # fmt: skip
        reward = await _reward(session, ctx, now)
        summary = {**_counts(row, answers),
                   "xp_earned": await gam.session_xp(session, actor.user_id, row.id,
                                                     [a.id for a in answers]),
                   **await _progress(session, actor, row, reward, now)}  # fmt: skip
        if reward is None:
            summary["reward_pending"] = True
        if row.mode == "test":
            xp = await gam.answers_xp(session, actor.user_id, [a.id for a in answers])
            summary["results"] = await answer_result.reveal_all(session, answers, xp)
        stored: dict[str, Any] = JSON.dump_python(summary, mode="json")
        summary = stored
        row.status, row.completed_at, row.summary = "completed", now, summary
        payload = SessionCompleted(
            session_id=row.id, kind=row.kind, mode=row.mode, item_count=row.item_count,
            answered=len(answers), correct=summary["correct"], wrong=summary["wrong"],
            skipped=summary["skipped"], score=Decimal(summary["score"]),
            xp_earned=summary["xp_earned"], completed_dhaka_date=dhaka_date(now))  # fmt: skip
        await nfr.publish(session, nfr.make_event(
            SESSION_COMPLETED, aggregate_type="practice_session", aggregate_id=row.id,
            payload=payload.model_dump(mode="json"), now=now, user_id=actor.user_id,
            track_enrolment_id=row.track_enrolment_id))  # fmt: skip
    return summary
