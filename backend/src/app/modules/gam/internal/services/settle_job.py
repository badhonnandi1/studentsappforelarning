"""``gam.streak.settle`` (06:00 Dhaka, queue ``gam``; 07 §C.7): settle through yesterday the
users nobody settled lazily, 1,000 per job, fanning out by user id.

Users active since midnight were settled by their own answers; users with no run and nothing
counted have nothing to settle and are skipped by the index predicate.
"""

from __future__ import annotations

import uuid
from datetime import date, time, timedelta
from typing import Any

from app.modules import nfr
from app.modules.gam.internal.engine.rules import rules_for
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services.settlement import settle_through
from app.modules.nfr.contracts.jobs import JobContext
from app.shared.dhaka_date import dhaka_date

KIND = "gam.streak.settle"
BATCH = 1000
PERIODIC = nfr.Periodic(KIND, "gam", nfr.daily_dhaka(time(6), "gam-streak-settle"))


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    session = ctx.session
    today = date.fromisoformat(payload["today"]) if "today" in payload else dhaka_date(ctx.now)
    after = uuid.UUID(payload["after"]) if payload.get("after") else None
    users = await repo.to_settle(session, today, after, BATCH)
    rules = await rules_for(session, ctx.now)
    for user_id in users:
        row = await repo.streak_for_update(session, user_id)
        if row is not None and row.last_settled_date < today - timedelta(days=1):
            await settle_through(session, row, today, ctx.now, rules)
    if len(users) == BATCH:
        last = str(users[-1])
        await nfr.enqueue(session, KIND, {"today": today.isoformat(), "after": last}, now=ctx.now,
                          queue="gam", dedupe_key=f"settle:{last}:{today.isoformat()}")  # fmt: skip
