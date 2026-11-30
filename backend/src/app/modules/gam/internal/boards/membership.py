"""Take one learner off the live boards, or put them back (07 §C.3 flags review).

Hiding removes the member from the current period's boards of every audience their ledger
rows map to; ``apply`` skips them from then on. Showing re-plans their rows of each current
period with the consumer's rules, sets the totals, and adds the positions inside the apply
window to the markers so a redelivered entry is not counted again. Closed periods keep their
snapshots; the read leaves hidden learners out of those.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.modules.gam.internal.boards import keys
from app.modules.gam.internal.boards.apply import WINDOW, Board, Entry, plan
from app.modules.gam.internal.repositories import ledger


async def _boards(session: AsyncSession, user_id: uuid.UUID, now: datetime,
                  *, everyone: bool) -> dict[str, Board]:  # fmt: skip
    """The user's current-period boards. ``everyone`` plans as if not hidden (to drop them)."""
    out: dict[str, Board] = {}
    for name in keys.PERIODS:
        period = keys.period_of(name, now)
        rows = [Entry(u, i, e, a, r) for u, i, e, a, r in
                await ledger.xp_rows_of(session, user_id, period.starts, period.ends) if e]  # fmt: skip
        out |= await plan(session, rows, period=period, ignore_hidden=everyone)
    return out


async def drop(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    boards = await _boards(session, user_id, now, everyone=True)
    async with get_redis().pipeline(transaction=False) as pipe:
        for key in boards:
            pipe.zrem(key, str(user_id))
        await pipe.execute()
    return len(boards)


async def restore(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    boards = await _boards(session, user_id, now, everyone=False)
    floor = now - WINDOW
    async with get_redis().pipeline(transaction=True) as tx:
        for key, b in boards.items():
            tx.zadd(key, {str(user_id): sum(r.amount for r in b.items)})
            recent = {keys.position(r.recorded_at, r.transaction_id): keys.micros(r.recorded_at)
                      for r in b.items if r.recorded_at >= floor}  # fmt: skip
            if recent:
                tx.zadd(keys.marker_key(key), recent)
            if expire := b.period.expire_at():
                tx.expireat(key, expire)
        await tx.execute()
    return len(boards)
