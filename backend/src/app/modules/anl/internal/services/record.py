"""Record one answer into the projections, inside the answer transaction (07 §C.4 step 5):
the primary node and every ancestor (topic, chapter, subject, paper levels) and the Dhaka day."""

from __future__ import annotations

import uuid
from collections.abc import Collection

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import tax
from app.modules.anl.contracts.facts import AnswerFact
from app.modules.anl.internal.repositories import progress


async def chains(
    session: AsyncSession, node_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Each node with its ancestors, root first then the node."""
    ancestors = await tax.get_ancestors(session, list(node_ids))
    return {n: [a.id for a in ancestors.get(n, [])] + [n] for n in node_ids}


async def record_answer(session: AsyncSession, fact: AnswerFact) -> None:
    chain = (await chains(session, [fact.node_id]))[fact.node_id]
    await progress.increment(session, fact, chain)
