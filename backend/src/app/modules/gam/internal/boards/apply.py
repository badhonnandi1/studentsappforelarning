"""``gam.board.apply``: the batched consumer of ``reward.granted`` (07 §C.3, §C.7; 01 R20).

- Only XP rows with an enrolment count. Each lands on the boards of the period holding its
  ``recorded_at`` (weekly, monthly, all time) times the stored audiences of the learner's profile
  (national, district, institution), for the enrolment's track and exam year: 6–9 boards.
  Friends boards are computed at read.
- Users hidden by ``board_flags`` are skipped. Opted-out users are applied (they still see
  their own rank) and filtered at read.
- ``apply.lua`` makes each board exactly-once inside ``WINDOW`` (see the script).
- A fresh all-time national board whose users already had XP means Redis lost the boards:
  the track's current boards are rebuilt from the ledger (``gam.board.rebuild``).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.modules import auth, nfr
from app.modules.gam.contracts.events import REWARD_GRANTED
from app.modules.gam.internal.boards import keys
from app.modules.gam.internal.repositories import ledger, social
from app.modules.nfr.contracts.events import EventEnvelope

CONSUMER = "gam.board.apply"
REBUILD_KIND = "gam.board.rebuild"
SCRIPT = Path(__file__).with_name("apply.lua").read_text()
WINDOW = timedelta(hours=1)


@dataclass(frozen=True)
class Entry:
    user_id: uuid.UUID
    transaction_id: uuid.UUID
    enrolment_id: uuid.UUID
    amount: int
    recorded_at: datetime


@dataclass
class Board:
    key: str
    track: str
    period: keys.Period
    audience: str
    items: list[Entry] = field(default_factory=list)


def entries(events: Iterable[EventEnvelope]) -> list[Entry]:
    out = []
    for e in events:
        p = e.payload
        if e.type == REWARD_GRANTED and p["kind"] == "xp" and e.user_id and p["track_enrolment_id"]:
            out.append(Entry(e.user_id, uuid.UUID(p["transaction_id"]),
                             uuid.UUID(p["track_enrolment_id"]), int(p["amount"]),
                             datetime.fromisoformat(p["recorded_at"])))  # fmt: skip
    return out


def track_matches(track: str, wanted: str | None) -> bool:
    """``wanted`` is ``{track_id}.{exam_year}``, a bare ``{track_id}`` (every year) or None."""
    return wanted is None or track == wanted or track.split(".", 1)[0] == wanted


async def plan(
    session: AsyncSession, rows: list[Entry], *, period: keys.Period | None = None,
    track: str | None = None, ignore_hidden: bool = False,
) -> dict[str, Board]:  # fmt: skip
    """Boards → entries in ledger order; ``period`` and ``track`` narrow it (the rebuild)."""
    users = {r.user_id for r in rows}
    enrolments = await auth.get_enrolments(session, {r.enrolment_id for r in rows})
    profiles = await auth.get_board_profiles(session, users)
    hidden = set() if ignore_hidden else await social.hidden(session, users)
    boards: dict[str, Board] = {}
    for r in sorted(rows, key=lambda r: keys.position(r.recorded_at, r.transaction_id)):
        enrolment, profile = enrolments.get(r.enrolment_id), profiles.get(r.user_id)
        if enrolment is None or r.user_id in hidden:
            continue
        t = keys.track_part(enrolment.track_id, enrolment.exam_year)
        if not track_matches(t, track):
            continue
        where = keys.audiences(profile.district_id if profile else None,
                               profile.institution_id if profile else None)  # fmt: skip
        for name in (period.name,) if period else keys.PERIODS:
            p = keys.period_of(name, r.recorded_at)
            for audience, audience_id in where:
                key = keys.board_key(p, t, audience, audience_id)
                boards.setdefault(key, Board(key, t, p, audience)).items.append(r)
    return boards


async def push(redis: Redis, boards: dict[str, Board]) -> dict[str, tuple[int, bool]]:
    """Run the script per board in one pipeline: board → (applied, fresh)."""
    window = WINDOW // timedelta(microseconds=1)
    async with redis.pipeline(transaction=False) as pipe:
        for b in boards.values():
            flat: list[str | int] = []
            for r in b.items:
                flat += [keys.position(r.recorded_at, r.transaction_id), keys.micros(r.recorded_at),
                         str(r.user_id), r.amount]  # fmt: skip
            pipe.eval(SCRIPT, 2, b.key, keys.marker_key(b.key), b.period.expire_at() or 0,
                      window, *flat)  # fmt: skip
        results = await pipe.execute()
    return {k: (int(a), bool(f)) for k, (a, f) in zip(boards, results, strict=True)}


async def _lost(session: AsyncSession, board: Board) -> bool:
    first = min(r.recorded_at for r in board.items)
    return await ledger.has_xp_before(session, {r.user_id for r in board.items}, first)


async def apply_entries(session: AsyncSession, rows: list[Entry], now: datetime) -> int:
    """Apply in the caller's transaction (for the rebuild enqueue); the board entries applied."""
    if not rows:
        return 0
    boards = await plan(session, rows)
    done = await push(get_redis(), boards)
    tracks = {b.track for k, b in boards.items() if done[k][1] and b.period.name == "all_time"
              and b.audience == "national" and await _lost(session, b)}  # fmt: skip
    for t in tracks:
        for name in keys.PERIODS:
            p = keys.period_of(name, now)
            await nfr.enqueue(session, REBUILD_KIND, {"period": name, "period_key": p.key,
                              "track": t}, now=now, queue="gam",
                              dedupe_key=f"lb-rebuild:{name}:{p.key}:{t}:{now:%Y%m%d%H}")  # fmt: skip
    return sum(applied for applied, _ in done.values())


@nfr.consumer(CONSUMER, [REWARD_GRANTED], queue="gam")
async def on_rewards(session: AsyncSession, events: list[EventEnvelope]) -> None:
    await apply_entries(session, entries(events), datetime.now(UTC))
