"""Rebuild one (user, enrolment) from its answers with the delta function the transaction uses
(07 §B.5): ``compare`` reports differences without writing (the weekly audit's check).

PRAC feeds the facts (ANL never reads ``practice``) in the order the transaction saw them,
``received_at`` then id, which also fixes the order of each node's ``recent`` outcomes.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.anl.contracts.facts import AnswerFact
from app.modules.anl.internal.repositories import progress
from app.modules.anl.internal.services.deltas import Day, State, Topic
from app.modules.anl.internal.services.record import chains

TOPIC_FIELDS = tuple(Topic.__dataclass_fields__)
DAY_FIELDS = tuple(Day.__dataclass_fields__)


async def compute(session: AsyncSession, facts: Iterable[AnswerFact]) -> State:
    ordered = list(facts)
    by_node = await chains(session, {f.node_id for f in ordered})
    state = State()
    for fact in ordered:
        state.add(fact, by_node[fact.node_id])
    return state


async def live(session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID) -> State:
    state = State()
    for row in await progress.topics(session, user_id, enrolment_id):
        state.topics[row.node_id] = Topic(**{k: getattr(row, k) for k in TOPIC_FIELDS})
    for day in await progress.days(session, user_id, enrolment_id):
        state.days[day.dhaka_date] = Day(**{k: getattr(day, k) for k in DAY_FIELDS})
    return state


def differences(expected: State, actual: State) -> list[str]:
    """Human-readable keys of every row that differs, e.g. ``topic:<id>`` or ``day:2026-03-01``."""
    keys = [f"topic:{n}" for n in expected.topics.keys() | actual.topics.keys()
            if expected.topics.get(n) != actual.topics.get(n)]  # fmt: skip
    keys += [f"day:{d.isoformat()}" for d in expected.days.keys() | actual.days.keys()
             if expected.days.get(d) != actual.days.get(d)]  # fmt: skip
    return sorted(keys)


async def rebuild_user(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID,
    facts: Iterable[AnswerFact], *, compare: bool = False,
) -> list[str]:  # fmt: skip
    """Inside the caller's transaction. Returns the differences between the rebuilt and the
    live state (before the write, when not comparing)."""
    expected = await compute(session, facts)
    found = differences(expected, await live(session, user_id, enrolment_id))
    if compare:
        return found
    owner = {"user_id": user_id, "track_enrolment_id": enrolment_id}
    await progress.replace(
        session, user_id, enrolment_id,
        [{**owner, "node_id": n, **vars(t)} for n, t in expected.topics.items()],
        [{**owner, "dhaka_date": d, **vars(day)} for d, day in expected.days.items()],
    )  # fmt: skip
    return found


async def apply_rescore(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID,
    facts: Iterable[AnswerFact],
) -> None:  # fmt: skip
    """A key correction changed some outcomes. ``recent`` depends on answer order, so the
    (user, enrolment) is rebuilt from its facts instead of patched, in the caller's
    transaction."""
    await rebuild_user(session, user_id, enrolment_id, facts)
