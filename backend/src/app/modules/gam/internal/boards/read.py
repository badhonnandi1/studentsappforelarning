"""``GET /v1/leaderboards`` (07 §D.3, §C.11; NFR-07): top 100, the viewer's rank ± 5.

- Rows carry only ``rank, first_name, institution_name, xp, is_self``.
- Opted-out users are left out of every other learner's lists; their own view still shows
  them (top and rank), counted as if they were visible. Ranks of everyone else skip opted-out users: the raw rank minus
  the opted-out users above (``ZMSCORE`` over the opt-out set).
- Equal XP keeps the sorted-set order (members in reverse byte order).
- Friends: the viewer's live friends plus the viewer, scored from the national board.
- A closed period reads ``leaderboard_snapshots`` (national and district only; other
  audiences of a closed period are empty).
- District and institution need the profile field, else 422 ``profile_incomplete``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, cast

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.redis import get_redis
from app.modules import auth
from app.modules.gam.internal.boards import keys
from app.modules.gam.internal.repositories import social

TOP, AROUND, CHUNK = 100, 5, 200
Ranked = list[tuple[str, int]]  # (member, xp), best first


def _audience_id(audience: str, profile: auth.BoardProfile | None) -> str:
    if audience in ("national", "friends"):
        return "all"
    value = getattr(profile, f"{audience}_id", None) if profile else None
    if value is None:
        raise ValidationAppError(f"The profile has no {audience}", code="profile_incomplete")
    return str(value)


def decode(rows: Any) -> Ranked:
    """redis-py types replies loosely; a ``withscores`` range is ``[(bytes, float)]``."""
    return [(m.decode(), int(s)) for m, s in rows]


def _near(window: Ranked, viewer: str, skip: set[str], rank: int) -> list[tuple[str, int, int]]:
    seen = [(m, s) for m, s in window if m == viewer or m not in skip]
    at = next(i for i, (m, _) in enumerate(seen) if m == viewer)
    lo = max(0, at - AROUND)
    return [(m, s, rank + i - at) for i, (m, s) in enumerate(seen[lo : at + AROUND + 1], start=lo)]


def _from_list(ordered: Ranked, viewer: str, skip: set[str]) -> tuple[Ranked, Any]:
    mine = [(m, s) for m, s in ordered if m == viewer or m not in skip]
    top = mine[:TOP]
    at = next((i for i, (m, _) in enumerate(mine) if m == viewer), None)
    if at is None:
        return top, (None, 0, [])
    return top, (at + 1, mine[at][1], _near(mine, viewer, skip, at + 1))


async def _live(redis: Redis, key: str, viewer: str, skip: set[str]) -> tuple[Ranked, Any]:
    top: Ranked = []
    start = 0
    while len(top) < TOP:
        chunk = decode(await redis.zrevrange(key, start, start + CHUNK - 1, withscores=True))
        top += [(m, s) for m, s in chunk if m == viewer or m not in skip]
        if len(chunk) < CHUNK:
            break
        start += CHUNK
    score, found = await redis.zscore(key, viewer), await redis.zrevrank(key, viewer)
    if score is None or found is None:
        return top[:TOP], (None, 0, [])
    raw = int(cast(int, found))
    others = sorted(skip - {viewer})
    above = 0
    if others:
        scores = await redis.zmscore(key, others)
        above = sum(1 for m, s in zip(others, scores, strict=True)
                    if s is not None and (s > score or (s == score and m > viewer)))  # fmt: skip
    rank, pad = raw + 1 - above, AROUND + min(len(others), 50)
    window = decode(await redis.zrevrange(key, max(0, raw - pad), raw + pad, withscores=True))
    return top[:TOP], (rank, int(score), _near(window, viewer, skip, rank))


async def _friends(session: AsyncSession, redis: Redis, key: str, viewer: uuid.UUID) -> Ranked:
    members = sorted(str(f) for f in await social.friend_ids(session, viewer) | {viewer})
    scores = await redis.zmscore(key, members)
    found = [(m, int(s)) for m, s in zip(members, scores, strict=True) if s is not None]
    return sorted(found, key=lambda x: (x[1], x[0]), reverse=True)


async def board_view(
    session: AsyncSession, viewer: uuid.UUID, *, period: keys.PeriodName, track_id: uuid.UUID,
    exam_year: int, audience: keys.Audience, period_key: str | None, now: datetime, lang: str,
) -> dict[str, Any]:  # fmt: skip
    current = keys.period_of(period, now)
    p = keys.parse_period(period, period_key) if period_key else current
    if p.starts is not None and p.starts > now:
        raise ValidationAppError("That period has not started", code="invalid_period_key")
    profile = (await auth.get_board_profiles(session, [viewer], lang=lang)).get(viewer)
    track, audience_id = keys.track_part(track_id, exam_year), _audience_id(audience, profile)
    skip = {str(u) for u in await auth.get_board_opt_outs(session)}
    me_id, redis = str(viewer), get_redis()
    if p.key != current.key:  # closed
        entries = await social.snapshot(
            session, keys.board_name(p, track, audience, audience_id), p.key
        )
        gone = {str(u) for u in await social.hidden(session)}  # hidden since the close
        ordered = [(e["user_id"], int(e["xp"])) for e in entries or [] if e["user_id"] not in gone]
        top, me = _from_list(ordered if audience in ("national", "district") else [], me_id, skip)
    elif audience == "friends":
        key = keys.board_key(p, track, "national", "all")
        top, me = _from_list(await _friends(session, redis, key, viewer), me_id, skip)
    else:
        top, me = await _live(redis, keys.board_key(p, track, audience, audience_id), me_id, skip)
    rank, xp, near = me
    ids = {uuid.UUID(m) for m, _ in top} | {uuid.UUID(m) for m, _, _ in near}
    names = await auth.get_board_profiles(session, ids, lang=lang)

    def row(member: str, score: int, at: int) -> dict[str, Any]:
        who = names.get(uuid.UUID(member))
        return {"rank": at, "first_name": who.first_name if who else None, "xp": score,
                "institution_name": who.institution_name if who else None,
                "is_self": member == me_id}  # fmt: skip

    hidden = viewer in await social.hidden(session, [viewer])
    return {
        "board": {"period": p.name, "period_key": p.key, "audience": audience,
                  "label": "self_reported" if audience == "institution" else None,
                  "closes_at": p.ends if p.key == current.key else None},
        "top": [row(m, s, i) for i, (m, s) in enumerate(top, start=1)],
        "me": {"rank": rank, "xp": xp, "neighbours": [row(m, s, r) for m, s, r in near],
               "visible": bool(profile and profile.visible) and not hidden},
    }  # fmt: skip


async def leaderboard(session: AsyncSession, viewer: uuid.UUID, **query: Any) -> dict[str, Any]:
    """``board_view`` in its own read transaction (the route's entry point)."""
    async with session.begin():
        return await board_view(session, viewer, **query)
