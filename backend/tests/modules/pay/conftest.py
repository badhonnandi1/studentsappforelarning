"""PAY fixtures: a small curriculum, a student, and a product builder."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules.pay.internal.models import Product, ProductGrant
from app.modules.tax.internal.models import TaxonomyNode
from tests.modules.tax.conftest import NOW, add, make_track
from tests.support.users import make_user

__all__ = ["NOW", "Tree", "make_product"]


@dataclass
class Tree:
    track_id: uuid.UUID
    version_id: uuid.UUID
    subject: uuid.UUID
    chapter: uuid.UUID
    topic: uuid.UUID
    free_chapter: uuid.UUID
    free_topic: uuid.UUID


@pytest.fixture
def curator() -> Actor:
    return Actor(user_id=uuid7(), session_id=uuid7(), roles=frozenset({"content_lead"}),
                 audience="admin", sso=True, amr=("mfa",))  # fmt: skip


@pytest.fixture
async def tree(session: AsyncSession, curator: Actor) -> Tree:
    built = await make_track(session, curator)
    v = built.version_id
    subject = await add(session, curator, v, "physics", "subject")
    chapter = await add(session, curator, v, "physics.motion", "chapter", subject)
    topic = await add(session, curator, v, "physics.motion.speed", "topic", chapter)
    free_ch = await add(session, curator, v, "physics.intro", "chapter", subject, sort=1)
    free_topic = await add(session, curator, v, "physics.intro.units", "topic", free_ch)
    async with session.begin():
        await session.execute(update(TaxonomyNode).where(TaxonomyNode.id == free_ch)
                              .values(is_free=True))  # fmt: skip
    return Tree(built.track_id, v, subject, chapter, topic, free_ch, free_topic)


@pytest.fixture
async def student(session: AsyncSession) -> uuid.UUID:
    async with session.begin():
        return (await make_user(session)).id


async def make_product(
    session: AsyncSession, *grants: tuple[str, uuid.UUID | None, str | None], **fields: Any
) -> uuid.UUID:
    """An active 30-day product with the given ``(scope_type, scope_id, feature)`` grants."""
    values: dict[str, Any] = {"code": f"p-{uuid.uuid4().hex[:10]}", "kind": "pass",
                              "name_bn": "পাস", "name_en": "Pass", "price_poisha": 24900,
                              "validity_kind": "days", "validity_days": 30, "status": "active",
                              **fields}  # fmt: skip
    async with session.begin():
        product = Product(id=uuid7(), **values)
        session.add(product)
        await session.flush()
        session.add_all(ProductGrant(id=uuid7(), product_id=product.id, scope_type=t,
                                     scope_id=i, feature_code=f) for t, i, f in grants)  # fmt: skip
    return product.id
