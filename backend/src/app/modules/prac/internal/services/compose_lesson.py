"""The lesson rule (v2 §1.1): one recall item, two or three application items, one past-paper
item, and one open mistake from this subject when there is one; 5–8 items in all.

A slot the bank cannot fill is left for the top-up, which takes any open item of the topic
through the policy until the lesson has five.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules import qb, tax
from app.modules.prac.internal.policies.base import PolicyContext
from app.modules.prac.internal.policies.rule_based import DEFAULT_POLICY
from app.modules.prac.internal.services import candidates, history
from app.modules.prac.internal.services.candidates import Ctx, Pool
from app.modules.prac.internal.services.composed import Composed

RECALL = frozenset({"knowledge", "comprehension"})
APPLICATION = frozenset({"application", "higher_ability"})
PAST_PAPER = frozenset({"board", "admission", "job", "school"})
MIN_ITEMS, MAX_ITEMS = 5, 8


class _Picker:
    def __init__(self, ctx: PolicyContext) -> None:
        self.ctx = ctx
        self.chosen: list[qb.Candidate] = []

    def take(self, pool: Pool, n: int, keep: Callable[[qb.Candidate], bool] = bool) -> None:
        room = min(n, MAX_ITEMS - len(self.chosen))
        if room > 0:
            options = [c for c in pool.without(self.chosen) if keep(c)]
            self.chosen.extend(DEFAULT_POLICY.select(self.ctx, options, room))


async def _subject_of(session: AsyncSession, node: tax.NodeDTO) -> tax.NodeDTO:
    chain = (await tax.get_ancestors(session, [node.id])).get(node.id, [])
    return chain[0] if chain else node


async def lesson(session: AsyncSession, ctx: Ctx, node: tax.NodeDTO) -> Composed:
    pool = await candidates.pool(session, ctx, qb.SelectableFilter(node_ids=(node.id,)))
    picker = _Picker(await candidates.policy_context(session, ctx, pool))
    picker.take(pool, 1, lambda c: c.bloom_level in RECALL)
    picker.take(pool, 3, lambda c: c.bloom_level in APPLICATION)
    picker.take(pool, 1, lambda c: c.source_kind in PAST_PAPER)
    subject = await _subject_of(session, node)
    mistakes = await history.open_mistakes(session, ctx.user_id, subject.id, 5)
    if mistakes:
        own = await candidates.pool(session, ctx, qb.SelectableFilter(question_ids=tuple(mistakes)))
        picker.take(own, 1)
    picker.take(pool, MIN_ITEMS - len(picker.chosen))
    chosen = await candidates.enough(session, ctx, pool, picker.chosen, MIN_ITEMS)
    return Composed.of(chosen, mode="learn", node_id=node.id)
