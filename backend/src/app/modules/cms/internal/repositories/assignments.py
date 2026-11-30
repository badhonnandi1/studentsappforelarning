"""Review assignments: queues by assignee, open work per question, and load per reviewer."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.cms.internal.models import ReviewAssignment
from app.modules.cms.internal.models.workflow import OPEN


async def add(session: AsyncSession, row: ReviewAssignment) -> ReviewAssignment:
    session.add(row)
    await session.flush()
    return row


async def open_for(
    session: AsyncSession, question_id: uuid.UUID, kinds: Collection[str], *, lock: bool = False
) -> list[ReviewAssignment]:
    stmt = select(ReviewAssignment).where(
        ReviewAssignment.question_id == question_id,
        ReviewAssignment.kind.in_(kinds),
        ReviewAssignment.status.in_(OPEN),
    )
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    return list((await session.scalars(stmt.order_by(ReviewAssignment.assigned_at))).all())


async def finish(
    session: AsyncSession, ids: Sequence[uuid.UUID], status: str, *, now: datetime
) -> None:
    """Close assignments as ``done`` or ``cancelled``."""
    if ids:
        await session.execute(
            update(ReviewAssignment)
            .where(ReviewAssignment.id.in_(ids))
            .values(status=status, completed_at=now)
            .execution_options(synchronize_session="fetch")
        )


async def load(
    session: AsyncSession, user_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[int, datetime | None]]:
    """Per user: open assignments now, and when they were last given one (any status)."""
    if not user_ids:
        return {}
    is_open = ReviewAssignment.status.in_(OPEN)
    stmt = (
        select(
            ReviewAssignment.assignee_id,
            func.count().filter(is_open),
            func.max(ReviewAssignment.assigned_at),
        )
        .where(ReviewAssignment.assignee_id.in_(user_ids))
        .group_by(ReviewAssignment.assignee_id)
    )
    rows = (await session.execute(stmt)).all()
    return {u: (int(n), last) for u, n, last in rows if u is not None}


async def queue(
    session: AsyncSession,
    assignee_id: uuid.UUID,
    *,
    kind: str | None,
    status: str,
    after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[ReviewAssignment]:
    """My queue, soonest due first; keyset on ``(due_at, id)``."""
    stmt = select(ReviewAssignment).where(
        ReviewAssignment.assignee_id == assignee_id, ReviewAssignment.status == status
    )
    if kind is not None:
        stmt = stmt.where(ReviewAssignment.kind == kind)
    if after is not None:
        due, last_id = after
        stmt = stmt.where(
            (ReviewAssignment.due_at > due)
            | ((ReviewAssignment.due_at == due) & (ReviewAssignment.id > last_id))
        )
    stmt = stmt.order_by(ReviewAssignment.due_at, ReviewAssignment.id).limit(limit)
    return list((await session.scalars(stmt)).all())


async def stale(
    session: AsyncSession, before: datetime, kinds: Collection[str], limit: int
) -> list[ReviewAssignment]:
    """Open assignments untouched since ``before`` (or unassigned), oldest first, locked."""
    stmt = (
        select(ReviewAssignment)
        .where(
            ReviewAssignment.status == "open",
            ReviewAssignment.kind.in_(kinds),
            ReviewAssignment.question_id.is_not(None),
            (ReviewAssignment.assigned_at < before) | ReviewAssignment.assignee_id.is_(None),
        )
        .order_by(ReviewAssignment.assigned_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    return list((await session.scalars(stmt)).all())
