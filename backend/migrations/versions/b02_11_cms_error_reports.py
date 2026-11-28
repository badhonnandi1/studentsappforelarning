"""cms.error_reports (01 §3.8, 06 §B.4).

Revision ID: b02_11
Revises: b02_12

Built in step 9, after ``b02_12`` (search, step 7), so it revises that. Beyond 01:
``subject_node_id`` (the question's subject when reported: the queue filter and the triage
scope, as on ``review_assignments``) and ``triage_breached_at`` / ``resolve_breached_at``
(set when ``cms.sla_breached`` is emitted, so each breach is announced once).
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b02_11"
down_revision = "b02_12"
branch_labels = None
depends_on = None

S = "cms"
KINDS = "('wrong_key', 'typo', 'wrong_explanation', 'out_of_syllabus', 'other')"
STATUSES = "('open', 'triaged', 'resolved', 'rejected', 'merged')"
RESOLUTIONS = "('key_corrected', 'content_fixed', 'no_change', 'retired')"


def _fk(name: str, target: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "error_reports", sa.Column("id", UUID(as_uuid=True), primary_key=True),
        _fk("question_id", "qbank.questions.id"),
        _fk("question_version_id", "qbank.question_versions.id"),
        _fk("reporter_user_id", "identity.users.id"),
        _fk("subject_node_id", "curriculum.taxonomy_nodes.id"),
        sa.Column("kind", sa.Text, nullable=False), sa.Column("text", sa.Text),
        sa.Column("status", sa.Text, nullable=False, server_default="open"),
        _fk("merged_into_id", "cms.error_reports.id", nullable=True),
        sa.Column("triage_due_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now() + interval '24 hours'")),
        sa.Column("resolve_due_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now() + interval '72 hours'")),
        sa.Column("resolution", sa.Text), _fk("resolved_by", "identity.users.id", nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("triage_breached_at", sa.DateTime(timezone=True)),
        sa.Column("resolve_breached_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.CheckConstraint(f"kind IN {KINDS}", name="kind"),
        sa.CheckConstraint(f"status IN {STATUSES}", name="status"),
        sa.CheckConstraint(f"resolution IN {RESOLUTIONS}", name="resolution"),
        sa.CheckConstraint("char_length(text) <= 1000", name="text"),
        sa.CheckConstraint("(status = 'merged') = (merged_into_id IS NOT NULL)", name="merged"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_error_reports_status_triage_due_at", "error_reports",
                    ["status", "triage_due_at"], schema=S)  # fmt: skip
    op.create_index("ix_error_reports_question_id_status", "error_reports",
                    ["question_id", "status"], schema=S)  # fmt: skip
    op.create_index("ix_error_reports_reporter_user_id_created_at", "error_reports",
                    ["reporter_user_id", sa.text("created_at DESC")], schema=S)  # fmt: skip
    op.create_index("ix_error_reports_merged_into_id", "error_reports", ["merged_into_id"],
                    schema=S, postgresql_where=sa.text("merged_into_id IS NOT NULL"))  # fmt: skip


def downgrade() -> None:
    op.drop_table("error_reports", schema=S)
