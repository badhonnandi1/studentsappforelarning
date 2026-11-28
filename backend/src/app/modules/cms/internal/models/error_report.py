"""``cms.error_reports`` (01 §3.8; ``b02_11``): the student error-report queue, merged per
question, with triage (24 h) and resolution (72 h) SLA timers."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, uuid_pk

USERS = "identity.users.id"
KINDS = ("wrong_key", "typo", "wrong_explanation", "out_of_syllabus", "other")
STATUSES = ("open", "triaged", "resolved", "rejected", "merged")
RESOLUTIONS = ("key_corrected", "content_fixed", "no_change", "retired")
ACTIVE = ("open", "triaged")


def _fk(target: str, *, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), nullable=nullable)


def _due(hours: int) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False,
                         server_default=text(f"now() + interval '{hours} hours'"))  # fmt: skip


class ErrorReport(Base):
    __tablename__ = "error_reports"
    __table_args__ = (
        check_in("kind", KINDS),
        check_in("status", STATUSES),
        check_in("resolution", RESOLUTIONS),
        CheckConstraint("char_length(text) <= 1000", name="text"),
        CheckConstraint("(status = 'merged') = (merged_into_id IS NOT NULL)", name="merged"),
        Index("ix_error_reports_status_triage_due_at", "status", "triage_due_at"),
        Index("ix_error_reports_question_id_status", "question_id", "status"),
        Index(
            "ix_error_reports_reporter_user_id_created_at",
            "reporter_user_id",
            text("created_at DESC"),
        ),
        Index(
            "ix_error_reports_merged_into_id",
            "merged_into_id",
            postgresql_where=text("merged_into_id IS NOT NULL"),
        ),
        {"schema": "cms"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    question_id: Mapped[uuid.UUID] = _fk("qbank.questions.id")
    question_version_id: Mapped[uuid.UUID] = _fk("qbank.question_versions.id")
    reporter_user_id: Mapped[uuid.UUID] = _fk(USERS)
    subject_node_id: Mapped[uuid.UUID] = _fk("curriculum.taxonomy_nodes.id")
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    text: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    merged_into_id: Mapped[uuid.UUID | None] = _fk("cms.error_reports.id", nullable=True)
    triage_due_at: Mapped[datetime] = _due(24)
    resolve_due_at: Mapped[datetime] = _due(72)
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_by: Mapped[uuid.UUID | None] = _fk(USERS, nullable=True)
    resolved_at: Mapped[datetime | None] = tstz()
    triage_breached_at: Mapped[datetime | None] = tstz()
    resolve_breached_at: Mapped[datetime | None] = tstz()
    created_at: Mapped[datetime] = created_at()
