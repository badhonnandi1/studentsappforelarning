"""``qbank.questions`` and ``qbank.question_versions`` (01 §3.7; ``b02_04``, ``b02_09``).

A question is the identity; a version is the immutable unit every attempt pins (QB-06). Both rows
are created in one transaction: ``questions.current_version_id`` is ``DEFERRABLE INITIALLY
DEFERRED``. A trigger (``b02_09``) rejects content changes once a version is published or retired.
"""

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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, updated_at, uuid_pk
from app.modules.qb.contracts.question_types import QUESTION_TYPES

S = {"schema": "qbank"}
STATUSES = ("draft", "in_review", "verified", "published", "retired")
RIGHTS = ("own", "licensed", "public_board", "unknown")
BLOOM_LEVELS = ("knowledge", "comprehension", "application", "higher_ability")
SOURCE_KINDS = (
    "board",
    "admission",
    "job",
    "school",
    "textbook_exercise",
    "model_test",
    "original",
)
PIPELINE = ("pending", "done", "failed")
LANGS = ("bn", "en")


def _uuid_fk(target: str, *, nullable: bool = False) -> Mapped[Any]:
    return mapped_column(UUID(as_uuid=True), ForeignKey(target), nullable=nullable)


def _text_fk(target: str) -> Mapped[Any]:
    return mapped_column(Text, ForeignKey(target))


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        check_in("type", sorted(QUESTION_TYPES)),
        check_in("status", STATUSES),
        check_in("source_rights", RIGHTS),
        CheckConstraint("status <> 'published' OR source_rights <> 'unknown'", name="rights"),
        Index("ix_questions_status", "status"),
        Index(
            "ix_questions_tenant_id", "tenant_id", postgresql_where=text("tenant_id IS NOT NULL")
        ),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    type: Mapped[str] = mapped_column(Text, nullable=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    family_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # FK in B7
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    source_rights: Mapped[str] = mapped_column(Text, nullable=False, server_default="unknown")
    rights_note: Mapped[str | None] = mapped_column(Text)
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "qbank.question_versions.id", use_alter=True, deferrable=True, initially="DEFERRED"
        ),
    )
    created_by: Mapped[uuid.UUID] = _uuid_fk("identity.users.id")
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()


class QuestionVersion(Base):
    __tablename__ = "question_versions"
    __table_args__ = (
        CheckConstraint("version_no >= 1", name="version_no"),
        CheckConstraint("marks > 0", name="marks"),
        CheckConstraint("time_estimate_s BETWEEN 5 AND 7200", name="time_estimate_s"),
        CheckConstraint("difficulty_author BETWEEN 1 AND 5", name="difficulty_author"),
        CheckConstraint("video_url ~ '^https://'", name="video_url"),
        check_in("bloom_level", BLOOM_LEVELS),
        check_in("source_kind", SOURCE_KINDS),
        check_in("status", STATUSES),
        check_in("render_status", PIPELINE),
        check_in("index_status", PIPELINE),
        UniqueConstraint("question_id", "version_no"),
        Index(
            "uq_question_versions_published",
            "question_id",
            unique=True,
            postgresql_where=text("status = 'published'"),
        ),
        Index("ix_question_versions_selectable", "status", "render_status", "index_status"),
        Index("ix_question_versions_tags", "tags", postgresql_using="gin"),
        Index("ix_question_versions_source_board_source_year", "source_board", "source_year"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    question_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.questions.id", ondelete="RESTRICT"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    answer_key: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    marks: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False, server_default="1")
    time_estimate_s: Mapped[int] = mapped_column(Integer, nullable=False, server_default="60")
    difficulty_author: Mapped[int | None] = mapped_column(SmallInteger)
    difficulty_computed: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    bloom_level: Mapped[str | None] = mapped_column(Text)
    source: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    source_board: Mapped[str | None] = _text_fk("curriculum.boards.code")
    source_year: Mapped[int | None] = mapped_column(SmallInteger)
    source_kind: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    video_url: Mapped[str | None] = mapped_column(Text)
    concept_note_id: Mapped[uuid.UUID | None] = _uuid_fk("qbank.concept_notes.id", nullable=True)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    supersedes_id: Mapped[uuid.UUID | None] = _uuid_fk("qbank.question_versions.id", nullable=True)
    authored_by: Mapped[uuid.UUID] = _uuid_fk("identity.users.id")
    verified_at: Mapped[datetime | None] = tstz()
    published_at: Mapped[datetime | None] = tstz()
    retired_at: Mapped[datetime | None] = tstz()
    render_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    index_status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    created_at: Mapped[datetime] = created_at()
