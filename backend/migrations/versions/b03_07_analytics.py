"""analytics: topic_progress, daily_study, projection_versions, rebuild_audits (ANL-01, ANL-03;
01 §3.11).

Revision ID: b03_07
Revises: b03_05

Both progress tables are projections: rebuilt from answers by the same delta function the
answer transaction uses. ``recent`` holds the last 50 outcomes on the node ('1' right, '0'
wrong or skipped) for readiness; ``b03_06`` (bookmarks, step 10) joins the chain later.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b03_07"
down_revision = "b03_05"
branch_labels = None
depends_on = None

S = "analytics"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")


def _fk(target: str) -> sa.ForeignKey:
    return sa.ForeignKey(target, ondelete="RESTRICT")


def _owner() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("user_id", UUID(as_uuid=True), _fk("identity.users.id"), primary_key=True),
        sa.Column("track_enrolment_id", UUID(as_uuid=True), _fk("identity.track_enrolments.id"),
                  primary_key=True),
    ]  # fmt: skip


def _count(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.Integer, nullable=False, server_default="0")


def upgrade() -> None:
    op.create_table(
        "topic_progress", *_owner(),
        sa.Column("node_id", UUID(as_uuid=True), _fk("curriculum.taxonomy_nodes.id"),
                  primary_key=True),
        _count("attempts"), _count("correct"), _count("wrong"), _count("skipped"),
        sa.Column("time_spent_ms", sa.BigInteger, nullable=False, server_default="0"),
        sa.Column("recent", sa.Text, nullable=False, server_default=""),
        sa.Column("last_attempt_at", TSTZ),
        sa.Column("projection_version", sa.SmallInteger, nullable=False, server_default="1"),
        sa.CheckConstraint("correct >= 0 AND wrong >= 0 AND skipped >= 0", name="counts"),
        sa.CheckConstraint("attempts = correct + wrong + skipped", name="attempts"),
        sa.CheckConstraint("time_spent_ms >= 0", name="time_spent_ms"),
        sa.CheckConstraint("recent ~ '^[01]{0,50}$'", name="recent"),
        schema=S,
    )  # fmt: skip
    op.create_index("ix_topic_progress_user_enrolment_attempts", "topic_progress",
                    ["user_id", "track_enrolment_id", "attempts"], schema=S)  # fmt: skip
    op.create_table(
        "daily_study", *_owner(),
        sa.Column("dhaka_date", sa.Date, primary_key=True),
        _count("answers"), _count("sessions"),
        sa.Column("time_spent_ms", sa.BigInteger, nullable=False, server_default="0"),
        sa.CheckConstraint("answers >= 0 AND sessions >= 0 AND time_spent_ms >= 0",
                           name="counts"),
        schema=S,
    )  # fmt: skip
    op.create_table(
        "projection_versions",
        sa.Column("projection", sa.Text, primary_key=True),
        sa.Column("version", sa.SmallInteger, primary_key=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("started_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("activated_at", TSTZ),
        sa.CheckConstraint("status IN ('building', 'active', 'retired')", name="status"),
        schema=S,
    )
    op.execute(
        "INSERT INTO analytics.projection_versions (projection, version, status, activated_at) "
        "VALUES ('mistakes', 1, 'active', now()), ('topic_progress', 1, 'active', now())"
    )
    op.create_table(
        "rebuild_audits",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("run_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("sample_size", sa.Integer, nullable=False),
        sa.Column("mismatches", sa.Integer, nullable=False),
        sa.Column("details_key", sa.Text),
        sa.CheckConstraint("sample_size >= 0 AND mismatches >= 0", name="counts"),
        schema=S,
    )


def downgrade() -> None:
    for table in ("rebuild_audits", "projection_versions", "daily_study", "topic_progress"):
        op.drop_table(table, schema=S)
