"""Who gets the next review, verify or tie-break (06 §C.3, CMS-03).

Eligible: an active staff user whose grant for the kind's permission covers the question's
primary node (``scope.covers``), minus the excluded people (the author, and anyone who already
verified the version). Of those, the one with the fewest open assignments wins; ties go to the
one who was last given work longest ago (never first), then by id: a round robin. With nobody
eligible, the assignment waits unassigned in the subject's pool, and
``cms.assignment_unassigned`` tells the leads.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from typing import Final

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.modules import auth, nfr
from app.modules.cms.contracts import events
from app.modules.cms.internal.models import ReviewAssignment
from app.modules.cms.internal.repositories import assignments as repo
from app.modules.cms.internal.services import scope

SLA: Final = timedelta(hours=72)
PERMISSION: Final = {"review": "content.verify", "verify": "content.verify",
                     "tiebreak": "content.verify"}  # fmt: skip
NEVER: Final = datetime.min.replace(tzinfo=UTC)


async def eligible(
    session: AsyncSession, kind: str, node_id: uuid.UUID, exclude: Collection[uuid.UUID]
) -> list[uuid.UUID]:
    covered: dict[tuple[str, uuid.UUID | None], bool] = {}
    found: set[uuid.UUID] = set()
    for grant in await auth.list_users_with_permission(session, PERMISSION[kind]):
        if grant.user_id in exclude or grant.user_id in found:
            continue
        key = (grant.scope_type, grant.scope_id)
        if key not in covered:
            covered[key] = await scope.covers(session, *key, node_id)
        if covered[key]:
            found.add(grant.user_id)
    return sorted(found)


async def pick(session: AsyncSession, candidates: list[uuid.UUID]) -> uuid.UUID | None:
    if not candidates:
        return None
    loads = await repo.load(session, candidates)

    def rank(user_id: uuid.UUID) -> tuple[int, datetime, uuid.UUID]:
        count, last = loads.get(user_id, (0, None))
        return count, last or NEVER, user_id

    return min(candidates, key=rank)


async def create(
    session: AsyncSession,
    *,
    question_id: uuid.UUID,
    kind: str,
    node_id: uuid.UUID,
    now: datetime,
    exclude: Collection[uuid.UUID] = (),
    assignee_id: uuid.UUID | None = None,
    tenant_id: uuid.UUID | None = None,
) -> ReviewAssignment:
    """An open assignment; picks the assignee unless one is given."""
    if assignee_id is None:
        assignee_id = await pick(session, await eligible(session, kind, node_id, exclude))
    row = await repo.add(session, ReviewAssignment(
        id=uuid7(), question_id=question_id, assignee_id=assignee_id, kind=kind,
        subject_node_id=await scope.subject_of(session, node_id), status="open",
        due_at=now + SLA, assigned_at=now,
    ))  # fmt: skip
    if assignee_id is None:
        payload = events.AssignmentUnassigned(
            question_id=question_id, kind=kind, subject_node_id=row.subject_node_id
        )
        await nfr.publish(session, nfr.make_event(
            events.ASSIGNMENT_UNASSIGNED, aggregate_type="review_assignment",
            aggregate_id=row.id, payload=payload.model_dump(mode="json"), now=now,
            tenant_id=tenant_id,
        ))  # fmt: skip
    return row
