"""Bulk reads behind ``qb.get_versions`` and ``qb.get_selectable_versions`` (06 §C.3)."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.qb.contracts.selection import SelectableFilter
from app.modules.qb.internal.models import (
    CqSubpart,
    Question,
    QuestionNodeMap,
    QuestionVersion,
    QvContent,
    RubricPoint,
)

QV = QuestionVersion


async def versions(
    session: AsyncSession, ids: Collection[uuid.UUID]
) -> list[tuple[QuestionVersion, str]]:
    """Each found version with its question's type."""
    if not ids:
        return []
    stmt = select(QV, Question.type).join(Question, Question.id == QV.question_id)
    rows = await session.execute(stmt.where(QV.id.in_(ids)))
    return [(version, qtype) for version, qtype in rows]


async def content(
    session: AsyncSession, ids: Collection[uuid.UUID], lang: str | None
) -> list[QvContent]:
    stmt = select(QvContent).where(QvContent.question_version_id.in_(ids))
    if lang is not None:
        stmt = stmt.where(QvContent.lang == lang)
    return list((await session.scalars(stmt.order_by(QvContent.lang))).all())


async def subparts(
    session: AsyncSession, ids: Collection[uuid.UUID], *, with_rubric: bool
) -> tuple[list[CqSubpart], list[RubricPoint]]:
    stmt = select(CqSubpart).where(CqSubpart.question_version_id.in_(ids))
    parts = list((await session.scalars(stmt.order_by(CqSubpart.ordinal))).all())
    if not parts or not with_rubric:
        return parts, []
    rubric = select(RubricPoint).where(RubricPoint.subpart_id.in_([p.id for p in parts]))
    return parts, list((await session.scalars(rubric.order_by(RubricPoint.ordinal))).all())


def primary_node(question_id: Any) -> Any:
    """The question's primary node (or, failing that, its first mapped node)."""
    return (
        select(QuestionNodeMap.node_id)
        .where(QuestionNodeMap.question_id == question_id)
        .order_by(QuestionNodeMap.is_primary.desc(), QuestionNodeMap.node_id)
        .limit(1)
        .scalar_subquery()
    )


async def primary_nodes(
    session: AsyncSession, question_ids: Collection[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    if not question_ids:
        return {}
    stmt = select(Question.id, primary_node(Question.id)).where(Question.id.in_(question_ids))
    return {q: n for q, n in (await session.execute(stmt)).all() if n is not None}


async def selectable(
    session: AsyncSession, f: SelectableFilter, node_ids: Sequence[uuid.UUID] | None
) -> Sequence[Any]:
    """``node_ids`` is the expanded node set (``None``: any node). Ordered by version id."""
    stmt = (
        select(
            QV.id.label("question_version_id"), QV.question_id, Question.type,
            Question.family_id, QV.marks, QV.difficulty_author, QV.bloom_level,
            primary_node(QV.question_id).label("primary_node_id"), QV.source_kind,
            QV.source_board, QV.source_year,
        )
        .join(Question, Question.id == QV.question_id)
        .where(QV.status == "published", QV.render_status == "done", QV.index_status == "done")
    )  # fmt: skip
    if node_ids is not None:
        stmt = stmt.where(exists().where(
            QuestionNodeMap.question_id == QV.question_id, QuestionNodeMap.node_id.in_(node_ids)
        ))  # fmt: skip
    tenant = Question.tenant_id.is_(None)
    stmt = stmt.where(
        tenant if f.tenant_id is None else tenant | (Question.tenant_id == f.tenant_id)
    )
    if f.lang is not None:
        stmt = stmt.where(exists().where(
            QvContent.question_version_id == QV.id, QvContent.lang == f.lang
        ))  # fmt: skip
    for column, value in (
        (QV.source_kind, f.source_kind), (QV.source_board, f.source_board),
        (QV.source_year, f.source_year), (QV.source["unit"].astext, f.source_unit),
        (QV.source["exam_name"].astext, f.source_exam_name),
    ):  # fmt: skip
        if value is not None:
            stmt = stmt.where(column == value)
    for column, values in (
        (Question.type, f.types), (QV.difficulty_author, f.difficulty),
    ):  # fmt: skip
        if values:
            stmt = stmt.where(column.in_(values))
    if f.question_ids:
        stmt = stmt.where(QV.question_id.in_(f.question_ids))
    if f.exclude_ids:
        stmt = stmt.where(QV.id.not_in(f.exclude_ids))
    return (await session.execute(stmt.order_by(QV.id).limit(f.limit))).all()
