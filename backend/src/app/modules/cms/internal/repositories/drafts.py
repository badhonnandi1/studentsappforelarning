"""Editor drafts: one autosave per (question, editor)."""

from __future__ import annotations

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cms.internal.models import EditorDraft


async def get(
    session: AsyncSession, question_id: uuid.UUID, editor_id: uuid.UUID, *, lock: bool = False
) -> EditorDraft | None:
    stmt = select(EditorDraft).where(
        EditorDraft.question_id == question_id, EditorDraft.editor_id == editor_id
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return (await session.execute(stmt)).scalar_one_or_none()


async def remove(session: AsyncSession, question_id: uuid.UUID, editor_id: uuid.UUID) -> None:
    await session.execute(
        delete(EditorDraft).where(
            EditorDraft.question_id == question_id, EditorDraft.editor_id == editor_id
        )
    )
