"""cms.corrections (CMS-04a; 01 §3.8, 07 §B.2): one rescoring run per key correction.

Revision ID: b03_12
Revises: b03_06

``processed``, ``changed``, ``total_estimate``, ``started_at`` and ``finished_at`` back
``GET /v1/admin/corrections/{id}`` (07 §D.6). ``practice_cursor`` mirrors the cursor that the
PRAC job carries in its payload, for visibility only. ``exam_cursor`` and the merit columns
are used from B5.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "b03_12"
down_revision = "b03_06"
branch_labels = None
depends_on = None

S = "cms"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")


def _fk(target: str, *, ondelete: str = "RESTRICT") -> sa.ForeignKey:
    return sa.ForeignKey(target, ondelete=ondelete)


def upgrade() -> None:
    versions = "qbank.question_versions.id"
    op.create_table(
        "corrections",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("question_id", UUID(as_uuid=True), _fk("qbank.questions.id"), nullable=False),
        sa.Column("old_version_id", UUID(as_uuid=True), _fk(versions), nullable=False),
        sa.Column("new_version_id", UUID(as_uuid=True), _fk(versions), nullable=False),
        sa.Column(
            "error_report_id", UUID(as_uuid=True), _fk("cms.error_reports.id", ondelete="SET NULL")
        ),
        sa.Column("reason", sa.Text, nullable=False, server_default="key_changed"),
        sa.Column("rescoring_status", sa.Text, nullable=False, server_default="pending"),
        sa.Column("practice_cursor", JSONB),
        sa.Column("exam_cursor", JSONB),
        sa.Column("processed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("changed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("total_estimate", sa.Integer),
        sa.Column("affected_users", sa.Integer, nullable=False, server_default="0"),
        sa.Column(
            "merit_republish_required", sa.Boolean, nullable=False, server_default=sa.false()
        ),
        sa.Column("merit_approved_by", UUID(as_uuid=True), _fk("identity.users.id")),
        sa.Column("started_at", TSTZ),
        sa.Column("finished_at", TSTZ),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.UniqueConstraint(
            "old_version_id", "new_version_id", name="uq_corrections_old_version_new_version"
        ),
        sa.CheckConstraint(
            "reason IN ('key_changed', 'invalidated')", name="ck_corrections_reason"
        ),
        sa.CheckConstraint(
            "rescoring_status IN ('pending', 'running', 'done', 'failed')",
            name="ck_corrections_rescoring_status",
        ),
        sa.CheckConstraint("old_version_id <> new_version_id", name="ck_corrections_distinct"),
        schema=S,
    )
    op.create_index("ix_corrections_question_id", "corrections", ["question_id"], schema=S)
    op.create_index("ix_corrections_error_report_id", "corrections", ["error_report_id"],
                    schema=S)  # fmt: skip


def downgrade() -> None:
    op.drop_table("corrections", schema=S)
