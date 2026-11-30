"""``commerce.products``, ``product_grants`` and ``quota_policies`` (PAY-01, 01 §3.14; ``b03_01``).

A product unlocks what its grants name. A NULL ``limit_value`` in a quota policy is unlimited.
The migration holds the full set of CHECK constraints; the models repeat the enum-like ones.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import BigInteger, Date, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, updated_at, uuid_pk
from app.modules.pay.contracts.access import SCOPE_TYPES

PRODUCT_KINDS = ("plan", "pass", "pack")
PRODUCT_STATUSES = ("draft", "active", "archived")
VALIDITY_KINDS = ("days", "until_exam")
PERIODS = ("dhaka_day", "dhaka_week")


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        check_in("kind", PRODUCT_KINDS),
        check_in("status", PRODUCT_STATUSES),
        check_in("validity_kind", VALIDITY_KINDS),
        Index("ix_products_until_exam_track_id", "until_exam_track_id"),
        {"schema": "commerce"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    name_bn: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    price_poisha: Mapped[int] = mapped_column(BigInteger, nullable=False)
    validity_kind: Mapped[str] = mapped_column(Text, nullable=False)
    validity_days: Mapped[int | None] = mapped_column(Integer)
    until_exam_track_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.tracks.id", ondelete="RESTRICT")
    )
    trial_days: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    play_product_id: Mapped[str | None] = mapped_column(Text)
    apple_product_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()


class ProductGrant(Base):
    __tablename__ = "product_grants"
    __table_args__ = (
        check_in("scope_type", SCOPE_TYPES),
        Index("ix_product_grants_product_id", "product_id"),
        Index("ix_product_grants_scope", "scope_type", "scope_id"),
        {"schema": "commerce"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commerce.products.id", ondelete="CASCADE"), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(Text, nullable=False)
    scope_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    feature_code: Mapped[str | None] = mapped_column(Text)
    quota: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class QuotaPolicy(Base):
    __tablename__ = "quota_policies"
    __table_args__ = (
        check_in("plan_code", ("free", "paid")),
        check_in("period", PERIODS),
        UniqueConstraint(
            "plan_code", "feature", "effective_from", name="uq_quota_policies_plan_feature_from"
        ),
        {"schema": "commerce"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    plan_code: Mapped[str] = mapped_column(Text, nullable=False)
    feature: Mapped[str] = mapped_column(Text, nullable=False)
    limit_value: Mapped[int | None] = mapped_column(Integer)
    period: Mapped[str] = mapped_column(Text, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    created_at: Mapped[datetime] = created_at()
