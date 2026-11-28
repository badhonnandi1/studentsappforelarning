"""Streak settlement and counting (07 §C.6.4, R-06): ``settle_through`` is the one settlement
function, used lazily in the answer path and by the 06:00 job; ``count_day`` counts D after it.

Freezes live in the ledger: a grant is ``freeze_grant(started_on, milestone)`` (+1), a used
freeze ``freeze_consume(day)`` (-1); ``streak_state.freezes_held`` mirrors their sum.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr
from app.modules.gam.contracts import reward_keys
from app.modules.gam.contracts.events import STREAK_SETTLED, StreakSettled
from app.modules.gam.contracts.rewards import RewardIntent, StreakView
from app.modules.gam.internal.engine.rules import RuleSet
from app.modules.gam.internal.engine.streak_rules import Run, Settled, counts, preview, settle_until
from app.modules.gam.internal.models import StreakState
from app.modules.gam.internal.repositories import state as repo
from app.modules.gam.internal.services.grants import write
from app.shared.dhaka_date import dhaka_date

RUN_FIELDS = ("current_length", "longest", "started_on", "last_counted_date",
              "last_settled_date", "freezes_held")  # fmt: skip


def run_of(row: StreakState) -> Run:
    return Run(**{f: getattr(row, f) for f in RUN_FIELDS})


def _freeze_intents(settled: list[Settled]) -> list[tuple[date, RewardIntent]]:
    out = []
    for s in settled:
        if s.granted is not None and s.started_on is not None:
            out.append((s.day, RewardIntent("freeze_grant", 1, reward_keys.freeze_grant(
                s.started_on, s.granted), "streak", None, kind="freeze")))  # fmt: skip
        if s.status == "frozen":
            out.append((s.day, RewardIntent("freeze_consume", -1,
                                            reward_keys.freeze_consume(s.day), "streak", None,
                                            kind="freeze")))  # fmt: skip
    return out


async def settle_through(
    session: AsyncSession, row: StreakState, before: date, now: datetime, rules: RuleSet
) -> list[Settled]:
    """Settle the locked ``row`` for every day before ``before``; never ``before`` itself."""
    run = run_of(row)
    settled = settle_until(run, before, await repo.counted_days(session, row.user_id,
                                                                run.last_settled_date), rules.streak)  # fmt: skip
    for f in RUN_FIELDS:
        setattr(row, f, getattr(run, f))
    row.updated_at = now
    written = [s for s in settled if s.status != "idle"]
    await repo.record_settled(session, row.user_id, [(s.day, s.status) for s in written], now)
    for on, intent in _freeze_intents(written):
        await write(session, row.user_id, None, [intent], on=on, recorded_at=now,
                    rule_version=rules.version)  # fmt: skip
    for s in written:
        payload = StreakSettled(dhaka_date=s.day, status=s.status,  # type: ignore[arg-type]
                                length=run.current_length, freezes_held=run.freezes_held)  # fmt: skip
        await nfr.publish(session, nfr.make_event(
            STREAK_SETTLED, aggregate_type="streak", aggregate_id=row.user_id,
            payload=payload.model_dump(mode="json"), now=now, user_id=row.user_id))  # fmt: skip
    return settled


async def count_day(
    session: AsyncSession, user_id: uuid.UUID, on: date, answers: int, exams: int,
    now: datetime, rules: RuleSet,
) -> StreakView:  # fmt: skip
    """Lazy settlement before ``on``, then count ``on`` if it qualifies and is unsettled."""
    row = await repo.streak_for_update(session, user_id, first_day=on)
    if row is None:
        raise RuntimeError("streak_state row vanished")
    await settle_through(session, row, on, now, rules)
    if on > row.last_settled_date and counts(answers, exams, rules.streak):
        await repo.mark_counted(session, user_id, on)
        row.last_counted_date = max(row.last_counted_date or on, on)
    return await view(session, row, now, rules)


async def view(
    session: AsyncSession, row: StreakState | None, now: datetime, rules: RuleSet
) -> StreakView:
    """As shown to the student: days before today settled in memory, plus today if counted."""
    if row is None:
        return StreakView(0, 0, 0, today_counted=False)
    run = run_of(row)
    counted = await repo.counted_days(session, row.user_id, run.last_settled_date)
    ahead, today = preview(run, dhaka_date(now), counted, rules.streak)
    length = ahead.current_length + (1 if today else 0)
    return StreakView(length, max(ahead.longest, length), ahead.freezes_held, today_counted=today)
