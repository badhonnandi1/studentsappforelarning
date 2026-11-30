"""``gam.board.rebuild``: boards recomputed from the ledger (07 §C.3, §C.7; 01 R20, F.1 #8).

- Each hash partition's XP rows in the period's ``recorded_at`` window are streamed page by
  page and planned exactly as the consumer plans them (same enrolment, profile and hidden
  rules), so a rebuild equals the incremental state.
- New sorted sets are written to temp keys, then one MULTI renames them over the live keys,
  seeds each marker with the positions inside the apply window, and deletes boards of the
  period (and track) that no longer have rows, e.g. a user hidden since.
- XP that the consumer applied to the old keys while the scan ran is re-applied through the
  script for the last ``CATCH_UP``; the marker makes that exactly-once.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.redis import get_redis
from app.modules.gam.internal.boards import keys
from app.modules.gam.internal.boards.apply import REBUILD_KIND, WINDOW, Entry, plan, push
from app.modules.gam.internal.repositories import ledger
from app.modules.nfr.contracts.jobs import JobContext

KIND = REBUILD_KIND
PARTITIONS, PAGE = 64, 2000
CATCH_UP = timedelta(minutes=10)
CHUNK = 1000
Scores = dict[str, dict[str, float]]


async def _pages(
    session: AsyncSession, starts: datetime | None, ends: datetime | None
) -> AsyncIterator[list[Entry]]:
    for n in range(PARTITIONS):
        after = None
        while True:
            rows = await ledger.xp_page(session, n, starts, ends, after, PAGE)
            batch = [Entry(u, i, e, a, r) for u, i, e, a, r in rows if e is not None]
            if batch:
                yield batch
            if len(rows) < PAGE:
                break
            after = (rows[-1][4], rows[-1][1])


def _prune(recent: dict[str, float]) -> None:
    floor = max(recent.values(), default=0) - WINDOW // timedelta(microseconds=1)
    for pos in [p for p, at in recent.items() if at <= floor]:
        del recent[pos]


async def _swap(redis: Redis, period: keys.Period, track: str | None, sums: Scores,
                recent: Scores) -> None:  # fmt: skip
    part = "*" if track is None else track if "." in track else f"{track}.*"
    pattern = f"lb:{period.name}:{period.key}:{part}:*"
    existing = {k.decode() async for k in redis.scan_iter(match=pattern, count=1000)}
    tag = uuid7().hex
    temp = {key: f"lb:tmp:{tag}:{key.removeprefix('lb:')}" for key in sums}
    async with redis.pipeline(transaction=False) as pipe:
        for key, scores in sums.items():
            items = list(scores.items())
            for i in range(0, len(items), CHUNK):
                pipe.zadd(temp[key], dict(items[i : i + CHUNK]))
        await pipe.execute()
    expire = period.expire_at()
    async with redis.pipeline(transaction=True) as tx:
        for key in sums:
            marker = keys.marker_key(key)
            tx.rename(temp[key], key)
            tx.delete(marker)
            tx.zadd(marker, recent[key])
            if expire:
                tx.expireat(key, expire)
                tx.expireat(marker, expire)
        for stale in existing - sums.keys():
            tx.delete(stale, keys.marker_key(stale))
        await tx.execute()


async def rebuild(
    session: AsyncSession, period: keys.Period, track: str | None, now: datetime
) -> int:
    """Rebuild one period's boards (one track's, or all); the number of boards written."""
    sums: Scores = defaultdict(dict)
    recent: Scores = defaultdict(dict)
    async for rows in _pages(session, period.starts, period.ends):
        for key, board in (await plan(session, rows, period=period, track=track)).items():
            for r in board.items:
                member = str(r.user_id)
                sums[key][member] = sums[key].get(member, 0) + r.amount
                recent[key][keys.position(r.recorded_at, r.transaction_id)] = keys.micros(
                    r.recorded_at
                )
            if len(recent[key]) > 4 * PAGE:
                _prune(recent[key])
    for marks in recent.values():
        _prune(marks)
    redis = get_redis()
    await _swap(redis, period, track, sums, recent)
    since = now - CATCH_UP if period.starts is None else max(period.starts, now - CATCH_UP)
    caught = [r async for page in _pages(session, since, period.ends) for r in page]
    if caught:
        await push(redis, await plan(session, caught, period=period, track=track))
    return len(sums)


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    name = payload["period"]
    key = payload.get("period_key")
    period = keys.parse_period(name, key) if key else keys.period_of(name, ctx.now)
    await rebuild(ctx.session, period, payload.get("track"), ctx.now)
