"""The rewards summary, the daily-goal change and the history page (07 §D.1 ``/v1/rewards/*``)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.core.pagination import time_id_after, time_id_cursor
from app.core.security.actor import Actor
from app.modules.gam.contracts.rewards import StreakView
from app.modules.gam.internal.engine.levels import progress
from app.modules.gam.internal.engine.rules import rules_for
from app.modules.gam.internal.repositories import ledger
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services.day_credit import goal_on
from app.modules.gam.internal.services.settlement import view
from app.shared.dhaka_date import dhaka_date


async def get_streak(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> StreakView:
    """Inside the caller's transaction; no locks."""
    return await view(
        session, await repo.streak(session, user_id), now, await rules_for(session, now)
    )


async def summary(session: AsyncSession, actor: Actor, now: datetime) -> dict[str, Any]:
    async with session.begin():
        return await get_summary(session, actor.user_id, now)


def small(full: dict[str, Any]) -> dict[str, Any]:
    """The home card's ``SummarySmall``: level, XP, today's goal and the streak."""
    today, streak = full["today"], full["streak"]
    return {"xp_total": full["xp_total"], "level": full["level"],
            "goal": {"xp": today["xp"], "goal_xp": today["goal_xp"],
                     "reached": today["goal_reached"]},
            "streak": {"length": streak["length"], "today_counted": streak["today_counted"],
                       "at_risk": streak["at_risk"]}}  # fmt: skip


async def get_summary(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    """Inside the caller's transaction; no locks."""
    today = dhaka_date(now)
    rules = await rules_for(session, now)
    totals = await repo.totals(session, user_id)
    day = await repo.day(session, user_id, today)
    streak = await view(session, await repo.streak(session, user_id), now, rules)
    xp = totals.xp_total if totals else 0
    level = progress(xp)
    goal = (day.goal_xp if day else goal_on(totals, today)) if totals else rules.daily_goal_default
    out: dict[str, Any] = {
        "xp_total": xp, "level": level.level, "xp_into_level": level.xp_into_level,
        "xp_for_next_level": level.xp_for_next_level,
        "today": {"dhaka_date": today, "xp": day.xp_total if day else 0, "goal_xp": goal,
                  "goal_reached": bool(day and day.goal_reached_at),
                  "answers": day.answers_count if day else 0,
                  "capped": bool(day and day.xp_from_answers >= rules.limits.answer_xp_daily_cap)},
        "streak": {"length": streak.length, "longest": streak.longest,
                   "freezes_held": streak.freezes_held, "today_counted": streak.today_counted,
                   "at_risk": streak.length > 0 and not streak.today_counted},
    }  # fmt: skip
    if totals and totals.pending_goal_from and totals.pending_goal_from > today:
        out["pending_goal"] = {"xp": totals.pending_goal_xp, "from": totals.pending_goal_from}
    return out


async def set_daily_goal(
    session: AsyncSession, actor: Actor, goal_xp: int, now: datetime
) -> dict[str, Any]:
    """**[Rule]** A change applies from the next Dhaka day (v2 §5.2); choosing the current goal
    cancels a pending change."""
    tomorrow = dhaka_date(now) + timedelta(days=1)
    async with session.begin():
        rules = await rules_for(session, now)
        if goal_xp not in rules.daily_goal_options:
            raise ValidationAppError("Choose one of the offered daily goals", code="invalid_goal",
                                     details={"options": list(rules.daily_goal_options)})  # fmt: skip
        totals = await repo.totals_for_update(session, actor.user_id, rules.daily_goal_default)
        same = goal_xp == totals.daily_goal_xp
        totals.pending_goal_xp, totals.pending_goal_from = (
            (None, None) if same else (goal_xp, tomorrow)
        )
        totals.updated_at = now
    return {
        "goal_xp_pending": None if same else goal_xp,
        "effective_from": None if same else tomorrow,
    }


async def history(
    session: AsyncSession, actor: Actor, kind: str | None, cursor: str | None, limit: int
) -> dict[str, Any]:
    before = time_id_after(cursor)
    async with session.begin():
        rows = await ledger.page(session, actor.user_id, kind=kind, before=before, limit=limit + 1)
    items = [{"id": r.id, "kind": r.kind, "amount": r.amount, "reason_code": r.reason_code,
              "effective_dhaka_date": r.effective_dhaka_date, "recorded_at": r.recorded_at}
             for r in rows[:limit]]  # fmt: skip
    last = rows[limit - 1] if len(rows) > limit else None
    return {
        "items": items,
        "next_cursor": time_id_cursor(last.recorded_at, last.id) if last else None,
    }
