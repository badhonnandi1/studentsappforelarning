"""``GET /v1/leaderboards`` (07 §D.3). Rows name a learner only by first name and the
self-reported institution (NFR-07)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class BoardRow(BaseModel):
    rank: int
    first_name: str | None
    institution_name: str | None
    xp: int
    is_self: bool


class BoardMeta(BaseModel):
    period: Literal["weekly", "monthly", "all_time"]
    period_key: str
    audience: Literal["national", "district", "institution", "friends"]
    label: Literal["self_reported"] | None = None
    closes_at: datetime | None = None


class BoardMe(BaseModel):
    rank: int | None
    xp: int
    neighbours: list[BoardRow]
    visible: bool


class LeaderboardOut(BaseModel):
    board: BoardMeta
    top: list[BoardRow]
    me: BoardMe
