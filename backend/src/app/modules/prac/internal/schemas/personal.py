"""Mistakes, bookmarks, folders, notes and student error reports (07 §D.2)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ReportKind = Literal["wrong_key", "typo", "wrong_explanation", "out_of_syllabus", "other"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SubjectRef(BaseModel):
    id: uuid.UUID
    name: str | None


class MistakeOut(BaseModel):
    question_id: uuid.UUID
    subject: SubjectRef
    first_wrong_at: datetime
    last_answer_at: datetime
    consecutive_correct: int


class SubjectCount(BaseModel):
    subject: SubjectRef
    count: int


class MistakesPage(BaseModel):
    items: list[MistakeOut]
    next_cursor: str | None
    counts_by_subject: list[SubjectCount]


class FolderIn(_In):
    name: str = Field(min_length=1, max_length=40)


class FolderPatch(_In):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    sort: int | None = Field(default=None, ge=0, le=32767)

    @model_validator(mode="after")
    def _something(self) -> FolderPatch:
        if not self.model_fields_set:
            raise ValueError("send name or sort")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("name cannot be null")
        if "sort" in self.model_fields_set and self.sort is None:
            raise ValueError("sort cannot be null")
        return self


class FolderOut(BaseModel):
    id: uuid.UUID
    name: str
    sort: int
    created_at: datetime


class FoldersOut(BaseModel):
    items: list[FolderOut]


class BookmarkIn(_In):
    folder_id: uuid.UUID | None = None


class BookmarkOut(BaseModel):
    question_id: uuid.UUID
    folder_id: uuid.UUID | None
    created_at: datetime
    snippet: str | None


class BookmarksPage(BaseModel):
    items: list[BookmarkOut]
    next_cursor: str | None


class NoteIn(_In):
    body: str = Field(min_length=1, max_length=2000)


class NoteOut(BaseModel):
    question_id: uuid.UUID
    body: str
    updated_at: datetime


class ErrorReportIn(_In):
    question_version_id: uuid.UUID
    kind: ReportKind
    text: str | None = Field(default=None, max_length=500)


class ErrorReportOut(BaseModel):
    report_id: uuid.UUID
    status: str
