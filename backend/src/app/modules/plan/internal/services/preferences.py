"""Notification preferences (07 §D.5; 01 §3.4 ``preferences``).

API categories map to stored notice categories: ``results`` covers ``result`` and
``correction``. ``payment`` and everything without a toggle (``system`` carries security
notices) are always on. Opt-outs are stored as ``{"content": false}``. Quiet hours are shown
as ``null`` when they are off (stored as equal start and end).
"""

from __future__ import annotations

import uuid
from datetime import datetime, time
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.modules.plan.internal.models import Preference
from app.modules.plan.internal.services.quiet_hours import Window

TOGGLES = {"streak": ("streak",), "exam": ("exam",), "results": ("result", "correction"),
           "content": ("content",), "payment": ("payment",)}  # fmt: skip
ALWAYS_ON = frozenset({"payment"})
DEFAULT_QUIET: Window = (time(22, 0), time(7, 0))
OFF = time(0, 0)


async def row(session: AsyncSession, user_id: uuid.UUID) -> Preference | None:
    return await session.get(Preference, user_id)


def quiet_of(pref: Preference | None) -> Window | None:
    window = DEFAULT_QUIET if pref is None else (pref.quiet_start, pref.quiet_end)
    return None if window[0] == window[1] else window


def wants(pref: Preference | None, category: str) -> bool:
    """Whether pushes of ``category`` are on (the inbox row is written regardless)."""
    if pref is None:
        return True
    if not pref.push_enabled:
        return False
    toggle = next((k for k, cats in TOGGLES.items() if category in cats), None)
    return toggle is None or toggle in ALWAYS_ON or pref.categories.get(toggle, True)


def _hhmm(t: time) -> str:
    return t.strftime("%H:%M")


def view(pref: Preference | None) -> dict[str, Any]:
    quiet = quiet_of(pref)
    opted = pref.categories if pref else {}
    return {"push_enabled": pref.push_enabled if pref else True,
            "quiet_start": _hhmm(quiet[0]) if quiet else None,
            "quiet_end": _hhmm(quiet[1]) if quiet else None,
            "categories": {k: k in ALWAYS_ON or opted.get(k, True) for k in TOGGLES}}  # fmt: skip


async def update(
    session: AsyncSession, user_id: uuid.UUID, *, push_enabled: bool, quiet: Window | None,
    categories: dict[str, bool], now: datetime,
) -> dict[str, Any]:  # fmt: skip
    off = [k for k in ALWAYS_ON if categories.get(k) is False]
    if off:
        raise ValidationAppError("Payment notices cannot be turned off", code="category_always_on")
    start, end = quiet or (OFF, OFF)
    values = {"push_enabled": push_enabled, "quiet_start": start, "quiet_end": end,
              "categories": {k: v for k, v in categories.items() if not v}, "updated_at": now}  # fmt: skip
    async with session.begin():
        stmt = insert(Preference).values(user_id=user_id, **values)
        await session.execute(stmt.on_conflict_do_update(index_elements=["user_id"], set_=values))
        saved = await session.get(Preference, user_id, populate_existing=True)
        return view(saved)


async def read(session: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    async with session.begin():
        return view(await row(session, user_id))
