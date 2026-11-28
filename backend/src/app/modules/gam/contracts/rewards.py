"""What PRAC (and later EXAM) hands GAM, and what GAM returns (07 §C.2 file plan)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

NotebookTransition = Literal["none", "added", "reopened", "cleared", "unchanged"]
Flag = Literal["rapid_guess", "repeat_suppressed"]


@dataclass(frozen=True)
class NearbyAnswer:
    """Another answer by the same user to the same question within the repeat window."""

    answer_id: uuid.UUID
    effective_at: datetime


@dataclass(frozen=True)
class AnswerRewardContext:
    user_id: uuid.UUID
    track_enrolment_id: uuid.UUID
    answer_id: uuid.UUID
    question_id: uuid.UUID
    question_version_id: uuid.UUID
    is_correct: bool | None
    notebook_transition: NotebookTransition
    time_spent_ms: int
    time_estimate_s: int | None
    effective_at: datetime
    effective_dhaka_date: date
    recorded_at: datetime
    context: str
    scoring_source: str
    is_ai_item: bool = False
    nearby: tuple[NearbyAnswer, ...] = field(default=())


@dataclass(frozen=True)
class RewardIntent:
    reason_code: str
    amount: int
    key: str
    source_type: str
    source_id: uuid.UUID | None
    capped: bool = False
    kind: Literal["xp", "freeze"] = "xp"


@dataclass(frozen=True)
class StreakView:
    length: int
    longest: int
    freezes_held: int
    today_counted: bool


@dataclass(frozen=True)
class GoalView:
    dhaka_date: date
    xp: int
    goal_xp: int
    reached: bool


@dataclass(frozen=True)
class RewardOutcome:
    xp_awarded: int
    flags: frozenset[Flag]
    streak: StreakView
    goal: GoalView
    goal_reached: bool  # reached by this answer


@dataclass(frozen=True)
class SessionRewardContext:
    """A completed practice session, as PRAC hands it to GAM (07 §B.4)."""

    user_id: uuid.UUID
    track_enrolment_id: uuid.UUID
    session_id: uuid.UUID
    answers: int  # stored answers in the session
    completed_at: datetime


@dataclass(frozen=True)
class CorrectionRewardContext:
    """An answer that a key correction made correct (07 §C.1 step 11, v2 §5.5)."""

    user_id: uuid.UUID
    track_enrolment_id: uuid.UUID
    answer_id: uuid.UUID
    correction_id: uuid.UUID
    rescored_at: datetime


@dataclass(frozen=True)
class SessionReward:
    xp_awarded: int  # the +10 and a daily goal it reached
    streak: StreakView
    goal: GoalView
