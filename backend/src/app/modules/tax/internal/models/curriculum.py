"""``curriculum.boards``, ``tracks``, ``track_levels``, ``syllabus_versions`` and
``track_exam_dates`` (01 §4.6; ``b02_01``, ``b02_02``)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
    false,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db_base import Base, check_in, tstz, updated_at, uuid_pk

S = {"schema": "curriculum"}
TRACK_KINDS = ("academic", "admission", "job", "madrasah", "technical")
BOARD_KINDS = ("general", "madrasah", "technical")
VERSION_STATUSES = ("draft", "active", "retired")


def _track_fk(*, primary_key: bool = False) -> Mapped[uuid.UUID]:
    fk = ForeignKey("curriculum.tracks.id")
    return mapped_column(UUID(as_uuid=True), fk, nullable=False, primary_key=primary_key)


class Board(Base):
    __tablename__ = "boards"
    __table_args__ = (check_in("kind", BOARD_KINDS), S)

    code: Mapped[str] = mapped_column(Text, primary_key=True)
    name_bn: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (
        check_in("kind", TRACK_KINDS),
        CheckConstraint("code ~ '^[a-z0-9][a-z0-9-]{2,39}$'", name="code"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    name_bn: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)
    sort: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    icon: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())
    bilingual_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=false()
    )


class TrackLevel(Base):
    __tablename__ = "track_levels"
    __table_args__ = (
        CheckConstraint("depth BETWEEN 1 AND 10", name="depth"),
        UniqueConstraint("track_id", "level_code"),
        S,
    )

    track_id: Mapped[uuid.UUID] = _track_fk(primary_key=True)
    depth: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    level_code: Mapped[str] = mapped_column(Text, nullable=False)
    name_bn: Mapped[str] = mapped_column(Text, nullable=False)
    name_en: Mapped[str] = mapped_column(Text, nullable=False)


class SyllabusVersion(Base):
    __tablename__ = "syllabus_versions"
    __table_args__ = (
        CheckConstraint("year BETWEEN 2020 AND 2045", name="year"),
        check_in("status", VERSION_STATUSES),
        UniqueConstraint("track_id", "year"),
        S,
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    track_id: Mapped[uuid.UUID] = _track_fk()
    year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'draft'"))
    copied_from_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("curriculum.syllabus_versions.id")
    )
    published_at: Mapped[datetime | None] = tstz()
    updated_at: Mapped[datetime] = updated_at()


class TrackExamDate(Base):
    __tablename__ = "track_exam_dates"
    __table_args__ = (UniqueConstraint("track_id", "exam_year"), S)

    id: Mapped[uuid.UUID] = uuid_pk()
    track_id: Mapped[uuid.UUID] = _track_fk()
    exam_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=false())
    updated_at: Mapped[datetime] = updated_at()
