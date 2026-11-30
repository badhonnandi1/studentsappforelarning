"""Products, their grants and quota policies (07 §C.3)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.pay.internal.models import Product, ProductGrant, QuotaPolicy


async def get_product(
    session: AsyncSession, product_id: uuid.UUID, *, lock: bool = False
) -> Product | None:
    stmt = select(Product).where(Product.id == product_id)
    return await session.scalar(stmt.with_for_update() if lock else stmt)


async def product_by_code(session: AsyncSession, code: str) -> Product | None:
    return await session.scalar(select(Product).where(Product.code == code))


async def list_products(
    session: AsyncSession, *, track_id: uuid.UUID | None, active_only: bool
) -> Sequence[Product]:
    """Products for a track: those valid until its exam, or granting it, or granting ``all``."""
    stmt = select(Product).order_by(Product.price_poisha, Product.code)
    if active_only:
        stmt = stmt.where(Product.status == "active")
    if track_id is not None:
        granted = select(ProductGrant.product_id).where(
            or_(ProductGrant.scope_type == "all",
                (ProductGrant.scope_type == "track") & (ProductGrant.scope_id == track_id))
        )  # fmt: skip
        stmt = stmt.where(or_(Product.until_exam_track_id == track_id, Product.id.in_(granted)))
    return (await session.scalars(stmt)).all()


async def grants_by_product(
    session: AsyncSession, product_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[ProductGrant]]:
    out: dict[uuid.UUID, list[ProductGrant]] = defaultdict(list)
    if not product_ids:
        return out
    stmt = select(ProductGrant).where(ProductGrant.product_id.in_(product_ids))
    for grant in (await session.scalars(stmt.order_by(ProductGrant.id))).all():
        out[grant.product_id].append(grant)
    return out


async def replace_grants(
    session: AsyncSession, product_id: uuid.UUID, grants: Sequence[ProductGrant]
) -> None:
    for old in (await grants_by_product(session, [product_id]))[product_id]:
        await session.delete(old)
    await session.flush()
    session.add_all(grants)


async def policy_at(
    session: AsyncSession, plan_code: str, feature: str, on: date
) -> QuotaPolicy | None:
    """The policy in force on ``on``: the latest ``effective_from`` not after it."""
    stmt = (select(QuotaPolicy)
            .where(QuotaPolicy.plan_code == plan_code, QuotaPolicy.feature == feature,
                   QuotaPolicy.effective_from <= on)
            .order_by(QuotaPolicy.effective_from.desc()).limit(1))  # fmt: skip
    return await session.scalar(stmt)


async def get_policy(
    session: AsyncSession, policy_id: uuid.UUID, *, lock: bool = False
) -> QuotaPolicy | None:
    stmt = select(QuotaPolicy).where(QuotaPolicy.id == policy_id)
    return await session.scalar(stmt.with_for_update() if lock else stmt)


async def list_policies(session: AsyncSession) -> Sequence[QuotaPolicy]:
    stmt = select(QuotaPolicy).order_by(
        QuotaPolicy.feature, QuotaPolicy.plan_code, QuotaPolicy.effective_from
    )
    return (await session.scalars(stmt)).all()
