"""Quotas (07 §C.3, PAY-02): the v1 free limits, paid plans by feature grant, refunds, the
recount when the counter is missing, weekly periods, and Redis being down."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from redis.asyncio import Redis
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import TooManyRequestsError, UnavailableError
from app.modules import pay
from app.modules.pay.internal.services import quotas
from app.shared.dhaka_date import dhaka_day_range, dhaka_today
from tests.modules.pay.conftest import NOW, make_product

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
Q = pay.QuotaFeature.QUESTIONS


async def take(session: AsyncSession, user: uuid.UUID, feature: pay.QuotaFeature,
               n: int = 1) -> pay.QuotaStatus:  # fmt: skip
    async with session.begin():
        return await pay.consume_quota(session, user, feature, NOW, n)


@pytest.fixture
def no_recounters() -> Iterator[None]:
    saved = dict(quotas._RECOUNTERS)
    quotas._RECOUNTERS.clear()
    yield
    quotas._RECOUNTERS.clear()
    quotas._RECOUNTERS.update(saved)


async def test_free_questions_stop_at_50_until_dhaka_midnight(
    session: AsyncSession, student: uuid.UUID
) -> None:
    status = await take(session, student, Q, 50)
    assert (status.plan_code, status.limit, status.used, status.remaining) == ("free", 50, 50, 0)
    with pytest.raises(TooManyRequestsError) as err:
        await take(session, student, Q)
    reset = dhaka_day_range(dhaka_today(NOW))[1]
    assert err.value.code == "quota_exhausted"
    assert err.value.headers == {"Retry-After": str(int((reset - NOW).total_seconds()))}
    await pay.refund_quota(session, student, Q, NOW, 2)
    assert (await take(session, student, Q, 2)).used == 50


async def test_a_feature_grant_moves_the_user_to_the_paid_limits(
    session: AsyncSession, student: uuid.UUID
) -> None:
    product = await make_product(session, ("feature", None, "questions"),
                                 ("feature", None, "ai_messages"))  # fmt: skip
    async with session.begin():
        await pay.grant(session, user_id=student, product_id=product, source="admin",
                        source_ref=None, now=NOW)  # fmt: skip
    await pay.invalidate_access(student)
    assert (await take(session, student, Q, 500)).limit is None  # unlimited
    ai = await take(session, student, pay.QuotaFeature.AI_MESSAGES, 100)
    assert (ai.plan_code, ai.limit) == ("paid", 100)
    with pytest.raises(TooManyRequestsError):
        await take(session, student, pay.QuotaFeature.AI_MESSAGES)
    photos = await take(session, student, pay.QuotaFeature.PHOTO_SOLVES)
    assert (photos.plan_code, photos.limit) == ("free", 2)  # not granted by this product


async def test_a_missing_counter_is_recounted_from_the_owner(
    session: AsyncSession, student: uuid.UUID, app_redis: Redis, no_recounters: None
) -> None:
    del no_recounters
    seen: list[tuple[datetime, datetime]] = []

    async def answers_today(_: AsyncSession, user: uuid.UUID, start: datetime,
                            end: datetime) -> int:  # fmt: skip
        assert user == student
        seen.append((start, end))
        return 48

    pay.register_recounter(Q, answers_today)
    await take(session, student, Q)
    await app_redis.flushdb()  # Redis lost its data
    assert (await take(session, student, Q, 2)).used == 50
    assert seen[-1] == dhaka_day_range(dhaka_today(NOW))
    with pytest.raises(TooManyRequestsError):
        await take(session, student, Q)


async def test_live_exams_count_per_saturday_week(
    session: AsyncSession, student: uuid.UUID
) -> None:
    status = await take(session, student, pay.QuotaFeature.LIVE_EXAMS)
    assert status.limit == 1
    assert status.resets_at.weekday() == 5  # the next Saturday, Dhaka midnight
    assert timedelta(0) < status.resets_at - NOW <= timedelta(days=7)
    with pytest.raises(TooManyRequestsError):
        await take(session, student, pay.QuotaFeature.LIVE_EXAMS)


async def test_redis_down_fails_open_for_questions_only(
    session: AsyncSession, student: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Down:
        async def eval(self, *_: object) -> object:
            raise RedisConnectionError("down")

    monkeypatch.setattr(quotas, "get_redis", lambda: Down())
    assert (await take(session, student, Q)).limit is None
    with pytest.raises(UnavailableError):
        await take(session, student, pay.QuotaFeature.AI_MESSAGES)
    await pay.refund_quota(session, student, Q, NOW)  # logged, not raised
