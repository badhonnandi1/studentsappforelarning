"""When an answer counts (v2 §5.3, 01 §3.9 ``effective_at`` rules).

The device time is ``last_server_sync + monotonic_since_sync_ms``: the server's own clock at
the last sync plus a monotonic counter, so a wrong or changed wall clock cannot move it. It is
accepted when it is no later than receipt + 2 min and no earlier than receipt minus the window
(6 h at P0). Anything else, or no evidence (a reboot, a web reload), counts at receipt.
``answered_at`` is stored for audit and never used here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from app.modules.prac.contracts.answers import ClientClock
from app.shared.dhaka_date import dhaka_date

FUTURE_SLACK = timedelta(minutes=2)


@dataclass(frozen=True)
class Effective:
    at: datetime
    source: Literal["device", "receipt"]
    late: bool  # evidence present but older than the window (flag ``late_sync``)

    @property
    def dhaka_date(self) -> date:
        return dhaka_date(self.at)


def effective_time(
    received_at: datetime, client: ClientClock | None, window: timedelta
) -> Effective:
    receipt = Effective(received_at, "receipt", late=False)
    if client is None or client.last_server_sync is None or client.monotonic_since_sync_ms is None:
        return receipt
    device = client.last_server_sync + timedelta(milliseconds=client.monotonic_since_sync_ms)
    if device > received_at + FUTURE_SLACK:
        return receipt
    if received_at - device > window:
        return Effective(received_at, "receipt", late=True)
    return Effective(device, "device", late=False)
