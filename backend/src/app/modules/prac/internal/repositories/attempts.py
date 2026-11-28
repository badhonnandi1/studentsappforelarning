"""``attempt_answers`` reads and writes (01 §3.9). Every query names ``user_id``, so it touches
one of the 64 partitions; the version scan for rescoring arrives in step 11."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.prac.internal.models import AttemptAnswer, ScoreAdjustment
from app.modules.prac.internal.models.attempt import SELF_MARKED


async def insert_answer(session: AsyncSession, values: dict[str, Any]) -> bool:
    """``False`` when ``(user_id, id)`` is already stored (the replay path)."""
    stmt = insert(AttemptAnswer).values(values).on_conflict_do_nothing(
        index_elements=["user_id", "id"]).returning(AttemptAnswer.id)  # fmt: skip
    return (await session.execute(stmt)).scalar_one_or_none() is not None


async def get(
    session: AsyncSession, user_id: uuid.UUID, answer_id: uuid.UUID
) -> AttemptAnswer | None:
    stmt = select(AttemptAnswer).where(AttemptAnswer.user_id == user_id,
                                       AttemptAnswer.id == answer_id)  # fmt: skip
    return await session.scalar(stmt.execution_options(populate_existing=True))


async def in_session(
    session: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID
) -> Sequence[AttemptAnswer]:
    stmt = select(AttemptAnswer).where(AttemptAnswer.user_id == user_id,
                                       AttemptAnswer.session_id == session_id)  # fmt: skip
    return (await session.scalars(stmt.order_by(AttemptAnswer.received_at, AttemptAnswer.id))).all()


async def answered_in_session(
    session: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID, version_id: uuid.UUID
) -> bool:
    stmt = select(AttemptAnswer.id).where(
        AttemptAnswer.user_id == user_id, AttemptAnswer.session_id == session_id,
        AttemptAnswer.question_version_id == version_id).limit(1)  # fmt: skip
    return await session.scalar(stmt) is not None


@dataclass(frozen=True)
class Scored:
    """One answer as projections see it: the latest adjustment wins over ``is_correct``."""

    answer_id: uuid.UUID
    effective_at: datetime
    correct: bool | None  # None: skipped (counts as wrong)


def _scored(user_id: uuid.UUID) -> Any:
    """Answers with their score as projections see it; written answers still waiting for their
    self-mark are left out (they have no score yet)."""
    a = AttemptAnswer
    latest = (
        select(ScoreAdjustment.new_is_correct)
        .where(ScoreAdjustment.user_id == a.user_id, ScoreAdjustment.answer_id == a.id)
        .order_by(ScoreAdjustment.created_at.desc()).limit(1)
        .correlate(a).scalar_subquery()
    )  # fmt: skip
    adjusted = (
        select(func.count())
        .where(ScoreAdjustment.user_id == a.user_id, ScoreAdjustment.answer_id == a.id)
        .correlate(a)
    )
    pending = (a.scoring_source == "self") & (a.flags.op("&")(SELF_MARKED) == 0)
    return select(a.question_id, a.id, a.effective_at, a.is_correct, latest,
                  adjusted.scalar_subquery()).where(a.user_id == user_id, ~pending)  # fmt: skip


async def scored_for_question(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID
) -> list[Scored]:
    """In ``effective_at``, ``received_at``, ``id`` order."""
    a = AttemptAnswer
    stmt = _scored(user_id).where(a.question_id == question_id)
    rows = await session.execute(stmt.order_by(a.effective_at, a.received_at, a.id))
    return [Scored(i, at, adj if n else correct) for _, i, at, correct, adj, n in rows.all()]


async def last_attempts(
    session: AsyncSession, user_id: uuid.UUID, question_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    if not question_ids:
        return {}
    stmt = (
        select(AttemptAnswer.question_id, func.max(AttemptAnswer.effective_at))
        .where(AttemptAnswer.user_id == user_id,
               AttemptAnswer.question_id.in_(list(question_ids)))
        .group_by(AttemptAnswer.question_id)
    )  # fmt: skip
    rows: list[tuple[uuid.UUID, datetime]] = [(q, at) for q, at in await session.execute(stmt)]
    return dict(rows)


async def count_days(session: AsyncSession, user_id: uuid.UUID, first: date, last: date) -> int:
    """Answers whose effective Dhaka date is in ``[first, last]`` (the quota recount)."""
    stmt = select(func.count()).where(AttemptAnswer.user_id == user_id,
                                      AttemptAnswer.effective_dhaka_date.between(first, last))  # fmt: skip
    return int(await session.scalar(stmt) or 0)


async def nearby(
    session: AsyncSession, user_id: uuid.UUID, question_id: uuid.UUID, at: datetime,
    window: timedelta,
) -> list[tuple[uuid.UUID, datetime]]:  # fmt: skip
    """The user's other answers to the question with ``effective_at`` within ``window`` of
    ``at`` (either side): GAM's repeat rule reads their ledger keys."""
    a = AttemptAnswer
    stmt = select(a.id, a.effective_at).where(
        a.user_id == user_id, a.question_id == question_id,
        a.effective_at.between(at - window, at + window))  # fmt: skip
    return [(i, t) for i, t in await session.execute(stmt)]


async def count_in_session(session: AsyncSession, user_id: uuid.UUID, session_id: uuid.UUID) -> int:
    stmt = select(func.count()).where(AttemptAnswer.user_id == user_id,
                                      AttemptAnswer.session_id == session_id)  # fmt: skip
    return int(await session.scalar(stmt) or 0)


async def add_flags(
    session: AsyncSession, user_id: uuid.UUID, answer_id: uuid.UUID, bits: int
) -> None:
    await session.execute(update(AttemptAnswer).where(
        AttemptAnswer.user_id == user_id, AttemptAnswer.id == answer_id)
        .values(flags=AttemptAnswer.flags.op("|")(bits)))  # fmt: skip


async def set_self_mark(
    session: AsyncSession, user_id: uuid.UUID, answer_id: uuid.UUID, *, is_correct: bool,
    marks: Decimal,
) -> bool:  # fmt: skip
    """The one ``UPDATE`` of an answer (01 §3.9): a written answer's self-mark, set once. False
    when the row is not a written answer still waiting for it."""
    a = AttemptAnswer
    result = await session.execute(update(a).where(
        a.user_id == user_id, a.id == answer_id, a.scoring_source == "self",
        a.is_correct.is_(None)).values(is_correct=is_correct, marks_awarded=marks,
                                       flags=a.flags.op("|")(SELF_MARKED)))  # fmt: skip
    return int(getattr(result, "rowcount", 0) or 0) == 1


async def for_user(session: AsyncSession, user_id: uuid.UUID) -> Sequence[AttemptAnswer]:
    """Every answer of the user (one partition), in receipt order: rebuilds."""
    stmt = select(AttemptAnswer).where(AttemptAnswer.user_id == user_id)
    return (await session.scalars(stmt.order_by(AttemptAnswer.received_at, AttemptAnswer.id))).all()
