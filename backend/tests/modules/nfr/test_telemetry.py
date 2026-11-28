"""Client telemetry (07 §C.1 step 12, §E ``test_telemetry``): batch validation with rejected
events reported by index, the Redis stream with enrichment, the flush to Parquet with acks
and trimming, recovery of entries a dead run left unacknowledged, and the body cap."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from redis.asyncio import Redis
from redis.exceptions import ResponseError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import FrozenClock
from app.core.ids import uuid7
from app.core.storage import get_storage
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.jobs import parquet_writer, telemetry_flush
from app.modules.nfr.internal.services import telemetry
from tests.support.full_app import STUDENT, student_session

pytestmark = [pytest.mark.db, pytest.mark.usefixtures("app_redis")]
STREAM = telemetry.STREAM


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock(datetime.now(UTC))


def _event(kind: str = "question_view", **over: Any) -> dict[str, Any]:
    return {"type": kind, "occurred_at": datetime.now(UTC).isoformat(),
            "props": {"screen": "practice", "ms": 120}, **over}  # fmt: skip


async def _post(api: httpx.AsyncClient, heads: dict[str, str], events: list[Any]) -> httpx.Response:
    return await api.post("/v1/events:batch", json={"events": events}, headers=heads)


async def _entries(redis: Redis) -> list[tuple[str, dict[bytes, bytes]]]:
    rows: Any = await redis.xrange(STREAM)
    return [(i.decode(), fields) for i, fields in rows]


async def _bucket() -> str:
    storage = get_storage()
    await storage.ensure_bucket(storage.settings.s3_bucket_events)
    return storage.settings.s3_bucket_events


async def test_batch_validation_and_stream(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, app_redis: Redis
) -> None:
    heads, sid = await student_session(session, STUDENT, clock.now())
    out = await _post(api, heads, [
        _event(), _event("crash_dump"), {"type": "screen_view"},
        _event("client_timing", props={"blob": "x" * 200, **{f"k{i}": "y" * 199 for i in range(10)}}),
        _event("screen_view", props={"nested": {"a": 1}}), _event("lesson_open", props={}),
        "not an object", _event(session_id="nope"),
    ])  # fmt: skip
    assert out.status_code == 202, out.text
    assert out.json() == {"accepted": 2, "rejected": [
        {"index": 1, "reason": "unknown_type"}, {"index": 2, "reason": "invalid"},
        {"index": 3, "reason": "props_too_large"}, {"index": 4, "reason": "invalid"},
        {"index": 6, "reason": "invalid"}, {"index": 7, "reason": "invalid"}]}  # fmt: skip
    records = [json.loads(fields[b"v"]) for _, fields in await _entries(app_redis)]
    assert [r["type"] for r in records] == ["question_view", "lesson_open"]
    assert {(r["user_id"], r["device_session_id"]) for r in records} == {(str(STUDENT), str(sid))}
    assert records[0]["props"] == {"ms": 120, "screen": "practice"}
    assert (await _post(api, heads, [])).status_code == 422
    assert (await _post(api, heads, [_event()] * 101)).status_code == 422
    big = await _post(api, heads, [_event(props={"p": "x" * 200})] * 350)
    assert big.status_code == 413
    assert (await _post(api, {}, [_event()])).status_code == 401


async def test_flush_writes_parquet_acks_and_trims(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock, app_redis: Redis
) -> None:
    bucket = await _bucket()
    heads, _ = await student_session(session, STUDENT, clock.now())
    assert (await _post(api, heads, [_event(), _event("screen_view")])).status_code == 202
    ids = [i for i, _ in await _entries(app_redis)]
    assert await telemetry_flush.flush_once(app_redis) == 2
    data = await get_storage().get_object(bucket, telemetry_flush.object_key(ids[0], ids[-1]))
    table = parquet_writer.read_parquet(data).to_pylist()
    assert [r["stream_id"] for r in table] == ids
    assert [r["type"] for r in table] == ["question_view", "screen_view"]
    assert {r["user_id"] for r in table} == {str(STUDENT)}
    assert json.loads(table[0]["props"]) == {"ms": 120, "screen": "practice"}
    assert await app_redis.xlen(STREAM) == 0
    assert (await app_redis.xpending(STREAM, telemetry_flush.GROUP))["pending"] == 0
    assert await telemetry_flush.flush_once(app_redis) == 0


async def test_entries_left_by_a_dead_run_are_claimed(
    app_redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    bucket = await _bucket()
    good = json.dumps({"type": "screen_view", "occurred_at": "2026-11-29T10:00:00+00:00",
                       "received_at": "2026-11-29T10:00:01+00:00", "user_id": str(STUDENT),
                       "props": {}})  # fmt: skip
    await app_redis.xadd(STREAM, {"v": good})
    await app_redis.xadd(STREAM, {"v": "{broken"})
    await app_redis.xgroup_create(STREAM, telemetry_flush.GROUP, id="0")
    read: Any = await app_redis.xreadgroup(telemetry_flush.GROUP, "dead", {STREAM: ">"},
                                           count=10)  # fmt: skip
    assert len(read[0][1]) == 2  # delivered to a run that died before XACK
    assert await telemetry_flush.flush_once(app_redis) == 0  # not idle long enough yet
    assert await app_redis.xlen(STREAM) == 2
    monkeypatch.setattr(telemetry_flush, "CLAIM_IDLE_MS", 0)
    assert await telemetry_flush.flush_once(app_redis) == 1  # the broken entry is only acked
    ids = [i.decode() for i, _ in read[0][1]]
    data = await get_storage().get_object(bucket, telemetry_flush.object_key(ids[0], ids[-1]))
    assert [r["stream_id"] for r in parquet_writer.read_parquet(data).to_pylist()] == ids[:1]
    assert await app_redis.xlen(STREAM) == 0


async def test_redis_down_is_503(
    api: httpx.AsyncClient, session: AsyncSession, clock: FrozenClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    heads, _ = await student_session(session, STUDENT, clock.now())
    dead = Redis.from_url("redis://127.0.0.1:1/0", socket_connect_timeout=0.2)
    monkeypatch.setattr(telemetry, "get_redis", lambda: dead)
    out = await _post(api, heads, [_event()])
    assert (out.status_code, out.json()["error"]["code"]) == (503, "unavailable")
    await dead.aclose()


async def test_job_runs_in_rounds_and_surfaces_redis_errors(
    app_redis: Redis, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _bucket()
    await app_redis.xadd(STREAM, {"v": "{broken"})
    for i in range(3):
        await app_redis.xadd(STREAM, {"v": json.dumps({
            "type": "screen_view", "occurred_at": "2026-11-29T10:00:00+00:00",
            "received_at": f"2026-11-29T10:00:0{i}+00:00", "user_id": str(STUDENT)})})  # fmt: skip
    monkeypatch.setattr(telemetry_flush, "READ", 1)
    monkeypatch.setattr(telemetry_flush, "ROUNDS", 2)
    assert await telemetry_flush.flush_once(app_redis) == 1  # the broken read wrote nothing
    assert await app_redis.xlen(STREAM) == 2  # rounds used up; the next minute carries on
    ctx = JobContext(uuid7(), telemetry_flush.KIND, "maintenance", 1, None, datetime.now(UTC))  # type: ignore[arg-type]
    await telemetry_flush.handle(ctx, {})
    assert await app_redis.xlen(STREAM) == 0
    await app_redis.delete(STREAM)
    await app_redis.set(STREAM, "not a stream")
    with pytest.raises(ResponseError):
        await telemetry_flush.flush_once(app_redis)
