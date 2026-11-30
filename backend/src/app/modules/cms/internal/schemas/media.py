"""Body for ``POST /v1/admin/questions/{id}/media`` (06 §C.1 step 10)."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Alt = Annotated[str, StringConstraints(min_length=1, max_length=500)] | None


class MediaIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    upload_key: Annotated[str, StringConstraints(min_length=1, max_length=300)]
    alt_text_bn: Alt = None
    alt_text_en: Alt = None
