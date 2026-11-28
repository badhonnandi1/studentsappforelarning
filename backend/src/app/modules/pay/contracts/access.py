"""PAY access contracts (07 §C.3): scopes, decisions and quotas other modules use.

Access to content is the union of the user's active entitlements: a node is open if it or an
ancestor is free in TAX, or an active entitlement's product grants a scope covering it
(``all`` ⊇ track ⊇ syllabus version ⊇ node by ancestry). Features are granted only by name.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict

SCOPE_TYPES: Final = ("all", "track", "syllabus_version", "node", "exam", "exam_series", "feature")
SOURCES: Final = ("payment", "coupon", "admin", "institution_seat", "trial", "scholarship",
                  "referral", "reward_store", "family_plan")  # fmt: skip
ScopeType = Literal["track", "syllabus_version", "node", "exam", "exam_series", "feature"]
PlanCode = Literal["free", "paid"]


class QuotaFeature(StrEnum):
    """Metered features. B3 consumes ``questions``; AI (B4) and live exams (B5) use the rest."""

    QUESTIONS = "questions"
    AI_MESSAGES = "ai_messages"
    PHOTO_SOLVES = "photo_solves"
    LIVE_EXAMS = "live_exams"


class AccessScope(BaseModel):
    """What is asked for: content by id (``feature`` is None) or a feature by name."""

    model_config = ConfigDict(frozen=True)

    type: ScopeType
    id: uuid.UUID | None = None
    feature: str | None = None


class AccessDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    allowed: bool
    reason: Literal["free", "entitled", "not_entitled"]
    plan_code: PlanCode


class QuotaStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    feature: QuotaFeature
    plan_code: PlanCode
    limit: int | None  # None is unlimited
    used: int
    resets_at: datetime

    @property
    def remaining(self) -> int | None:
        return None if self.limit is None else max(self.limit - self.used, 0)
