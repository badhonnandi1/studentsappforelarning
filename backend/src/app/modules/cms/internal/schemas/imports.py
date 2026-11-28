"""Bodies for ``/v1/admin/imports`` and ``/v1/admin/nodes:import`` (06 §D.1, §D.2)."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Key = Annotated[str, StringConstraints(min_length=1, max_length=300)]
Header = Annotated[str, StringConstraints(min_length=1, max_length=100)]
Column = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]{1,40}$")]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MappingProfile(_In):
    """File header → canonical field (see ``qb/internal/importers/base.py``)."""

    columns: dict[Header, Column] = Field(default_factory=dict, max_length=200)
    sheet: Header | None = None


class ImportIn(_In):
    kind: Literal["xlsx", "csv", "docx", "json"]
    upload_key: Key
    source_rights: Literal["own", "licensed", "public_board", "unknown"]
    rights_note: Annotated[str, StringConstraints(max_length=500)] | None = None
    mapping_profile: MappingProfile = Field(default_factory=MappingProfile)
    default_node_id: uuid.UUID | None = None


class TreeImportIn(_In):
    syllabus_version_id: uuid.UUID
    upload_key: Key
