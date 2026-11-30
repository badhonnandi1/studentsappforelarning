"""Reads and writes of practice rescoring (07 §B.4, §C.1 step 11).

``attempt_answers`` is HASH-partitioned into 64 on ``user_id``. The job walks one partition at a
time through its ``(question_version_id)`` index, keyset on ``(user_id, id)``, so each batch
touches one partition's rows of the old version.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from decimal import Decimal
from functools import cache
from typing import Any

from sqlalchemy import Row, distinct, func, select, tuple_
from sqlalchemy.dialects.postgresql import distinct_on, insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import TableClause, column, table

from app.modules.prac.internal.models import AttemptAnswer, PracticeSession, ScoreAdjustment

MODULUS = 64
PRACTICE = ("practice_learn", "practice_test")
COLUMNS = ("user_id", "id", "track_enrolment_id", "session_id", "question_id",
           "question_version_id", "context", "response", "is_correct", "marks_awarded",
           "scoring_source", "flags")  # fmt: skip
Pair = tuple[uuid.UUID, uuid.UUID]


@cache
def partition(remainder: int) -> TableClause:
    src = AttemptAnswer.__table__.c
    return table(f"attempt_answers_p{remainder:02d}", *(column(n, src[n].type) for n in COLUMNS),
                 schema="practice")  # fmt: skip


async def batch(
    session: AsyncSession, version_id: uuid.UUID, remainder: int, after: Pair | None, limit: int
) -> Sequence[Row[Any]]:
    t = partition(remainder)
    stmt = select(*t.c).where(t.c.question_version_id == version_id, t.c.context.in_(PRACTICE))
    if after is not None:
        stmt = stmt.where(tuple_(t.c.user_id, t.c.id) > after)
    return (await session.execute(stmt.order_by(t.c.user_id, t.c.id).limit(limit))).all()


async def estimate(session: AsyncSession, version_id: uuid.UUID) -> int:
    a = AttemptAnswer
    stmt = select(func.count()).where(a.question_version_id == version_id, a.context.in_(PRACTICE))
    return int(await session.scalar(stmt) or 0)


async def latest(
    session: AsyncSession, pairs: Collection[Pair]
) -> dict[Pair, tuple[bool | None, Decimal]]:
    """The newest adjustment of each ``(user_id, answer_id)`` that has one."""
    if not pairs:
        return {}
    s = ScoreAdjustment
    stmt = (select(s.user_id, s.answer_id, s.new_is_correct, s.new_marks)
            .where(tuple_(s.user_id, s.answer_id).in_(list(pairs)))
            .ext(distinct_on(s.user_id, s.answer_id))
            .order_by(s.user_id, s.answer_id, s.created_at.desc()))  # fmt: skip
    return {(u, a): (c, m) for u, a, c, m in (await session.execute(stmt)).all()}


async def latest_for_user(
    session: AsyncSession, user_id: uuid.UUID
) -> dict[uuid.UUID, bool | None]:
    """Answer id → its newest ``new_is_correct``, for the ANL facts."""
    s = ScoreAdjustment
    stmt = (select(s.answer_id, s.new_is_correct).where(s.user_id == user_id)
            .ext(distinct_on(s.answer_id)).order_by(s.answer_id, s.created_at.desc()))  # fmt: skip
    return dict((await session.execute(stmt)).all())


async def insert_new(session: AsyncSession, rows: list[dict[str, Any]]) -> set[Pair]:
    """``ON CONFLICT DO NOTHING`` on ``(user_id, answer_id, correction_id)``; the pairs written."""
    if not rows:
        return set()
    s = ScoreAdjustment
    stmt = insert(s).values(rows).on_conflict_do_nothing().returning(s.user_id, s.answer_id)
    return {(u, a) for u, a in (await session.execute(stmt)).all()}


async def negatives(
    session: AsyncSession, session_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    if not session_ids:
        return {}
    p = PracticeSession
    rows = await session.execute(select(p.id, p.negative_marking).where(p.id.in_(session_ids)))
    return dict(rows.all())


def _changed(correction_id: uuid.UUID) -> Any:
    s = ScoreAdjustment
    return (s.correction_id == correction_id) & s.old_is_correct.is_distinct_from(s.new_is_correct)


async def affected_count(session: AsyncSession, correction_id: uuid.UUID) -> int:
    stmt = select(func.count(distinct(ScoreAdjustment.user_id))).where(_changed(correction_id))
    return int(await session.scalar(stmt) or 0)


async def affected_page(
    session: AsyncSession, correction_id: uuid.UUID, after: uuid.UUID | None, limit: int
) -> list[tuple[uuid.UUID, int]]:
    """Users whose result changed, with how many of their answers changed."""
    s = ScoreAdjustment
    stmt = select(s.user_id, func.count()).where(_changed(correction_id))
    if after is not None:
        stmt = stmt.where(s.user_id > after)
    rows = await session.execute(stmt.group_by(s.user_id).order_by(s.user_id).limit(limit))
    return [(u, int(n)) for u, n in rows.all()]
