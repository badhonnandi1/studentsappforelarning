"""qbank.import_jobs, import_rows and rendering_failures (06 §B.3).

Revision ID: b02_08
Revises: b02_07

``import_jobs.kind`` also allows ``tree`` (accepted addition: TAX tree imports reuse the job).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "b02_08"
down_revision = "b02_07"
branch_labels = None
depends_on = None

S = "qbank"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
KINDS = "kind IN ('xlsx', 'csv', 'docx', 'json', 'tree', 'pdf', 'image')"
RIGHTS = "source_rights IN ('own', 'licensed', 'public_board', 'unknown')"
JOB_STATUS = (
    "status IN ('uploaded', 'validating', 'validated', 'committing', 'committed', 'failed')"
)
ROW_STATUS = "status IN ('valid', 'invalid', 'imported', 'duplicate', 'skipped')"
FIELDS = "field IN ('body', 'options', 'explanation', 'stimulus', 'subpart')"


def upgrade() -> None:
    op.create_table(
        "import_jobs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("uploaded_by", UUID(as_uuid=True), sa.ForeignKey("identity.users.id"),
                  nullable=False),
        sa.Column("storage_key", sa.Text, nullable=False),
        sa.Column("source_rights", sa.Text, nullable=False),
        sa.Column("source_note", sa.Text),
        sa.Column("default_node_id", UUID(as_uuid=True),
                  sa.ForeignKey("curriculum.taxonomy_nodes.id")),
        sa.Column("mapping_profile", JSONB, nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.Text, nullable=False, server_default="uploaded"),
        sa.Column("totals", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("report_key", sa.Text),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("finished_at", TSTZ),
        sa.CheckConstraint(KINDS, name="kind"),
        sa.CheckConstraint(RIGHTS, name="source_rights"),
        sa.CheckConstraint(JOB_STATUS, name="status"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_import_jobs_uploaded_by_created_at", "import_jobs",
                    ["uploaded_by", sa.text("created_at DESC")], schema=S)  # fmt: skip
    op.create_index("ix_import_jobs_status", "import_jobs", ["status"], schema=S)
    op.create_table(
        "import_rows",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("import_job_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.import_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("row_no", sa.Integer, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("errors", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("question_id", UUID(as_uuid=True), sa.ForeignKey(f"{S}.questions.id")),
        sa.Column("payload", JSONB, nullable=False),
        sa.CheckConstraint(ROW_STATUS, name="status"),
        sa.UniqueConstraint("import_job_id", "row_no"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_import_rows_import_job_id_status", "import_rows",
                    ["import_job_id", "status"], schema=S)  # fmt: skip
    op.create_table(
        "rendering_failures",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("question_version_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.question_versions.id"), nullable=False),
        sa.Column("lang", sa.Text, nullable=False),
        sa.Column("field", sa.Text, nullable=False),
        sa.Column("error", sa.Text, nullable=False),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("resolved_at", TSTZ),
        sa.CheckConstraint("lang IN ('bn', 'en')", name="lang"),
        sa.CheckConstraint(FIELDS, name="field"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_rendering_failures_open", "rendering_failures", ["question_version_id"],
                    postgresql_where=sa.text("resolved_at IS NULL"), schema=S)  # fmt: skip


def downgrade() -> None:
    op.drop_table("rendering_failures", schema=S)
    op.drop_table("import_rows", schema=S)
    op.drop_table("import_jobs", schema=S)
