"""Friends (07 §D.3): the list, the code and the add."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field


class FriendOut(BaseModel):
    user_id: uuid.UUID
    first_name: str | None
    institution_name: str | None
    since: datetime


class FriendsOut(BaseModel):
    items: list[FriendOut]


class FriendCodeOut(BaseModel):
    code: str
    qr_payload: str
    rotated_at: datetime


class AddFriendIn(BaseModel):
    code: str = Field(min_length=1, max_length=16)
