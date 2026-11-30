"""``preferences.usual_study_hour``: the nightly upsert and the reads the reminder uses."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.plan.internal.models import Preference


async def upsert(
    session: AsyncSession, hours: Sequence[tuple[uuid.UUID, int]], now: datetime
) -> None:
    if not hours:
        return
    stmt = insert(Preference).values([{"user_id": u, "usual_study_hour": h, "updated_at": now}
                                      for u, h in hours])  # fmt: skip
    await session.execute(stmt.on_conflict_do_update(
        index_elements=["user_id"],
        set_={"usual_study_hour": stmt.excluded.usual_study_hour, "updated_at": now},
        where=Preference.usual_study_hour.is_distinct_from(stmt.excluded.usual_study_hour),
    ))  # fmt: skip


async def of(session: AsyncSession, user_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, int]:
    rows = await session.execute(select(Preference.user_id, Preference.usual_study_hour).where(
        Preference.user_id.in_(user_ids), Preference.usual_study_hour.is_not(None)))  # fmt: skip
    return {u: h for u, h in rows.all() if h is not None}


async def at_hour(
    session: AsyncSession, hour: int, after: uuid.UUID | None, limit: int
) -> list[uuid.UUID]:
    """Users whose usual hour is ``hour``, in id order (``ix_preferences_study_hour``)."""
    stmt = select(Preference.user_id).where(Preference.usual_study_hour == hour)
    if after is not None:
        stmt = stmt.where(Preference.user_id > after)
    return list((await session.scalars(stmt.order_by(Preference.user_id).limit(limit))).all())
