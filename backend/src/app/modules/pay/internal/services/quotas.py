"""Free and paid quotas (PAY-02, 07 §C.3).

The plan for a feature is ``paid`` when an active entitlement grants that feature by name,
otherwise ``free``. The limit is the policy in force on the Dhaka date. A Redis counter per
user, feature and period is checked and incremented in one Lua call, and expires when the
period resets (Dhaka midnight, or Saturday for weekly quotas).

**Counter missing** (a new period, or Redis lost its data): it is rebuilt from the module that
owns the record of use. PRAC registers the ``questions`` recount (answers today) through
``register_recounter``; a feature with no recounter starts at 0.

**Redis down:** ``questions`` fails open so practice never stops; the paid-cost features (AI
messages, photo solves, live exams) fail closed with 503.
"""

from __future__ import annotations

import contextlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timedelta
from typing import Final

from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import TooManyRequestsError, UnavailableError
from app.core.redis import get_redis
from app.modules.pay.contracts.access import PlanCode, QuotaFeature, QuotaStatus
from app.modules.pay.internal.repositories import catalogue
from app.modules.pay.internal.services.access import get_access_summary
from app.shared.dhaka_date import dhaka_day_range, dhaka_today, dhaka_week_start

log = logging.getLogger(__name__)
Recounter = Callable[[AsyncSession, uuid.UUID, datetime, datetime], Awaitable[int]]
_RECOUNTERS: dict[QuotaFeature, Recounter] = {}
FAIL_OPEN: Final = frozenset({QuotaFeature.QUESTIONS})
# KEYS[1] counter; ARGV: n, limit (-1 unlimited), seed ('' when unknown), ttl seconds.
# Returns {1, used} when taken, {0, used} when refused, {-1, 0} when a seed is needed.
_CONSUME: Final = """
local cur = redis.call('GET', KEYS[1])
if not cur then
  if ARGV[3] == '' then return {-1, 0} end
  redis.call('SET', KEYS[1], ARGV[3], 'EX', ARGV[4], 'NX')
  cur = redis.call('GET', KEYS[1])
end
cur = tonumber(cur)
local n, limit = tonumber(ARGV[1]), tonumber(ARGV[2])
if n == 0 then return {1, cur} end
if limit >= 0 and cur + n > limit then return {0, cur} end
return {1, redis.call('INCRBY', KEYS[1], n)}
"""
_REFUND: Final = """
local cur = tonumber(redis.call('GET', KEYS[1]) or '0')
local new = math.max(cur - tonumber(ARGV[1]), 0)
if redis.call('EXISTS', KEYS[1]) == 1 then redis.call('SET', KEYS[1], new, 'KEEPTTL') end
return new
"""


def _reading(session: AsyncSession) -> AbstractAsyncContextManager[object]:
    """Quotas are taken before the caller's transaction (07 §B.4), so open one if none is."""
    return contextlib.nullcontext() if session.in_transaction() else session.begin()


def register_recounter(feature: QuotaFeature, fn: Recounter) -> None:
    _RECOUNTERS[feature] = fn


def _period(period: str, now: datetime) -> tuple[datetime, datetime, str]:
    today = dhaka_today(now)
    if period == "dhaka_week":
        start_day = dhaka_week_start(today)
        start, _ = dhaka_day_range(start_day)
        return start, start + timedelta(days=7), f"w{start_day.isoformat()}"
    start, end = dhaka_day_range(today)
    return start, end, f"d{today.isoformat()}"


async def _plan(session: AsyncSession, user_id: uuid.UUID, feature: str, now: datetime) -> PlanCode:
    summary = await get_access_summary(session, user_id, now)
    return "paid" if feature in summary.features else "free"


async def _run(
    session: AsyncSession, user_id: uuid.UUID, feature: QuotaFeature, now: datetime, n: int
) -> tuple[bool, QuotaStatus]:
    async with _reading(session):
        plan = await _plan(session, user_id, feature, now)
        policy = await catalogue.policy_at(session, plan, feature, dhaka_today(now))
    limit = None if policy is None else policy.limit_value
    start, end, tag = _period(policy.period if policy else "dhaka_day", now)
    key, ttl = f"pay:quota:{feature}:{user_id}:{tag}", int((end - now).total_seconds()) + 3600
    args: list[int | str] = [n, -1 if limit is None else limit, "", ttl]
    ok, used = await get_redis().eval(_CONSUME, 1, key, *args)
    if ok == -1:
        recount = _RECOUNTERS.get(feature)
        async with _reading(session):
            args[2] = 0 if recount is None else await recount(session, user_id, start, end)
        ok, used = await get_redis().eval(_CONSUME, 1, key, *args)
    status = QuotaStatus(feature=feature, plan_code=plan, limit=limit, used=int(used),
                         resets_at=end)  # fmt: skip
    return ok == 1, status


async def consume_quota(
    session: AsyncSession, user_id: uuid.UUID, feature: QuotaFeature, now: datetime, n: int = 1
) -> QuotaStatus:
    """Take ``n`` units or raise 429 ``quota_exhausted`` (``Retry-After``: the reset)."""
    try:
        ok, status = await _run(session, user_id, feature, now, n)
    except RedisError:
        log.warning("pay_quota_redis_unavailable", extra={"feature": str(feature)})
        if feature in FAIL_OPEN:
            end = _period("dhaka_day", now)[1]
            return QuotaStatus(feature=feature, plan_code="free", limit=None, used=0,
                               resets_at=end)  # fmt: skip
        raise UnavailableError("Quota service unavailable, try again shortly") from None
    if not ok:
        wait = int((status.resets_at - now).total_seconds())
        raise TooManyRequestsError("Today's free limit is used up", retry_after=wait,
                                   code="quota_exhausted")  # fmt: skip
    return status


async def quota_status(
    session: AsyncSession, user_id: uuid.UUID, feature: QuotaFeature, now: datetime
) -> QuotaStatus:
    return (await _run(session, user_id, feature, now, 0))[1]


async def refund_quota(
    session: AsyncSession, user_id: uuid.UUID, feature: QuotaFeature, now: datetime, n: int = 1
) -> None:
    """Give back units taken for work that then failed. Never below zero."""
    async with _reading(session):
        plan = await _plan(session, user_id, feature, now)
        policy = await catalogue.policy_at(session, plan, feature, dhaka_today(now))
    tag = _period(policy.period if policy else "dhaka_day", now)[2]
    try:
        await get_redis().eval(_REFUND, 1, f"pay:quota:{feature}:{user_id}:{tag}", n)
    except RedisError:
        log.warning("pay_quota_redis_unavailable", extra={"feature": str(feature)})
