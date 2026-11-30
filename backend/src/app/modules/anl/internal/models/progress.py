"""``topic_progress``, ``daily_study``, ``projection_versions``, ``rebuild_audits`` (01 §3.11)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, uuid_pk


def _fk(target: str) -> ForeignKey:
    return ForeignKey(target, ondelete="RESTRICT")


def _user() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), _fk("identity.users.id"), primary_key=True)


def _enrolment() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), _fk("identity.track_enrolments.id"), primary_key=True)


def _count() -> Mapped[int]:
    return mapped_column(Integer, nullable=False, server_default="0")


class TopicProgress(Base):
    __tablename__ = "topic_progress"
    __table_args__ = (
        CheckConstraint("correct >= 0 AND wrong >= 0 AND skipped >= 0", name="counts"),
        CheckConstraint("attempts = correct + wrong + skipped", name="attempts"),
        CheckConstraint("time_spent_ms >= 0", name="time_spent_ms"),
        CheckConstraint("recent ~ '^[01]{0,50}$'", name="recent"),
        Index("ix_topic_progress_user_enrolment_attempts", "user_id", "track_enrolment_id",
              "attempts"),
        {"schema": "analytics"},
    )  # fmt: skip

    user_id: Mapped[uuid.UUID] = _user()
    track_enrolment_id: Mapped[uuid.UUID] = _enrolment()
    node_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True),
                                               _fk("curriculum.taxonomy_nodes.id"),
                                               primary_key=True)  # fmt: skip
    attempts: Mapped[int] = _count()
    correct: Mapped[int] = _count()
    wrong: Mapped[int] = _count()
    skipped: Mapped[int] = _count()
    time_spent_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    recent: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    last_attempt_at: Mapped[datetime | None] = tstz()
    projection_version: Mapped[int] = mapped_column(SmallInteger, nullable=False,
                                                    server_default="1")  # fmt: skip


class DailyStudy(Base):
    __tablename__ = "daily_study"
    __table_args__ = (
        CheckConstraint("answers >= 0 AND sessions >= 0 AND time_spent_ms >= 0", name="counts"),
        {"schema": "analytics"},
    )

    user_id: Mapped[uuid.UUID] = _user()
    track_enrolment_id: Mapped[uuid.UUID] = _enrolment()
    dhaka_date: Mapped[date] = mapped_column(Date, primary_key=True)
    answers: Mapped[int] = _count()
    sessions: Mapped[int] = _count()
    time_spent_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")


class ProjectionVersion(Base):
    __tablename__ = "projection_versions"
    __table_args__ = (
        check_in("status", ("building", "active", "retired")),
        {"schema": "analytics"},
    )

    projection: Mapped[str] = mapped_column(Text, primary_key=True)
    version: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime] = created_at()
    activated_at: Mapped[datetime | None] = tstz()


class RebuildAudit(Base):
    __tablename__ = "rebuild_audits"
    __table_args__ = (
        CheckConstraint("sample_size >= 0 AND mismatches >= 0", name="counts"),
        {"schema": "analytics"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    run_at: Mapped[datetime] = created_at()
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False)
    mismatches: Mapped[int] = mapped_column(Integer, nullable=False)
    details_key: Mapped[str | None] = mapped_column(Text)
