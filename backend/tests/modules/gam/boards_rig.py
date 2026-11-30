"""Leaderboard test rig: a track, two districts and a school; learners with a profile and an
enrolment; XP written to the ledger and handed to the consumer as it would be."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules.auth.internal.models import (
    District,
    Institution,
    PrivacySetting,
    Profile,
    TrackEnrolment,
)
from app.modules.gam.internal.boards import keys, read
from app.modules.gam.internal.boards.apply import Entry, apply_entries
from app.modules.gam.internal.models import BoardFlag, FriendLink, RewardTransaction
from app.shared.dhaka_date import dhaka_date
from tests.modules.gam.conftest import NOON
from tests.modules.tax.conftest import make_track
from tests.support.users import make_user

YEAR = 2028


@dataclass(frozen=True)
class World:
    track: uuid.UUID
    version: uuid.UUID
    school: uuid.UUID


@dataclass(frozen=True)
class Pupil:
    user: uuid.UUID
    enrolment: uuid.UUID


def curator() -> Actor:
    return Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                 audience="admin", sso=True, amr=("mfa",))  # fmt: skip


async def make_world(session: AsyncSession) -> World:
    built = await make_track(session, curator())
    school = uuid7()
    async with session.begin():
        session.add_all([District(id=1, division="Dhaka", name_bn="ঢাকা", name_en="Dhaka"),
                         District(id=2, division="Chattogram", name_bn="চট্টগ্রাম",
                                  name_en="Chattogram")])  # fmt: skip
        await session.flush()
        session.add(Institution(id=school, name_bn="ঢাকা কলেজ", name_en="Dhaka College",
                                kind="school_college", district_id=1))  # fmt: skip
    return World(built.track_id, built.version_id, school)


async def pupil(
    session: AsyncSession, world: World, name: str, *, district: int | None = 1,
    school: bool = True, visible: bool = True, hidden: bool = False,
) -> Pupil:  # fmt: skip
    async with session.begin():
        user = (await make_user(session, first_name=name)).id
        session.add(Profile(user_id=user, district_id=district,
                            institution_id=world.school if school else None))  # fmt: skip
        if not visible:
            session.add(PrivacySetting(user_id=user, leaderboard_visible=False, opt_out_by="self"))
        if hidden:
            session.add(BoardFlag(user_id=user, flag_count=25, hidden_from_boards=True))
        enrolment = TrackEnrolment(id=uuid7(), user_id=user, track_id=world.track,
                                   syllabus_version_id=world.version, exam_year=YEAR,
                                   version_lang="bn")  # fmt: skip
        session.add(enrolment)
    return Pupil(user, enrolment.id)


async def befriend(session: AsyncSession, a: Pupil, b: Pupil) -> None:
    low, high = sorted((a.user, b.user))
    async with session.begin():
        session.add(FriendLink(user_a_id=low, user_b_id=high))


async def earn(session: AsyncSession, who: Pupil, amount: int, at: datetime = NOON) -> Entry:
    """One XP row in the ledger; the consumer's view of it."""
    row = RewardTransaction(id=uuid7(), user_id=who.user, track_enrolment_id=who.enrolment,
                            kind="xp", amount=amount, reason_code="answer_correct",
                            source_type="answer", idempotency_key=f"test:{uuid7()}",
                            rule_version=1, effective_dhaka_date=dhaka_date(at), recorded_at=at)  # fmt: skip
    async with session.begin():
        session.add(row)
    return Entry(who.user, row.id, who.enrolment, amount, at)


async def apply(session: AsyncSession, *rows: Entry, now: datetime = NOON) -> int:
    async with session.begin():
        return await apply_entries(session, list(rows), now)


async def view(session: AsyncSession, world: World, who: Pupil, *, now: datetime = NOON,
               **query: Any) -> dict[str, Any]:  # fmt: skip
    values: dict[str, Any] = {"period": "weekly", "audience": "national", "period_key": None,
                              "lang": "en", **query}  # fmt: skip
    return await read.leaderboard(session, who.user, track_id=world.track, exam_year=YEAR,
                                  now=now, **values)  # fmt: skip


def board(world: World, period: str, audience: str, audience_id: str, at: datetime = NOON) -> str:
    p = keys.period_of(period, at)  # type: ignore[arg-type]
    return keys.board_key(p, keys.track_part(world.track, YEAR), audience, audience_id)


async def scores(redis: Redis, key: str) -> dict[str, int]:
    return dict(read.decode(await redis.zrange(key, 0, -1, withscores=True)))


async def all_boards(redis: Redis) -> dict[str, dict[str, int]]:
    """Every live board (not markers, not temp keys) → member → XP."""
    out = {}
    async for raw in redis.scan_iter(match="lb:*"):
        key = raw.decode()
        if not key.startswith(("lb:marker:", "lb:tmp:")):
            out[key] = await scores(redis, key)
    return out
