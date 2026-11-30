"""``cms.workflow_events``, ``key_verifications``, ``review_assignments`` and ``editor_drafts``
(01 §3.8; ``b02_10``). CMS owns the workflow; the question rows themselves belong to QB."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, updated_at, uuid_pk

S = {"schema": "cms"}
USERS = "identity.users.id"
QUESTIONS = "qbank.questions.id"
VERSIONS = "qbank.question_versions.id"
STATUSES = ("draft", "in_review", "verified", "published", "retired")
ROLES = ("verifier", "tiebreak")
KINDS = ("review", "verify", "tiebreak", "error_triage", "ai_review")
ASSIGNMENT_STATUSES = ("open", "in_progress", "done", "escalated", "cancelled")
OPEN = ("open", "in_progress")


def _fk(target: str, *, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), nullable=nullable)


class WorkflowEvent(Base):
    __tablename__ = "workflow_events"
    __table_args__ = (
        check_in("from_status", STATUSES),
        check_in("to_status", STATUSES),
        CheckConstraint("char_length(note) <= 2000", name="note"),
        Index("ix_workflow_events_question_id_created_at", "question_id", "created_at"),
        Index("ix_workflow_events_actor_id_created_at", "actor_id", text("created_at DESC")),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    question_id: Mapped[uuid.UUID] = _fk(QUESTIONS)
    question_version_id: Mapped[uuid.UUID | None] = _fk(VERSIONS, nullable=True)
    from_status: Mapped[str | None] = mapped_column(Text)
    to_status: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[uuid.UUID] = _fk(USERS)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()


class KeyVerification(Base):
    __tablename__ = "key_verifications"
    __table_args__ = (
        CheckConstraint("verifier_id <> author_id", name="verifier_not_author"),
        check_in("role", ROLES),
        UniqueConstraint("question_version_id", "verifier_id"),
        Index("ix_key_verifications_question_version_id_role", "question_version_id", "role"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    question_version_id: Mapped[uuid.UUID] = _fk(VERSIONS)
    author_id: Mapped[uuid.UUID] = _fk(USERS)
    verifier_id: Mapped[uuid.UUID] = _fk(USERS)
    role: Mapped[str] = mapped_column(Text, nullable=False, server_default="verifier")
    entered_key: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    matches: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = created_at()


class ReviewAssignment(Base):
    __tablename__ = "review_assignments"
    __table_args__ = (
        check_in("kind", KINDS),
        check_in("status", ASSIGNMENT_STATUSES),
        Index("ix_review_assignments_assignee_id_status_due_at", "assignee_id", "status", "due_at"),
        Index(
            "ix_review_assignments_subject_node_id_status_due_at",
            "subject_node_id",
            "status",
            "due_at",
        ),
        Index(
            "uq_review_assignments_open",
            "question_id",
            "kind",
            unique=True,
            postgresql_where=text("status IN ('open', 'in_progress')"),
        ),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    question_id: Mapped[uuid.UUID | None] = _fk(QUESTIONS, nullable=True)
    item_ref_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    assignee_id: Mapped[uuid.UUID | None] = _fk(USERS, nullable=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    subject_node_id: Mapped[uuid.UUID] = _fk("curriculum.taxonomy_nodes.id")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    assigned_at: Mapped[datetime] = created_at()
    completed_at: Mapped[datetime | None] = tstz()


class EditorDraft(Base):
    __tablename__ = "editor_drafts"
    __table_args__ = (UniqueConstraint("question_id", "editor_id"), S)

    id: Mapped[uuid.UUID] = uuid_pk()
    question_id: Mapped[uuid.UUID] = _fk(QUESTIONS)
    editor_id: Mapped[uuid.UUID] = _fk(USERS)
    base_version_id: Mapped[uuid.UUID | None] = _fk(VERSIONS, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = updated_at()
