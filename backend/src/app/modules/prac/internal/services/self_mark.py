"""The self-mark of a written answer (07 §D.1, 01 §3.9, v2 §5.5).

A ``cq``, ``short`` or ``essay`` answer is stored with ``is_correct`` NULL and
``scoring_source = self``. Its owner marks it once against the rubric:

- every part of the pinned version is marked exactly once, ``0 <= marks <= part.marks``, with
  rubric point ids of that part (422 otherwise);
- the row's one ``UPDATE`` sets the total, ``SELF_MARKED`` and ``is_correct``: true only for full
  marks, so a part that lost marks keeps the question in the Mistake Notebook. A second
  self-mark is 409;
- the notebook entry is recomputed and the (user, enrolment) is rebuilt in ANL from its facts
  (the answer was ``pending`` there). GAM is untouched: a self-marked answer earns attempt XP
  only, and that was granted when it was saved.

The answer's practice session row is locked first, as the answer transaction does, so a save in
the same session cannot interleave with the ANL rebuild.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.security.actor import Actor
from app.modules import anl, nfr, qb
from app.modules.prac.internal.models import AttemptAnswer
from app.modules.prac.internal.repositories import attempts
from app.modules.prac.internal.schemas.answers import SelfMarkIn, SelfMarkOut
from app.modules.prac.internal.services import anl_facts, notebook
from app.modules.prac.internal.services.answer_effects import subject_in, topic_chain
from app.modules.prac.internal.services.session_view import owned

CENTS = Decimal("0.01")  # marks are numeric(7, 2)


def total(version: qb.QuestionVersionDTO, body: SelfMarkIn) -> Decimal:
    parts = {p.id: p for p in version.subparts}
    given = {p.subpart_id for p in body.parts}
    if len(given) != len(body.parts) or given != set(parts):
        raise ValidationAppError("Mark every part of the question once", code="parts_mismatch")
    for mark in body.parts:
        part = parts[mark.subpart_id]
        if mark.marks_awarded > part.marks:
            raise ValidationAppError("The marks are more than the part is worth",
                                     code="marks_out_of_range")  # fmt: skip
        if not set(mark.rubric_point_ids) <= {r.id for r in part.rubric}:
            raise ValidationAppError("A rubric point is not in this part",
                                     code="unknown_rubric_point")  # fmt: skip
    return sum((m.marks_awarded for m in body.parts), Decimal(0)).quantize(CENTS)


async def _answer(session: AsyncSession, actor: Actor, answer_id: uuid.UUID) -> AttemptAnswer:
    row = await attempts.get(session, actor.user_id, answer_id)
    if row is None:
        raise NotFoundError("Answer not found", code="answer_not_found")
    if row.session_id is not None:
        await owned(session, actor, row.session_id, lock=True)
        row = await attempts.get(session, actor.user_id, answer_id)
    if row is None or row.scoring_source != "self":
        raise ConflictError("Only a written answer is self-marked", code="not_self_marked")
    if row.is_correct is not None:
        raise ConflictError("The answer is already self-marked", code="already_self_marked")
    return row


async def _effects(session: AsyncSession, row: AttemptAnswer) -> None:
    node, chain = await topic_chain(session, row.question_id)
    await notebook.recompute_entry(session, row.user_id, row.question_id,
                                   lambda: _const(subject_in(node, chain)))  # fmt: skip
    facts = await anl_facts.facts(session, row.user_id, row.track_enrolment_id)
    await anl.apply_rescore(session, row.user_id, row.track_enrolment_id, facts)


async def self_mark(
    session: AsyncSession, actor: Actor, answer_id: uuid.UUID, body: SelfMarkIn, idem: nfr.Idem
) -> Any:
    async with session.begin():
        row = await _answer(session, actor, answer_id)
        found = await qb.get_versions(session, [row.question_version_id], include_key=True)
        if not found:
            raise NotFoundError("Answer not found", code="answer_not_found")
        version = found[0]
        marks = total(version, body)
        if not await attempts.set_self_mark(session, actor.user_id, answer_id,
                                            is_correct=marks == version.marks, marks=marks):  # fmt: skip
            raise ConflictError("The answer is already self-marked", code="already_self_marked")
        await session.refresh(row)  # the facts below read it through the identity map
        await _effects(session, row)
        return await idem.record(200, SelfMarkOut(marks_awarded=str(marks)), answer_id)


async def _const(value: uuid.UUID) -> uuid.UUID:
    return value
