"""``notify``: the inbox row (the record) and its push (PLAN-02; 07 §C.3).

- Both languages are rendered from the ``inbox`` template (first line = title), so the inbox
  follows the reader's language and the push follows the recipient's locale.
- ``dedupe_key`` goes through ``processed_events`` (``nfr.claim_once``, per UTC day); a
  repeat returns None and writes nothing.
- The push is a ``plan.push.deliver`` job in the caller's transaction. It reads preferences
  and quiet hours when it runs, so a change made in the meantime is respected.
- ``schedule_notify`` runs ``notify`` at a later moment (the streak reminder).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import nfr
from app.modules.plan.internal.models import Notification
from app.modules.plan.internal.services import templates

DELIVER_KIND = "plan.push.deliver"
SCHEDULED_KIND = "plan.notify.scheduled"
QUEUE = "notify"


async def _render(session: AsyncSession, code: str, params: Mapping[str, object], lang: str
                  ) -> tuple[str, str]:  # fmt: skip
    text = templates.render(await templates.load(session, code, lang, "inbox"), params, lang)
    title, _, body = text.partition("\n")
    return title.strip(), body.strip()


async def notify(
    session: AsyncSession, user_id: uuid.UUID, category: str, template_code: str,
    params: Mapping[str, object], dedupe_key: str | None, critical: bool = False, *,
    now: datetime, deep_link: str | None = None, data: dict[str, Any] | None = None,
    source_event_id: uuid.UUID | None = None, expires_at: datetime | None = None,
) -> uuid.UUID | None:  # fmt: skip
    """The notification id, or None for a repeated ``dedupe_key``. Needs the caller's
    transaction."""
    if not session.in_transaction():
        raise RuntimeError("notify() needs the caller's transaction")
    key = f"{user_id}:{dedupe_key}"
    if dedupe_key is not None and not await nfr.claim_once(session, "plan.notify", key, now):
        return None
    (title_bn, body_bn), (title_en, body_en) = [
        await _render(session, template_code, params, lang) for lang in ("bn", "en")]  # fmt: skip
    at = now.astimezone(UTC)
    row = Notification(id=uuid7(), created_on=at.date(), user_id=user_id, category=category,
                       template_code=template_code, title_bn=title_bn, title_en=title_en,
                       body_bn=body_bn, body_en=body_en, deep_link=deep_link, data=data or {},
                       source_event_id=source_event_id, is_critical=critical, created_at=at,
                       expires_at=expires_at)  # fmt: skip
    session.add(row)
    await session.flush()
    payload = {"notification_id": str(row.id), "created_on": row.created_on.isoformat()}
    await nfr.enqueue(session, DELIVER_KIND, payload, now=at, queue=QUEUE)
    return row.id


async def schedule_notify(
    session: AsyncSession, user_id: uuid.UUID, category: str, template_code: str,
    params: Mapping[str, object], dedupe_key: str, at: datetime, *, now: datetime,
    deep_link: str | None = None,
) -> uuid.UUID | None:  # fmt: skip
    """Enqueue ``notify`` for ``at``; the job id, or None when this key is already scheduled
    (kept a day past ``at``)."""
    payload = {"user_id": str(user_id), "category": category, "template_code": template_code,
               "params": dict(params), "dedupe_key": dedupe_key, "deep_link": deep_link}  # fmt: skip
    return await nfr.enqueue(session, SCHEDULED_KIND, payload, now=now, queue=QUEUE, run_at=at,
                             dedupe_key=f"notify:{user_id}:{dedupe_key}",
                             dedupe_until=at + timedelta(days=1))  # fmt: skip


async def run_scheduled(ctx: nfr.JobContext, payload: dict[str, Any]) -> None:
    await notify(ctx.session, uuid.UUID(payload["user_id"]), payload["category"],
                 payload["template_code"], payload["params"], payload["dedupe_key"],
                 now=ctx.now, deep_link=payload.get("deep_link"))  # fmt: skip
