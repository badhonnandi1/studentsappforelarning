"""What PLAN needs to know about a recipient (R-03: PLAN never imports AUTH; AUTH registers
the loader at startup, as it does for the grants loader)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class Recipient:
    locale: Literal["bn", "en"]
    is_minor: bool  # non-critical pushes are held 22:00–07:00 Dhaka (v2 §7.4)


class RecipientLoader(Protocol):
    async def __call__(
        self, session: AsyncSession, user_ids: set[uuid.UUID], now: datetime
    ) -> dict[uuid.UUID, Recipient]: ...
