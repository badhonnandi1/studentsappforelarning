"""``qbank.import_jobs``, ``import_rows`` and ``rendering_failures`` (01 §3.7; ``b02_08``).

``import_jobs.kind`` also allows ``tree``, so TAX tree imports reuse the pipeline (06 accepted
addition). Rows with errors are reported and never partially imported.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, Integer, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, uuid_pk
from app.modules.qb.internal.models.question import LANGS, RIGHTS

S = {"schema": "qbank"}
IMPORT_KINDS = ("xlsx", "csv", "docx", "json", "tree", "pdf", "image")
IMPORT_STATUSES = ("uploaded", "validating", "validated", "committing", "committed", "failed")
ROW_STATUSES = ("valid", "invalid", "imported", "duplicate", "skipped")
RENDER_FIELDS = ("body", "options", "explanation", "stimulus", "subpart")


class ImportJob(Base):
    __tablename__ = "import_jobs"
    __table_args__ = (
        check_in("kind", IMPORT_KINDS),
        check_in("source_rights", RIGHTS),
        check_in("status", IMPORT_STATUSES),
        Index("ix_import_jobs_uploaded_by_created_at", "uploaded_by", text("created_at DESC")),
        Index("ix_import_jobs_status", "status"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id"), nullable=False
    )
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    source_rights: Mapped[str] = mapped_column(Text, nullable=False)
    source_note: Mapped[str | None] = mapped_column(Text)
    default_node_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.taxonomy_nodes.id")
    )
    mapping_profile: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="uploaded")
    totals: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    report_key: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = created_at()
    finished_at: Mapped[datetime | None] = tstz()


class ImportRow(Base):
    __tablename__ = "import_rows"
    __table_args__ = (
        check_in("status", ROW_STATUSES),
        UniqueConstraint("import_job_id", "row_no"),
        Index("ix_import_rows_import_job_id_status", "import_job_id", "status"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    import_job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.import_jobs.id", ondelete="CASCADE"), nullable=False
    )
    row_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.questions.id")
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)


class RenderingFailure(Base):
    __tablename__ = "rendering_failures"
    __table_args__ = (
        check_in("lang", LANGS),
        check_in("field", RENDER_FIELDS),
        Index(
            "ix_rendering_failures_open",
            "question_version_id",
            postgresql_where=text("resolved_at IS NULL"),
        ),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    question_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("qbank.question_versions.id"), nullable=False
    )
    lang: Mapped[str] = mapped_column(Text, nullable=False)
    field: Mapped[str] = mapped_column(Text, nullable=False)
    error: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = created_at()
    resolved_at: Mapped[datetime | None] = tstz()
