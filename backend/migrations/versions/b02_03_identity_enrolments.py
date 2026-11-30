"""identity.track_enrolments (AUTH-05, 01 §3.2) and the ``profiles.board_code`` FK (06 §B.3).

Revision ID: b02_03
Revises: b02_02

Several enrolments per account; at most one *active* per (user, track, exam year). The board FK
is an expand step: added ``NOT VALID`` (no long lock), then validated. B1 only checked the code's
shape, so the validation fails loudly if a stored code is not a seeded board.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b02_03"
down_revision = "b02_02"
branch_labels = None
depends_on = None

S = "identity"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")
BOARD_FK = "fk_profiles_board_code"  # the naming convention's name


def upgrade() -> None:
    op.create_table(
        "track_enrolments",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True),
                  sa.ForeignKey("identity.users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("track_id", UUID(as_uuid=True),
                  sa.ForeignKey("curriculum.tracks.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("syllabus_version_id", UUID(as_uuid=True),
                  sa.ForeignKey("curriculum.syllabus_versions.id", ondelete="RESTRICT"),
                  nullable=False),
        sa.Column("exam_year", sa.SmallInteger, nullable=False),
        sa.Column("group_code", sa.Text),
        sa.Column("version_lang", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default="active"),
        sa.Column("promoted_from_id", UUID(as_uuid=True),
                  sa.ForeignKey("identity.track_enrolments.id", ondelete="RESTRICT")),
        sa.Column("enrolled_at", TSTZ, nullable=False, server_default=NOW),
        sa.Column("closed_at", TSTZ),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("exam_year BETWEEN 2020 AND 2045", name="exam_year"),
        sa.CheckConstraint("group_code IN ('science', 'business', 'humanities')",
                           name="group_code"),
        sa.CheckConstraint("version_lang IN ('bn', 'en')", name="version_lang"),
        sa.CheckConstraint("status IN ('active', 'completed', 'closed')", name="status"),
        sa.CheckConstraint("(status = 'active') = (closed_at IS NULL)", name="closed_at"),
        schema=S,
    )  # fmt: skip
    op.create_index(
        "uq_track_enrolments_active", "track_enrolments", ["user_id", "track_id", "exam_year"],
        unique=True, postgresql_where=sa.text("status = 'active'"), schema=S,
    )  # fmt: skip
    op.create_index("ix_track_enrolments_user_id", "track_enrolments", ["user_id"], schema=S)
    op.create_index("ix_track_enrolments_track_id", "track_enrolments", ["track_id"], schema=S)
    op.create_index(
        "ix_track_enrolments_syllabus_version_id", "track_enrolments", ["syllabus_version_id"],
        schema=S,
    )  # fmt: skip
    op.execute(
        f"ALTER TABLE identity.profiles ADD CONSTRAINT {BOARD_FK} FOREIGN KEY (board_code) "
        "REFERENCES curriculum.boards (code) ON DELETE RESTRICT NOT VALID"
    )
    op.execute(f"ALTER TABLE identity.profiles VALIDATE CONSTRAINT {BOARD_FK}")


def downgrade() -> None:
    op.drop_constraint(BOARD_FK, "profiles", schema=S, type_="foreignkey")
    op.drop_table("track_enrolments", schema=S)
