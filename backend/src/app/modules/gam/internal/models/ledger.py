"""``reward_rules`` and the append-only ``reward_transactions`` (HASH, 64 partitions, 01 §3.13)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, Date, DateTime, Index, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, created_at

KINDS = ("xp", "freeze", "badge", "coins")


class RewardRule(Base):
    __tablename__ = "reward_rules"
    __table_args__ = (CheckConstraint("version > 0", name="version"), {"schema": "rewards"})

    version: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                     unique=True)  # fmt: skip
    rules: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = created_at()


class RewardTransaction(Base):
    __tablename__ = "reward_transactions"
    __table_args__ = (
        CheckConstraint("kind IN ('xp', 'freeze', 'badge', 'coins')", name="kind"),
        CheckConstraint("amount <> 0", name="amount"),
        CheckConstraint("reverses_id IS NULL OR amount < 0", name="reverses"),
        UniqueConstraint("user_id", "idempotency_key", name="uq_reward_transactions_key"),
        Index("ix_reward_transactions_recorded", "recorded_at"),
        Index("ix_reward_transactions_user_day", "user_id", "effective_dhaka_date"),
        {"schema": "rewards", "postgresql_partition_by": "HASH (user_id)"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    track_enrolment_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_code: Mapped[str] = mapped_column(Text, nullable=False)
    source_type: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False)
    effective_dhaka_date: Mapped[date] = mapped_column(Date, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
