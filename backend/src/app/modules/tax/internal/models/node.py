"""``curriculum.taxonomy_nodes``: the configurable-depth tree of one syllabus version (01 §4.6)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, created_at, updated_at, uuid_pk
from app.modules.tax.internal.models.ltree_type import Ltree


class TaxonomyNode(Base):
    __tablename__ = "taxonomy_nodes"
    __table_args__ = (
        CheckConstraint("depth BETWEEN 1 AND 10", name="depth"),
        CheckConstraint("stable_key ~ '^[a-z0-9_.-]+$'", name="stable_key"),
        CheckConstraint("parent_id <> id", name="parent_not_self"),
        UniqueConstraint("syllabus_version_id", "stable_key"),
        Index("ix_taxonomy_nodes_path", "path", postgresql_using="gist"),
        Index("ix_taxonomy_nodes_parent_id_sort", "parent_id", "sort"),
        Index(
            "ix_taxonomy_nodes_syllabus_version_id_level_code", "syllabus_version_id", "level_code"
        ),
        {"schema": "curriculum"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    syllabus_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.syllabus_versions.id"), nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.taxonomy_nodes.id")
    )
    level_code: Mapped[str] = mapped_column(Text, nullable=False)
    depth: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    path: Mapped[str] = mapped_column(Ltree(), nullable=False)
    stable_key: Mapped[str] = mapped_column(Text, nullable=False)
    name_bn: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    sort: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    icon: Mapped[str | None] = mapped_column(Text)
    is_free: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    marks_weight: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    created_at: Mapped[datetime] = created_at()
    updated_at: Mapped[datetime] = updated_at()
