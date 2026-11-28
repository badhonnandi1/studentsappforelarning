"""The GAM reward context of stored answers (07 §C.4 step 6): for the answer transaction, for
``gam.repair_from_answer`` through the loader PRAC registers at startup, and for
``gam.rebuild_totals`` (every answer of a user, built in memory).

Outside the live transaction the notebook transition is read back from the entry: ``cleared``
for the answer whose time is the entry's ``cleared_at``, else ``unchanged``. If a question was
cleared, reopened and cleared again, that names the last clearing answer; the +5 key is per
question, so only its day can differ from the live award."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import gam, qb
from app.modules.prac.internal.models import AttemptAnswer, MistakeEntry
from app.modules.prac.internal.models.attempt import AI_ITEM
from app.modules.prac.internal.repositories import attempts, mistakes

# GAM applies its own repeat window (24 h in rules v1); PRAC hands over a wider span so a rule
# change up to a week needs no code change here.
NEARBY = timedelta(days=7)


def _context(
    row: AttemptAnswer, transition: gam.NotebookTransition, time_estimate_s: int | None,
    near: Sequence[tuple[uuid.UUID, datetime]],
) -> gam.AnswerRewardContext:  # fmt: skip
    return gam.AnswerRewardContext(
        user_id=row.user_id, track_enrolment_id=row.track_enrolment_id, answer_id=row.id,
        question_id=row.question_id, question_version_id=row.question_version_id,
        is_correct=row.is_correct, notebook_transition=transition,
        time_spent_ms=row.time_spent_ms, time_estimate_s=time_estimate_s,
        effective_at=row.effective_at, effective_dhaka_date=row.effective_dhaka_date,
        recorded_at=row.received_at, context=row.context, scoring_source=row.scoring_source,
        is_ai_item=bool(row.flags & AI_ITEM),
        nearby=tuple(gam.NearbyAnswer(i, at) for i, at in near if i != row.id),
    )  # fmt: skip


def _read_back(row: AttemptAnswer, entry: MistakeEntry | None) -> gam.NotebookTransition:
    cleared = (
        entry is not None and entry.status == "cleared" and entry.cleared_at == row.effective_at
    )
    return "cleared" if cleared else "unchanged"


async def build(
    session: AsyncSession, row: AttemptAnswer, transition: gam.NotebookTransition,
    time_estimate_s: int | None,
) -> gam.AnswerRewardContext:  # fmt: skip
    near = await attempts.nearby(session, row.user_id, row.question_id, row.effective_at, NEARBY)
    return _context(row, transition, time_estimate_s, near)


async def _estimates(session: AsyncSession, ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, int]:
    return {v.id: v.time_estimate_s for v in await qb.get_versions(session, list(set(ids)))}


async def for_user(session: AsyncSession, user_id: uuid.UUID) -> list[gam.AnswerRewardContext]:
    rows = await attempts.for_user(session, user_id)
    entries = {e.question_id: e for e in await mistakes.for_user(session, user_id)}
    estimates = await _estimates(session, [r.question_version_id for r in rows])
    by_question: dict[uuid.UUID, list[AttemptAnswer]] = {}
    for row in rows:
        by_question.setdefault(row.question_id, []).append(row)
    return [_context(row, _read_back(row, entries.get(row.question_id)),
                     estimates.get(row.question_version_id),
                     [(o.id, o.effective_at) for o in by_question[row.question_id]
                      if abs(o.effective_at - row.effective_at) <= NEARBY])
            for row in rows]  # fmt: skip


async def load(
    session: AsyncSession, user_id: uuid.UUID, answer_id: uuid.UUID, now: datetime
) -> gam.AnswerRewardContext | None:
    """The repair path: the notebook was already recomputed in the answer transaction."""
    del now
    row = await attempts.get(session, user_id, answer_id)
    if row is None:
        return None
    entry = await mistakes.get(session, user_id, row.question_id)
    cleared = (
        entry is not None and entry.status == "cleared" and entry.cleared_at == row.effective_at
    )
    found = await qb.get_versions(session, [row.question_version_id])
    estimate = found[0].time_estimate_s if found else None
    return await build(session, row, "cleared" if cleared else "unchanged", estimate)
