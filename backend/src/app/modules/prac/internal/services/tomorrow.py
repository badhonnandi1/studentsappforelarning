"""**[Rule]** The "tomorrow" card (v2 §1 "Next practice at P0", PRAC-01): open mistakes in the
subject, then the weakest topics (ANL-03), then the next topic on the path.

- On the finish screen the subject is the session's; on home there is none, so the subject
  with the most open mistakes is taken (ties in TAX order).
- A weak topic must be one the learner can open; ``count`` is then the default session size.
- ``review_mistakes`` counts the open entries in that subject. With no path left the card is
  ``next_topic`` without a node and a count of 0.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import anl, auth, pay, tax
from app.modules.prac.internal.models import PracticeSession
from app.modules.prac.internal.repositories import mistakes
from app.modules.prac.internal.services.compose_other import DEFAULT_COUNT
from app.modules.prac.internal.services.path import Step, chapters, steps, tax_order


@dataclass(frozen=True)
class Learner:
    """What home and the finish screen read about the learner in one enrolment."""

    nodes: list[tax.NodeDTO]  # active syllabus nodes
    progress: anl.ProgressRead
    path: list[Step]
    allowed: set[uuid.UUID]  # chapters and weak topics the learner can open
    open_by_subject: dict[uuid.UUID, int]


async def gather(
    session: AsyncSession, user_id: uuid.UUID, enrolment: auth.EnrolmentDTO, now: datetime
) -> Learner:
    tree = await tax.get_tree(session, enrolment.syllabus_version_id)
    nodes = [n for n in tree.nodes if n.is_active] if tree else []
    progress = await anl.get_progress(session, user_id, enrolment.id, nodes)
    wanted = {c.id for c in chapters(nodes)} | set(progress.weakest)
    allowed = await pay.allowed_nodes(session, user_id, wanted, now)
    return Learner(nodes, progress, steps(nodes, progress.coverage, allowed), allowed,
                   await mistakes.open_counts(session, user_id))  # fmt: skip


def subject_of(nodes: Sequence[tax.NodeDTO], node_id: uuid.UUID | None) -> uuid.UUID | None:
    """The ``subject`` at or above the node, else the root; ``None`` without a node."""
    by_id = {n.id: n for n in nodes}
    node = by_id.get(node_id) if node_id else None
    while node is not None and node.level_code != "subject" and node.parent_id in by_id:
        node = by_id[node.parent_id]
    return node.id if node is not None else None


async def for_session(
    session: AsyncSession, user_id: uuid.UUID, row: PracticeSession, now: datetime
) -> dict[str, Any]:
    enrolment = await auth.get_enrolment(session, row.track_enrolment_id)
    if enrolment is None:
        return {"kind": "next_topic", "node_id": None, "count": 0}
    learner = await gather(session, user_id, enrolment, now)
    return card(learner, subject=subject_of(learner.nodes, row.node_id))


def card(learner: Learner, *, subject: uuid.UUID | None = None) -> dict[str, Any]:
    open_by_subject, allowed = learner.open_by_subject, learner.allowed
    order = {n.id: i for i, n in enumerate(tax_order(learner.nodes))}
    scope = [subject] if subject is not None else sorted(
        (s for s in open_by_subject if s in order), key=lambda s: (-open_by_subject[s], order[s]))  # fmt: skip
    for s in scope:
        if open_by_subject.get(s, 0):
            return {"kind": "review_mistakes", "node_id": s, "count": open_by_subject[s]}
    weak = next((t for t in learner.progress.weakest if t in allowed), None)
    if weak is not None:
        return {"kind": "weak_topic", "node_id": weak, "count": DEFAULT_COUNT}
    step = next((s for s in learner.path if s.state == "current"), None)
    if step is not None:
        return {"kind": "next_topic", "node_id": step.node.id, "count": DEFAULT_COUNT}
    return {"kind": "next_topic", "node_id": None, "count": 0}
