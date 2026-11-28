"""``commerce.entitlements`` and ``entitlement_events`` (PAY-02, 01 §3.14; ``b03_02``).

An entitlement is active while ``status = 'active'`` and ``starts_at <= now < ends_at`` (an
open ``ends_at`` never ends). Expiry is computed, not stored.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, updated_at, uuid_pk
from app.modules.pay.contracts.access import SOURCES

EVENT_KINDS = ("granted", "revoked", "shortened")


class Entitlement(Base):
    __tablename__ = "entitlements"
    __table_args__ = (
        check_in("source", SOURCES),
        check_in("status", ("active", "revoked")),
        Index("ix_entitlements_user_status_ends", "user_id", "status", "ends_at"),
        Index("ix_entitlements_product_id", "product_id"),
        Index("ix_entitlements_beneficiary_user_id", "beneficiary_user_id"),
        Index(
            "uq_entitlements_trial",
            "user_id",
            "product_id",
            unique=True,
            postgresql_where=text("source = 'trial'"),
        ),
        {"schema": "commerce"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id", ondelete="RESTRICT"), nullable=False
    )
    beneficiary_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id", ondelete="RESTRICT")
    )
    product_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commerce.products.id", ondelete="RESTRICT"), nullable=False
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    source_ref: Mapped[str | None] = mapped_column(Text)
    starts_at: Mapped[datetime] = tstz(nullable=False)  # type: ignore[assignment]
    ends_at: Mapped[datetime | None] = tstz()
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()


class EntitlementEvent(Base):
    __tablename__ = "entitlement_events"
    __table_args__ = (
        check_in("kind", EVENT_KINDS),
        Index("ix_entitlement_events_entitlement_id", "entitlement_id"),
        Index("ix_entitlement_events_actor_id", "actor_id"),
        {"schema": "commerce"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    entitlement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commerce.entitlements.id", ondelete="CASCADE"),
        nullable=False,
    )  # fmt: skip
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id", ondelete="RESTRICT")
    )
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at()
