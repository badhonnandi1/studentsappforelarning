"""Does a grant's scope cover a question's node? (06 §C.4 "Assignment scope", CMS-03)

- ``global`` covers everything.
- ``subject`` (a taxonomy node id) covers that node and everything below it
  (``tax.is_descendant``).
- ``track`` covers every node of that track's syllabus versions.
- ``tenant`` and ``batch`` scopes are institution scopes (B9) and cover no bank content.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError
from app.core.security.actor import Actor
from app.modules import tax


async def track_of(session: AsyncSession, node_id: uuid.UUID) -> uuid.UUID | None:
    node = await tax.get_node(session, node_id)
    version = None if node is None else await tax.get_syllabus_version(
        session, node.syllabus_version_id)  # fmt: skip
    return None if version is None else version.track_id


async def covers(
    session: AsyncSession, scope_type: str, scope_id: uuid.UUID | None, node_id: uuid.UUID
) -> bool:
    if scope_type == "global":
        return True
    if scope_id is None:
        return False
    if scope_type == "subject":
        return await tax.is_descendant(session, node_id, scope_id)
    if scope_type == "track":
        return await track_of(session, node_id) == scope_id
    return False


async def holds(session: AsyncSession, actor: Actor, permission: str, node_id: uuid.UUID) -> bool:
    if actor.is_super_admin:
        return True
    for grant in actor.grants:
        if grant.permission == permission and await covers(
            session, grant.scope_type, grant.scope_id, node_id
        ):
            return True
    return False


async def require(session: AsyncSession, actor: Actor, permission: str, node_id: uuid.UUID) -> None:
    if not await holds(session, actor, permission, node_id):
        raise ForbiddenError(f"Your {permission} grant does not cover this question")


async def roots(session: AsyncSession, actor: Actor, permission: str) -> list[uuid.UUID] | None:
    """The subtree roots the caller's ``permission`` grants cover; ``None`` when unrestricted."""
    if actor.is_super_admin:
        return None
    found: list[uuid.UUID] = []
    for grant in actor.grants:
        if grant.permission != permission:
            continue
        if grant.scope_type == "global":
            return None
        if grant.scope_id is not None and grant.scope_type == "subject":
            found.append(grant.scope_id)
        elif grant.scope_id is not None and grant.scope_type == "track":
            found.extend(await tax.get_track_roots(session, grant.scope_id))
    return list(dict.fromkeys(found))


async def subject_of(session: AsyncSession, node_id: uuid.UUID) -> uuid.UUID:
    """The subject-level node a question belongs to (the queue it lands in), or the node's
    root when the tree has no ``subject`` level above it."""
    node = await tax.get_node(session, node_id)
    if node is None or node.level_code == "subject":
        return node_id
    chain = (await tax.get_ancestors(session, [node_id])).get(node_id, [])
    subjects = [n.id for n in chain if n.level_code == "subject"]
    return subjects[-1] if subjects else (chain[0].id if chain else node_id)
