"""Rewards requests and responses (07 §D.1)."""

from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class TodayOut(BaseModel):
    dhaka_date: date
    xp: int
    goal_xp: int
    goal_reached: bool
    answers: int
    capped: bool


class StreakOut(BaseModel):
    length: int
    longest: int
    freezes_held: int
    today_counted: bool
    at_risk: bool


class PendingGoalOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    xp: int
    from_: date = Field(alias="from")


class SummaryOut(BaseModel):
    xp_total: int
    level: int
    xp_into_level: int
    xp_for_next_level: int
    today: TodayOut
    streak: StreakOut
    pending_goal: PendingGoalOut | None = None


class DailyGoalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal_xp: int  # one of the rule set's options; checked by the service


class DailyGoalOut(BaseModel):
    goal_xp_pending: int | None
    effective_from: date | None


class HistoryItemOut(BaseModel):
    id: uuid.UUID
    kind: str
    amount: int
    reason_code: str
    effective_dhaka_date: date
    recorded_at: datetime


class HistoryOut(BaseModel):
    items: list[HistoryItemOut]
    next_cursor: str | None = None
