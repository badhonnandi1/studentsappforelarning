"""Client telemetry intake (07 §C.1 step 12): validate, enrich, ``XADD telemetry:stream``.

- Only the five allow-listed types are kept (``unknown_type`` otherwise).
- ``props`` is a flat object of short scalars, at most 2 KB as JSON (``props_too_large``).
  A flat shape keeps free text and nested personal data out of the event log.
- The body is capped at 64 KB by the body-limit middleware.
- Each kept event is enriched with the caller's user id, device session id and the receipt
  time, and appended to the stream (``MAXLEN ~ 2,000,000``, 01 §3.17) in one pipeline.
- Telemetry is best-effort: when Redis is down the batch is refused with 503 so the client
  may retry it. Nothing is written to Postgres.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from redis.exceptions import RedisError

from app.core.errors import UnavailableError
from app.core.redis import get_redis
from app.core.security.actor import Actor
from app.core.telemetry import counter
from app.modules.nfr.internal.schemas.telemetry import TYPES, EventBatchIn, TelemetryEvent

STREAM = "telemetry:stream"
MAXLEN = 2_000_000
PROPS_LIMIT = 2048


def _compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, default=str)


def check(raw: Any) -> TelemetryEvent | str:
    """The event, or the reason it is rejected."""
    if not isinstance(raw, dict) or raw.get("type") not in TYPES:
        return "unknown_type" if isinstance(raw, dict) and "type" in raw else "invalid"
    try:
        event = TelemetryEvent.model_validate(raw)
    except ValidationError:
        return "invalid"
    if len(_compact(event.props).encode()) > PROPS_LIMIT:
        return "props_too_large"
    return event


def _record(event: TelemetryEvent, actor: Actor, now: datetime) -> str:
    return _compact({
        "type": event.type, "occurred_at": event.occurred_at.isoformat(),
        "received_at": now.isoformat(), "user_id": str(actor.user_id),
        "device_session_id": str(actor.session_id),
        "session_id": None if event.session_id is None else str(event.session_id),
        "question_version_id": None if event.question_version_id is None
        else str(event.question_version_id),
        "props": event.props,
    })  # fmt: skip


async def ingest(actor: Actor, body: EventBatchIn, now: datetime) -> dict[str, Any]:
    kept, rejected = [], []
    for index, raw in enumerate(body.events):
        outcome = check(raw)
        if isinstance(outcome, str):
            rejected.append({"index": index, "reason": outcome})
        else:
            kept.append(_record(outcome, actor, now))
    if kept:
        try:
            async with get_redis().pipeline(transaction=False) as pipe:
                for record in kept:
                    pipe.xadd(STREAM, {"v": record}, maxlen=MAXLEN, approximate=True)
                await pipe.execute()
        except RedisError as exc:
            raise UnavailableError("Telemetry is unavailable; retry later") from exc
    counter("app_telemetry_events_total").add(len(kept), {"result": "accepted"})
    if rejected:
        counter("app_telemetry_events_total").add(len(rejected), {"result": "rejected"})
    return {"accepted": len(kept), "rejected": rejected}
