"""Composers for the other session kinds (07 §C.5). The lesson has its own file."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.modules import pay, qb, tax
from app.modules.prac.internal.policies.rule_based import DEFAULT_POLICY
from app.modules.prac.internal.schemas.sessions import CustomFilters
from app.modules.prac.internal.services import candidates, history
from app.modules.prac.internal.services.candidates import Ctx, Pool
from app.modules.prac.internal.services.composed import Composed

MIN_ITEMS = 5  # policy-chosen kinds
DEFAULT_COUNT = 10
MAX_LISTED = 100  # textbook exercises, mistakes
MAX_PAPER = 200


async def _by_policy(
    session: AsyncSession, ctx: Ctx, pool: Pool, count: int, minimum: int = MIN_ITEMS
) -> list[qb.Candidate]:
    chosen = DEFAULT_POLICY.select(await candidates.policy_context(session, ctx, pool), pool.open,
                                   count)  # fmt: skip
    return await candidates.enough(session, ctx, pool, chosen, minimum)


async def custom(session: AsyncSession, ctx: Ctx, f: CustomFilters) -> Composed:
    for node_id in f.node_ids:
        await candidates.require_node(session, ctx, node_id)
    src = f.source
    pool = await candidates.pool(session, ctx, qb.SelectableFilter(
        node_ids=tuple(f.node_ids), types=tuple(f.types), difficulty=tuple(f.difficulty),
        source_kind=src.kind if src else None, source_board=src.board if src else None,
        source_year=src.year if src else None, source_unit=src.unit if src else None,
        source_exam_name=src.exam_name if src else None,
    ))  # fmt: skip
    chosen = await _by_policy(session, ctx, pool, f.count)
    marking = f.negative_marking.per_wrong_marks if f.negative_marking else 0
    return Composed.of(chosen, mode="learn", filters=f.model_dump(mode="json"),
                       time_limit_s=f.time_limit_s, negative_marking=marking)  # fmt: skip


async def chapter(session: AsyncSession, ctx: Ctx, node: tax.NodeDTO, count: int | None,
                  kind_filters: dict[str, object] | None = None) -> Composed:  # fmt: skip
    """Chapter practice, and weak-topic practice (the policy restricted to one node)."""
    pool = await candidates.pool(session, ctx, qb.SelectableFilter(node_ids=(node.id,)))
    chosen = await _by_policy(session, ctx, pool, count or DEFAULT_COUNT)
    return Composed.of(chosen, mode="learn", node_id=node.id, filters=dict(kind_filters or {}))


def _tree_order(tree: tax.TreeDTO) -> dict[uuid.UUID, int]:
    """Depth-first position of every node, siblings by ``sort`` (the textbook's order)."""
    children: dict[uuid.UUID | None, list[tax.NodeDTO]] = {}
    for n in tree.nodes:
        children.setdefault(n.parent_id, []).append(n)
    order: dict[uuid.UUID, int] = {}
    stack = sorted(children.get(None, []), key=lambda n: (n.sort, n.id), reverse=True)
    while stack:
        node = stack.pop()
        order[node.id] = len(order)
        stack.extend(sorted(children.get(node.id, []), key=lambda n: (n.sort, n.id), reverse=True))
    return order


async def textbook(session: AsyncSession, ctx: Ctx, node: tax.NodeDTO) -> Composed:
    pool = await candidates.pool(session, ctx, qb.SelectableFilter(
        node_ids=(node.id,), source_kind="textbook_exercise"))  # fmt: skip
    tree = await tax.get_tree(session, node.syllabus_version_id)
    order = _tree_order(tree) if tree is not None else {}
    listed = sorted(pool.open, key=lambda c: (order.get(c.primary_node_id or node.id, 0),
                                              c.question_version_id))[:MAX_LISTED]  # fmt: skip
    chosen = await candidates.enough(session, ctx, pool, listed, 1)
    return Composed.of(chosen, mode="learn", node_id=node.id)


async def _listed(
    session: AsyncSession, ctx: Ctx, question_ids: Sequence[uuid.UUID]
) -> tuple[Pool, list[qb.Candidate]]:
    """Given questions in the given order, each as its current published version."""
    pool = await candidates.pool(
        session, ctx, qb.SelectableFilter(question_ids=tuple(question_ids))
    )
    by_question = {c.question_id: c for c in pool.open}
    return pool, [by_question[q] for q in dict.fromkeys(question_ids) if q in by_question]


async def mistakes(
    session: AsyncSession, ctx: Ctx, subject: tax.NodeDTO | None, count: int | None
) -> Composed:
    wanted = await history.open_mistakes(session, ctx.user_id, subject.id if subject else None,
                                         min(count or MAX_LISTED, MAX_LISTED))  # fmt: skip
    pool, chosen = await _listed(session, ctx, wanted)
    chosen = await candidates.enough(session, ctx, pool, chosen, 1)
    return Composed.of(chosen, mode="learn", node_id=subject.id if subject else None)


async def similar(session: AsyncSession, ctx: Ctx, question_ids: Sequence[uuid.UUID]) -> Composed:
    pool, chosen = await _listed(session, ctx, question_ids)
    chosen = await candidates.enough(session, ctx, pool, chosen, 1)
    return Composed.of(
        chosen, mode="learn", filters={"question_ids": [str(q) for q in question_ids]}
    )


async def past_paper(session: AsyncSession, ctx: Ctx, paper_id: uuid.UUID) -> Composed:
    paper = await qb.get_paper(session, paper_id)
    track = ctx.enrolment.track_id
    if (paper is None or paper.status != "published" or paper.tenant_id is not None
            or (paper.track_ids and track not in paper.track_ids)):  # fmt: skip
        raise NotFoundError("Paper not found", code="paper_not_found")
    versions = await qb.get_versions(session, [i.question_version_id for i in paper.items])
    live = [v for v in versions if v.selectable][:MAX_PAPER]
    nodes = await qb.get_primary_nodes(session, [v.question_id for v in live])
    allowed = await pay.allowed_nodes(session, ctx.user_id, set(nodes.values()), ctx.now)
    items = [(v.question_id, v.id) for v in live if nodes.get(v.question_id) in allowed]
    if not items:
        await candidates.enough(session, ctx, Pool([], len(live)), [], 1)
    return Composed(items, mode="test", paper_id=paper.id,
                    time_limit_s=min(max(paper.duration_min * 60, 60), 14400))  # fmt: skip
