"""``qbank.qv_content`` (bn and en per version) and ``qbank.question_media`` (01 §3.7)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, LargeBinary, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, uuid_pk
from app.modules.qb.internal.models.question import LANGS

S = {"schema": "qbank"}
MEDIA_KINDS = ("image", "svg", "audio")
MEDIA_MIMES = (
    "image/png", "image/jpeg", "image/webp", "image/svg+xml", "audio/mpeg", "audio/ogg",
)  # fmt: skip
VERSION_FK = "qbank.question_versions.id"


class QvContent(Base):
    __tablename__ = "qv_content"
    __table_args__ = (check_in("lang", LANGS), S)

    question_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(VERSION_FK), primary_key=True
    )
    lang: Mapped[str] = mapped_column(Text, primary_key=True)
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    stimulus: Mapped[str | None] = mapped_column(Text)
    explanation: Mapped[str | None] = mapped_column(Text)
    rendered_html: Mapped[str | None] = mapped_column(Text)
    rendered_options: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    rendered_explanation: Mapped[str | None] = mapped_column(Text)
    content_sha256: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class QuestionMedia(Base):
    __tablename__ = "question_media"
    __table_args__ = (
        check_in("kind", MEDIA_KINDS),
        check_in("mime", MEDIA_MIMES),
        CheckConstraint("bytes BETWEEN 1 AND 5242880", name="bytes"),
        Index("ix_question_media_question_version_id", "question_version_id"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    question_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(VERSION_FK), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    mime: Mapped[str] = mapped_column(Text, nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    alt_text_bn: Mapped[str | None] = mapped_column(Text)
    alt_text_en: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
