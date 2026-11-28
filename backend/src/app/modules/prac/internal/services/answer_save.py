"""Save one practice answer (PRAC-02, 07 §C.4): idempotent on ``(user_id, answer_id)``.

The quota unit is taken before the transaction and given back when the answer turns out to be
a replay or the transaction fails. Inside it the session row lock serialises answers to one
session, so concurrent replays of one ``answer_id`` see the stored row; the unique key settles
the rest. A replay returns the stored row (``duplicate: true``) whatever its body says, with
the XP that answer earned. A new answer then runs ``answer_effects`` (notebook, ANL, the GAM
savepoint, the outbox) in the same transaction.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security.actor import Actor
from app.modules import gam, pay, qb
from app.modules.prac.contracts.answers import AnswerResult, SaveAnswerRequest
from app.modules.prac.internal.models import AttemptAnswer, PracticeSession
from app.modules.prac.internal.repositories import attempts
from app.modules.prac.internal.repositories import sessions as repo
from app.modules.prac.internal.services import answer_effects, answer_score
from app.modules.prac.internal.services.effective_time import effective_time
from app.modules.prac.internal.services.session_view import owned

log = structlog.get_logger(__name__)
QUESTIONS = pay.QuotaFeature.QUESTIONS
STATEMENT_TIMEOUT = "2s"


def _views(
    rewards: gam.RewardOutcome | None,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if rewards is None:
        return None, None
    s, g = rewards.streak, rewards.goal
    return ({"length": s.length, "longest": s.longest, "freezes_held": s.freezes_held,
             "today_counted": s.today_counted},
            {"dhaka_date": g.dhaka_date.isoformat(), "xp": g.xp, "goal_xp": g.goal_xp,
             "reached": g.reached})  # fmt: skip


async def _result(
    session: AsyncSession, row: AttemptAnswer, mode: str, *, duplicate: bool,
    rewards: gam.RewardOutcome | None,
) -> AnswerResult:  # fmt: skip
    if mode != "learn":
        return AnswerResult(answer_id=row.id, duplicate=duplicate)
    found = await qb.get_versions(session, [row.question_version_id], include_key=True)
    version = found[0] if found else None
    return AnswerResult(
        answer_id=row.id, duplicate=duplicate, question_version_id=row.question_version_id,
        is_correct=row.is_correct, marks_awarded=str(row.marks_awarded),
        answer_key=version.answer_key if version else None,
        explanation_html=answer_score.explanation(version, row.lang) if version else None,
        effective_at=row.effective_at, xp_awarded=rewards.xp_awarded if rewards else 0,
        reward_pending=rewards is None, streak=_views(rewards)[0], goal=_views(rewards)[1],
    )  # fmt: skip


async def _replay(
    session: AsyncSession, stored: AttemptAnswer, body: SaveAnswerRequest, now: datetime
) -> AnswerResult:
    same = (stored.question_version_id, stored.lang, stored.response) == (
        body.question_version_id, body.lang, body.response)  # fmt: skip
    if not same:
        log.warning("answer_replay_mismatch", answer_id=str(stored.id))
    parent = await repo.get(session, stored.session_id) if stored.session_id else None
    mode = parent.mode if parent else "test"
    rewards = (await gam.answer_outcome(session, stored.user_id, stored.id,
                                        stored.effective_dhaka_date, now)
               if mode == "learn" else None)  # fmt: skip
    return await _result(session, stored, mode, duplicate=True, rewards=rewards)


async def _record(
    session: AsyncSession, actor: Actor, row: PracticeSession, body: SaveAnswerRequest,
    now: datetime, window: timedelta,
) -> AnswerResult:  # fmt: skip
    effective = effective_time(now, body.client, window)
    scored = await answer_score.check_and_score(session, row, body, effective)
    answer = AttemptAnswer(
        id=body.answer_id, user_id=actor.user_id, track_enrolment_id=row.track_enrolment_id,
        session_id=row.id, context=scored.context, question_id=scored.item.question_id,
        question_version_id=body.question_version_id, lang=body.lang, response=body.response,
        is_correct=scored.score.is_correct, marks_awarded=answer_score.marks_of(scored.score),
        time_spent_ms=body.time_spent_ms, answered_at=body.answered_at, received_at=now,
        effective_at=effective.at, effective_dhaka_date=effective.dhaka_date,
        effective_source=effective.source,
        clock_evidence=body.client.model_dump(mode="json") if body.client else None,
        scoring_source=scored.scoring_source, flags=scored.flags,
    )  # fmt: skip
    values = {c.key: getattr(answer, c.key) for c in AttemptAnswer.__table__.columns}
    if not await attempts.insert_answer(session, values):  # same id raced in another session
        stored = await attempts.get(session, actor.user_id, body.answer_id)
        return await _replay(session, _present(stored), body, now)
    rewards = await answer_effects.apply(session, answer, scored.score.outcome,
                                         scored.version.time_estimate_s)  # fmt: skip
    return await _result(session, answer, row.mode, duplicate=False, rewards=rewards)


def _present(row: AttemptAnswer | None) -> AttemptAnswer:
    if row is None:
        raise RuntimeError("the conflicting answer row is missing")
    return row


async def save(
    session: AsyncSession, actor: Actor, session_id: uuid.UUID, body: SaveAnswerRequest,
    now: datetime, *, window: timedelta,
) -> AnswerResult:  # fmt: skip
    async with session.begin():
        stored = await attempts.get(session, actor.user_id, body.answer_id)
        if stored is not None:
            return await _replay(session, stored, body, now)
    await pay.consume_quota(session, actor.user_id, QUESTIONS, now)
    try:
        async with session.begin():
            await session.execute(text(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'"))
            row = await owned(session, actor, session_id, lock=True)
            stored = await attempts.get(session, actor.user_id, body.answer_id)
            result = (await _replay(session, stored, body, now) if stored is not None
                      else await _record(session, actor, row, body, now, window))  # fmt: skip
    except Exception:
        await pay.refund_quota(session, actor.user_id, QUESTIONS, now)
        raise
    if result.duplicate:
        await pay.refund_quota(session, actor.user_id, QUESTIONS, now)
    return result
