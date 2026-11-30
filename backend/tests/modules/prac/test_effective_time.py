"""Effective time (v2 §5.3, 01 §3.9): device evidence inside the window counts, a wrong wall
clock is ignored, anything else counts at receipt."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.modules.prac.contracts.answers import ClientClock
from app.modules.prac.internal.services.effective_time import effective_time

RECEIVED = datetime(2026, 3, 1, 19, 0, tzinfo=UTC)  # 01:00 on 2 March in Dhaka
SIX_H = timedelta(hours=6)


def clock(minutes_before: float, mono_ms: int = 0) -> ClientClock:
    sync = RECEIVED - timedelta(minutes=minutes_before) - timedelta(milliseconds=mono_ms)
    return ClientClock(last_server_sync=sync, monotonic_since_sync_ms=mono_ms)


@pytest.mark.parametrize(
    ("client", "source", "minutes_before", "late"),
    [
        (None, "receipt", 0, False),  # no evidence (web reload)
        (ClientClock(), "receipt", 0, False),  # empty evidence (a reboot)
        (ClientClock(monotonic_since_sync_ms=5), "receipt", 0, False),
        (clock(30, mono_ms=600_000), "device", 30, False),  # offline half an hour
        (clock(359), "device", 359, False),  # just inside six hours
        (clock(361), "receipt", 0, True),  # outside the window: late sync
        (clock(-1), "device", -1, False),  # ahead within the 2-minute slack
        (clock(-3), "receipt", 0, False),  # too far in the future
    ],
)
def test_effective_time_rules(
    client: ClientClock | None, source: str, minutes_before: float, late: bool
) -> None:
    got = effective_time(RECEIVED, client, SIX_H)
    assert (got.source, got.late) == (source, late)
    assert got.at == RECEIVED - timedelta(minutes=minutes_before)


def test_dhaka_date_follows_the_effective_time() -> None:
    assert effective_time(RECEIVED, None, SIX_H).dhaka_date == date(2026, 3, 2)
    before_midnight = effective_time(RECEIVED, clock(90), SIX_H)
    assert before_midnight.dhaka_date == date(2026, 3, 1)


def test_the_window_is_configurable() -> None:
    assert effective_time(RECEIVED, clock(24 * 60), timedelta(hours=72)).source == "device"
