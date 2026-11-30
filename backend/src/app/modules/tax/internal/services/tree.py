"""Node edits: create, move, reorder and deactivate (06 §C.1 step 1, §C.4 "Node levels").

A node's depth is its parent's depth + 1 and its ``level_code`` is the track's level at that
depth. A subtree moves only under a parent at the same depth, so every depth and level code in
it stays valid and one ``UPDATE`` rewrites the paths. Each write locks the syllabus version row,
which serialises edits per version and moves ``updated_at`` (the tree cache key and ETag).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import nfr, ops
from app.modules.tax.contracts.dto import NodeDTO
from app.modules.tax.internal.models import SyllabusVersion, TaxonomyNode
from app.modules.tax.internal.models.ltree_type import label
from app.modules.tax.internal.repositories import nodes, tracks
from app.modules.tax.internal.schemas.admin import NodeIn, NodePatch

EDITABLE = ("name_bn", "name_en", "sort", "icon", "is_free", "is_active", "marks_weight")
NULLABLE = frozenset({"icon", "marks_weight"})


def bump(previous: datetime, now: datetime) -> datetime:
    """``now``, but always later than ``previous`` so ETags and cache keys change."""
    return max(now, previous + timedelta(microseconds=1))


def node_etag(node: TaxonomyNode) -> str:
    return f'"n{int(node.updated_at.timestamp() * 1_000_000)}"'


def node_out(node: TaxonomyNode) -> dict[str, Any]:
    return {**NodeDTO.model_validate(node).model_dump(mode="json"), "etag": node_etag(node)}


async def open_version(session: AsyncSession, version_id: uuid.UUID) -> SyllabusVersion:
    version = await tracks.get_version(session, version_id, for_update=True)
    if version is None:
        raise NotFoundError("Syllabus version not found")
    if version.status == "retired":
        raise ConflictError("A retired syllabus version cannot change", code="version_retired")
    return version


async def level_map(session: AsyncSession, track_id: uuid.UUID) -> dict[int, str]:
    return {level.depth: level.level_code for level in await tracks.levels(session, track_id)}


def check_level(levels: dict[int, str], depth: int, level_code: str) -> None:
    expected = levels.get(depth)
    if expected != level_code:
        raise ValidationAppError(
            "level_code must be the track's level at this depth",
            code="level_mismatch",
            details={"depth": depth, "expected": expected, "got": level_code},
        )


def _invalid_move(message: str) -> ValidationAppError:
    return ValidationAppError(message, code="invalid_move")


async def create_node(
    session: AsyncSession, actor: Actor, body: NodeIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        version = await open_version(session, body.syllabus_version_id)
        parent = None
        if body.parent_id is not None:
            parent = await nodes.get(session, body.parent_id)
            if parent is None or parent.syllabus_version_id != version.id:
                raise ValidationAppError(
                    "The parent must be a node of the same syllabus version", code="invalid_parent"
                )
        depth = 1 if parent is None else parent.depth + 1
        check_level(await level_map(session, version.track_id), depth, body.level_code)
        if await nodes.by_stable_key(session, version.id, body.stable_key) is not None:
            raise ConflictError(
                "This stable_key is already used in the version", code="duplicate_stable_key"
            )
        node_id = uuid7()
        fields = body.model_dump(exclude={"syllabus_version_id", "parent_id"})
        row = TaxonomyNode(
            id=node_id,
            syllabus_version_id=version.id,
            parent_id=body.parent_id,
            depth=depth,
            path=label(node_id) if parent is None else f"{parent.path}.{label(node_id)}",
            created_at=now,
            updated_at=now,
            **fields,
        )
        nodes.add_all(session, [row])
        version.updated_at = bump(version.updated_at, now)
        target = ops.AuditTarget(type="taxonomy_node", id=str(node_id))
        async with ops.audited(session, actor, "tax.node.create", target, now=now) as audit:
            audit.after = {"syllabus_version_id": version.id, **body.model_dump(mode="json")}
        await session.flush()
        return await idem.record(201, node_out(row), node_id)


async def _move(session: AsyncSession, node: TaxonomyNode, parent_id: uuid.UUID | None) -> None:
    if parent_id is None:
        raise _invalid_move("Only a top-level node can have no parent")
    parent = await nodes.get(session, parent_id)
    if parent is None or parent.syllabus_version_id != node.syllabus_version_id:
        raise _invalid_move("The new parent must be a node of the same syllabus version")
    if parent.depth != node.depth - 1:
        raise _invalid_move("The new parent must be at the same level as the current one")
    if parent.path == node.path or parent.path.startswith(f"{node.path}."):
        raise _invalid_move("A node cannot move under itself")
    await nodes.move_subtree(session, node, parent, node.updated_at)
    await session.refresh(node)


async def update_node(
    session: AsyncSession,
    actor: Actor,
    node_id: uuid.UUID,
    patch: NodePatch,
    if_match: str | None,
    now: datetime,
) -> tuple[dict[str, Any], str]:
    """Apply a PATCH; a stale ``If-Match`` is ``409 version_conflict``. Return body and ETag."""
    async with session.begin():
        found = await nodes.get(session, node_id)
        if found is None:
            raise NotFoundError("Node not found")
        version = await open_version(session, found.syllabus_version_id)
        node = await nodes.get(session, node_id, for_update=True)
        if node is None:
            raise NotFoundError("Node not found")
        if if_match is not None and if_match.removeprefix("W/") != node_etag(node):
            raise ConflictError("The node changed since you read it", code="version_conflict")
        before = NodeDTO.model_validate(node).model_dump(mode="json")
        given = patch.model_fields_set
        stamp = bump(node.updated_at, now)
        if "parent_id" in given and patch.parent_id != node.parent_id:
            node.updated_at = stamp
            await _move(session, node, patch.parent_id)
        for name in EDITABLE:
            if name in given:
                value = getattr(patch, name)
                if value is None and name not in NULLABLE:
                    raise ValidationAppError(f"{name} cannot be null", details={"field": name})
                setattr(node, name, value)
        node.updated_at = stamp
        version.updated_at = bump(version.updated_at, now)
        target = ops.AuditTarget(type="taxonomy_node", id=str(node_id))
        async with ops.audited(session, actor, "tax.node.update", target, now=now) as audit:
            audit.before = before
            audit.after = NodeDTO.model_validate(node).model_dump(mode="json")
        await session.flush()
        return node_out(node), node_etag(node)
