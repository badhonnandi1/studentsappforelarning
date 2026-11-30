"""``qbank.cq_subparts`` and ``qbank.rubric_points`` (01 §3.7; ``b02_05``).

The number of CQ parts and their marks are data (higher maths and accounting use 3). Rubric
points cascade with their subpart, which only matters for drafts: published rows are immutable.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, SmallInteger, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, uuid_pk
from app.modules.qb.internal.models.question import BLOOM_LEVELS

S = {"schema": "qbank"}


class CqSubpart(Base):
    __tablename__ = "cq_subparts"
    __table_args__ = (
        CheckConstraint("ordinal BETWEEN 1 AND 8", name="ordinal"),
        CheckConstraint("marks > 0", name="marks"),
        check_in("bloom_level", BLOOM_LEVELS),
        UniqueConstraint("question_version_id", "ordinal"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    question_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.question_versions.id"), nullable=False
    )
    label: Mapped[str] = mapped_column(Text, nullable=False)
    ordinal: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    marks: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    bloom_level: Mapped[str | None] = mapped_column(Text)
    prompt_bn: Mapped[str] = mapped_column(Text, nullable=False)
    prompt_en: Mapped[str | None] = mapped_column(Text)
    model_answer_bn: Mapped[str | None] = mapped_column(Text)
    model_answer_en: Mapped[str | None] = mapped_column(Text)


class RubricPoint(Base):
    __tablename__ = "rubric_points"
    __table_args__ = (
        CheckConstraint("marks > 0", name="marks"),
        UniqueConstraint("subpart_id", "ordinal"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    subpart_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.cq_subparts.id", ondelete="CASCADE"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    description_bn: Mapped[str] = mapped_column(Text, nullable=False)
    description_en: Mapped[str | None] = mapped_column(Text)
    marks: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    authored_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
