"""ANL reads for other modules (07 §C.5 home): chapter coverage and the weakest topics, from one
read of the projections, in the caller's transaction.

- Coverage of a chapter is readiness's: the share of its leaf topics with an attempt.
- The weakest topics are the weak-areas rule (ANL-03): leaf topics with at least 10 attempts,
  lowest accuracy first, ties to more attempts, then the stable key.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import tax
from app.modules.anl.internal.services.deltas import Topic
from app.modules.anl.internal.services.readiness import CHAPTER, coverage_of
from app.modules.anl.internal.services.rebuild import live

WEAK_MIN_ATTEMPTS = 10


@dataclass(frozen=True)
class ProgressRead:
    coverage: dict[uuid.UUID, float]  # chapter id -> 0..1
    weakest: list[uuid.UUID]  # leaf topic ids, weakest first


def weak(
    nodes: Sequence[tax.NodeDTO], topics: Mapping[uuid.UUID, Topic]
) -> list[tuple[tax.NodeDTO, Topic]]:
    parents = {n.parent_id for n in nodes}
    found = [(n, topics[n.id]) for n in nodes if n.id not in parents and n.id in topics
             and topics[n.id].attempts >= WEAK_MIN_ATTEMPTS]  # fmt: skip
    return sorted(found, key=lambda p: (p[1].correct / p[1].attempts, -p[1].attempts,
                                        p[0].stable_key))  # fmt: skip


async def get_progress(
    session: AsyncSession, user_id: uuid.UUID, enrolment_id: uuid.UUID,
    nodes: Sequence[tax.NodeDTO],
) -> ProgressRead:  # fmt: skip
    """``nodes``: the enrolment's active syllabus nodes (the caller has them already)."""
    state = await live(session, user_id, enrolment_id)
    chapters = [n for n in nodes if n.level_code == CHAPTER]
    return ProgressRead({c.id: float(coverage_of(nodes, c, state.topics)) for c in chapters},
                        [n.id for n, _ in weak(nodes, state.topics)])  # fmt: skip
