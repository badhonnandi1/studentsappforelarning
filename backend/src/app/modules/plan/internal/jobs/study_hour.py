"""``plan.study_hour.compute`` (03:00 Dhaka, queue ``notify``; 07 §C.7): the most common Dhaka
hour of each learner's answers over the last 14 days, upserted into ``usual_study_hour``.

PRAC supplies the hours through the registered provider. 1,000 users per job, fanning out by
user id. Learners with no answers in the window keep the hour they had.
"""

from __future__ import annotations

import uuid
from datetime import date, time, timedelta
from typing import Any

from app.modules import nfr
from app.modules.nfr.contracts.jobs import JobContext
from app.modules.plan.internal.repositories import study_hours
from app.modules.plan.internal.services import sources
from app.shared.dhaka_date import dhaka_date

KIND = "plan.study_hour.compute"
QUEUE = "notify"
BATCH = 1000
WINDOW_DAYS = 14
PERIODIC = nfr.Periodic(KIND, QUEUE, nfr.daily_dhaka(time(3), "plan-study-hour"))


async def handle(ctx: JobContext, payload: dict[str, Any]) -> None:
    today = date.fromisoformat(payload["today"]) if "today" in payload else dhaka_date(ctx.now)
    after = uuid.UUID(payload["after"]) if payload.get("after") else None
    since = today - timedelta(days=WINDOW_DAYS)
    hours = await sources.answer_hours()(ctx.session, since, after, BATCH)
    await study_hours.upsert(ctx.session, hours, ctx.now)
    if len(hours) == BATCH:
        last = str(hours[-1][0])
        await nfr.enqueue(ctx.session, KIND, {"today": today.isoformat(), "after": last},
                          now=ctx.now, queue=QUEUE,
                          dedupe_key=f"study-hour:{last}:{today.isoformat()}")  # fmt: skip
