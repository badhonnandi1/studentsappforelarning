"""``search_questions`` (06 §C.1 step 7, NFR-04 lexical): filters, then four ranked candidate
lists merged by reciprocal rank fusion (``k = 60``; the vector list joins in B4).

1. **Lexical:** ``tsv @@`` an OR query of the query's lexemes, by ``ts_rank``.
2. **Folded trigram:** the folded query ``<%`` ``folded_text`` (misspelt Bangla).
3. **Banglish trigram:** the romanised, folded query ``<%`` ``banglish_text`` (Latin script,
   and Bangla against Bangla through the same romanisation).
4. **Maths:** overlap of the query's canonical maths tokens with ``math_tokens``.

A query that reads as a whole formula (no ``$``, not Bangla, maths characters) is ranked by the
maths list alone: the text lists only match stray LaTeX letters and digits, and a distractor
found by two of them would outrank the formula's best match (06 §F.1 #6). When the maths list
finds nothing, all four lists run.

Each list keeps its best ``CANDIDATES`` rows; a version's rows in both languages count as one
hit (its best). Ties break on the entity id, and the cursor is an offset into that order, so
pages are stable while the index does not change. Without ``q`` the order is newest first.
"""

from __future__ import annotations

import base64
import uuid
from typing import Any, Final

from sqlalchemy import ARRAY, Select, Text, cast, func, literal, or_, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ValidationAppError
from app.modules.nfr.contracts.search import SearchFilter, SearchHit, SearchPage
from app.modules.nfr.internal.models import SearchDocument as D
from app.modules.nfr.internal.search import math_canonical, text_fields
from app.shared import bangla_text

RRF_K: Final = 60
CANDIDATES: Final = 500
TRGM_THRESHOLD: Final = "0.35"
MATH_HINTS: Final = frozenset("^_=\\{}+*/")


def _uuids(values: tuple[uuid.UUID, ...]) -> Any:
    return cast(list(values), ARRAY(PG_UUID(as_uuid=True)))


def _where(f: SearchFilter) -> list[Any]:
    conds: list[Any] = [D.entity_type == f.entity_type, D.status.in_(f.statuses)]
    if f.lang is not None:
        conds.append(D.lang == f.lang)
    if f.node_ids:
        conds.append(D.node_ids.overlap(_uuids(f.node_ids)))
    if f.within is not None:
        conds.append(D.node_ids.overlap(_uuids(f.within)))
    if f.direct_node_ids:
        conds.append(D.metadata_["direct_node_ids"].has_any(
            cast([str(n) for n in f.direct_node_ids], ARRAY(Text))))  # fmt: skip
    if f.question_types:
        conds.append(D.question_type.in_(f.question_types))
    if f.public:
        conds.append(D.tenant_id.is_(None))
    elif f.tenant_ids is not None:
        conds.append(or_(D.tenant_id.is_(None), D.tenant_id.in_(f.tenant_ids)))
    for column, value in ((D.source_kind, f.source_kind), (D.source_year, f.source_year)):
        if value is not None:
            conds.append(column == value)
    if f.difficulty_min is not None:
        conds.append(D.difficulty >= f.difficulty_min)
    if f.difficulty_max is not None:
        conds.append(D.difficulty <= f.difficulty_max)
    contained = {**f.metadata, **({"tags": list(f.metadata_tags)} if f.metadata_tags else {})}
    if contained:
        conds.append(D.metadata_.contains(cast(contained, JSONB)))
    return conds


def formula(q: str) -> bool:
    """The whole query is a formula: no maths delimiters, not Bangla, and a maths character."""
    return (not math_canonical.segments(q) and not bangla_text.is_bangla(q)
            and any(c in MATH_HINTS for c in q))  # fmt: skip


def maths_of(q: str) -> list[str]:
    """Delimited maths in the query, or the whole query when it reads as a formula."""
    if math_canonical.segments(q):
        return math_canonical.text_tokens(q)
    return math_canonical.tokens(q) if formula(q) else []


def _lists(q: str, conds: list[Any]) -> list[Select[uuid.UUID, uuid.UUID]]:
    """The text lists, then the maths list (last) when the query has maths."""
    cols = (D.entity_id, D.id)
    out: list[Select[uuid.UUID, uuid.UUID]] = []
    if words := text_fields.lexemes(text_fields.plain(q)):
        tsq = func.to_tsquery("simple", literal(text_fields.tsquery(words)))
        out.append(select(*cols).where(*conds, D.tsv.op("@@")(tsq))
                   .order_by(func.ts_rank(D.tsv, tsq).desc(), D.id))  # fmt: skip
    plain = text_fields.plain(q)
    for column, form in ((D.folded_text, bangla_text.fold(plain)),
                         (D.banglish_text, text_fields.banglish(plain))):  # fmt: skip
        if form.strip():
            out.append(select(*cols).where(*conds, literal(form).op("<%")(column))
                       .order_by(func.word_similarity(form, column).desc(), D.id))  # fmt: skip
    if tokens := maths_of(q):
        wanted = cast(tokens, ARRAY(Text))
        each = func.unnest(D.math_tokens).table_valued("tok").render_derived()
        overlap = select(func.count()).select_from(each) \
            .where(each.c.tok == func.any(wanted)).scalar_subquery()  # fmt: skip
        out.append(select(*cols).where(*conds, D.math_tokens.overlap(wanted))
                   .order_by(overlap.desc(), D.id))  # fmt: skip
    return [s.limit(CANDIDATES) for s in out]


def _offset(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        return int(base64.urlsafe_b64decode(cursor.encode()).decode())
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationAppError("The cursor is not valid", details={"field": "cursor"}) from exc


def _cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(str(offset).encode()).decode()


async def _fuse(
    session: AsyncSession, lists: list[Select[uuid.UUID, uuid.UUID]]
) -> dict[uuid.UUID, float]:
    scores: dict[uuid.UUID, float] = {}
    for stmt in lists:
        seen: set[uuid.UUID] = set()
        for entity_id, _row_id in (await session.execute(stmt)).all():
            if entity_id in seen:  # the entity's other language: its best rank counts
                continue
            seen.add(entity_id)
            scores[entity_id] = scores.get(entity_id, 0.0) + 1.0 / (RRF_K + len(seen))
    return scores


async def _ranked(session: AsyncSession, q: str, conds: list[Any]) -> list[tuple[uuid.UUID, float]]:
    await session.execute(select(func.set_config("pg_trgm.word_similarity_threshold",
                                                 TRGM_THRESHOLD, True)))  # fmt: skip
    lists = _lists(q, conds)
    alone = formula(q) and bool(maths_of(q))  # the maths list is then the last one
    scores = await _fuse(session, lists[-1:]) if alone else {}
    if not scores:
        scores = await _fuse(session, lists)
    return sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))


async def search_questions(
    session: AsyncSession, filters: SearchFilter, q: str | None, *, limit: int,
    cursor: str | None = None,
) -> SearchPage:  # fmt: skip
    """Search rows matching ``filters``; with ``q``, ranked by fusion. Read-only."""
    conds, start = _where(filters), _offset(cursor)
    if q and q.strip():
        ranked = (await _ranked(session, q.strip(), conds))[start : start + limit + 1]
    else:
        newest = select(D.entity_id, func.max(D.updated_at).label("at")).where(*conds) \
            .group_by(D.entity_id).order_by(func.max(D.updated_at).desc(), D.entity_id) \
            .offset(start).limit(limit + 1)  # fmt: skip
        ranked = [(row.entity_id, 0.0) for row in (await session.execute(newest)).all()]
    more, page = len(ranked) > limit, ranked[:limit]
    rows: dict[uuid.UUID, D] = {}
    if page:  # one row per entity: the filter's language, else Bangla, else English
        stmt = select(D).where(*conds, D.entity_id.in_([e for e, _ in page])) \
            .order_by(D.entity_id, D.lang != (filters.lang or "bn"))  # fmt: skip
        for row in (await session.scalars(stmt)).all():
            rows.setdefault(row.entity_id, row)
    hits = [SearchHit(entity_id=e, question_id=rows[e].question_id, lang=rows[e].lang,
                      status=rows[e].status, score=round(s, 6), metadata=rows[e].metadata_)
            for e, s in page if e in rows]  # fmt: skip
    return SearchPage(hits=hits, next_cursor=_cursor(start + limit) if more else None)
