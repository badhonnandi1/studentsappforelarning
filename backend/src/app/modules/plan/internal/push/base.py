"""The ``PushProvider`` port. Adapters never log a token, a title or a body."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol


@dataclass(frozen=True)
class PushMessage:
    token: str
    title: str
    body: str
    data: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PushResult:
    status: Literal["sent", "token_invalid"]
    provider_ref: str | None = None


class PushError(Exception):
    """A send that may succeed later (timeouts, 429, 5xx). The message carries no token."""


class PushRejectedError(Exception):
    """The provider refused this message for good (other 4xx)."""


class PushProvider(Protocol):
    name: str

    async def send(self, message: PushMessage) -> PushResult: ...
