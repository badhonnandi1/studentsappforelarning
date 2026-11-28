"""``attempt_answers`` (HASH, 64 partitions, no outgoing FKs) and ``score_adjustments`` (01 §3.9).

An answer is immutable once ``is_correct`` is set; a key correction is an adjustment row.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, created_at, uuid_pk

CONTEXTS = ("practice_learn", "practice_test", "written_self", "exam_live", "exam_practice",
            "exam_reattempt", "duel")  # fmt: skip
RAPID_GUESS, LATE_SYNC, RETIRED_VERSION, AI_ITEM, SELF_MARKED, REPEAT_SUPPRESSED = (
    1, 2, 4, 8, 16, 32)  # fmt: skip


class AttemptAnswer(Base):
    __tablename__ = "attempt_answers"
    __table_args__ = (
        CheckConstraint("num_nonnulls(session_id, exam_attempt_id) <= 1", name="one_parent"),
        check_in("context", CONTEXTS),
        check_in("lang", ("bn", "en")),
        CheckConstraint("time_spent_ms BETWEEN 0 AND 86400000", name="time_spent_ms"),
        check_in("effective_source", ("device", "receipt")),
        check_in("scoring_source", ("auto", "self", "teacher", "ai_estimate")),
        CheckConstraint("flags >= 0", name="flags"),
        Index("ix_attempt_answers_user_question_eff", "user_id", "question_id",
              text("effective_at DESC")),
        Index("ix_attempt_answers_qv", "question_version_id"),
        Index("ix_attempt_answers_user_session", "user_id", "session_id",
              postgresql_where=text("session_id IS NOT NULL")),
        Index("ix_attempt_answers_exam_attempt", "exam_attempt_id",
              postgresql_where=text("exam_attempt_id IS NOT NULL")),
        Index("ix_attempt_answers_user_day", "user_id", "effective_dhaka_date"),
        Index("ix_attempt_answers_received_brin", "received_at", postgresql_using="brin"),
        {"schema": "practice", "postgresql_partition_by": "HASH (user_id)"},
    )  # fmt: skip

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    track_enrolment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    exam_attempt_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    context: Mapped[str] = mapped_column(Text, nullable=False)
    question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    question_version_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    lang: Mapped[str] = mapped_column(Text, nullable=False)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    is_correct: Mapped[bool | None] = mapped_column(Boolean)
    marks_awarded: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False,
                                                   server_default="0")  # fmt: skip
    time_spent_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False,
                                                  server_default=func.now())  # fmt: skip
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    effective_dhaka_date: Mapped[date] = mapped_column(Date, nullable=False)
    effective_source: Mapped[str] = mapped_column(Text, nullable=False)
    clock_evidence: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    scoring_source: Mapped[str] = mapped_column(Text, nullable=False, server_default="auto")
    flags: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")


class ScoreAdjustment(Base):
    __tablename__ = "score_adjustments"
    __table_args__ = (
        UniqueConstraint("user_id", "answer_id", "correction_id",
                         name="uq_score_adjustments_user_answer_correction"),
        Index("ix_score_adjustments_user_answer_created", "user_id", "answer_id",
              text("created_at DESC")),
        Index("ix_score_adjustments_correction_id", "correction_id"),
        {"schema": "practice"},
    )  # fmt: skip

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("identity.users.id", ondelete="RESTRICT"), nullable=False
    )
    answer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    correction_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    old_is_correct: Mapped[bool | None] = mapped_column(Boolean)
    new_is_correct: Mapped[bool | None] = mapped_column(Boolean)
    old_marks: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    new_marks: Mapped[Decimal] = mapped_column(Numeric(7, 2), nullable=False)
    created_at: Mapped[datetime] = created_at()
