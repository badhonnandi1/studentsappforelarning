"""Admin question search (06 §D.2 ``GET /v1/admin/questions``, CMS-05).

- **With ``q``:** ``nfr.search_questions`` ranks the indexed versions (published and retired:
  only those are in ``search_documents``), then QB supplies the rows. ``status`` other than
  published or retired matches nothing here.
- **Without ``q``:** ``qb.list_questions``, every status, newest first, one row per question
  (its latest version).
- **Scope:** results stay inside the caller's ``content.read`` grants. A subject grant is
  that subtree, a track grant the subtrees of its top-level nodes, a global grant (or super
  admin) everything; institution scopes cover no bank content.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Any

from pydantic_core import to_jsonable_python
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pagination import time_id_after, time_id_cursor
from app.core.security.actor import Actor
from app.modules import nfr, qb, tax
from app.modules.cms.internal.schemas.search import SearchParams

PERMISSION = "content.read"
DOC_STATUS = {"published": "active", "retired": "retired"}


async def scope_roots(session: AsyncSession, actor: Actor) -> list[uuid.UUID] | None:
    """The subtree roots the caller may read; ``None`` when unrestricted."""
    if actor.is_super_admin:
        return None
    roots: list[uuid.UUID] = []
    for grant in actor.grants:
        if grant.permission != PERMISSION:
            continue
        if grant.scope_type == "global":
            return None
        if grant.scope_id is not None and grant.scope_type == "subject":
            roots.append(grant.scope_id)
        elif grant.scope_id is not None and grant.scope_type == "track":
            roots.extend(await tax.get_track_roots(session, grant.scope_id))
    return list(dict.fromkeys(roots))


def _filter(p: SearchParams, roots: list[uuid.UUID] | None) -> nfr.SearchFilter:
    node = () if p.node_id is None else (p.node_id,)
    meta: dict[str, Any] = {k: v for k, v in {
        "source_board": p.source_board, "bloom": p.bloom, "rights": p.rights,
        "author_id": None if p.author_id is None else str(p.author_id),
        "has_explanation": p.has_explanation}.items() if v is not None}  # fmt: skip
    statuses = ("active", "retired") if p.status is None else tuple(
        s for s in (DOC_STATUS.get(p.status),) if s)  # fmt: skip
    return nfr.SearchFilter(
        lang=p.lang, statuses=statuses, node_ids=node if p.include_descendants else (),
        direct_node_ids=() if p.include_descendants else node,
        within=None if roots is None else tuple(roots),
        question_types=() if p.type is None else (p.type,),
        tenant_ids=None if p.tenant_id is None else (p.tenant_id,),
        source_year=p.source_year, difficulty_min=p.difficulty_min,
        difficulty_max=p.difficulty_max, metadata=meta, metadata_tags=tuple(p.tags),
    )  # fmt: skip


async def _list_filter(
    session: AsyncSession, p: SearchParams, roots: list[uuid.UUID] | None
) -> qb.ListFilter:
    nodes: frozenset[uuid.UUID] | None = None
    if p.node_id is not None:
        nodes = frozenset(await tax.get_subtree_ids(session, [p.node_id])
                          if p.include_descendants else {p.node_id})  # fmt: skip
    within = None if roots is None else frozenset(await tax.get_subtree_ids(session, roots))
    return qb.ListFilter(
        types=() if p.type is None else (p.type,), statuses=() if p.status is None else
        (p.status,), node_ids=nodes, within=within, source_board=p.source_board,
        source_year=p.source_year, bloom=p.bloom, difficulty_min=p.difficulty_min,
        difficulty_max=p.difficulty_max, tags=tuple(p.tags), rights=p.rights,
        author_id=p.author_id, has_explanation=p.has_explanation, lang=p.lang,
        tenant_ids=None if p.tenant_id is None else (p.tenant_id,),
    )  # fmt: skip


async def _items(
    session: AsyncSession, rows: list[qb.QuestionRow], scores: dict[uuid.UUID, float] | None
) -> list[dict[str, Any]]:
    names = {n.id: n for n in await tax.get_nodes(session, [i for r in rows for i in r.node_ids])}
    items = []
    for row in rows:
        item = asdict(row)
        item["nodes"] = [{"id": i, "name_bn": names[i].name_bn, "name_en": names[i].name_en,
                          "is_primary": i == row.primary_node_id}
                         for i in item.pop("node_ids") if i in names]  # fmt: skip
        del item["primary_node_id"]
        if scores is not None:
            item["score"] = scores.get(row.version_id)
        items.append(item)
    return items


async def search(session: AsyncSession, actor: Actor, p: SearchParams) -> dict[str, Any]:
    async with session.begin():
        roots = await scope_roots(session, actor)
        if roots == []:
            return {"items": [], "next_cursor": None}
        if p.q and p.q.strip():
            found = await nfr.search_questions(session, _filter(p, roots), p.q,
                                               limit=p.limit, cursor=p.cursor)  # fmt: skip
            rows = await qb.question_rows(session, [h.entity_id for h in found.hits])
            scores = {h.entity_id: h.score for h in found.hits}
            items, cursor = await _items(session, rows, scores), found.next_cursor
        else:
            listed = await qb.list_questions(session, await _list_filter(session, p, roots),
                                             after=time_id_after(p.cursor), limit=p.limit + 1)  # fmt: skip
            more, listed = len(listed) > p.limit, listed[: p.limit]
            items = await _items(session, listed, None)
            last = listed[-1] if more else None
            cursor = None if last is None else time_id_cursor(last.updated_at, last.question_id)
    return dict(to_jsonable_python({"items": items, "next_cursor": cursor}))
