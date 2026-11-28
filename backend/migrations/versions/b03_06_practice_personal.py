"""practice.bookmark_folders, practice.bookmarks, practice.question_notes (PRAC-06; 01 §3.9).

Revision ID: b03_06
Revises: b03_11

The file keeps 07's name (``b03_06``) but runs after ``b03_11``: step 10 builds it. Bookmarks
and notes are keyed by question, not version, so they follow corrections (v2 §1.4).

A folder's bookmarks are deleted with the folder (07 §D.2). 01 says ``SET NULL``, but with
``uq (user_id, question_id, folder_id) NULLS NOT DISTINCT`` that would fail whenever the
question is also bookmarked unfiled.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision = "b03_06"
down_revision = "b03_11"
branch_labels = None
depends_on = None

S = "practice"
TSTZ = sa.DateTime(timezone=True)
NOW = sa.text("now()")


def _fk(target: str) -> sa.ForeignKey:
    return sa.ForeignKey(target, ondelete="RESTRICT")


def upgrade() -> None:
    op.create_table(
        "bookmark_folders",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), _fk("identity.users.id"), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("sort", sa.SmallInteger, nullable=False, server_default="0"),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("char_length(name) BETWEEN 1 AND 60", name="name"),
        sa.UniqueConstraint("user_id", "name", name="uq_bookmark_folders_user_name"),
        schema=S,
    )  # fmt: skip
    op.create_table(
        "bookmarks",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", UUID(as_uuid=True), _fk("identity.users.id"), nullable=False),
        sa.Column("question_id", UUID(as_uuid=True), _fk("qbank.questions.id"), nullable=False),
        sa.Column("folder_id", UUID(as_uuid=True),
                  sa.ForeignKey(f"{S}.bookmark_folders.id", ondelete="CASCADE")),
        sa.Column("created_at", TSTZ, nullable=False, server_default=NOW),
        schema=S,
    )  # fmt: skip
    op.execute(f"ALTER TABLE {S}.bookmarks ADD CONSTRAINT uq_bookmarks_user_question_folder "
               "UNIQUE NULLS NOT DISTINCT (user_id, question_id, folder_id)")  # fmt: skip
    op.create_index("ix_bookmarks_user_folder_created", "bookmarks",
                    ["user_id", "folder_id", sa.text("created_at DESC")], schema=S)  # fmt: skip
    op.create_table(
        "question_notes",
        sa.Column("user_id", UUID(as_uuid=True), _fk("identity.users.id"), primary_key=True),
        sa.Column("question_id", UUID(as_uuid=True), _fk("qbank.questions.id"), primary_key=True),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("updated_at", TSTZ, nullable=False, server_default=NOW),
        sa.CheckConstraint("char_length(body) <= 4000", name="body"),
        schema=S,
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("question_notes", schema=S)
    op.drop_table("bookmarks", schema=S)
    op.drop_table("bookmark_folders", schema=S)
