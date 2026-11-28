"""``nfr.telemetry.flush`` (queue ``maintenance``, every minute; 07 §C.1 step 12).

Each run reads ``telemetry:stream`` through the ``flush`` consumer group and writes each read
to one Parquet object in the events bucket. It acknowledges entries only once the object is
stored, then trims what every reader is done with.

- Delivery is at least once. Entries read by a run that died before its ``XACK`` are claimed
  again after 5 minutes idle, so a crash can at worst write one batch twice. Each row keeps
  its stream id, which lets readers drop duplicates.
- Object keys name the first and last stream id. A rerun of the same batch overwrites its
  own object instead of adding one.
- An entry that cannot be parsed is logged and acknowledged; it can never be written.
- A run stops after 20 reads of 5,000 entries; the next minute carries on.
"""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import structlog
from redis.asyncio import Redis
from redis.exceptions import ResponseError

from app.core.redis import get_redis
from app.core.storage import get_storage
from app.core.telemetry import counter
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.nfr.internal.services.telemetry import STREAM

log = structlog.get_logger(__name__)
KIND = "nfr.telemetry.flush"
GROUP, CONSUMER = "flush", "flusher"
READ, ROUNDS, CLAIM_IDLE_MS = 5000, 20, 5 * 60 * 1000
_TS = pa.timestamp("us", tz="UTC")
COLUMNS = ("stream_id", "type", "occurred_at", "received_at", "user_id", "device_session_id",
           "session_id", "question_version_id", "props")  # fmt: skip
SCHEMA = pa.schema([pa.field(c, _TS if c.endswith("_at") else pa.string(),
                             nullable=c not in ("stream_id", "type", "user_id"))
                    for c in COLUMNS])  # fmt: skip
Entry = tuple[bytes, dict[bytes, bytes]]


def _text(value: bytes | str) -> str:
    return value.decode() if isinstance(value, bytes) else value


def _row(entry: Entry) -> dict[str, Any] | None:
    try:
        data = json.loads(entry[1][b"v"])
        return {**{c: data.get(c) for c in COLUMNS}, "stream_id": _text(entry[0]),
                "occurred_at": datetime.fromisoformat(data["occurred_at"]),
                "received_at": datetime.fromisoformat(data["received_at"]),
                "props": json.dumps(data.get("props") or {}, separators=(",", ":"),
                                    sort_keys=True)}  # fmt: skip
    except (KeyError, TypeError, ValueError):
        log.warning("telemetry_entry_unreadable", stream_id=_text(entry[0]))
        return None


def to_parquet(rows: list[dict[str, Any]]) -> bytes:
    table = pa.Table.from_pylist(rows, schema=SCHEMA)
    buffer = io.BytesIO()
    pq.write_table(table, buffer, compression="zstd")
    return buffer.getvalue()


def object_key(first: str, last: str) -> str:
    at = datetime.fromtimestamp(int(first.split("-")[0]) / 1000, UTC)
    return f"telemetry/date={at:%Y-%m-%d}/hour={at:%H}/flush-{first}-{last}.parquet"


async def _group(redis: Redis) -> None:
    try:
        await redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def _flush(redis: Redis, entries: list[Entry]) -> int:
    if not entries:
        return 0
    rows = [r for r in map(_row, entries) if r is not None]
    if rows:
        storage = get_storage()
        key = object_key(_text(entries[0][0]), _text(entries[-1][0]))
        await storage.put_object(storage.settings.s3_bucket_events, key, to_parquet(rows),
                                 "application/vnd.apache.parquet")  # fmt: skip
    await redis.xack(STREAM, GROUP, *(e[0] for e in entries))
    return len(rows)


def _next(stream_id: str) -> str:
    ms, seq = stream_id.split("-")
    return f"{ms}-{int(seq) + 1}"


async def _trim(redis: Redis) -> None:
    """Drop entries below the oldest unacknowledged one (or all delivered ones)."""
    pending = await redis.xpending(STREAM, GROUP)
    if pending["pending"]:
        floor = _text(pending["min"])
    else:
        group = next(g for g in await redis.xinfo_groups(STREAM) if _text(g["name"]) == GROUP)
        floor = _next(_text(group["last-delivered-id"]))
    await redis.xtrim(STREAM, minid=floor, approximate=False)


async def flush_once(redis: Redis) -> int:
    """Flush what is in the stream now; how many rows were written."""
    await _group(redis)
    claimed = await redis.xautoclaim(STREAM, GROUP, CONSUMER, CLAIM_IDLE_MS, "0-0", count=READ)
    written = await _flush(redis, list(claimed[1]))
    for _ in range(ROUNDS):
        read: Any = await redis.xreadgroup(GROUP, CONSUMER, {STREAM: ">"}, count=READ)
        entries = list(read[0][1]) if read else []  # [[stream, [(id, fields), ...]]]
        written += await _flush(redis, entries)
        if len(entries) < READ:
            break
    await _trim(redis)
    counter("app_telemetry_flushed_total").add(written)
    return written


async def handle(_ctx: JobContext, _payload: dict[str, Any]) -> None:
    written = await flush_once(get_redis())
    if written:
        log.info("telemetry_flushed", rows=written)
