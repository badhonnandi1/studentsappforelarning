"""Questions and versions: get, lock, open and published version, next version number."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.qb.internal.models import (
    CqSubpart,
    Question,
    QuestionNodeMap,
    QuestionVersion,
    QvContent,
    RubricPoint,
)

OPEN = ("draft", "in_review", "verified")


async def get(session: AsyncSession, question_id: uuid.UUID) -> Question | None:
    return await session.get(Question, question_id)


async def lock(session: AsyncSession, question_id: uuid.UUID) -> Question | None:
    stmt = select(Question).where(Question.id == question_id).with_for_update()
    stmt = stmt.execution_options(populate_existing=True)
    return (await session.execute(stmt)).scalar_one_or_none()


async def get_version(session: AsyncSession, version_id: uuid.UUID) -> QuestionVersion | None:
    return await session.get(QuestionVersion, version_id)


async def lock_version(session: AsyncSession, version_id: uuid.UUID) -> QuestionVersion | None:
    stmt = select(QuestionVersion).where(QuestionVersion.id == version_id).with_for_update()
    stmt = stmt.execution_options(populate_existing=True)
    return (await session.execute(stmt)).scalar_one_or_none()


async def versions_of(session: AsyncSession, question_id: uuid.UUID) -> list[QuestionVersion]:
    stmt = (
        select(QuestionVersion)
        .where(QuestionVersion.question_id == question_id)
        .order_by(QuestionVersion.version_no.desc())
    )
    return list((await session.scalars(stmt)).all())


async def next_version_no(session: AsyncSession, question_id: uuid.UUID) -> int:
    stmt = select(func.coalesce(func.max(QuestionVersion.version_no), 0) + 1).where(
        QuestionVersion.question_id == question_id
    )
    return int((await session.execute(stmt)).scalar_one())


async def version_in(
    session: AsyncSession, question_id: uuid.UUID, statuses: Sequence[str]
) -> QuestionVersion | None:
    """The newest version of the question in one of ``statuses``."""
    stmt = (
        select(QuestionVersion)
        .where(QuestionVersion.question_id == question_id, QuestionVersion.status.in_(statuses))
        .order_by(QuestionVersion.version_no.desc())
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def content_of(session: AsyncSession, version_id: uuid.UUID) -> list[QvContent]:
    stmt = select(QvContent).where(QvContent.question_version_id == version_id)
    return list((await session.scalars(stmt.order_by(QvContent.lang))).all())


async def subparts_of(
    session: AsyncSession, version_id: uuid.UUID
) -> list[tuple[CqSubpart, list[RubricPoint]]]:
    stmt = select(CqSubpart).where(CqSubpart.question_version_id == version_id)
    parts = list((await session.scalars(stmt.order_by(CqSubpart.ordinal))).all())
    if not parts:
        return []
    rubric = select(RubricPoint).where(RubricPoint.subpart_id.in_([p.id for p in parts]))
    points = list((await session.scalars(rubric.order_by(RubricPoint.ordinal))).all())
    return [(p, [r for r in points if r.subpart_id == p.id]) for p in parts]


async def node_map(session: AsyncSession, question_id: uuid.UUID) -> list[QuestionNodeMap]:
    stmt = select(QuestionNodeMap).where(QuestionNodeMap.question_id == question_id)
    return list((await session.scalars(stmt)).all())
