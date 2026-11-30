"""Board flags (07 §C.3 ``flags.py``; GAM-01 anti-abuse; 01 §3.13 ``board_flags``).

- ``gam.board.flags`` consumes ``answer.recorded``: each rapid guess adds to ``flag_count``
  and to ``recent`` (counts per Dhaka day, the last 7 days). When ``recent`` reaches the
  rule (``boards.auto_hide_flags_7d``, 20) the learner is hidden pending review. XP is never
  reduced (C12); only the boards change.
- A reviewer's decision (``decide``) hides or shows the learner. Showing clears ``recent``,
  so 20 new flags are needed to hide them again.
- Board membership follows through ``gam.board.member``, which runs after the commit and
  reads the committed state, so it is idempotent and never acts on a rolled-back change.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import nfr
from app.modules.gam.internal.boards import membership
from app.modules.gam.internal.engine.rules import rules_for
from app.modules.gam.internal.models import BoardFlag
from app.modules.gam.internal.repositories import flags as repo
from app.modules.nfr.contracts.events import EventEnvelope
from app.modules.nfr.contracts.jobs import JobContext
from app.shared.dhaka_date import dhaka_date

ANSWER_RECORDED = "answer.recorded"  # PRAC's event; GAM reads only its payload
CONSUMER = "gam.board.flags"
MEMBER_KIND = "gam.board.member"
DAYS = 7
AUTO_REASON = "auto_rapid_guess"


def view(row: BoardFlag) -> dict[str, Any]:
    return {"user_id": row.user_id, "flag_count": row.flag_count,
            "hidden": row.hidden_from_boards, "last_flag_at": row.last_flag_at}  # fmt: skip


def merge(recent: dict[str, int], days: list[date], today: date) -> dict[str, int]:
    """Add one per day in ``days`` and keep the last ``DAYS`` Dhaka days."""
    out = dict(recent)
    for d in days:
        out[d.isoformat()] = out.get(d.isoformat(), 0) + 1
    oldest = (today - timedelta(days=DAYS - 1)).isoformat()
    return {d: n for d, n in sorted(out.items()) if d >= oldest}


async def follow(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> None:
    await nfr.enqueue(session, MEMBER_KIND, {"user_id": str(user_id)}, now=now, queue="gam")


async def record(
    session: AsyncSession, events: list[EventEnvelope], now: datetime
) -> set[uuid.UUID]:
    """Count the batch's rapid guesses; the learners hidden by it."""
    hits: dict[uuid.UUID, list[EventEnvelope]] = defaultdict(list)
    for e in events:
        if e.type == ANSWER_RECORDED and e.user_id and e.payload.get("rapid_guess"):
            hits[e.user_id].append(e)
    limit = (await rules_for(session, now)).boards.auto_hide_flags_7d if hits else 0
    hidden = set()
    for user_id in sorted(hits):
        row = await repo.locked(session, user_id, now)
        found = hits[user_id]
        days = [date.fromisoformat(e.payload["effective_dhaka_date"]) for e in found]
        row.flag_count += len(found)
        row.last_flag_at = max([*(e.recorded_at for e in found), *filter(None, [row.last_flag_at])])
        row.recent = merge(row.recent, days, dhaka_date(now))
        row.updated_at = now
        if not row.hidden_from_boards and sum(row.recent.values()) >= limit:
            row.hidden_from_boards, row.reason = True, AUTO_REASON
            hidden.add(user_id)
            await follow(session, user_id, now)
    return hidden


@nfr.consumer(CONSUMER, [ANSWER_RECORDED], queue="gam")
async def on_answers(session: AsyncSession, events: list[EventEnvelope]) -> None:
    await record(session, events, datetime.now(UTC))


async def handle_member(ctx: JobContext, payload: dict[str, Any]) -> None:
    """Drop or restore one learner on the live boards to match ``board_flags``."""
    user_id = uuid.UUID(payload["user_id"])
    row = await repo.get(ctx.session, user_id)
    if row is not None and row.hidden_from_boards:
        await membership.drop(ctx.session, user_id, ctx.now)
    else:
        await membership.restore(ctx.session, user_id, ctx.now)
