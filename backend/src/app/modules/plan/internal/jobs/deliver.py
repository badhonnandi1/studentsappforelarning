"""``plan.push.deliver``: one notice to each live token of its recipient (PLAN-02).

The notice row is locked, so two runs of one notice never send twice. A token that already
has a ``sent`` delivery for the notice is skipped, so a retried job is a no-op where it
succeeded.

- Nothing is sent when push is off, the category is opted out, the notice has expired or
  the user is gone.
- During quiet hours the job re-enqueues itself for the end of the window.
- ``UNREGISTERED`` invalidates the token. A retryable failure (or an open breaker) leaves the
  delivery ``pending``, and the job comes back with backoff; after ``ROUNDS`` it is
  ``failed``.
- Results are committed per run, never rolled back by a retry.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any

import structlog

from app.core.errors import UnavailableError
from app.core.security.crypto import decrypt_field
from app.core.telemetry import counter
from app.modules import nfr
from app.modules.plan.internal.models import Delivery, Notification, PushToken
from app.modules.plan.internal.push import provider
from app.modules.plan.internal.push.base import PushError, PushMessage, PushRejectedError
from app.modules.plan.internal.repositories import inbox, push
from app.modules.plan.internal.services import preferences, quiet_hours, recipients
from app.modules.plan.internal.services.notify import DELIVER_KIND, QUEUE
from app.modules.plan.internal.services.tokens import TOKEN_CONTEXT

log = structlog.get_logger(__name__)
ROUNDS = 5


def _message(n: Notification, token: PushToken, lang: str) -> PushMessage:
    en = lang == "en"
    data = {"notification_id": str(n.id), "category": n.category, "deep_link": n.deep_link or ""}
    return PushMessage(decrypt_field(token.token_enc, TOKEN_CONTEXT),
                       n.title_en if en else n.title_bn, n.body_en if en else n.body_bn, data)  # fmt: skip


async def _again(ctx: nfr.JobContext, payload: dict[str, Any], at: datetime, round_: int) -> None:
    await nfr.enqueue(ctx.session, DELIVER_KIND, payload | {"round": round_}, now=ctx.now,
                      queue=QUEUE, run_at=at)  # fmt: skip


async def _send(n: Notification, token: PushToken, d: Delivery, lang: str, now: datetime) -> bool:
    """Send one; True when it should be tried again later."""
    d.attempts += 1
    try:
        result = await provider().send(_message(n, token, lang))
    except (PushError, UnavailableError) as exc:
        d.error = str(exc)[:200]
        return True
    except PushRejectedError as exc:
        d.status, d.error = "failed", str(exc)[:200]
        return False
    if result.status == "token_invalid":
        d.status, token.invalidated_at = "token_invalid", now
    else:
        d.status, d.sent_at, d.provider_ref, d.error = "sent", now, result.provider_ref, None
        token.last_used_at = now
    counter("app_push_total").add(1, {"status": d.status, "category": n.category})
    return False


async def run(ctx: nfr.JobContext, payload: dict[str, Any]) -> None:
    session, now, round_ = ctx.session, ctx.now, int(payload.get("round", 0))
    n = await inbox.lock(session, uuid.UUID(payload["notification_id"]),
                         date.fromisoformat(payload["created_on"]))  # fmt: skip
    if n is None or (n.expires_at is not None and n.expires_at <= now):
        return
    pref = await preferences.row(session, n.user_id)
    who = await recipients.load(session, n.user_id, now)
    if who is None or not (n.is_critical or preferences.wants(pref, n.category)):
        return
    hold = quiet_hours.release_at(now, quiet=preferences.quiet_of(pref), minor=who.is_minor,
                                  critical=n.is_critical)  # fmt: skip
    if hold is not None:
        await _again(ctx, payload, hold, round_)
        return
    done = await push.deliveries(session, n.id, n.created_on)
    retry, last = False, round_ + 1 >= ROUNDS
    for token in await push.live_tokens(session, n.user_id):
        d = done.get(token.id)
        if d is not None and d.status != "pending":
            continue
        if d is None:
            d = push.new_delivery(n.id, token.id, now)
            session.add(d)
        if await _send(n, token, d, who.locale, now):
            d.status = "failed" if last else d.status
            retry = retry or not last
    if retry:
        await _again(ctx, payload, now + timedelta(minutes=2**round_), round_ + 1)
