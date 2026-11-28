"""Read-only lookups behind ``tax``'s public API (06 §C.3), in the caller's transaction."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.tax.contracts.dto import (
    ExamDateDTO,
    NodeDTO,
    SyllabusVersionDTO,
    TrackDTO,
    TreeDTO,
)
from app.modules.tax.internal.models.ltree_type import ids_of
from app.modules.tax.internal.repositories import nodes, tracks


async def get_track(session: AsyncSession, track_id: uuid.UUID) -> TrackDTO | None:
    row = await tracks.get_track(session, track_id)
    return None if row is None else TrackDTO.model_validate(row)


async def get_syllabus_version(
    session: AsyncSession, version_id: uuid.UUID
) -> SyllabusVersionDTO | None:
    row = await tracks.get_version(session, version_id)
    return None if row is None else SyllabusVersionDTO.model_validate(row)


async def get_version_for_year(
    session: AsyncSession, track_id: uuid.UUID, year: int
) -> SyllabusVersionDTO | None:
    row = await tracks.version_for_year(session, track_id, year)
    return None if row is None else SyllabusVersionDTO.model_validate(row)


async def board_exists(session: AsyncSession, code: str) -> bool:
    return await tracks.board_exists(session, code)


async def get_top_level_keys(session: AsyncSession, version_id: uuid.UUID) -> set[str]:
    """Active depth-1 ``stable_key``s, e.g. the groups of an SSC version."""
    return await nodes.top_level_keys(session, version_id)


async def get_levels(session: AsyncSession, track_id: uuid.UUID) -> dict[int, str]:
    return {level.depth: level.level_code for level in await tracks.levels(session, track_id)}


async def get_node(session: AsyncSession, node_id: uuid.UUID) -> NodeDTO | None:
    row = await nodes.get(session, node_id)
    return None if row is None else NodeDTO.model_validate(row)


async def get_nodes(session: AsyncSession, node_ids: Sequence[uuid.UUID]) -> list[NodeDTO]:
    return [NodeDTO.model_validate(row) for row in await nodes.by_ids(session, node_ids)]


async def get_tree(session: AsyncSession, version_id: uuid.UUID) -> TreeDTO | None:
    """The whole tree, inactive nodes included (staff and internal use)."""
    version = await tracks.get_version(session, version_id)
    if version is None:
        return None
    rows = await nodes.in_version(session, version_id)
    return TreeDTO(
        version=SyllabusVersionDTO.model_validate(version),
        nodes=tuple(NodeDTO.model_validate(row) for row in rows),
    )


async def get_ancestors(
    session: AsyncSession, node_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[NodeDTO]]:
    """For each node, its ancestors root first (the node itself excluded); one query each way."""
    found = await nodes.by_ids(session, node_ids)
    chains = {row.id: ids_of(row.path)[:-1] for row in found}
    wanted = {i for chain in chains.values() for i in chain}
    by_id = {row.id: NodeDTO.model_validate(row) for row in await nodes.by_ids(session, [*wanted])}
    return {node_id: [by_id[i] for i in chain] for node_id, chain in chains.items()}


async def is_descendant(session: AsyncSession, node_id: uuid.UUID, ancestor_id: uuid.UUID) -> bool:
    return await nodes.is_descendant(session, node_id, ancestor_id)


async def get_subtree_ids(session: AsyncSession, node_ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    """The nodes and all their descendants: "this chapter and everything under it"."""
    return await nodes.subtree_ids(session, node_ids)


async def get_track_roots(session: AsyncSession, track_id: uuid.UUID) -> list[uuid.UUID]:
    """The top-level nodes of every syllabus version of a track (a track scope as subtrees)."""
    return await nodes.track_roots(session, track_id)


async def get_exam_date(
    session: AsyncSession, track_id: uuid.UUID, exam_year: int
) -> ExamDateDTO | None:
    row = await tracks.exam_date(session, track_id, exam_year)
    return None if row is None else ExamDateDTO.model_validate(row)
