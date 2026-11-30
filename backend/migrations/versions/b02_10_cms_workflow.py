"""cms.workflow_events, key_verifications, review_assignments and editor_drafts (06 §B.4).

Revision ID: b02_10
Revises: b02_09

``key_verifications`` rejects verifier = author in the database (R7, 06 §F.1 item 4).
``review_assignments`` allows one open assignment per question and kind.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "b02_10"
down_revision = "b02_09"
branch_labels = None
depends_on = None

S = "cms"
USERS = "identity.users.id"
QUESTIONS = "qbank.questions.id"
VERSIONS = "qbank.question_versions.id"
STATUSES = "('draft', 'in_review', 'verified', 'published', 'retired')"


def _id() -> sa.Column[object]:
    return sa.Column("id", UUID(as_uuid=True), primary_key=True)


def _fk(name: str, target: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, UUID(as_uuid=True), sa.ForeignKey(target), nullable=nullable)


def _now(name: str) -> sa.Column[object]:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False,
                     server_default=sa.text("now()"))  # fmt: skip


def upgrade() -> None:
    op.create_table(
        "workflow_events", _id(), _fk("question_id", QUESTIONS),
        _fk("question_version_id", VERSIONS, nullable=True),
        sa.Column("from_status", sa.Text), sa.Column("to_status", sa.Text, nullable=False),
        _fk("actor_id", USERS), sa.Column("note", sa.Text), _now("created_at"),
        sa.CheckConstraint(f"from_status IN {STATUSES}", name="from_status"),
        sa.CheckConstraint(f"to_status IN {STATUSES}", name="to_status"),
        sa.CheckConstraint("char_length(note) <= 2000", name="note"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_workflow_events_question_id_created_at", "workflow_events",
                    ["question_id", "created_at"], schema=S)  # fmt: skip
    op.create_index("ix_workflow_events_actor_id_created_at", "workflow_events",
                    ["actor_id", sa.text("created_at DESC")], schema=S)  # fmt: skip
    op.create_table(
        "key_verifications", _id(), _fk("question_version_id", VERSIONS),
        _fk("author_id", USERS), _fk("verifier_id", USERS),
        sa.Column("role", sa.Text, nullable=False, server_default="verifier"),
        sa.Column("entered_key", JSONB, nullable=False),
        sa.Column("matches", sa.Boolean, nullable=False), _now("created_at"),
        sa.CheckConstraint("verifier_id <> author_id", name="verifier_not_author"),
        sa.CheckConstraint("role IN ('verifier', 'tiebreak')", name="role"),
        sa.UniqueConstraint("question_version_id", "verifier_id"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_key_verifications_question_version_id_role", "key_verifications",
                    ["question_version_id", "role"], schema=S)  # fmt: skip
    op.create_table(
        "review_assignments", _id(), _fk("question_id", QUESTIONS, nullable=True),
        sa.Column("item_ref_id", UUID(as_uuid=True)),
        _fk("assignee_id", USERS, nullable=True), sa.Column("kind", sa.Text, nullable=False),
        _fk("subject_node_id", "curriculum.taxonomy_nodes.id"),
        sa.Column("status", sa.Text, nullable=False, server_default="open"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False), _now("assigned_at"),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "kind IN ('review', 'verify', 'tiebreak', 'error_triage', 'ai_review')", name="kind"),
        sa.CheckConstraint(
            "status IN ('open', 'in_progress', 'done', 'escalated', 'cancelled')", name="status"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_review_assignments_assignee_id_status_due_at", "review_assignments",
                    ["assignee_id", "status", "due_at"], schema=S)  # fmt: skip
    op.create_index("ix_review_assignments_subject_node_id_status_due_at", "review_assignments",
                    ["subject_node_id", "status", "due_at"], schema=S)  # fmt: skip
    op.create_index("uq_review_assignments_open", "review_assignments", ["question_id", "kind"],
                    unique=True, schema=S,
                    postgresql_where=sa.text("status IN ('open', 'in_progress')"))  # fmt: skip
    op.create_table(
        "editor_drafts", _id(), _fk("question_id", QUESTIONS), _fk("editor_id", USERS),
        _fk("base_version_id", VERSIONS, nullable=True),
        sa.Column("payload", JSONB, nullable=False), _now("updated_at"),
        sa.UniqueConstraint("question_id", "editor_id"),
        schema=S,
    )  # fmt: skip


def downgrade() -> None:
    for table in ("editor_drafts", "review_assignments", "key_verifications", "workflow_events"):
        op.drop_table(table, schema=S)
