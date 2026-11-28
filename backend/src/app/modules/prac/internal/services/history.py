"""The learner's history as composers see it: last attempt per question, open mistakes.

Both read tables that arrive in step 3 (``attempt_answers``, ``mistake_entries``, 07 §C.1).
Until then they report no history, so every item is "unseen" and no mistake slot is filled.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession


async def last_attempts(
    session: AsyncSession, user_id: uuid.UUID, question_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, datetime]:
    del session, user_id, question_ids
    return {}


async def open_mistakes(
    session: AsyncSession, user_id: uuid.UUID, subject_node_id: uuid.UUID | None, limit: int
) -> list[uuid.UUID]:
    """Question ids of open notebook entries, oldest first."""
    del session, user_id, subject_node_id, limit
    return []
