"""The ANL facts of one (user, enrolment), read from ``attempt_answers`` with each answer's
newest adjustment (07 §B.5). Used by the rebuild after a key correction and, in step 13, by the
rebuild audit.

The order is ``received_at`` then id, the order in which the answer transaction recorded them.
A written answer still waiting for its self-mark is ``pending``. The first answer received
in a session counts the session.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import anl, qb
from app.modules.prac.internal.models.attempt import SELF_MARKED
from app.modules.prac.internal.repositories import attempts, rescoring

RECORDED = ("practice_learn", "practice_test", "written_self")


def _outcome(correct: bool | None) -> anl.Outcome:
    return "correct" if correct is True else "wrong" if correct is False else "skipped"


async def facts(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID
) -> list[anl.AnswerFact]:
    rows = [r for r in await attempts.for_user(session, user_id)
            if r.track_enrolment_id == enrolment_id and r.context in RECORDED]  # fmt: skip
    if not rows:
        return []
    adjusted = await rescoring.latest_for_user(session, user_id)
    nodes = await qb.get_primary_nodes(session, list({r.question_id for r in rows}))
    seen: set[uuid.UUID] = set()
    out = []
    for r in rows:
        first = r.session_id is not None and r.session_id not in seen
        if r.session_id is not None:
            seen.add(r.session_id)
        pending = r.scoring_source == "self" and not r.flags & SELF_MARKED
        correct = adjusted.get(r.id, r.is_correct)
        out.append(anl.AnswerFact(
            user_id=user_id, track_enrolment_id=enrolment_id, node_id=nodes[r.question_id],
            outcome="pending" if pending else _outcome(correct), time_spent_ms=r.time_spent_ms,
            effective_at=r.effective_at, effective_dhaka_date=r.effective_dhaka_date,
            new_session=first))  # fmt: skip
    return out
