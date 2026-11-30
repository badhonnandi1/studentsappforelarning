"""``topic_progress`` and ``daily_study`` writes and reads (01 §3.11). Live writes are
increments, so concurrent answers on one node never lose an update."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import date

from sqlalchemy import Text, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.anl.contracts.facts import AnswerFact
from app.modules.anl.internal.models import DailyStudy, TopicProgress
from app.modules.anl.internal.services.deltas import RECENT, Day, Topic


async def increment(session: AsyncSession, fact: AnswerFact, chain: Collection[uuid.UUID]) -> None:
    one = Topic()
    one.add(fact)
    t = TopicProgress.__table__
    stmt = insert(TopicProgress).values([
        {"user_id": fact.user_id, "track_enrolment_id": fact.track_enrolment_id, "node_id": n,
         **vars(one)} for n in sorted(chain)])  # fmt: skip
    ex = stmt.excluded
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["user_id", "track_enrolment_id", "node_id"],
        set_={
            "attempts": t.c.attempts + ex.attempts, "correct": t.c.correct + ex.correct,
            "wrong": t.c.wrong + ex.wrong, "skipped": t.c.skipped + ex.skipped,
            "time_spent_ms": t.c.time_spent_ms + ex.time_spent_ms,
            "recent": func.right(t.c.recent + ex.recent, RECENT),
            "last_attempt_at": func.greatest(t.c.last_attempt_at, ex.last_attempt_at),
        }))  # fmt: skip
    day = Day()
    day.add(fact)
    d = DailyStudy.__table__
    stmt_d = insert(DailyStudy).values(user_id=fact.user_id, dhaka_date=fact.effective_dhaka_date,
                                       track_enrolment_id=fact.track_enrolment_id, **vars(day))  # fmt: skip
    exd = stmt_d.excluded
    await session.execute(stmt_d.on_conflict_do_update(
        index_elements=["user_id", "track_enrolment_id", "dhaka_date"],
        set_={"answers": d.c.answers + exd.answers, "sessions": d.c.sessions + exd.sessions,
              "time_spent_ms": d.c.time_spent_ms + exd.time_spent_ms}))  # fmt: skip


async def topics(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID
) -> Sequence[TopicProgress]:
    stmt = select(TopicProgress).where(TopicProgress.user_id == user_id,
                                       TopicProgress.track_enrolment_id == enrolment_id)  # fmt: skip
    return (await session.scalars(stmt.execution_options(populate_existing=True))).all()


async def days(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID, since: date | None = None
) -> Sequence[DailyStudy]:
    stmt = select(DailyStudy).where(DailyStudy.user_id == user_id,
                                    DailyStudy.track_enrolment_id == enrolment_id)  # fmt: skip
    if since is not None:
        stmt = stmt.where(DailyStudy.dhaka_date >= since)
    return (await session.scalars(stmt.execution_options(populate_existing=True))).all()


async def replace(session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID,
                  topic_rows: list[dict[str, object]], day_rows: list[dict[str, object]]) -> None:  # fmt: skip
    """The rebuild's write: the (user, enrolment) rows are swapped in one transaction."""
    for model in (TopicProgress, DailyStudy):
        await session.execute(delete(model).where(model.user_id == user_id,
                                                  model.track_enrolment_id == enrolment_id))  # fmt: skip
    if topic_rows:
        await session.execute(insert(TopicProgress).values(topic_rows))
    if day_rows:
        await session.execute(insert(DailyStudy).values(day_rows))


async def sample(
    session: AsyncSession, bucket: int, buckets: int, limit: int
) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """The (user, enrolment) pairs with study days whose user hashes to ``bucket`` of
    ``buckets``: a stable 1% that rotates with the week (the rebuild audit)."""
    d = DailyStudy
    user_hash = func.hashtext(func.cast(d.user_id, Text)).op("&")(0x7FFFFFFF)
    stmt = (select(d.user_id, d.track_enrolment_id).distinct()
            .where(user_hash % buckets == bucket)
            .order_by(d.user_id, d.track_enrolment_id).limit(limit))  # fmt: skip
    return [(u, e) for u, e in (await session.execute(stmt)).all()]
