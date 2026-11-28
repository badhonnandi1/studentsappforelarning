"""The workflow state machine (06 §C.4): each allowed ``(from, to)`` and the permission it needs.

``None -> draft`` is a new question or version. Who may act beyond the permission (not the
author for verify and publish; an assignment for verify) is checked by the services; the
database also rejects an author verifying their own key.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError
from app.core.security.actor import Actor
from app.modules.cms.internal.services import scope

AUTHOR: Final = "content.author"
VERIFY: Final = "content.verify"
PUBLISH: Final = "content.publish"

ALLOWED: Final[dict[tuple[str | None, str], str]] = {
    (None, "draft"): AUTHOR,
    ("draft", "in_review"): AUTHOR,
    ("in_review", "verified"): VERIFY,
    ("in_review", "draft"): VERIFY,
    ("verified", "published"): PUBLISH,
    ("published", "retired"): PUBLISH,
}


def required_permission(current: str | None, to: str) -> str:
    """409 ``invalid_transition`` for a move the table does not allow."""
    permission = ALLOWED.get((current, to))
    if permission is None:
        raise ConflictError(
            f"A {current or 'new'} version cannot move to {to}",
            code="invalid_transition",
            details={"from": current, "to": to},
        )
    return permission


def assert_transition(current: str | None, to: str, held: Collection[str]) -> str:
    """``held`` is what the actor holds over the question's node; returns the permission."""
    permission = required_permission(current, to)
    if permission not in held:
        raise ForbiddenError(f"Moving a version to {to} needs {permission}")
    return permission


async def check(
    session: AsyncSession, actor: Actor, current: str | None, to: str, node_id: uuid.UUID
) -> None:
    """The transition is allowed and the actor's grant for it covers the node."""
    permission = required_permission(current, to)
    held = {permission} if await scope.holds(session, actor, permission, node_id) else set()
    assert_transition(current, to, held)
