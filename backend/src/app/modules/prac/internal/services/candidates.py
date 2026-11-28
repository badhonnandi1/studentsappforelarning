"""Candidate pools for composers (07 §C.3, §C.5): selectable versions in the enrolment's
syllabus and language, split into the ones the learner may open and the rest.

Every item's access is its primary node's (free nodes always open). Too few open items gives
403 ``forbidden`` with ``details.upgrade`` when access is the reason, or 422
``too_few_candidates`` with ``details.available`` when the bank is.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError, ValidationAppError
from app.modules import auth, pay, qb, tax
from app.modules.prac.internal.policies.base import PolicyContext
from app.modules.prac.internal.services import history


@dataclass(frozen=True)
class Ctx:
    user_id: uuid.UUID
    enrolment: auth.EnrolmentDTO
    now: datetime
    seed: str

    @property
    def lang(self) -> str:
        return self.enrolment.version_lang


@dataclass(frozen=True)
class Pool:
    open: list[qb.Candidate]  # accessible, in QB order
    total: int  # matching items before the access filter

    def without(self, chosen: Sequence[qb.Candidate]) -> list[qb.Candidate]:
        taken = {c.question_id for c in chosen}
        families = {c.family_id for c in chosen if c.family_id is not None}
        return [c for c in self.open if c.question_id not in taken and c.family_id not in families]


async def require_node(session: AsyncSession, ctx: Ctx, node_id: uuid.UUID) -> tax.NodeDTO:
    """A node of the enrolment's syllabus version (any other is "not found" for this learner)."""
    node = await tax.get_node(session, node_id)
    if node is None or node.syllabus_version_id != ctx.enrolment.syllabus_version_id:
        raise NotFoundError("Node not found", code="node_not_found")
    return node


async def pool(session: AsyncSession, ctx: Ctx, filters: qb.SelectableFilter) -> Pool:
    found = await qb.get_selectable_versions(session, filters.model_copy(update={"lang": ctx.lang}))
    nodes = {c.primary_node_id for c in found if c.primary_node_id is not None}
    in_syllabus = {n.id for n in await tax.get_nodes(session, list(nodes))
                   if n.syllabus_version_id == ctx.enrolment.syllabus_version_id}  # fmt: skip
    mine = [c for c in found if c.primary_node_id in in_syllabus]
    allowed = await pay.allowed_nodes(session, ctx.user_id, in_syllabus, ctx.now)
    return Pool([c for c in mine if c.primary_node_id in allowed], len(mine))


async def policy_context(session: AsyncSession, ctx: Ctx, pool: Pool) -> PolicyContext:
    seen = await history.last_attempts(session, ctx.user_id, {c.question_id for c in pool.open})
    return PolicyContext(user_id=ctx.user_id, seed=ctx.seed, last_attempt=seen)


async def enough(
    session: AsyncSession, ctx: Ctx, pool: Pool, chosen: Sequence[qb.Candidate], minimum: int
) -> list[qb.Candidate]:
    """``chosen`` if it reaches ``minimum``, else the 403 or 422 that explains why not."""
    if len(chosen) >= minimum:
        return list(chosen)
    if pool.total >= minimum:
        offers = await pay.offers_for_track(session, ctx.enrolment.track_id)
        raise ForbiddenError("This content needs an upgrade", code="forbidden",
                             details={"upgrade": [str(p) for p in offers]})  # fmt: skip
    raise ValidationAppError("Not enough questions for this session", code="too_few_candidates",
                             details={"available": len(pool.open)})  # fmt: skip
