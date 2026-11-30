"""The learner's own rows (01 §3.9): the Mistake Notebook projection, bookmark folders,
bookmarks and personal notes (keyed by question, so they follow corrections)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, tstz, updated_at, uuid_pk


def _fk(target: str) -> ForeignKey:
    return ForeignKey(target, ondelete="RESTRICT")


class MistakeEntry(Base):
    __tablename__ = "mistake_entries"
    __table_args__ = (
        check_in("status", ("open", "cleared")),
        CheckConstraint("consecutive_correct >= 0", name="consecutive_correct"),
        CheckConstraint("(status = 'cleared') = (cleared_at IS NOT NULL)", name="cleared_at"),
        Index("ix_mistake_entries_user_open", "user_id", "subject_node_id",
              text("last_answer_at DESC"), postgresql_where=text("status = 'open'")),
        {"schema": "practice"},
    )  # fmt: skip

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("identity.users.id"),
                                               primary_key=True)  # fmt: skip
    question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("qbank.questions.id"),
                                                   primary_key=True)  # fmt: skip
    subject_node_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), _fk("curriculum.taxonomy_nodes.id"), nullable=False
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="open")
    first_wrong_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_answer_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consecutive_correct: Mapped[int] = mapped_column(SmallInteger, nullable=False,
                                                     server_default="0")  # fmt: skip
    cleared_at: Mapped[datetime | None] = tstz()
    projection_version: Mapped[int] = mapped_column(SmallInteger, nullable=False,
                                                    server_default="1")  # fmt: skip


def _user() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), _fk("identity.users.id"), nullable=False)


class BookmarkFolder(Base):
    __tablename__ = "bookmark_folders"
    __table_args__ = (
        CheckConstraint("char_length(name) BETWEEN 1 AND 60", name="name"),
        UniqueConstraint("user_id", "name", name="uq_bookmark_folders_user_name"),
        {"schema": "practice"},
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = _user()
    name: Mapped[str] = mapped_column(Text, nullable=False)
    sort: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    created_at: Mapped[datetime] = created_at()


class Bookmark(Base):
    __tablename__ = "bookmarks"
    __table_args__ = (
        UniqueConstraint("user_id", "question_id", "folder_id", postgresql_nulls_not_distinct=True,
                         name="uq_bookmarks_user_question_folder"),
        Index("ix_bookmarks_user_folder_created", "user_id", "folder_id", text("created_at DESC")),
        {"schema": "practice"},
    )  # fmt: skip

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = _user()
    question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("qbank.questions.id"),
                                                   nullable=False)  # fmt: skip
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("practice.bookmark_folders.id", ondelete="CASCADE")
    )
    created_at: Mapped[datetime] = created_at()


class QuestionNote(Base):
    __tablename__ = "question_notes"
    __table_args__ = (
        CheckConstraint("char_length(body) <= 4000", name="body"),
        {"schema": "practice"},
    )

    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("identity.users.id"),
                                               primary_key=True)  # fmt: skip
    question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), _fk("qbank.questions.id"),
                                                   primary_key=True)  # fmt: skip
    body: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = updated_at()
