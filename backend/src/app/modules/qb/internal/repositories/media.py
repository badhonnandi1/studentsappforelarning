"""``qbank.question_media`` reads, and the text a version's media references live in."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.qb.internal.models import CqSubpart, QuestionMedia, QuestionVersion, QvContent


async def add(session: AsyncSession, row: QuestionMedia) -> QuestionMedia:
    session.add(row)
    await session.flush()
    return row


async def of_question(session: AsyncSession, question_id: uuid.UUID) -> list[QuestionMedia]:
    """Media attached to any version: a new version keeps using the files of earlier ones."""
    rows = await session.scalars(
        select(QuestionMedia)
        .join(QuestionVersion, QuestionVersion.id == QuestionMedia.question_version_id)
        .where(QuestionVersion.question_id == question_id)
        .order_by(QuestionMedia.created_at, QuestionMedia.id)
    )
    return list(rows)


def _texts(content: QvContent) -> Iterator[str]:
    yield from (t for t in (content.body, content.stimulus, content.explanation) if t)
    for option in content.options or []:
        yield from (str(v) for v in option.values() if isinstance(v, str))


async def version_texts(session: AsyncSession, version_id: uuid.UUID) -> list[str]:
    """Every authored text of the version (both languages, options and CQ subparts)."""
    contents = await session.scalars(
        select(QvContent).where(QvContent.question_version_id == version_id))  # fmt: skip
    out = [t for c in contents for t in _texts(c)]
    subparts = await session.scalars(
        select(CqSubpart).where(CqSubpart.question_version_id == version_id))  # fmt: skip
    for s in subparts:
        out.extend(t for t in (s.prompt_bn, s.prompt_en, s.model_answer_bn, s.model_answer_en)
                   if t)  # fmt: skip
    return out
