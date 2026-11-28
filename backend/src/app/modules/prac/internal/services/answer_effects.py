"""Everything a new answer changes after its row is inserted (07 §C.4 steps 4–7), inside the
answer transaction: the notebook, ANL progress, GAM rewards in a savepoint, then the outbox.

A GAM failure rolls back only its savepoint: the answer, notebook and progress still commit,
``gam.repair_from_answer`` is enqueued in the same transaction, and the caller reports
``reward_pending``. Any other failure fails the whole answer (and the quota unit is refunded).
"""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import anl, gam, nfr, qb, tax
from app.modules.prac.contracts.events import ANSWER_RECORDED, AnswerRecorded
from app.modules.prac.internal.models import AttemptAnswer
from app.modules.prac.internal.models.attempt import RAPID_GUESS, REPEAT_SUPPRESSED
from app.modules.prac.internal.repositories import attempts
from app.modules.prac.internal.services import notebook, reward_context

log = structlog.get_logger(__name__)
OUTCOMES: dict[str, anl.Outcome] = {"correct": "correct", "wrong": "wrong",
                                    "skipped": "skipped", "manual": "pending"}  # fmt: skip


async def topic_chain(session: AsyncSession, question_id: uuid.UUID) -> tuple[uuid.UUID, list[tax.NodeDTO]]:  # fmt: skip
    """The question's primary node and its ancestors, root first."""
    node = (await qb.get_primary_nodes(session, [question_id]))[question_id]
    return node, (await tax.get_ancestors(session, [node])).get(node, [])


def subject_in(node: uuid.UUID, chain: list[tax.NodeDTO]) -> uuid.UUID:
    """The notebook groups by subject: the ``subject`` ancestor, else the root, else the node."""
    subjects = [n.id for n in chain if n.level_code == "subject"]
    return subjects[0] if subjects else (chain[0].id if chain else node)


async def _rewards(session: AsyncSession, ctx: gam.AnswerRewardContext) -> gam.RewardOutcome | None:
    try:
        async with session.begin_nested():
            return await gam.record_answer_rewards(session, ctx)
    except Exception:
        log.exception("reward_savepoint_failed", answer_id=str(ctx.answer_id))
        await gam.enqueue_repair(session, ctx.user_id, ctx.answer_id, ctx.recorded_at)
        return None


async def apply(
    session: AsyncSession, row: AttemptAnswer, outcome: str, time_estimate_s: int
) -> gam.RewardOutcome | None:
    node, chain = await topic_chain(session, row.question_id)
    transition: gam.NotebookTransition = "none"
    if outcome != "manual":
        transition = await notebook.recompute_entry(session, row.user_id, row.question_id,
                                                    lambda: _const(subject_in(node, chain)))  # fmt: skip
    first = row.session_id is not None and await attempts.count_in_session(
        session, row.user_id, row.session_id) == 1  # fmt: skip
    await anl.record_answer(session, anl.AnswerFact(
        user_id=row.user_id, track_enrolment_id=row.track_enrolment_id, node_id=node,
        outcome=OUTCOMES[outcome], time_spent_ms=row.time_spent_ms,
        effective_at=row.effective_at, effective_dhaka_date=row.effective_dhaka_date,
        new_session=first))  # fmt: skip
    ctx = await reward_context.build(session, row, transition, time_estimate_s)
    rewarded = await _rewards(session, ctx)
    if rewarded is not None and "repeat_suppressed" in rewarded.flags:
        await attempts.add_flags(session, row.user_id, row.id, REPEAT_SUPPRESSED)
    payload = AnswerRecorded(
        answer_id=row.id, context=row.context, session_id=row.session_id,
        question_id=row.question_id, question_version_id=row.question_version_id,
        topic_node_ids=[node, *reversed([n.id for n in chain])], is_correct=row.is_correct,
        marks_awarded=row.marks_awarded, time_spent_ms=row.time_spent_ms,
        effective_dhaka_date=row.effective_dhaka_date,
        rapid_guess=bool(row.flags & RAPID_GUESS),
    )  # fmt: skip
    await nfr.publish(session, nfr.make_event(
        ANSWER_RECORDED, aggregate_type="answer", aggregate_id=row.id,
        payload=payload.model_dump(mode="json"), now=row.received_at,
        occurred_at=row.effective_at, user_id=row.user_id,
        track_enrolment_id=row.track_enrolment_id))  # fmt: skip
    return rewarded


async def _const(value: uuid.UUID) -> uuid.UUID:
    return value
