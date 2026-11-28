"""CMS fixtures: staff with real role grants, actors carrying matching grants, and a flow
helper that takes a question from create to in review."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor, Grant
from app.modules.cms.internal.models import ReviewAssignment
from app.modules.cms.internal.schemas.workflow import SubmitIn, VerifyIn
from app.modules.cms.internal.services import publish, questions, verify
from tests.modules.qb.conftest import Tree, question, tree
from tests.modules.tax.conftest import NOW, curator, no_key
from tests.support.users import grant_role, make_user

__all__ = ["curator", "tree"]
AUTHOR = ("content.read", "content.author")
VERIFY = ("content.read", "content.verify")
LEAD = ("content.read", "content.lead", "content.publish")


@pytest.fixture(autouse=True)
def _redis(app_redis: Redis) -> None:
    """QB forgets cached versions on publish and retire."""
    del app_redis


def actor(
    user_id: uuid.UUID,
    perms: tuple[str, ...],
    scope: tuple[str, uuid.UUID | None] = ("global", None),
) -> Actor:
    grants = tuple(Grant(p, scope[0], scope[1]) for p in perms)
    return Actor(user_id=user_id, session_id=uuid7(), roles=frozenset({"staff"}),
                 audience="admin", sso=True, amr=("mfa",), grants=grants)  # fmt: skip


@dataclass
class Staff:
    author: Actor
    verifiers: list[Actor]  # reviewer role grants scoped to the tree's subject
    lead: Actor

    def by_id(self, user_id: uuid.UUID | None) -> Actor:
        return next(a for a in self.verifiers if a.user_id == user_id)


async def staff_user(
    session: AsyncSession, role: str, scope: tuple[str, uuid.UUID | None] = ("global", None)
) -> uuid.UUID:
    async with session.begin():
        user = await make_user(session)
        await grant_role(session, user.id, role, scope_type=scope[0], scope_id=scope[1])
        return user.id


@pytest.fixture
async def staff(session: AsyncSession, tree: Tree) -> Staff:
    scope = ("subject", tree.subject)
    author = await staff_user(session, "content_author")
    verifiers = [await staff_user(session, "reviewer", scope) for _ in range(3)]
    async with session.begin():
        lead = (await make_user(session)).id
    return Staff(actor(author, AUTHOR), [actor(v, VERIFY, scope) for v in verifiers],
                 actor(lead, LEAD))  # fmt: skip


@dataclass
class Flow:
    question_id: uuid.UUID
    version_id: uuid.UUID


async def created(
    session: AsyncSession, staff: Staff, tree: Tree, qtype: str = "mcq_single", **over: Any
) -> Flow:
    body = question(tree, qtype, **over)
    out = await questions.create(session, staff.author, body, NOW, no_key(session, staff.author))
    return Flow(uuid.UUID(out["question_id"]), uuid.UUID(out["question_version_id"]))


async def submitted(
    session: AsyncSession, staff: Staff, tree: Tree, qtype: str = "mcq_single", **over: Any
) -> Flow:
    flow = await created(session, staff, tree, qtype, **over)
    body = SubmitIn(question_version_id=flow.version_id, note=None)
    await publish.submit(session, staff.author, flow.question_id, body, NOW,
                         no_key(session, staff.author))  # fmt: skip
    return flow


async def open_assignment(session: AsyncSession, question_id: uuid.UUID) -> ReviewAssignment:
    stmt = select(ReviewAssignment).where(ReviewAssignment.question_id == question_id,
                                          ReviewAssignment.status == "open")  # fmt: skip
    async with session.begin():
        return (await session.scalars(stmt)).one()


async def enter(
    session: AsyncSession, who: Actor, flow: Flow, key: dict[str, Any]
) -> dict[str, Any]:
    out = await verify.verify(session, who, flow.version_id, VerifyIn(entered_key=key), NOW,
                              no_key(session, who))  # fmt: skip
    return dict(out)


async def assignee(session: AsyncSession, staff: Staff, flow: Flow) -> Actor:
    return staff.by_id((await open_assignment(session, flow.question_id)).assignee_id)


async def verified(session: AsyncSession, staff: Staff, tree: Tree, **over: Any) -> Flow:
    flow = await submitted(session, staff, tree, **over)
    who = await assignee(session, staff, flow)
    assert (await enter(session, who, flow, {"correct": ["ga"]}))["result"] == "verified"
    return flow
