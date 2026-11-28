"""Render bookkeeping: reusable finished renders and ``rendering_failures``."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import func, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.qb.internal.models import QuestionVersion, QvContent, RenderingFailure


async def finished(
    session: AsyncSession, keys: Iterable[tuple[str, bytes]], exclude: uuid.UUID
) -> dict[tuple[str, bytes], QvContent]:
    """Rendered content of another version with the same ``(lang, content_sha256)``."""
    wanted = list(keys)
    if not wanted:
        return {}
    stmt = (
        select(QvContent)
        .join(QuestionVersion, QuestionVersion.id == QvContent.question_version_id)
        .where(
            tuple_(QvContent.lang, QvContent.content_sha256).in_(wanted),
            QvContent.question_version_id != exclude,
            QvContent.rendered_html.is_not(None),
            QuestionVersion.render_status == "done",
        )
    )
    return {(row.lang, row.content_sha256): row for row in (await session.scalars(stmt)).all()}


async def resolve_failures(session: AsyncSession, version_id: uuid.UUID) -> None:
    await session.execute(
        update(RenderingFailure)
        .where(
            RenderingFailure.question_version_id == version_id,
            RenderingFailure.resolved_at.is_(None),
        )
        .values(resolved_at=func.now())
    )
