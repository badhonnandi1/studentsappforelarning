"""Friends (GAM-03, 07 §D.3; 01 §3.13 ``friend_codes``): a code or QR, a mutual link, no search.

- A code is 8 symbols from ``23456789A-HJ-NP-Z`` (32^8 values), issued on first read and
  replaced on rotation, which makes the old one stop working.
- Adding by code links the pair once (``user_a_id < user_b_id``); a removed link revives.
  Own code → 422 ``self_friend``; unknown → 404 ``friend_code_not_found``; a live link → 409
  ``already_friends``; 200 friends on either side → 409 ``friend_limit``.
- Every add attempt, failed or not, counts against 20 a Dhaka day (429 ``friend_add_limit``),
  so codes cannot be guessed by trying.
"""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime, time, timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, TooManyRequestsError, ValidationAppError
from app.core.redis import get_redis
from app.modules import auth, nfr
from app.modules.gam.internal.repositories import friends as repo
from app.shared.dhaka_date import DHAKA, dhaka_date

ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE = re.compile(r"^[23456789A-HJ-NP-Z]{8}$")
QR = "app://friends/add?code={code}"
MAX_FRIENDS, DAILY_ADDS, TRIES = 200, 20, 5


def new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def _view(code: str, rotated_at: datetime) -> dict[str, Any]:
    return {"code": code, "qr_payload": QR.format(code=code), "rotated_at": rotated_at}


async def my_code(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    async with session.begin():
        for _ in range(TRIES):
            row = await repo.code_of(session, user_id)
            if row is not None:
                return _view(row.code, row.rotated_at)
            await repo.insert_code(session, user_id, new_code(), now)
    raise RuntimeError("could not issue a friend code")


async def rotate(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    async with session.begin():
        if await repo.code_of(session, user_id) is None:
            await repo.insert_code(session, user_id, new_code(), now)
        for _ in range(TRIES):
            code = new_code()
            try:
                async with session.begin_nested():
                    await repo.set_code(session, user_id, code, now)
            except IntegrityError:  # the code is someone else's
                continue
            return _view(code, now)
    raise RuntimeError("could not rotate the friend code")


async def _count_attempt(user_id: uuid.UUID, now: datetime) -> None:
    day = dhaka_date(now)
    key = f"gam:friend_adds:{user_id}:{day:%Y%m%d}"
    redis = get_redis()
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(key)
        pipe.expire(key, 2 * 86400)
        attempts, _ = await pipe.execute()
    if int(attempts) > DAILY_ADDS:
        midnight = datetime.combine(day + timedelta(days=1), time(0), DHAKA)
        raise TooManyRequestsError("You have tried to add the most friends allowed today",
                                   retry_after=int((midnight - now).total_seconds()),
                                   code="friend_add_limit")  # fmt: skip


async def _rows(
    session: AsyncSession, items: list[tuple[uuid.UUID, datetime]], lang: str
) -> list[dict[str, Any]]:
    names = await auth.get_board_profiles(session, [u for u, _ in items], lang=lang)
    out = []
    for friend, since in items:
        who = names.get(friend)
        out.append({"user_id": friend, "first_name": who.first_name if who else None,
                    "institution_name": who.institution_name if who else None, "since": since})  # fmt: skip
    return out


async def add(
    session: AsyncSession, user_id: uuid.UUID, code: str, now: datetime, *, lang: str,
    idem: nfr.Idem,
) -> Any:  # fmt: skip
    await _count_attempt(user_id, now)
    code = code.strip().upper()
    async with session.begin():
        owner = await repo.owner_of(session, code) if CODE.match(code) else None
        if owner is None:
            raise NotFoundError("No learner has this friend code", code="friend_code_not_found")
        if owner == user_id:
            raise ValidationAppError("That is your own friend code", code="self_friend")
        await repo.lock_users(session, user_id, owner)
        if await repo.live(session, user_id, owner):
            raise ConflictError("You are already friends", code="already_friends")
        for who in (user_id, owner):
            if await repo.count(session, who) >= MAX_FRIENDS:
                raise ConflictError("A learner can have at most 200 friends", code="friend_limit")
        since = await repo.link(session, user_id, owner, now)
        return await idem.record(201, (await _rows(session, [(owner, since)], lang))[0], None)


async def remove(
    session: AsyncSession, user_id: uuid.UUID, friend: uuid.UUID, now: datetime
) -> None:
    """Idempotent: removing someone who is not a friend changes nothing."""
    async with session.begin():
        await repo.lock_users(session, user_id, friend)
        await repo.unlink(session, user_id, friend, now)


async def listing(session: AsyncSession, user_id: uuid.UUID, *, lang: str) -> dict[str, Any]:
    async with session.begin():
        return {"items": await _rows(session, await repo.friends(session, user_id), lang)}
