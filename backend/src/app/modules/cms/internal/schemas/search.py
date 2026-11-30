"""Admin search and bulk-edit bodies (06 §D.2 ``GET /v1/admin/questions``, ``:bulk``)."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.core.pagination import DEFAULT_LIMIT

Status = Literal["draft", "in_review", "verified", "published", "retired"]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class SearchParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    q: str | None = Field(default=None, max_length=200)
    lang: Literal["bn", "en"] | None = None
    type: str | None = None
    status: Status | None = None
    node_id: uuid.UUID | None = None
    include_descendants: bool = True
    source_board: str | None = None
    source_year: int | None = Field(default=None, ge=1950, le=2100)
    bloom: Literal["knowledge", "comprehension", "application", "higher_ability"] | None = None
    difficulty_min: int | None = Field(default=None, ge=1, le=5)
    difficulty_max: int | None = Field(default=None, ge=1, le=5)
    tags: list[Tag] = Field(default_factory=list, max_length=10)
    rights: Literal["own", "licensed", "public_board", "unknown"] | None = None
    author_id: uuid.UUID | None = None
    has_explanation: bool | None = None
    tenant_id: uuid.UUID | None = None
    cursor: str | None = None
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=100)


Action = Literal["add_tags", "remove_tags", "map_nodes", "unmap_nodes", "set_difficulty", "retire"]


class BulkParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tags: list[Tag] = Field(default_factory=list, max_length=30)
    node_ids: list[uuid.UUID] = Field(default_factory=list, max_length=20)
    primary_node_id: uuid.UUID | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    reason: str | None = Field(default=None, min_length=1, max_length=500)


NEEDS: dict[str, str] = {"add_tags": "tags", "remove_tags": "tags", "map_nodes": "node_ids",
                         "unmap_nodes": "node_ids", "retire": "reason"}  # fmt: skip


class BulkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    action: Action
    params: BulkParams = Field(default_factory=BulkParams)

    @model_validator(mode="after")
    def _needs(self) -> BulkIn:
        need = NEEDS.get(self.action)
        if need is not None and not getattr(self.params, need):
            raise ValueError(f"{self.action} needs params.{need}")
        return self
