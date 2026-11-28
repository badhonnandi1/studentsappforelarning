"""The learner's own rows: the Mistake Notebook projection (01 §3.9). Bookmarks and notes join
this file in step 10."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, tstz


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
