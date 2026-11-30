"""``platform.search_documents`` (01 §4.1): one search row per (entity, language)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, updated_at, uuid_pk

T = "search_documents"


def _uuids() -> Mapped[list[uuid.UUID]]:
    return mapped_column(ARRAY(UUID(as_uuid=True)), nullable=False, server_default="{}")


def _gin(column: str, *, trgm: bool = False) -> Index:
    if trgm:
        return Index(f"ix_{T}_{column}_trgm", column, postgresql_using="gin",
                     postgresql_ops={column: "gin_trgm_ops"})  # fmt: skip
    return Index(f"ix_{T}_{column}", column, postgresql_using="gin")


class SearchDocument(Base):
    __tablename__ = T
    __table_args__ = (
        CheckConstraint("entity_type IN ('question_version', 'concept_note', 'paper')",
                        name="entity_type"),
        CheckConstraint("lang IN ('bn', 'en')", name="lang"),
        CheckConstraint("status IN ('active', 'retired')", name="status"),
        UniqueConstraint("entity_type", "entity_id", "lang",
                         name="uq_search_documents_entity_type_entity_id_lang"),
        *(_gin(c) for c in ("tsv", "node_ids", "syllabus_version_ids", "math_tokens")),
        _gin("folded_text", trgm=True), _gin("banglish_text", trgm=True),
        Index(f"ix_{T}_tenant_id_status", "tenant_id", "status"),
        Index(f"ix_{T}_question_id", "question_id"),
        {"schema": "platform"},
    )  # fmt: skip

    id: Mapped[uuid.UUID] = uuid_pk()
    entity_type: Mapped[str] = mapped_column(
        Text, nullable=False, server_default="question_version"
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.questions.id")
    )
    question_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.question_versions.id")
    )
    lang: Mapped[str] = mapped_column(Text, nullable=False)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    syllabus_version_ids: Mapped[list[uuid.UUID]] = _uuids()
    node_ids: Mapped[list[uuid.UUID]] = _uuids()
    question_type: Mapped[str | None] = mapped_column(Text)
    difficulty: Mapped[int | None] = mapped_column(SmallInteger)
    source_kind: Mapped[str | None] = mapped_column(Text)
    source_year: Mapped[int | None] = mapped_column(SmallInteger)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="active")
    tsv: Mapped[Any] = mapped_column(TSVECTOR, nullable=False)
    folded_text: Mapped[str] = mapped_column(Text, nullable=False)
    banglish_text: Mapped[str] = mapped_column(Text, nullable=False)
    math_tokens: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False,
                                                   server_default="{}")  # fmt: skip
    embedding_model: Mapped[str | None] = mapped_column(Text)
    metadata_: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    updated_at: Mapped[datetime] = updated_at()
