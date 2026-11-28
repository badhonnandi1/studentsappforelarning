"""``user_totals``, ``daily_activity``, ``streak_state``, ``streak_days`` (01 §3.13): derived."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, tstz, updated_at


def _user() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("identity.users.id", ondelete="RESTRICT"),
                         primary_key=True)  # fmt: skip


def _int(default: str = "0") -> Mapped[int]:
    return mapped_column(Integer, nullable=False, server_default=default)


class UserTotals(Base):
    __tablename__ = "user_totals"
    __table_args__ = (
        CheckConstraint("xp_total >= 0 AND level >= 1", name="totals"),
        CheckConstraint("daily_goal_xp > 0 AND (pending_goal_xp IS NULL OR pending_goal_xp > 0)",
                        name="goal"),
        CheckConstraint("(pending_goal_xp IS NULL) = (pending_goal_from IS NULL)",
                        name="pending_goal"),
        {"schema": "rewards"},
    )  # fmt: skip

    user_id: Mapped[uuid.UUID] = _user()
    xp_total: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    level: Mapped[int] = _int("1")
    daily_goal_xp: Mapped[int] = _int("50")
    pending_goal_xp: Mapped[int | None] = mapped_column(Integer)
    pending_goal_from: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = updated_at()


class DailyActivity(Base):
    __tablename__ = "daily_activity"
    __table_args__ = (
        CheckConstraint("xp_from_answers >= 0", name="xp_from_answers"),
        CheckConstraint("answers_count >= 0 AND exams_submitted >= 0 AND xp_total >= 0",
                        name="counts"),
        CheckConstraint("goal_xp > 0", name="goal_xp"),
        {"schema": "rewards"},
    )  # fmt: skip

    user_id: Mapped[uuid.UUID] = _user()
    dhaka_date: Mapped[date] = mapped_column(Date, primary_key=True)
    answers_count: Mapped[int] = _int()
    exams_submitted: Mapped[int] = _int()
    xp_from_answers: Mapped[int] = _int()
    xp_total: Mapped[int] = _int()
    goal_xp: Mapped[int] = mapped_column(Integer, nullable=False)
    goal_reached_at: Mapped[datetime | None] = tstz()
    rule_version: Mapped[int] = mapped_column(Integer, nullable=False)


class StreakState(Base):
    __tablename__ = "streak_state"
    __table_args__ = (
        CheckConstraint("freezes_held BETWEEN 0 AND 2", name="freezes_held"),
        CheckConstraint("current_length >= 0 AND longest >= current_length", name="length"),
        CheckConstraint("(current_length = 0) = (started_on IS NULL)", name="started_on"),
        Index("ix_streak_state_to_settle", "user_id",
              postgresql_where=text("current_length > 0 OR last_counted_date > last_settled_date")),
        {"schema": "rewards"},
    )  # fmt: skip

    user_id: Mapped[uuid.UUID] = _user()
    current_length: Mapped[int] = _int()
    longest: Mapped[int] = _int()
    started_on: Mapped[date | None] = mapped_column(Date)
    last_counted_date: Mapped[date | None] = mapped_column(Date)
    last_settled_date: Mapped[date] = mapped_column(Date, nullable=False)
    freezes_held: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    updated_at: Mapped[datetime] = updated_at()


class StreakDay(Base):
    __tablename__ = "streak_days"
    __table_args__ = (
        check_in("status", ("counted", "frozen", "missed")),
        CheckConstraint("status = 'counted' OR settled_at IS NOT NULL", name="settled"),
        {"schema": "rewards"},
    )

    user_id: Mapped[uuid.UUID] = _user()
    dhaka_date: Mapped[date] = mapped_column(Date, primary_key=True)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    settled_at: Mapped[datetime | None] = tstz()
