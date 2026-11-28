"""Question media DTOs (06 §C.1 step 10): an upload checked and stored, then attached."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict

MediaKind = Literal["image", "svg", "audio"]


class PreparedMedia(BaseModel):
    """A checked file already copied to the content bucket, not yet in the database."""

    model_config = ConfigDict(frozen=True)

    kind: MediaKind
    mime: str
    storage_key: str
    bytes: int
    width: int | None
    height: int | None


class MediaView(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: uuid.UUID
    question_version_id: uuid.UUID
    kind: MediaKind
    mime: str
    storage_key: str
    bytes: int
    width: int | None
    height: int | None
    alt_text_bn: str | None
    alt_text_en: str | None

    @property
    def placeholder(self) -> str:
        """What the body uses: ``![alt](media:{id})``."""
        return f"media:{self.id}"
