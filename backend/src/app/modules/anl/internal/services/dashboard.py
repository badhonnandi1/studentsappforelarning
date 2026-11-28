"""The progress dashboard and weak areas (ANL-01, ANL-03; 07 §D.1 ``/v1/progress/*``).

Read in the learner's enrolment only: another user's enrolment is 404, never 403. The tree is
the enrolment's syllabus version down to topics with each node's attempts and accuracy. The
streak is GAM's, as the student sees it.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.security.actor import Actor
from app.modules import auth, gam, tax
from app.modules.anl.internal.services.deltas import Topic
from app.modules.anl.internal.services.readiness import readiness
from app.modules.anl.internal.services.rebuild import live
from app.shared.dhaka_date import dhaka_today

WEAK_MIN_ATTEMPTS = 10


async def _enrolment(
    session: AsyncSession, actor: Actor, enrolment_id: uuid.UUID
) -> auth.EnrolmentDTO:
    enrolment = await auth.get_enrolment(session, enrolment_id)
    if enrolment is None or enrolment.user_id != actor.user_id:
        raise NotFoundError("Enrolment not found", code="enrolment_not_found")
    return enrolment


def _accuracy(topic: Topic | None) -> float | None:
    return round(topic.correct / topic.attempts, 4) if topic and topic.attempts else None


def _name(node: tax.NodeDTO, lang: str) -> str:
    return node.name_en if lang == "en" and node.name_en else node.name_bn


def _tree(nodes: Sequence[tax.NodeDTO], topics: Mapping[uuid.UUID, Topic], lang: str) -> list[Any]:
    children: dict[uuid.UUID | None, list[tax.NodeDTO]] = {}
    for node in sorted(nodes, key=lambda n: (n.sort, n.stable_key)):
        children.setdefault(node.parent_id, []).append(node)

    def build(parent: uuid.UUID | None) -> list[dict[str, Any]]:
        return [{"node_id": n.id, "level": n.level_code, "name": _name(n, lang),
                 "attempts": topics[n.id].attempts if n.id in topics else 0,
                 "accuracy": _accuracy(topics.get(n.id)), "children": build(n.id)}
                for n in children.get(parent, [])]  # fmt: skip

    return build(None)


async def _nodes(session: AsyncSession, enrolment: auth.EnrolmentDTO) -> list[tax.NodeDTO]:
    tree = await tax.get_tree(session, enrolment.syllabus_version_id)
    return [n for n in tree.nodes if n.is_active] if tree else []


async def dashboard(
    session: AsyncSession, actor: Actor, enrolment_id: uuid.UUID, now: datetime
) -> dict[str, Any]:
    async with session.begin():
        enrolment = await _enrolment(session, actor, enrolment_id)
        nodes = await _nodes(session, enrolment)
        state = await live(session, actor.user_id, enrolment.id)
        streak = await gam.get_streak(session, actor.user_id, now)
    roots = [state.topics[n.id] for n in nodes if n.parent_id is None and n.id in state.topics]
    today = dhaka_today(now)

    def study(days: int) -> int:
        since = today - timedelta(days=days - 1)
        return sum(d.time_spent_ms for day, d in state.days.items() if day >= since)

    ready = readiness(nodes, state.topics)
    return {
        "readiness": {"score": ready.score, "coverage": ready.coverage,
                      "recent_accuracy": ready.recent_accuracy,
                      "method_version": ready.method_version},
        "tree": _tree(nodes, state.topics, enrolment.version_lang),
        "totals": {"attempts": sum(t.attempts for t in roots),
                   "correct": sum(t.correct for t in roots),
                   "study_time_ms_7d": study(7), "study_time_ms_30d": study(30)},
        "streak": {"length": streak.length, "longest": streak.longest,
                   "freezes": streak.freezes_held},
    }  # fmt: skip


async def weak_areas(
    session: AsyncSession, actor: Actor, enrolment_id: uuid.UUID, limit: int
) -> dict[str, Any]:
    """The lowest-accuracy leaf topics with at least 10 attempts; ties go to more attempts."""
    async with session.begin():
        enrolment = await _enrolment(session, actor, enrolment_id)
        nodes = await _nodes(session, enrolment)
        state = await live(session, actor.user_id, enrolment.id)
    parents = {n.parent_id for n in nodes}
    weak = [(n, state.topics[n.id]) for n in nodes if n.id not in parents and n.id in state.topics
            and state.topics[n.id].attempts >= WEAK_MIN_ATTEMPTS]  # fmt: skip
    weak.sort(key=lambda p: (p[1].correct / p[1].attempts, -p[1].attempts, p[0].stable_key))
    return {"items": [
        {"node_id": n.id, "name": _name(n, enrolment.version_lang), "accuracy": _accuracy(t),
         "attempts": t.attempts, "start_session": {"kind": "weak_topic", "node_id": n.id}}
        for n, t in weak[:limit]]}  # fmt: skip
