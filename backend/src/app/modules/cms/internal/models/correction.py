"""``cms.corrections`` (01 §3.8; ``b03_12``): one rescoring run per key correction."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, updated_at, uuid_pk

STATUSES = ("pending", "running", "done", "failed")
REASONS = ("key_changed", "invalidated")
VERSIONS = "qbank.question_versions.id"


def _fk(target: str, *, nullable: bool = False, ondelete: str = "RESTRICT") -> Mapped[Any]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target, ondelete=ondelete),
                         nullable=nullable)  # fmt: skip


class Correction(Base):
    __tablename__ = "corrections"
    __table_args__ = (
        UniqueConstraint("old_version_id", "new_version_id",
                         name="uq_corrections_old_version_new_version"),
        check_in("reason", REASONS),
        check_in("rescoring_status", STATUSES),
        CheckConstraint("old_version_id <> new_version_id", name="distinct"),
        Index("ix_corrections_question_id", "question_id"),
        Index("ix_corrections_error_report_id", "error_report_id"),
        {"schema": "cms"},
    )  # fmt: skip

    id: Mapped[uuid.UUID] = uuid_pk()
    question_id: Mapped[uuid.UUID] = _fk("qbank.questions.id")
    old_version_id: Mapped[uuid.UUID] = _fk(VERSIONS)
    new_version_id: Mapped[uuid.UUID] = _fk(VERSIONS)
    error_report_id: Mapped[uuid.UUID | None] = _fk("cms.error_reports.id", nullable=True,
                                                    ondelete="SET NULL")  # fmt: skip
    reason: Mapped[str] = mapped_column(Text, nullable=False, server_default="key_changed")
    rescoring_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    practice_cursor: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    exam_cursor: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    processed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    changed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    total_estimate: Mapped[int | None] = mapped_column(Integer)
    affected_users: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    merit_republish_required: Mapped[bool] = mapped_column(Boolean, nullable=False,
                                                           server_default="false")  # fmt: skip
    merit_approved_by: Mapped[uuid.UUID | None] = _fk("identity.users.id", nullable=True)
    started_at: Mapped[datetime | None] = tstz()
    finished_at: Mapped[datetime | None] = tstz()
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()
