"""``apply_adjustments`` (07 §B.4, §C.1 step 11): one batch of answers to the old version,
rescored with the new key, inside the job's transaction.

- Each answer gets a ``score_adjustments`` row: its current result (the newest earlier
  adjustment, else the stored score) against the new key. ``ON CONFLICT DO NOTHING`` makes a
  rerun of the batch write nothing twice.
- Only rows written now with a different result have effects:
  - the notebook entry is recomputed;
  - the (user, enrolment) is rebuilt in ANL from its facts;
  - an answer that is now correct and was not gets +3 ``key_correction`` from GAM, unless it
    was a rapid guess (which earned no correct XP to begin with).
- XP is never taken back on a downward correction (v2 §5.5).
- Written answers are marked by people, not keys, so they are left alone. A stored response
  that the type no longer parses is logged and skipped.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

import structlog
from pydantic import ValidationError
from sqlalchemy import Row
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import anl, gam, qb
from app.modules.prac.internal.models.attempt import RAPID_GUESS
from app.modules.prac.internal.repositories import rescoring as repo
from app.modules.prac.internal.services import anl_facts, notebook
from app.modules.prac.internal.services.answer_effects import subject_in, topic_chain
from app.modules.prac.internal.services.answer_score import marks_of

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class Rescore:
    """What every batch of one correction shares."""

    correction_id: uuid.UUID
    question_id: uuid.UUID
    question_type: str
    new_key: dict[str, Any]
    marks: Decimal  # the old (pinned) version's marks


@dataclass(frozen=True)
class Applied:
    changed: int
    users: frozenset[uuid.UUID]


def _score(r: Rescore, row: Row[Any], negative: Decimal) -> qb.Score | None:
    try:
        response = qb.parse_response(r.question_type, row.response)
        return qb.score_response(r.question_type, r.new_key, response, r.marks, negative)
    except (ValidationError, ValueError):
        log.warning("rescore_unparsable_response", answer_id=str(row.id))
        return None


async def _values(
    session: AsyncSession, r: Rescore, rows: list[Row[Any]], now: datetime
) -> list[dict[str, Any]]:
    current = await repo.latest(session, [(row.user_id, row.id) for row in rows])
    negative = await repo.negatives(session, {row.session_id for row in rows if row.session_id})
    out = []
    for row in rows:
        score = _score(r, row, negative.get(row.session_id, Decimal(0)))
        if score is None:
            continue
        old_correct, old_marks = current.get((row.user_id, row.id),
                                             (row.is_correct, row.marks_awarded))  # fmt: skip
        out.append({"id": uuid7(), "user_id": row.user_id, "answer_id": row.id,
                    "correction_id": r.correction_id, "old_is_correct": old_correct,
                    "new_is_correct": score.is_correct, "old_marks": old_marks,
                    "new_marks": marks_of(score), "created_at": now})  # fmt: skip
    return out


async def apply_adjustments(
    session: AsyncSession, r: Rescore, rows: list[Row[Any]], now: datetime
) -> Applied:
    rows = [row for row in rows if row.scoring_source != "self"]
    values = await _values(session, r, rows, now)
    written = await repo.insert_new(session, values)
    changed = [v for v in values if (v["user_id"], v["answer_id"]) in written
               and v["old_is_correct"] is not v["new_is_correct"]]  # fmt: skip
    if not changed:
        return Applied(0, frozenset())
    by_id = {row.id: row for row in rows}
    node, chain = await topic_chain(session, r.question_id)
    subject = subject_in(node, chain)
    users = {v["user_id"] for v in changed}
    for user in sorted(users):
        await notebook.recompute_entry(session, user, r.question_id, lambda: _const(subject))
    for user, enrolment in sorted({(v["user_id"], by_id[v["answer_id"]].track_enrolment_id)
                                   for v in changed}):  # fmt: skip
        await anl.apply_rescore(session, user, enrolment,
                                await anl_facts.facts(session, user, enrolment))  # fmt: skip
    rewards: dict[tuple[uuid.UUID, uuid.UUID], list[gam.CorrectionRewardContext]] = {}
    for v in changed:
        row = by_id[v["answer_id"]]
        if v["new_is_correct"] is True and not row.flags & RAPID_GUESS:
            rewards.setdefault((row.user_id, row.track_enrolment_id), []).append(
                gam.CorrectionRewardContext(user_id=row.user_id,
                    track_enrolment_id=row.track_enrolment_id, answer_id=row.id,
                    correction_id=r.correction_id, rescored_at=now))  # fmt: skip
    for pair in sorted(rewards):
        await gam.record_correction_rewards(session, rewards[pair])
    return Applied(len(changed), frozenset(users))


async def _const(value: uuid.UUID) -> uuid.UUID:
    return value
