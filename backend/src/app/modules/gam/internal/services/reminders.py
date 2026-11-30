"""Streak-at-risk reminders (07 §C.7, v2 §11): GAM decides, PLAN sends.

- ``gam.reminders.schedule`` runs hourly. At hh:00 Dhaka it takes the users whose usual study
  hour is the next hour (PLAN's ``ix_preferences_study_hour``), keeps those with a running
  streak and nothing counted that day, and enqueues ``gam.reminders.send`` for the start of
  that hour, deduped by ``remind:{user}:{date}`` until the end of that Dhaka day.
- ``gam.reminders.send`` checks the streak again (the learner may have studied meanwhile) and
  calls ``plan.notify``. The notice expires at the end of the day, so a push held by quiet
  hours never arrives the next morning about yesterday's streak.

Users without a learned study hour get no reminder. At most one a day per user.
"""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from typing import Any

from app.modules import nfr, plan
from app.modules.gam.internal.repositories import state as repo
from app.modules.nfr.contracts.jobs import JobContext
from app.shared.dhaka_date import DHAKA, dhaka_date

SCHEDULE_KIND = "gam.reminders.schedule"
SEND_KIND = "gam.reminders.send"
QUEUE = "gam"
BATCH = 1000
TEMPLATE = "gam.streak_at_risk"
PERIODIC = nfr.Periodic(SCHEDULE_KIND, QUEUE, nfr.hourly("gam-reminders"))


def _next_hour(now: datetime) -> datetime:
    local = now.astimezone(DHAKA).replace(minute=0, second=0, microsecond=0)
    return local + timedelta(hours=1)


def _end_of_day(at: datetime) -> datetime:
    return datetime.combine(dhaka_date(at) + timedelta(days=1), time(0), DHAKA)


async def schedule(ctx: JobContext, payload: dict[str, Any]) -> None:
    at = datetime.fromisoformat(payload["at"]) if "at" in payload else _next_hour(ctx.now)
    after = uuid.UUID(payload["after"]) if payload.get("after") else None
    day, session = dhaka_date(at), ctx.session
    users = await plan.users_with_study_hour(session, at.astimezone(DHAKA).hour, after, BATCH)
    for user_id in await repo.at_risk(session, users, day):
        await nfr.enqueue(session, SEND_KIND, {"user_id": str(user_id), "day": day.isoformat()},
                          now=ctx.now, queue=QUEUE, run_at=at,
                          dedupe_key=f"remind:{user_id}:{day.isoformat()}",
                          dedupe_until=_end_of_day(at))  # fmt: skip
    if len(users) == BATCH:
        await nfr.enqueue(session, SCHEDULE_KIND, {"at": at.isoformat(), "after": str(users[-1])},
                          now=ctx.now, queue=QUEUE,
                          dedupe_key=f"remind-batch:{users[-1]}:{at.isoformat()}")  # fmt: skip


async def send(ctx: JobContext, payload: dict[str, Any]) -> None:
    user_id, day = uuid.UUID(payload["user_id"]), payload["day"]
    risk = await repo.at_risk(ctx.session, [user_id], datetime.fromisoformat(day).date())
    if user_id not in risk:
        return  # counted meanwhile, or the streak ended
    end = datetime.combine(datetime.fromisoformat(day).date() + timedelta(days=1), time(0), DHAKA)
    await plan.notify(ctx.session, user_id, "streak", TEMPLATE, {"days": risk[user_id]},
                      f"remind:{day}", now=ctx.now, deep_link="app://home",
                      expires_at=end)  # fmt: skip
