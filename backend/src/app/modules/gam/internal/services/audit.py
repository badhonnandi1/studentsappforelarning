"""``gam.audit_user`` (07 §B.5, §C.13; the weekly audit and the replay gate): one user's GAM
projections recomputed in memory from their answer contexts and compared with the live rows,
without writing.

- Ledger: the answer and goal keys the fold yields against the stored ones (``missing``,
  ``extra``, ``amount``); ``user_totals`` against the ledger sum (``totals``).
- ``daily_activity``: the day's answer count and capped answer XP from the fold, its
  ``xp_total`` from the ledger rows of that day, its goal flag from the goal key.
- ``streak_state``: the answers counted in ``recorded_at`` order with the same lazy settlement
  the answer path runs (a day settled before a late answer arrives stays as settled), both runs
  then previewed to today as the student sees them. Exams count from Build 5 (none in B3).

Each difference is a short key such as ``missing:<key>`` or ``day:2026-03-01:answers``.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import astuple
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.rewards import AnswerRewardContext
from app.modules.gam.internal.engine.levels import level_for
from app.modules.gam.internal.engine.rules import rules_for
from app.modules.gam.internal.engine.streak_rules import Run, counts, preview, settle_until
from app.modules.gam.internal.models import DailyActivity, RewardTransaction
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services.rebuild import Folded, fold, rebuild_totals
from app.modules.gam.internal.services.settlement import run_of
from app.shared.dhaka_date import dhaka_date


def _ledger(rebuilt_keys: dict[str, int], stored: dict[str, int]) -> list[str]:
    out = [f"missing:{k}" for k in rebuilt_keys.keys() - stored.keys()]
    out += [f"extra:{k}" for k in stored.keys() - rebuilt_keys.keys()]
    out += [f"amount:{k}" for k in rebuilt_keys.keys() & stored.keys()
            if rebuilt_keys[k] != stored[k]]  # fmt: skip
    return out


async def _days(session: AsyncSession, user_id: uuid.UUID, folded: Folded) -> list[str]:
    t = RewardTransaction
    xp = dict((await session.execute(
        select(t.effective_dhaka_date, func.sum(t.amount))
        .where(t.user_id == user_id, t.kind == "xp").group_by(t.effective_dhaka_date))).all())  # fmt: skip
    rows = {d.dhaka_date: d for d in await session.scalars(
        select(DailyActivity).where(DailyActivity.user_id == user_id))}  # fmt: skip
    out = []
    for on in sorted(rows.keys() | folded.days.keys() | xp.keys()):
        row, day = rows.get(on), folded.days.get(on)
        live = ((row.answers_count, row.xp_from_answers, row.xp_total,
                 row.goal_reached_at is not None) if row else (0, 0, 0, False))  # fmt: skip
        goal = reward_keys.daily_goal(on) in folded.earned
        want = (day.answers if day else 0, day.capped if day else 0, int(xp.get(on, 0)), goal)
        out += [f"day:{on.isoformat()}:{name}"
                for name, a, b in zip(("answers", "capped", "xp", "goal"), want, live, strict=True)
                if a != b]  # fmt: skip
    return out


async def expected_run(
    session: AsyncSession, contexts: Sequence[AnswerRewardContext]
) -> tuple[Run | None, set[date]]:
    run: Run | None = None
    counted: set[date] = set()
    answers: dict[date, int] = {}
    for ctx in sorted(contexts, key=lambda c: (c.recorded_at, c.answer_id)):
        rules = (await rules_for(session, ctx.effective_at)).streak
        on = ctx.effective_dhaka_date
        run = run or Run(0, 0, None, None, on - timedelta(days=1), 0)
        answers[on] = answers.get(on, 0) + 1
        settle_until(run, on, counted, rules)
        if on > run.last_settled_date and counts(answers[on], 0, rules) and on not in counted:
            counted.add(on)
            run.last_counted_date = max(run.last_counted_date or on, on)
    return run, counted


async def _streak(
    session: AsyncSession, user_id: uuid.UUID, contexts: Sequence[AnswerRewardContext],
    now: datetime,
) -> list[str]:  # fmt: skip
    rules = (await rules_for(session, now)).streak
    today = dhaka_date(now)
    run, counted = await expected_run(session, contexts)
    row = await repo.streak(session, user_id)
    if run is None or row is None:
        return [] if run is None and row is None else ["streak:row"]
    live = run_of(row)
    live_counted = await repo.counted_days(session, user_id, live.last_settled_date)
    want, have = preview(run, today, counted, rules), preview(live, today, live_counted, rules)
    names = ("length", "longest", "started_on", "last_counted", "last_settled", "freezes")
    out = [f"streak:{n}" for n, a, b in zip(names, astuple(want[0]), astuple(have[0]), strict=True)
           if a != b]  # fmt: skip
    return out + (["streak:today"] if want[1] != have[1] else [])


async def audit_user(
    session: AsyncSession, user_id: uuid.UUID, contexts: Sequence[AnswerRewardContext],
    now: datetime,
) -> list[str]:  # fmt: skip
    rebuilt = await rebuild_totals(session, user_id, contexts, now, compare=True)
    out = _ledger(rebuilt.keys, rebuilt.stored)
    totals = await repo.totals(session, user_id)
    have = (totals.xp_total, totals.level) if totals else (0, 1)
    if have != (rebuilt.xp_total, level_for(rebuilt.xp_total)):
        out.append("totals")
    out += await _days(session, user_id, await fold(session, user_id, contexts))
    out += await _streak(session, user_id, contexts, now)
    return sorted(out)
