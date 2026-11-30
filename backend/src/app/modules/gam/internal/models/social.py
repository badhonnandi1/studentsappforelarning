"""``friend_codes``, ``friend_links``, ``board_flags``, ``leaderboard_snapshots`` (01 §3.13)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, created_at, tstz, updated_at


def _user() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), ForeignKey("identity.users.id", ondelete="RESTRICT"),
                         primary_key=True)  # fmt: skip


class FriendCode(Base):
    __tablename__ = "friend_codes"
    __table_args__ = ({"schema": "rewards"},)

    user_id: Mapped[uuid.UUID] = _user()
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    rotated_at: Mapped[datetime] = created_at()


class FriendLink(Base):
    __tablename__ = "friend_links"
    __table_args__ = (
        CheckConstraint("user_a_id < user_b_id", name="ordered"),
        Index("ix_friend_links_b", "user_b_id"),
        {"schema": "rewards"},
    )

    user_a_id: Mapped[uuid.UUID] = _user()
    user_b_id: Mapped[uuid.UUID] = _user()
    created_at: Mapped[datetime] = created_at()
    removed_at: Mapped[datetime | None] = tstz()


class BoardFlag(Base):
    __tablename__ = "board_flags"
    __table_args__ = (
        CheckConstraint("flag_count >= 0", name="flag_count"),
        Index("ix_board_flags_hidden", "user_id", postgresql_where=text("hidden_from_boards")),
        {"schema": "rewards"},
    )

    user_id: Mapped[uuid.UUID] = _user()
    flag_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    hidden_from_boards: Mapped[bool] = mapped_column(Boolean, nullable=False,
                                                     server_default="false")  # fmt: skip
    reason: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    reviewed_at: Mapped[datetime | None] = tstz()
    last_flag_at: Mapped[datetime | None] = tstz()
    recent: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False,
                                                   server_default=text("'{}'::jsonb"))  # fmt: skip
    updated_at: Mapped[datetime] = updated_at()


class LeaderboardSnapshot(Base):
    __tablename__ = "leaderboard_snapshots"
    __table_args__ = ({"schema": "rewards"},)

    board_key: Mapped[str] = mapped_column(Text, primary_key=True)
    period_key: Mapped[str] = mapped_column(Text, primary_key=True)
    closed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    entries: Mapped[list[Any]] = mapped_column(JSONB, nullable=False)
