"""Public tree reads behind a Redis cache keyed by the version's ``updated_at`` (06 §C.6).

``tax:tree:{syllabus_version_id}:{updated_epoch}`` holds the visible nodes of an active version
for a day; every tree edit moves ``updated_at``, so a stale key is never read again. A node is
visible when it and all its ancestors are active. ``depth`` counts levels below the root (or
below the top when no root is given); without it the whole tree is sent up to 5,000 nodes and
three levels beyond that.
"""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

import structlog
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.core.redis import get_json, set_json
from app.modules.tax.contracts.dto import NodeDTO
from app.modules.tax.internal.models import SyllabusVersion
from app.modules.tax.internal.models.ltree_type import label
from app.modules.tax.internal.repositories import nodes, tracks

log = structlog.get_logger(__name__)
TTL_S = 86_400
FULL_TREE_MAX = 5_000
DEFAULT_DEPTH = 3
Node = dict[str, Any]


def epoch_us(version: SyllabusVersion) -> int:
    return int(version.updated_at.timestamp() * 1_000_000)


def tree_etag(version: SyllabusVersion, *parts: object) -> str:
    raw = ":".join(str(p) for p in (version.id, epoch_us(version), *parts))
    return '"t' + hashlib.sha256(raw.encode()).hexdigest()[:24] + '"'


async def public_version(session: AsyncSession, version_id: uuid.UUID) -> SyllabusVersion:
    """Only ``active`` versions are public; anything else is a 404 (06 §D.1)."""
    version = await tracks.get_version(session, version_id)
    if version is None or version.status != "active":
        raise NotFoundError("Syllabus version not found")
    return version


async def _load(session: AsyncSession, version_id: uuid.UUID) -> list[Node]:
    rows = await nodes.in_version(session, version_id)
    hidden = {label(row.id) for row in rows if not row.is_active}
    return [
        NodeDTO.model_validate(row).model_dump(mode="json")
        for row in rows
        if hidden.isdisjoint(row.path.split("."))
    ]


async def visible_nodes(session: AsyncSession, version: SyllabusVersion) -> list[Node]:
    key = f"tax:tree:{version.id}:{epoch_us(version)}"
    try:
        cached = await get_json(key)
        if isinstance(cached, list):
            return cached
    except (RedisError, OSError):
        log.warning("tax_tree_cache_unavailable")
    loaded = await _load(session, version.id)
    try:
        await set_json(key, loaded, TTL_S)
    except (RedisError, OSError):
        log.warning("tax_tree_cache_unavailable")
    return loaded


def select_nodes(all_nodes: list[Node], root_id: uuid.UUID | None, depth: int | None) -> list[Node]:
    picked, base = all_nodes, 0
    if root_id is not None:
        root = next((n for n in all_nodes if n["id"] == str(root_id)), None)
        if root is None:
            raise NotFoundError("Root node not found in this tree")
        prefix = f"{root['path']}."
        picked = [n for n in all_nodes if n["id"] == root["id"] or n["path"].startswith(prefix)]
        base = int(root["depth"])
    if depth is None and len(picked) > FULL_TREE_MAX:
        depth = DEFAULT_DEPTH
    if depth is not None:
        picked = [n for n in picked if int(n["depth"]) <= base + depth]
    return picked


async def node_detail(session: AsyncSession, node_id: uuid.UUID) -> tuple[SyllabusVersion, Node]:
    """A visible node of an active version, with its ancestors (root first) and children."""
    row = await nodes.get(session, node_id)
    if row is None:
        raise NotFoundError("Node not found")
    version = await public_version(session, row.syllabus_version_id)
    visible = await visible_nodes(session, version)
    by_id = {n["id"]: n for n in visible}
    node = by_id.get(str(node_id))
    if node is None:
        raise NotFoundError("Node not found")
    chain = [str(uuid.UUID(hex=part)) for part in node["path"].split(".")[:-1]]
    ancestors = [by_id[i] for i in chain]
    kids = [n for n in visible if n["parent_id"] == node["id"]]
    return version, {**node, "ancestors": ancestors, "children": kids}
