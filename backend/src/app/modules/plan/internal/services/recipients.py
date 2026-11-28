"""The registered recipient loader (AUTH's, at startup)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.plan.contracts.recipients import Recipient, RecipientLoader

_loader: RecipientLoader | None = None


def set_recipient_loader(loader: RecipientLoader | None) -> None:
    global _loader
    _loader = loader


async def load(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> Recipient | None:
    """None when the user is gone (deleted accounts get no push)."""
    if _loader is None:
        raise RuntimeError("No recipient loader registered (AUTH startup registers it)")
    return (await _loader(session, {user_id}, now)).get(user_id)
