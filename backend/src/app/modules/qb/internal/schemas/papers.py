"""Admin bodies for papers and concept notes (06 §D.2)."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Body = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100_000)]
PaperKind = Literal["board", "admission", "job", "school", "model_test"]
NoteKind = Literal["concept", "cheat_sheet", "formula_sheet"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ItemIn(In):
    position: int = Field(ge=1, le=1_000)
    question_version_id: uuid.UUID
    section_label: Short | None = None


def _unique_positions(items: list[ItemIn] | None) -> None:
    if items is not None and len({i.position for i in items}) != len(items):
        raise ValueError("item positions must be unique")


class PaperIn(In):
    kind: PaperKind
    board_code: Annotated[str, StringConstraints(max_length=32)] | None = None
    year: int = Field(ge=1950, le=2100)
    unit: Short | None = None
    exam_name: Title | None = None
    title_bn: Title
    title_en: Title
    total_marks: Decimal = Field(gt=0, max_digits=7, decimal_places=2)
    duration_min: int = Field(ge=1, le=600)
    track_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    items: list[ItemIn] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def _positions(self) -> PaperIn:
        _unique_positions(self.items)
        return self


class PaperPatch(In):
    """Metadata at any time; ``items`` and ``track_ids`` only while the paper is a draft."""

    unit: Short | None = None
    exam_name: Title | None = None
    title_bn: Title | None = None
    title_en: Title | None = None
    total_marks: Decimal | None = Field(default=None, gt=0, max_digits=7, decimal_places=2)
    duration_min: int | None = Field(default=None, ge=1, le=600)
    status: Literal["draft", "published", "retired"] | None = None
    track_ids: list[uuid.UUID] | None = Field(default=None, max_length=20)
    items: list[ItemIn] | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _positions(self) -> PaperPatch:
        _unique_positions(self.items)
        return self


class NoteIn(In):
    node_id: uuid.UUID
    kind: NoteKind = "concept"
    title_bn: Title
    title_en: Title | None = None
    body: Body


class NotePatch(In):
    node_id: uuid.UUID | None = None
    title_bn: Title | None = None
    title_en: Title | None = None
    body: Body | None = None
    status: Literal["draft", "in_review", "published", "retired"] | None = None
