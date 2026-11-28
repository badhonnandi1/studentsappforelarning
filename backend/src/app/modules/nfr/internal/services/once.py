"""``claim_once``: a ``processed_events`` row keyed on a caller's dedupe key (01 §4.8 note).

The key becomes a UUIDv5 ``event_id`` under ``consumer = once:{scope}``, on the UTC day of
``now`` (the partition key). The claim therefore holds for that day; callers whose sends can
repeat across days put the day in the key (``remind:{user}:{date}``).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.nfr.internal.models import ProcessedEvent

NAMESPACE = uuid.UUID("0b5c8e4e-6a51-4c39-9f0e-2d1f8a7c3b10")


async def claim_once(session: AsyncSession, scope: str, key: str, now: datetime) -> bool:
    """True the first time ``(scope, key)`` is claimed today (UTC); False afterwards."""
    stmt = (
        insert(ProcessedEvent)
        .values(
            consumer=f"once:{scope}",
            event_id=uuid.uuid5(NAMESPACE, key),
            event_recorded_on=now.astimezone(UTC).date(),
        )
        .on_conflict_do_nothing()
        .returning(ProcessedEvent.event_id)
    )
    return (await session.execute(stmt)).scalar_one_or_none() is not None
