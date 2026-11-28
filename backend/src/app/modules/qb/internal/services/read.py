"""``get_versions`` and ``get_selectable_versions`` (06 §B.2, §C.3, §C.6), in the caller's session.

``qv:{id}:{lang}:{k|nk}`` holds a version DTO for 7 days (``lang`` is ``all`` when no language
is asked for). Only **selectable** versions are cached: their content is frozen by the trigger,
and the pipeline columns are final. Retiring or re-rendering a version moves columns the DTO
shows, so those paths call ``forget_versions``. Redis being down only costs the cache.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from typing import Any

import structlog
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.modules import tax
from app.modules.qb.contracts.selection import Candidate, SelectableFilter
from app.modules.qb.contracts.versions import ContentDTO, QuestionVersionDTO, SubpartDTO
from app.modules.qb.internal.repositories import versions_read as repo

log = structlog.get_logger(__name__)
TTL_S = 7 * 86_400
LANGS = ("bn", "en", "all")
PUBLIC_PART = ("id", "label", "ordinal", "marks", "bloom_level", "prompt_bn", "prompt_en")


def cache_key(version_id: uuid.UUID, lang: str | None, include_key: bool) -> str:
    return f"qv:{version_id}:{lang or 'all'}:{'k' if include_key else 'nk'}"


async def _cached(keys: list[str]) -> list[Any]:
    try:
        return list(await get_redis().mget(keys))
    except (RedisError, OSError):
        log.warning("qv_cache_unavailable")
        return [None] * len(keys)


async def _store(items: dict[str, str]) -> None:
    try:
        async with get_redis().pipeline(transaction=False) as pipe:
            for key, value in items.items():
                pipe.set(key, value, ex=TTL_S)
            await pipe.execute()
    except (RedisError, OSError):
        log.warning("qv_cache_unavailable")


async def forget_versions(ids: Iterable[uuid.UUID]) -> None:
    """Drop every cached form of these versions (after retire or a re-render)."""
    keys = [cache_key(i, lang, k) for i in ids for lang in LANGS for k in (True, False)]
    if not keys:
        return
    try:
        await get_redis().delete(*keys)
    except (RedisError, OSError):
        log.warning("qv_cache_unavailable")


async def _load(
    session: AsyncSession, ids: list[uuid.UUID], lang: str | None, include_key: bool
) -> list[QuestionVersionDTO]:
    found = await repo.versions(session, ids)
    if not found:
        return []
    got = [v.id for v, _ in found]
    content = await repo.content(session, got, lang)
    parts, points = await repo.subparts(session, got, with_rubric=include_key)
    out = []
    for version, qtype in found:
        own = [p for p in parts if p.question_version_id == version.id]
        subparts = [
            SubpartDTO.model_validate(
                {**{f: getattr(p, f) for f in PUBLIC_PART},
                 "rubric": [r for r in points if r.subpart_id == p.id]}
                | ({"model_answer_bn": p.model_answer_bn, "model_answer_en": p.model_answer_en}
                   if include_key else {})
            )
            for p in own
        ]  # fmt: skip
        out.append(QuestionVersionDTO.model_validate({
            **{f: getattr(version, f) for f in QuestionVersionDTO.model_fields
               if f not in {"type", "content", "subparts", "answer_key"}},
            "type": qtype,
            "content": [ContentDTO.model_validate(c) for c in content
                        if c.question_version_id == version.id],
            "subparts": subparts,
            "answer_key": version.answer_key if include_key else None,
        }))  # fmt: skip
    return out


async def get_versions(
    session: AsyncSession,
    ids: Sequence[uuid.UUID],
    *,
    include_key: bool = False,
    lang: str | None = None,
) -> list[QuestionVersionDTO]:
    """The versions in the order asked; unknown ids are left out (callers check the length).

    ``include_key=False`` (learner payloads) leaves out the key, model answers and rubric.
    ``lang`` keeps only that language's content.
    """
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return []
    keys = [cache_key(i, lang, include_key) for i in wanted]
    by_id: dict[uuid.UUID, QuestionVersionDTO] = {}
    for version_id, raw in zip(wanted, await _cached(keys), strict=True):
        if raw is not None:
            by_id[version_id] = QuestionVersionDTO.model_validate_json(raw)
    missing = [i for i in wanted if i not in by_id]
    loaded = await _load(session, missing, lang, include_key) if missing else []
    by_id.update({dto.id: dto for dto in loaded})
    fresh = {
        cache_key(d.id, lang, include_key): d.model_dump_json() for d in loaded if d.selectable
    }
    if fresh:
        await _store(fresh)
    return [by_id[i] for i in wanted if i in by_id]


async def get_selectable_versions(
    session: AsyncSession, filters: SelectableFilter
) -> list[Candidate]:
    """Published, rendered and indexed versions matching ``filters``, ordered by version id."""
    nodes: Sequence[uuid.UUID] | None = None
    if filters.node_ids:
        nodes = list(
            await tax.get_subtree_ids(session, filters.node_ids)
            if filters.include_descendants
            else filters.node_ids
        )
    rows = await repo.selectable(session, filters, nodes)
    return [Candidate.model_validate(row._mapping) for row in rows]
