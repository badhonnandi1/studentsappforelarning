"""Save one practice answer (PRAC-02, 07 §C.4): idempotent on ``(user_id, answer_id)``.

The quota unit is taken before the transaction and given back when the answer turns out to be
a replay or the transaction fails. Inside it the session row lock serialises answers to one
session, so concurrent replays of one ``answer_id`` see the stored row; the unique key settles
the rest. A replay returns the stored row (``duplicate: true``) whatever its body says. ANL,
GAM and the outbox join this transaction in step 6.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security.actor import Actor
from app.modules import pay, qb, tax
from app.modules.prac.contracts.answers import AnswerResult, SaveAnswerRequest
from app.modules.prac.internal.models import AttemptAnswer, PracticeSession
from app.modules.prac.internal.repositories import attempts
from app.modules.prac.internal.repositories import sessions as repo
from app.modules.prac.internal.services import answer_score, notebook
from app.modules.prac.internal.services.effective_time import effective_time
from app.modules.prac.internal.services.session_view import owned

log = structlog.get_logger(__name__)
QUESTIONS = pay.QuotaFeature.QUESTIONS


async def subject_of(session: AsyncSession, question_id: uuid.UUID) -> uuid.UUID:
    """The notebook groups by subject: the primary node's ``subject`` ancestor (or its root)."""
    node = (await qb.get_primary_nodes(session, [question_id]))[question_id]
    chain = (await tax.get_ancestors(session, [node])).get(node, [])
    subjects = [n.id for n in chain if n.level_code == "subject"]
    return subjects[0] if subjects else (chain[0].id if chain else node)


async def _result(
    session: AsyncSession, row: AttemptAnswer, mode: str, *, duplicate: bool
) -> AnswerResult:
    if mode != "learn":
        return AnswerResult(answer_id=row.id, duplicate=duplicate)
    found = await qb.get_versions(session, [row.question_version_id], include_key=True)
    version = found[0] if found else None
    return AnswerResult(
        answer_id=row.id, duplicate=duplicate, question_version_id=row.question_version_id,
        is_correct=row.is_correct, marks_awarded=str(row.marks_awarded),
        answer_key=version.answer_key if version else None,
        explanation_html=answer_score.explanation(version, row.lang) if version else None,
        effective_at=row.effective_at, xp_awarded=0, reward_pending=False, streak=None,
        goal=None,
    )  # fmt: skip


async def _replay(
    session: AsyncSession, stored: AttemptAnswer, body: SaveAnswerRequest
) -> AnswerResult:
    same = (stored.question_version_id, stored.lang, stored.response) == (
        body.question_version_id, body.lang, body.response)  # fmt: skip
    if not same:
        log.warning("answer_replay_mismatch", answer_id=str(stored.id))
    parent = await repo.get(session, stored.session_id) if stored.session_id else None
    return await _result(session, stored, parent.mode if parent else "test", duplicate=True)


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
        return await _replay(session, _present(stored), body)
    if scored.score.outcome != "manual":
        await notebook.recompute_entry(session, actor.user_id, answer.question_id,
                                       lambda: subject_of(session, answer.question_id))  # fmt: skip
    return await _result(session, answer, row.mode, duplicate=False)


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
            return await _replay(session, stored, body)
    await pay.consume_quota(session, actor.user_id, QUESTIONS, now)
    try:
        async with session.begin():
            row = await owned(session, actor, session_id, lock=True)
            stored = await attempts.get(session, actor.user_id, body.answer_id)
            result = (await _replay(session, stored, body) if stored is not None
                      else await _record(session, actor, row, body, now, window))  # fmt: skip
    except Exception:
        await pay.refund_quota(session, actor.user_id, QUESTIONS, now)
        raise
    if result.duplicate:
        await pay.refund_quota(session, actor.user_id, QUESTIONS, now)
    return result
