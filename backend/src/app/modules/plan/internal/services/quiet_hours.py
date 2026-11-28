"""Quiet hours (PLAN-02; v2 §7.4): when a push may go out.

- Critical notices go at once.
- Minors: non-critical pushes between 22:00 and 07:00 Dhaka wait until 07:00. They cannot
  turn this hold off; their own quiet hours apply as well.
- Everyone: the quiet hours in their preferences (22:00–07:00 by default). Equal start and
  end mean no quiet hours.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from app.shared.dhaka_date import DHAKA

Window = tuple[time, time]
MINOR_HOLD: Window = (time(22, 0), time(7, 0))


def inside(at: time, window: Window) -> bool:
    start, end = window
    if start == end:
        return False
    return start <= at < end if start < end else at >= start or at < end


def _end_after(at: datetime, end: time) -> datetime:
    candidate = datetime.combine(at.date(), end, DHAKA)
    return candidate if candidate > at else candidate + timedelta(days=1)


def release_at(
    now: datetime, *, quiet: Window | None, minor: bool, critical: bool
) -> datetime | None:
    """None to send now; otherwise the moment the last applicable window ends."""
    if critical:
        return None
    windows = [w for w in (quiet, MINOR_HOLD if minor else None) if w is not None]
    at, moved = now.astimezone(DHAKA), False
    for _ in range(len(windows) + 1):  # windows can chain (21:00–23:00 then 22:00–07:00)
        hit = next((w for w in windows if inside(at.time(), w)), None)
        if hit is None:
            break
        at, moved = _end_after(at, hit[1]), True
    return at if moved else None
