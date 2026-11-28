"""``check_entitlement`` when Redis is down (read from Postgres, drop silently), for a scope with
no id or an unknown syllabus version, and the ``entitlement.changed`` consumer dropping caches."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import pay
from app.modules.nfr import EventEnvelope
from app.modules.pay.contracts.events import ENTITLEMENT_CHANGED
from app.modules.pay.internal.services import access
from tests.modules.pay.conftest import NOW

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]


async def _reason(session: AsyncSession, user: uuid.UUID, scope: pay.AccessScope) -> str:
    async with session.begin():
        return (await pay.check_entitlement(session, user, scope, NOW)).reason


async def _down(*_: Any) -> Any:
    raise RedisError("down")


class _Broken:
    delete = staticmethod(_down)


async def test_redis_down_reads_postgres(
    session: AsyncSession, student: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(access, "get_json", _down)
    monkeypatch.setattr(access, "set_json", _down)
    monkeypatch.setattr(access, "get_redis", _Broken)
    assert await _reason(session, student, pay.AccessScope(type="track", id=uuid7())) == (
        "not_entitled"
    )
    await access.invalidate(student)  # logged, not raised


@pytest.mark.parametrize("scope", [pay.AccessScope(type="track"),
                                   pay.AccessScope(type="syllabus_version", id=uuid7())])  # fmt: skip
async def test_no_id_or_an_unknown_version_is_closed(
    session: AsyncSession, student: uuid.UUID, scope: pay.AccessScope
) -> None:
    assert await _reason(session, student, scope) == "not_entitled"


async def test_entitlement_changed_drops_each_users_cache(
    session: AsyncSession, student: uuid.UUID, app_redis: Redis
) -> None:
    await _reason(session, student, pay.AccessScope(type="track", id=uuid7()))
    key = access._key(student)
    assert await app_redis.exists(key)
    events = [EventEnvelope(event_id=uuid7(), type=ENTITLEMENT_CHANGED, occurred_at=NOW,
                            recorded_at=NOW, aggregate_type="entitlement", aggregate_id=uuid7(),
                            payload={"user_id": str(student)}) for _ in range(2)]  # fmt: skip
    await access.on_entitlement_changed(session, events)
    assert not await app_redis.exists(key)
