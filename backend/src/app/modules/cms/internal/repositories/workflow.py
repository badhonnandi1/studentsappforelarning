"""Workflow events (the per-question trail) and key verifications."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules.cms.internal.models import KeyVerification, WorkflowEvent


async def add_event(
    session: AsyncSession,
    question_id: uuid.UUID,
    version_id: uuid.UUID | None,
    transition: tuple[str | None, str],
    actor_id: uuid.UUID,
    *,
    now: datetime,
    note: str | None = None,
) -> None:
    session.add(WorkflowEvent(
        id=uuid7(), question_id=question_id, question_version_id=version_id,
        from_status=transition[0], to_status=transition[1], actor_id=actor_id, note=note,
        created_at=now,
    ))  # fmt: skip
    await session.flush()


async def events_of(session: AsyncSession, question_id: uuid.UUID) -> list[WorkflowEvent]:
    stmt = select(WorkflowEvent).where(WorkflowEvent.question_id == question_id)
    return list((await session.scalars(stmt.order_by(WorkflowEvent.created_at,
                                                     WorkflowEvent.id))).all())  # fmt: skip


async def add_verification(
    session: AsyncSession,
    version_id: uuid.UUID,
    author_id: uuid.UUID,
    verifier_id: uuid.UUID,
    *,
    role: str,
    entered_key: dict[str, Any],
    matches: bool,
    now: datetime,
) -> KeyVerification:
    row = KeyVerification(
        id=uuid7(), question_version_id=version_id, author_id=author_id, verifier_id=verifier_id,
        role=role, entered_key=entered_key, matches=matches, created_at=now,
    )  # fmt: skip
    session.add(row)
    await session.flush()
    return row


async def verifications_of(session: AsyncSession, version_id: uuid.UUID) -> list[KeyVerification]:
    stmt = select(KeyVerification).where(KeyVerification.question_version_id == version_id)
    return list((await session.scalars(stmt.order_by(KeyVerification.created_at))).all())
