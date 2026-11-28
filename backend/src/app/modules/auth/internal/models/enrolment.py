"""``identity.track_enrolments`` (AUTH-05, 01 §3.2; ``b02_03``).

An enrolment pins the syllabus version for its exam year, so a later curriculum version never
changes what an enrolled student studies. ``promoted_from_id`` is filled by AUTH-06 (Build 7).
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, SmallInteger, Text, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, tstz, updated_at, uuid_pk

ENROLMENT_GROUPS = ("science", "business", "humanities")
ENROLMENT_STATUSES = ("active", "completed", "closed")


class TrackEnrolment(Base):
    __tablename__ = "track_enrolments"
    __table_args__ = (
        CheckConstraint("exam_year BETWEEN 2020 AND 2045", name="exam_year"),
        check_in("group_code", ENROLMENT_GROUPS),
        check_in("version_lang", ("bn", "en")),
        check_in("status", ENROLMENT_STATUSES),
        CheckConstraint("(status = 'active') = (closed_at IS NULL)", name="closed_at"),
        Index(
            "uq_track_enrolments_active",
            "user_id",
            "track_id",
            "exam_year",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
        Index("ix_track_enrolments_user_id", "user_id"),
        Index("ix_track_enrolments_track_id", "track_id"),
        Index("ix_track_enrolments_syllabus_version_id", "syllabus_version_id"),
        {"schema": "identity"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id", ondelete="RESTRICT"), nullable=False
    )
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.tracks.id", ondelete="RESTRICT"), nullable=False
    )
    syllabus_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("curriculum.syllabus_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    exam_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    group_code: Mapped[str | None] = mapped_column(Text)
    version_lang: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    promoted_from_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.track_enrolments.id", ondelete="RESTRICT")
    )
    enrolled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    closed_at: Mapped[datetime | None] = tstz()
    updated_at: Mapped[datetime] = updated_at()
