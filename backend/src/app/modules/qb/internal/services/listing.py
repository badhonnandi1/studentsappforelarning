"""``list_questions`` (newest first, keyset on ``(questions.updated_at, id)``) and
``question_rows`` (rows for given versions, in the given order) for the CMS admin list."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import ARRAY, Text, cast, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.qb.contracts.listing import ListFilter, QuestionRow
from app.modules.qb.internal.models import Question, QuestionNodeMap, QuestionVersion, QvContent
from app.modules.qb.internal.services.search_index import snippet

QV = QuestionVersion


def _latest() -> Any:
    newer = aliased(QuestionVersion)
    top = select(func.max(newer.version_no)).where(newer.question_id == QV.question_id)
    return QV.version_no == top.scalar_subquery()


def _mapped(nodes: frozenset[uuid.UUID]) -> Any:
    return exists().where(QuestionNodeMap.question_id == Question.id,
                          QuestionNodeMap.node_id.in_(nodes))  # fmt: skip


def _content(*conds: Any) -> Any:
    return exists().where(QvContent.question_version_id == QV.id, *conds)


def _where(f: ListFilter) -> list[Any]:
    conds: list[Any] = []
    simple = ((Question.type, f.types), (QV.status, f.statuses))
    conds += [column.in_(values) for column, values in simple if values]
    equal = ((QV.source_board, f.source_board), (QV.source_year, f.source_year),
             (QV.bloom_level, f.bloom), (Question.source_rights, f.rights),
             (QV.authored_by, f.author_id))  # fmt: skip
    conds += [column == value for column, value in equal if value is not None]
    if f.difficulty_min is not None:
        conds.append(QV.difficulty_author >= f.difficulty_min)
    if f.difficulty_max is not None:
        conds.append(QV.difficulty_author <= f.difficulty_max)
    if f.tags:
        conds.append(QV.tags.contains(cast(list(f.tags), ARRAY(Text))))
    conds += [_mapped(nodes) for nodes in (f.node_ids, f.within) if nodes is not None]
    if f.has_explanation is not None:
        explained = _content(QvContent.explanation.is_not(None))
        conds.append(explained if f.has_explanation else ~explained)
    if f.lang is not None:
        conds.append(_content(QvContent.lang == f.lang))
    if f.tenant_ids is not None:
        conds.append(Question.tenant_id.is_(None) | Question.tenant_id.in_(f.tenant_ids))
    return conds


async def _rows(session: AsyncSession, pairs: Sequence[tuple[Question, QV]]) -> list[QuestionRow]:
    if not pairs:
        return []
    qids, vids = [q.id for q, _ in pairs], [v.id for _, v in pairs]
    maps = (await session.scalars(select(QuestionNodeMap).where(
        QuestionNodeMap.question_id.in_(qids)).order_by(QuestionNodeMap.created_at))).all()  # fmt: skip
    bodies = (await session.execute(select(QvContent.question_version_id, QvContent.lang,
              QvContent.body).where(QvContent.question_version_id.in_(vids)))).all()  # fmt: skip
    text = {(r.question_version_id, r.lang): r.body for r in bodies}
    return [
        QuestionRow(
            question_id=q.id, version_id=v.id, type=q.type, status=v.status,
            snippet_bn=snippet(text.get((v.id, "bn"))), snippet_en=snippet(text.get((v.id, "en"))),
            node_ids=[m.node_id for m in maps if m.question_id == q.id],
            primary_node_id=next(m.node_id for m in maps if m.question_id == q.id and m.is_primary),
            source={"board": v.source_board, "year": v.source_year, "kind": v.source_kind},
            difficulty=v.difficulty_author, tags=list(v.tags), updated_at=q.updated_at,
        )
        for q, v in pairs
    ]  # fmt: skip


async def list_questions(
    session: AsyncSession, filters: ListFilter, *, after: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[QuestionRow]:  # fmt: skip
    stmt = select(Question, QV).join(QV, QV.question_id == Question.id) \
        .where(_latest(), *_where(filters))  # fmt: skip
    if after is not None:
        at, last = after
        stmt = stmt.where((Question.updated_at < at)
                          | ((Question.updated_at == at) & (Question.id < last)))  # fmt: skip
    stmt = stmt.order_by(Question.updated_at.desc(), Question.id.desc()).limit(limit)
    pairs = [(q, v) for q, v in (await session.execute(stmt)).all()]
    return await _rows(session, pairs)


async def question_rows(
    session: AsyncSession, version_ids: Sequence[uuid.UUID]
) -> list[QuestionRow]:
    if not version_ids:
        return []
    stmt = (
        select(Question, QV).join(QV, QV.question_id == Question.id).where(QV.id.in_(version_ids))
    )
    found = {v.id: (q, v) for q, v in (await session.execute(stmt)).all()}
    return await _rows(session, [found[i] for i in version_ids if i in found])


async def current_rows(
    session: AsyncSession, question_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, QuestionRow]:
    """The current version's row of each question that has one, by question id (snippets for
    bookmarks)."""
    if not question_ids:
        return {}
    stmt = (select(Question, QV).join(QV, QV.id == Question.current_version_id)
            .where(Question.id.in_(question_ids)))  # fmt: skip
    rows = await _rows(session, [(q, v) for q, v in (await session.execute(stmt)).all()])
    return {r.question_id: r for r in rows}
