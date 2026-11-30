"""Taxonomy nodes: subtree and ancestor reads on ``ltree`` paths, bulk insert, subtree moves."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, literal, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tax.internal.models import SyllabusVersion, TaxonomyNode
from app.modules.tax.internal.models.ltree_type import Ltree

ORDER = (TaxonomyNode.depth, TaxonomyNode.sort, TaxonomyNode.stable_key)


def _ltree(value: str) -> object:
    return literal(value, Ltree())


async def get(
    session: AsyncSession, node_id: uuid.UUID, *, for_update: bool = False
) -> TaxonomyNode | None:
    return await session.get(TaxonomyNode, node_id, with_for_update=for_update)


async def by_ids(session: AsyncSession, ids: Sequence[uuid.UUID]) -> Sequence[TaxonomyNode]:
    if not ids:
        return []
    stmt = select(TaxonomyNode).where(TaxonomyNode.id.in_(ids))
    return (await session.scalars(stmt)).all()


async def by_stable_key(
    session: AsyncSession, version_id: uuid.UUID, stable_key: str
) -> TaxonomyNode | None:
    stmt = select(TaxonomyNode).where(
        TaxonomyNode.syllabus_version_id == version_id, TaxonomyNode.stable_key == stable_key
    )
    return await session.scalar(stmt)


async def in_version(session: AsyncSession, version_id: uuid.UUID) -> Sequence[TaxonomyNode]:
    """Every node of a version, parents before children."""
    stmt = select(TaxonomyNode).where(TaxonomyNode.syllabus_version_id == version_id)
    return (await session.scalars(stmt.order_by(*ORDER))).all()


async def top_level_keys(session: AsyncSession, version_id: uuid.UUID) -> set[str]:
    """``stable_key`` of the active depth-1 nodes of a version."""
    stmt = select(TaxonomyNode.stable_key).where(
        TaxonomyNode.syllabus_version_id == version_id,
        TaxonomyNode.depth == 1,
        TaxonomyNode.is_active,
    )
    return set((await session.scalars(stmt)).all())


async def track_roots(session: AsyncSession, track_id: uuid.UUID) -> list[uuid.UUID]:
    """The depth-1 nodes of every syllabus version of a track."""
    stmt = (
        select(TaxonomyNode.id)
        .join(SyllabusVersion, SyllabusVersion.id == TaxonomyNode.syllabus_version_id)
        .where(SyllabusVersion.track_id == track_id, TaxonomyNode.depth == 1)
    )
    return list((await session.scalars(stmt)).all())


async def count(session: AsyncSession, version_id: uuid.UUID) -> int:
    stmt = select(func.count()).where(TaxonomyNode.syllabus_version_id == version_id)
    return int(await session.scalar(stmt) or 0)


async def subtree(session: AsyncSession, node: TaxonomyNode) -> Sequence[TaxonomyNode]:
    """The node and all its descendants (``path <@ :p``)."""
    stmt = select(TaxonomyNode).where(
        TaxonomyNode.syllabus_version_id == node.syllabus_version_id,
        TaxonomyNode.path.descendant_of(_ltree(node.path)),
    )
    return (await session.scalars(stmt.order_by(*ORDER))).all()


async def ancestors(session: AsyncSession, node: TaxonomyNode) -> Sequence[TaxonomyNode]:
    """Root first, the node itself excluded (``path @> :p``)."""
    stmt = select(TaxonomyNode).where(
        TaxonomyNode.syllabus_version_id == node.syllabus_version_id,
        TaxonomyNode.path.ancestor_of(_ltree(node.path)),
        TaxonomyNode.id != node.id,
    )
    return (await session.scalars(stmt.order_by(TaxonomyNode.depth))).all()


async def children(session: AsyncSession, parent_id: uuid.UUID) -> Sequence[TaxonomyNode]:
    stmt = select(TaxonomyNode).where(TaxonomyNode.parent_id == parent_id)
    return (await session.scalars(stmt.order_by(TaxonomyNode.sort, TaxonomyNode.stable_key))).all()


async def is_descendant(session: AsyncSession, node_id: uuid.UUID, ancestor_id: uuid.UUID) -> bool:
    """True when ``node_id`` is ``ancestor_id`` or below it."""
    sql = text(
        "SELECT EXISTS (SELECT 1 FROM curriculum.taxonomy_nodes n "
        "JOIN curriculum.taxonomy_nodes a ON a.id = :a "
        "WHERE n.id = :n AND n.path <@ a.path)"
    )
    return bool(await session.scalar(sql, {"a": ancestor_id, "n": node_id}))


async def subtree_ids(session: AsyncSession, ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    """The given nodes and every node below them (active or not), in one query."""
    if not ids:
        return set()
    sql = text(
        "SELECT n.id FROM curriculum.taxonomy_nodes n JOIN curriculum.taxonomy_nodes a "
        "ON a.syllabus_version_id = n.syllabus_version_id AND n.path <@ a.path "
        "WHERE a.id = ANY(:ids)"
    )
    return set((await session.scalars(sql, {"ids": list(ids)})).all())


def add_all(session: AsyncSession, rows: Sequence[TaxonomyNode]) -> None:
    session.add_all(rows)


async def move_subtree(
    session: AsyncSession, node: TaxonomyNode, new_parent: TaxonomyNode, now: datetime
) -> int:
    """Re-root ``node``'s subtree under ``new_parent`` in one statement (06 §C.1 step 1).

    ``old_parent.path || label || rest`` becomes ``new_parent.path || label || rest``; depths are
    unchanged because the service allows only a parent at the same depth.
    """
    sql = text(
        "UPDATE curriculum.taxonomy_nodes "
        "SET path = CAST(:new_parent AS ltree) || subpath(path, :keep), updated_at = :now "
        "WHERE syllabus_version_id = :svid AND path <@ CAST(:old AS ltree)"
    )
    result = await session.execute(
        sql,
        {
            "new_parent": new_parent.path,
            "keep": node.depth - 1,
            "now": now,
            "svid": node.syllabus_version_id,
            "old": node.path,
        },
    )
    await session.execute(
        text("UPDATE curriculum.taxonomy_nodes SET parent_id = :p WHERE id = :id"),
        {"p": new_parent.id, "id": node.id},
    )
    return int(getattr(result, "rowcount", 0) or 0)
