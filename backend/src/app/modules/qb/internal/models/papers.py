"""``qbank.papers``, ``paper_items``, ``paper_tracks`` and ``concept_notes`` (01 §3.7; ``b02_06``,
``b02_07``). A paper pins versions, so it reads the same forever; one paper can serve several
tracks (SSC and Dakhil share papers)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, Numeric, SmallInteger, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, updated_at, uuid_pk

S = {"schema": "qbank"}
PAPER_KINDS = ("board", "admission", "job", "school", "model_test")
PAPER_STATUSES = ("draft", "published", "retired")
NOTE_KINDS = ("concept", "cheat_sheet", "formula_sheet")
NOTE_STATUSES = ("draft", "in_review", "published", "retired")


class Paper(Base):
    __tablename__ = "papers"
    __table_args__ = (
        check_in("kind", PAPER_KINDS),
        check_in("status", PAPER_STATUSES),
        CheckConstraint("duration_min BETWEEN 1 AND 600", name="duration_min"),
        CheckConstraint("total_marks > 0", name="total_marks"),
        Index("ix_papers_kind_board_code_year_unit", "kind", "board_code", "year", "unit"),
        Index("ix_papers_tenant_id_status", "tenant_id", "status"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    board_code: Mapped[str | None] = mapped_column(Text, ForeignKey("curriculum.boards.code"))
    year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    unit: Mapped[str | None] = mapped_column(Text)
    exam_name: Mapped[str | None] = mapped_column(Text)
    title_bn: Mapped[str] = mapped_column(Text, nullable=False)
    title_en: Mapped[str] = mapped_column(Text, nullable=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    total_marks: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    duration_min: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    created_at: Mapped[datetime] = created_at()


class PaperItem(Base):
    __tablename__ = "paper_items"
    __table_args__ = (
        CheckConstraint("position >= 1", name="position"),
        Index("ix_paper_items_question_version_id", "question_version_id"),
        S,
    )

    paper_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.papers.id", ondelete="CASCADE"), primary_key=True
    )
    position: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    question_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.question_versions.id"), nullable=False
    )
    section_label: Mapped[str | None] = mapped_column(Text)


class PaperTrack(Base):
    __tablename__ = "paper_tracks"
    __table_args__ = (Index("ix_paper_tracks_track_id", "track_id"), S)

    paper_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.papers.id", ondelete="CASCADE"), primary_key=True
    )
    track_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.tracks.id"), primary_key=True
    )


class ConceptNote(Base):
    __tablename__ = "concept_notes"
    __table_args__ = (
        check_in("kind", NOTE_KINDS),
        check_in("status", NOTE_STATUSES),
        Index("ix_concept_notes_node_id_kind_status", "node_id", "kind", "status"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.taxonomy_nodes.id"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False, server_default="concept")
    title_bn: Mapped[str] = mapped_column(Text, nullable=False)
    title_en: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    rendered_html: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="draft")
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    updated_at: Mapped[datetime] = updated_at()
