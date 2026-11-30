"""Board keys and periods (07 §C.3 ``boards/keys.py``, §C.6.5; 01 §3.17).

- A board is ``lb:{period}:{period_key}:{track}:{audience}:{audience_id}``; ``track`` is
  ``{track_id}.{exam_year}`` (GAM-03 boards are per track and exam year).
- An XP row counts toward the period holding its ``recorded_at`` (C12).
- The week starts Saturday 00:00 Dhaka. Its key is the ISO week of the Monday after that
  Saturday (``2026-W49`` for 28 Nov–4 Dec 2026), so the 01 ``YYYY-Www`` form holds.
  A month is ``YYYY-MM``; all time is ``all``.
- Weekly keys live 35 days after the period closes, monthly 400 days; all time has no TTL.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Literal

from app.core.errors import ValidationAppError
from app.shared.dhaka_date import DHAKA, dhaka_date

PeriodName = Literal["weekly", "monthly", "all_time"]
Audience = Literal["national", "district", "institution", "friends"]
PERIODS: tuple[PeriodName, ...] = ("weekly", "monthly", "all_time")
SATURDAY = 5
KEEP = {"weekly": timedelta(days=35), "monthly": timedelta(days=400)}
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Period:
    name: PeriodName
    key: str
    starts: datetime | None  # None for all time
    ends: datetime | None

    def expire_at(self) -> int | None:
        keep = KEEP.get(self.name)
        return None if keep is None or self.ends is None else int((self.ends + keep).timestamp())


def _midnight(day: date) -> datetime:
    return datetime.combine(day, time(0), DHAKA)


def _week(start: date) -> Period:
    iso = (start + timedelta(days=2)).isocalendar()
    return Period("weekly", f"{iso.year}-W{iso.week:02d}", _midnight(start),
                  _midnight(start + timedelta(days=7)))  # fmt: skip


def _month(first: date) -> Period:
    following = date(first.year + first.month // 12, first.month % 12 + 1, 1)
    return Period("monthly", f"{first:%Y-%m}", _midnight(first), _midnight(following))


def period_of(name: PeriodName, at: datetime) -> Period:
    day = dhaka_date(at)
    if name == "weekly":
        return _week(day - timedelta(days=(day.weekday() - SATURDAY) % 7))
    if name == "monthly":
        return _month(day.replace(day=1))
    return Period("all_time", "all", None, None)


def parse_period(name: PeriodName, key: str) -> Period:
    """A ``period_key`` from a request; a malformed one is 422 ``invalid_period_key``."""
    try:
        if name == "weekly":
            monday = datetime.strptime(f"{key}-1", "%G-W%V-%u").date()
            return _week(monday - timedelta(days=2))
        if name == "monthly":
            return _month(datetime.strptime(key, "%Y-%m").date())
    except ValueError:
        pass
    else:
        if key == "all":
            return period_of("all_time", datetime.now(DHAKA))
    raise ValidationAppError("Unknown period key", code="invalid_period_key")


def track_part(track_id: uuid.UUID, exam_year: int) -> str:
    return f"{track_id}.{exam_year}"


def board_name(period: Period, track: str, audience: str, audience_id: str) -> str:
    """The snapshot ``board_key`` (01: ``weekly:{track}:district:{id}``), period key apart."""
    return f"{period.name}:{track}:{audience}:{audience_id}"


def board_key(period: Period, track: str, audience: str, audience_id: str) -> str:
    return f"lb:{period.name}:{period.key}:{track}:{audience}:{audience_id}"


def marker_key(board: str) -> str:
    return f"lb:marker:{board.removeprefix('lb:')}"


def micros(at: datetime) -> int:
    return (at - EPOCH) // timedelta(microseconds=1)


def position(recorded_at: datetime, transaction_id: uuid.UUID) -> str:
    """A fixed-width, order-preserving ledger position ``(recorded_at, id)`` for the marker."""
    return f"{micros(recorded_at):017d}:{transaction_id.hex}"


def audiences(district_id: int | None, institution_id: uuid.UUID | None) -> list[tuple[str, str]]:
    """The stored audiences a profile places a learner in; friends are computed at read."""
    out = [("national", "all")]
    if district_id is not None:
        out.append(("district", str(district_id)))
    if institution_id is not None:
        out.append(("institution", str(institution_id)))
    return out
