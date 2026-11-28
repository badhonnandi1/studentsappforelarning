"""PLAN's recipient loader: locale and minor status, nothing else (no phone, no name)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.internal.models import User
from app.modules.auth.internal.services.summary import is_minor
from app.modules.plan.contracts.recipients import Recipient


async def load_recipients(
    session: AsyncSession, user_ids: set[uuid.UUID], now: datetime
) -> dict[uuid.UUID, Recipient]:
    rows = await session.scalars(select(User).where(User.id.in_(user_ids),
                                                    User.deleted_at.is_(None)))  # fmt: skip
    return {u.id: Recipient("en" if u.locale == "en" else "bn", is_minor(u, now)) for u in rows}
