"""The fake push provider (local, test): records messages in memory.

Tokens in ``unregistered`` answer like FCM's ``UNREGISTERED``; tokens in ``failing`` raise a
retryable error.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.modules.plan.internal.push.base import PushError, PushMessage, PushResult


@dataclass
class FakePushProvider:
    sent: list[PushMessage] = field(default_factory=list)
    unregistered: set[str] = field(default_factory=set)
    failing: set[str] = field(default_factory=set)
    name: str = "fake"

    async def send(self, message: PushMessage) -> PushResult:
        if message.token in self.unregistered:
            return PushResult("token_invalid")
        if message.token in self.failing:
            raise PushError("fake push failure")
        self.sent.append(message)
        return PushResult("sent", f"fake/{len(self.sent)}")
