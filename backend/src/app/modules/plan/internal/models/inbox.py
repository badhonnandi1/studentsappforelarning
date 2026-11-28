"""``notify.notifications``, ``deliveries`` (monthly partitions), ``push_tokens`` and
``preferences`` (01 §3.4, PLAN-02)."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    SmallInteger,
    Text,
    Time,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import BYTEA, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, updated_at

CATEGORIES = ("streak", "exam", "result", "correction", "payment", "content", "system", "social",
              "guardian", "teacher")  # fmt: skip
DELIVERY_CHANNELS = ("push", "sms", "whatsapp", "telegram", "email")
DELIVERY_STATUSES = ("pending", "sent", "failed", "suppressed_quiet_hours", "token_invalid")
PLATFORMS = ("fcm", "apns")
EMPTY = text("'{}'::jsonb")


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        check_in("category", CATEGORIES),
        CheckConstraint("deep_link ~ '^app://'", name="deep_link"),
        Index("ix_notifications_user", "user_id", text("created_at DESC")),
        Index("ix_notifications_unread", "user_id", postgresql_where=text("read_at IS NULL")),
        {"schema": "notify", "postgresql_partition_by": "RANGE (created_on)"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_on: Mapped[date] = mapped_column(Date, primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    category: Mapped[str] = mapped_column(Text, nullable=False)
    template_code: Mapped[str] = mapped_column(Text, nullable=False)
    title_bn: Mapped[str] = mapped_column(Text, nullable=False)
    title_en: Mapped[str] = mapped_column(Text, nullable=False)
    body_bn: Mapped[str] = mapped_column(Text, nullable=False)
    body_en: Mapped[str] = mapped_column(Text, nullable=False)
    deep_link: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=EMPTY)
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    is_critical: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    created_at: Mapped[datetime] = created_at()
    read_at: Mapped[datetime | None] = tstz()
    expires_at: Mapped[datetime | None] = tstz()


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        check_in("channel", DELIVERY_CHANNELS),
        check_in("status", DELIVERY_STATUSES),
        Index("ix_deliveries_notification", "notification_id"),
        Index(
            "ix_deliveries_pending",
            "status",
            "created_at",
            postgresql_where=text("status = 'pending'"),
        ),
        {"schema": "notify", "postgresql_partition_by": "RANGE (created_on)"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    created_on: Mapped[date] = mapped_column(Date, primary_key=True)
    notification_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    channel: Mapped[str] = mapped_column(Text, nullable=False)
    push_token_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    provider_ref: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
    sent_at: Mapped[datetime | None] = tstz()
    error: Mapped[str | None] = mapped_column(Text)


class PushToken(Base):
    __tablename__ = "push_tokens"
    __table_args__ = (
        check_in("platform", PLATFORMS),
        Index("ix_push_tokens_live", "user_id", postgresql_where=text("invalidated_at IS NULL")),
        {"schema": "notify"},
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("identity.users.id"),
                                               nullable=False)  # fmt: skip
    device_session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    platform: Mapped[str] = mapped_column(Text, nullable=False)
    token_enc: Mapped[bytes] = mapped_column(BYTEA, nullable=False)
    token_hash: Mapped[bytes] = mapped_column(BYTEA, nullable=False, unique=True)
    created_at: Mapped[datetime] = created_at()
    last_used_at: Mapped[datetime | None] = tstz()
    invalidated_at: Mapped[datetime | None] = tstz()


class Preference(Base):
    __tablename__ = "preferences"
    __table_args__ = (
        CheckConstraint("usual_study_hour BETWEEN 0 AND 23", name="usual_study_hour"),
        Index(
            "ix_preferences_study_hour",
            "usual_study_hour",
            postgresql_where=text("usual_study_hour IS NOT NULL"),
        ),
        {"schema": "notify"},
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("identity.users.id"),
                                               primary_key=True)  # fmt: skip
    push_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    quiet_start: Mapped[time] = mapped_column(Time, nullable=False, server_default="22:00")
    quiet_end: Mapped[time] = mapped_column(Time, nullable=False, server_default="07:00")
    categories: Mapped[dict[str, bool]] = mapped_column(JSONB, nullable=False, server_default=EMPTY)
    usual_study_hour: Mapped[int | None] = mapped_column(SmallInteger)
    updated_at: Mapped[datetime] = updated_at()
