"""Grant scope edges (06 §C.4) and draft autosave refusals (CMS-01)."""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules.cms.internal.schemas.workflow import DraftIn
from app.modules.cms.internal.services import drafts, scope
from app.modules.cms.internal.services.drafts import MAX_BYTES
from tests.modules.cms.conftest import VERIFY, Staff, actor, created
from tests.modules.qb.conftest import Tree
from tests.modules.tax.conftest import NOW


async def test_scope_edges(session: AsyncSession, tree: Tree) -> None:
    async with session.begin():
        assert not await scope.covers(session, "subject", None, tree.chapter)
        assert not await scope.covers(session, "tenant", uuid7(), tree.chapter)
        assert await scope.subject_of(session, tree.subject) == tree.subject
        assert await scope.subject_of(session, tree.chapter) == tree.subject
        boss = Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"super_admin"}),
                     audience="admin", sso=True, amr=("mfa",))  # fmt: skip
        assert await scope.holds(session, boss, "content.publish", tree.chapter)
        assert not await scope.holds(session, actor(uuid7(), VERIFY), "content.publish",
                                     tree.chapter)  # fmt: skip


async def test_draft_refusals(session: AsyncSession, staff: Staff, tree: Tree) -> None:
    flow = await created(session, staff, tree)
    huge = DraftIn(payload={"x": "a" * MAX_BYTES})
    with pytest.raises(ValidationAppError):
        await drafts.save(session, staff.author, flow.question_id, huge, NOW)
    with pytest.raises(ConflictError) as stale:
        await drafts.save(session, staff.author, flow.question_id,
                          DraftIn(payload={}, base_updated_at=NOW), NOW)  # fmt: skip
    assert stale.value.details == {"updated_at": None}
    with pytest.raises(ForbiddenError):
        await drafts.save(session, staff.verifiers[0], flow.question_id, DraftIn(payload={}), NOW)
