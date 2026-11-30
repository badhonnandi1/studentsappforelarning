"""The inbox read and mark-read (07 §D.5). Text follows the reader's language."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import time_id_after, time_id_cursor
from app.modules.plan.internal.models import Notification
from app.modules.plan.internal.repositories import inbox as repo


def _item(n: Notification, lang: str) -> dict[str, Any]:
    en = lang == "en"
    return {"id": n.id, "category": n.category, "title": n.title_en if en else n.title_bn,
            "body": n.body_en if en else n.body_bn, "deep_link": n.deep_link,
            "created_at": n.created_at, "read_at": n.read_at}  # fmt: skip


async def listing(
    session: AsyncSession, user_id: uuid.UUID, now: datetime, *, unread_only: bool,
    cursor: str | None, limit: int, lang: str,
) -> dict[str, Any]:  # fmt: skip
    after = time_id_after(cursor)
    async with session.begin():
        rows = await repo.page(session, user_id, now, unread_only=unread_only, after=after,
                               limit=limit + 1)  # fmt: skip
        unread = await repo.unread_count(session, user_id, now)
    more, rows = len(rows) > limit, rows[:limit]
    return {"items": [_item(n, lang) for n in rows], "unread_count": unread,
            "next_cursor": time_id_cursor(rows[-1].created_at, rows[-1].id) if more else None}  # fmt: skip


async def mark_read(
    session: AsyncSession, user_id: uuid.UUID, ids: list[uuid.UUID] | None, now: datetime
) -> None:
    async with session.begin():
        await repo.mark_read(session, user_id, ids, now)
