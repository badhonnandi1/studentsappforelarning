"""``gam.board.rollover`` (07 §C.3, §C.7): daily at 00:05 Dhaka; on a Saturday the week that
just closed, on the 1st the month, is frozen into ``leaderboard_snapshots``.

The closed period is first rebuilt from the ledger, so the snapshot holds XP recorded before
the close even when it was delivered late or Redis drifted. Then the top 100 of every national
and district board (01: institution and friends boards are not snapshotted) is written once;
a rerun finds the rows and changes nothing. The board keys keep their TTLs (``keys.KEEP``).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.modules import nfr
from app.modules.gam.internal.boards import keys
from app.modules.gam.internal.boards.read import TOP, decode
from app.modules.gam.internal.boards.rebuild import rebuild
from app.modules.gam.internal.repositories import social
from app.modules.nfr.contracts.jobs import JobContext
from app.shared.dhaka_date import DHAKA, dhaka_date

KIND = "gam.board.rollover"
PERIODIC = nfr.Periodic(KIND, "gam", nfr.daily_dhaka(time(0, 5), "gam-board-rollover"))
SNAPSHOT_AUDIENCES = ("national", "district")


def closed_on(today: date) -> list[keys.Period]:
    """The periods that closed at the midnight starting ``today``."""
    last_moment = datetime.combine(today, time(0), DHAKA) - timedelta(microseconds=1)
    out = []
    if today.weekday() == keys.SATURDAY:
        out.append(keys.period_of("weekly", last_moment))
    if today.day == 1:
        out.append(keys.period_of("monthly", last_moment))
    return out


async def close(session: AsyncSession, period: keys.Period, now: datetime) -> int:
    """Rebuild then snapshot one closed period; the number of snapshots written."""
    await rebuild(session, period, None, now)
    redis, written = get_redis(), 0
    for audience in SNAPSHOT_AUDIENCES:
        pattern = f"lb:{period.name}:{period.key}:*:{audience}:*"
        async for raw in redis.scan_iter(match=pattern, count=1000):
            key = raw.decode()
            _, _, _, track, _, audience_id = key.split(":", 5)
            top = decode(await redis.zrevrange(key, 0, TOP - 1, withscores=True))
            entries = [{"user_id": m, "xp": s} for m, s in top]
            name = keys.board_name(period, track, audience, audience_id)
            written += await social.save_snapshot(session, name, period.key,
                                                  period.ends or now, entries)  # fmt: skip
    return written


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    if payload.get("period") and payload.get("period_key"):
        periods = [keys.parse_period(payload["period"], payload["period_key"])]
    else:
        periods = closed_on(dhaka_date(ctx.now))
    for period in periods:
        await close(ctx.session, period, ctx.now)
