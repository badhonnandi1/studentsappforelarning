"""Admin catalogue writes (07 §D.4): products with their grants, and quota policies. Audited.

A product's grants are replaced as a whole when given. The track a grant or ``until_exam``
names must exist in TAX; other scope ids (syllabus versions, nodes, exams) are checked by the
module that owns them when access is asked for, since exams arrive in B5.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAppError
from app.core.ids import uuid7
from app.core.security.actor import Actor
from app.modules import nfr, ops, tax
from app.modules.pay.internal.models import Product, ProductGrant, QuotaPolicy
from app.modules.pay.internal.repositories import catalogue
from app.modules.pay.internal.schemas.admin import (
    GrantIn,
    ProductIn,
    ProductPatch,
    QuotaPolicyIn,
    QuotaPolicyPatch,
)
from app.modules.pay.internal.services.views import product_out

PRODUCT_FIELDS = ("name_bn", "name_en", "price_poisha", "trial_days", "status",
                  "play_product_id", "apple_product_id", "validity_kind", "validity_days",
                  "until_exam_track_id")  # fmt: skip


def _target(kind: str, row_id: uuid.UUID) -> ops.AuditTarget:
    return ops.AuditTarget(type=kind, id=str(row_id))


async def _check_tracks(session: AsyncSession, ids: list[uuid.UUID | None]) -> None:
    for track_id in {i for i in ids if i is not None}:
        if await tax.get_track(session, track_id) is None:
            raise ValidationAppError("Unknown track", code="unknown_track")


def _grants(product_id: uuid.UUID, grants: list[GrantIn]) -> list[ProductGrant]:
    return [ProductGrant(id=uuid7(), product_id=product_id, scope_type=g.scope_type,
                         scope_id=g.scope_id,
                         feature_code=None if g.feature_code is None else str(g.feature_code),
                         quota=g.quota) for g in grants]  # fmt: skip


def _track_ids(grants: list[GrantIn], until: uuid.UUID | None) -> list[uuid.UUID | None]:
    return [until, *(g.scope_id for g in grants if g.scope_type == "track")]


async def create_product(
    session: AsyncSession, actor: Actor, body: ProductIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        if await catalogue.product_by_code(session, body.code) is not None:
            raise ConflictError("A product with this code exists", code="duplicate_code")
        await _check_tracks(session, _track_ids(body.grants, body.until_exam_track_id))
        product = Product(id=uuid7(), created_at=now, updated_at=now,
                          **body.model_dump(exclude={"grants"}))  # fmt: skip
        session.add(product)
        await session.flush()
        grants = _grants(product.id, body.grants)
        session.add_all(grants)
        async with ops.audited(session, actor, "pay.product.create",
                               _target("product", product.id), now=now) as audit:  # fmt: skip
            audit.after = body.model_dump(mode="json")
        await session.flush()
        return await idem.record(201, product_out(product, grants), product.id)


async def update_product(
    session: AsyncSession, actor: Actor, product_id: uuid.UUID, patch: ProductPatch,
    now: datetime,
) -> dict[str, Any]:  # fmt: skip
    async with session.begin():
        product = await catalogue.get_product(session, product_id, lock=True)
        if product is None:
            raise NotFoundError("No such product")
        await _check_tracks(session, _track_ids(patch.grants or [], patch.until_exam_track_id))
        old = (await catalogue.grants_by_product(session, [product.id]))[product.id]
        async with ops.audited(session, actor, "pay.product.update",
                               _target("product", product.id), now=now) as audit:  # fmt: skip
            audit.before = product_out(product, old)
            for name in PRODUCT_FIELDS:
                if name in patch.model_fields_set:
                    setattr(product, name, getattr(patch, name))
            product.updated_at = now
            grants = old
            if patch.grants is not None:
                grants = _grants(product.id, patch.grants)
                await catalogue.replace_grants(session, product.id, grants)
            try:
                await session.flush()
            except IntegrityError:
                raise ValidationAppError("The product's validity is inconsistent",
                                         code="invalid_validity") from None  # fmt: skip
            audit.after = product_out(product, grants)
        return product_out(product, grants)


def policy_out(row: QuotaPolicy) -> dict[str, Any]:
    return {"id": str(row.id), "plan_code": row.plan_code, "feature": row.feature,
            "limit_value": row.limit_value, "period": row.period,
            "effective_from": row.effective_from.isoformat()}  # fmt: skip


async def create_policy(
    session: AsyncSession, actor: Actor, body: QuotaPolicyIn, now: datetime, idem: nfr.Idem
) -> Any:
    async with session.begin():
        row = QuotaPolicy(id=uuid7(), created_at=now, **body.model_dump(mode="json"))
        row.effective_from = body.effective_from
        session.add(row)
        try:
            await session.flush()
        except IntegrityError:
            raise ConflictError("A policy for this plan, feature and date exists",
                                code="duplicate_policy") from None  # fmt: skip
        async with ops.audited(session, actor, "pay.quota_policy.create",
                               _target("quota_policy", row.id), now=now) as audit:  # fmt: skip
            audit.after = policy_out(row)
        await session.flush()
        return await idem.record(201, policy_out(row), row.id)


async def update_policy(
    session: AsyncSession, actor: Actor, policy_id: uuid.UUID, patch: QuotaPolicyPatch,
    now: datetime,
) -> dict[str, Any]:  # fmt: skip
    async with session.begin():
        row = await catalogue.get_policy(session, policy_id, lock=True)
        if row is None:
            raise NotFoundError("No such quota policy")
        async with ops.audited(session, actor, "pay.quota_policy.update",
                               _target("quota_policy", row.id), now=now) as audit:  # fmt: skip
            audit.before = policy_out(row)
            if "limit_value" in patch.model_fields_set:
                row.limit_value = patch.limit_value  # null is unlimited
            if patch.period is not None:
                row.period = patch.period
            await session.flush()
            audit.after = policy_out(row)
        return policy_out(row)
