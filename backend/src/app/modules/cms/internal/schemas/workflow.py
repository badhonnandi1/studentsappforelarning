"""Request bodies of the CMS question workflow routes (06 §D.2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Note = Field(default=None, max_length=2000)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DraftIn(_In):
    """Editor autosave. ``payload`` has the version shape but may be incomplete."""

    payload: dict[str, Any]
    base_updated_at: datetime | None = None


class NewVersionIn(_In):
    """Without ``payload``, the caller's editor draft is used; without either, the newest
    published or retired version is copied forward."""

    payload: dict[str, Any] | None = None


class PreviewIn(_In):
    payload: dict[str, Any] | None = None
    question_version_id: uuid.UUID | None = None
    lang: Literal["bn", "en"] = "bn"
    device: Literal["mobile", "desktop"] = "mobile"


class SubmitIn(_In):
    question_version_id: uuid.UUID
    note: str | None = Note


class VerifyIn(_In):
    """``entered_key`` is typed per question type; CQ, short and essay send
    ``{"confirm": true}``."""

    entered_key: dict[str, Any]
    note: str | None = Note


class RetireIn(_In):
    reason: str = Field(min_length=1, max_length=500)


class AssignIn(_In):
    question_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    assignee_id: uuid.UUID
    kind: Literal["review", "verify", "tiebreak"]
