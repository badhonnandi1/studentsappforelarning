"""``practice_sessions`` and ``session_items`` (01 §4.9): a session pins ordered versions."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, uuid_pk

KINDS = ("lesson", "custom", "chapter", "textbook", "past_paper", "mistakes", "weak_topic",
         "similar", "review", "ai_quiz", "daily_mix", "diagnostic", "speed_drill")  # fmt: skip
STATUSES = ("open", "completed", "abandoned")


class PracticeSession(Base):
    __tablename__ = "practice_sessions"
    __table_args__ = (
        check_in("mode", ("learn", "test")),
        check_in("kind", KINDS),
        check_in("status", STATUSES),
        CheckConstraint("time_limit_s BETWEEN 60 AND 14400", name="time_limit_s"),
        CheckConstraint("negative_marking >= 0 AND negative_marking <= 1", name="negative_marking"),
        CheckConstraint("item_count BETWEEN 1 AND 200", name="item_count"),
        CheckConstraint("status <> 'completed' OR completed_at IS NOT NULL", name="completed_at"),
        UniqueConstraint("user_id", "client_session_id", name="uq_practice_sessions_user_client"),
        Index("ix_practice_sessions_user_started", "user_id", text("started_at DESC")),
        Index(
            "ix_practice_sessions_user_open", "user_id", postgresql_where=text("status = 'open'")
        ),
        {"schema": "practice"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id", ondelete="RESTRICT"), nullable=False
    )
    track_enrolment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.track_enrolments.id", ondelete="RESTRICT"),
        nullable=False,
    )  # fmt: skip
    client_session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    mode: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    filters: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    node_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.taxonomy_nodes.id", ondelete="RESTRICT")
    )
    paper_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.papers.id", ondelete="RESTRICT")
    )
    time_limit_s: Mapped[int | None] = mapped_column(Integer)
    negative_marking: Mapped[Decimal] = mapped_column(
        Numeric(4, 2), nullable=False, server_default="0"
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    item_count: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    started_at: Mapped[datetime] = created_at()
    completed_at: Mapped[datetime | None] = tstz()
    summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = created_at()


class SessionItem(Base):
    __tablename__ = "session_items"
    __table_args__ = (CheckConstraint("position >= 1", name="position"), {"schema": "practice"})

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("practice.practice_sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )  # fmt: skip
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.questions.id", ondelete="RESTRICT"), nullable=False
    )
    question_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.question_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )  # fmt: skip
