"""Admin catalogue bodies (07 §D.4): products with their grants, and quota policies."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.pay.contracts.access import QuotaFeature

Code = Field(pattern=r"^[a-z0-9][a-z0-9_.-]{1,63}$")


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope_type: Literal["all", "track", "syllabus_version", "node", "exam", "exam_series",
                        "feature"]  # fmt: skip
    scope_id: uuid.UUID | None = None
    feature_code: QuotaFeature | None = None
    quota: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.scope_type == "feature") != (self.feature_code is not None):
            raise ValueError("feature_code is required for, and only for, a feature grant")
        if (self.scope_type in ("all", "feature")) != (self.scope_id is None):
            raise ValueError("scope_id is required except for all and feature grants")
        return self


class _Validity(BaseModel):
    validity_kind: Literal["days", "until_exam"] | None = None
    validity_days: int | None = Field(default=None, ge=1, le=3660)
    until_exam_track_id: uuid.UUID | None = None

    def validity_ok(self) -> bool:
        if self.validity_kind == "days":
            return self.validity_days is not None and self.until_exam_track_id is None
        if self.validity_kind == "until_exam":
            return self.until_exam_track_id is not None and self.validity_days is None
        return True


class ProductIn(_Validity):
    model_config = ConfigDict(extra="forbid")

    code: str = Code
    kind: Literal["plan", "pass", "pack"]
    name_bn: str = Field(min_length=1, max_length=120)
    name_en: str = Field(min_length=1, max_length=120)
    price_poisha: int = Field(ge=0, le=10_000_000)
    validity_kind: Literal["days", "until_exam"]
    grants: list[GrantIn] = Field(min_length=1, max_length=50)
    trial_days: int | None = Field(default=None, ge=1, le=60)
    status: Literal["draft", "active", "archived"] = "draft"
    play_product_id: str | None = Field(default=None, max_length=120)
    apple_product_id: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.validity_ok():
            raise ValueError("days needs validity_days; until_exam needs until_exam_track_id")
        return self


class ProductPatch(_Validity):
    """Any subset. Changing validity needs the kind and its value together."""

    model_config = ConfigDict(extra="forbid")

    name_bn: str | None = Field(default=None, min_length=1, max_length=120)
    name_en: str | None = Field(default=None, min_length=1, max_length=120)
    price_poisha: int | None = Field(default=None, ge=0, le=10_000_000)
    grants: list[GrantIn] | None = Field(default=None, min_length=1, max_length=50)
    trial_days: int | None = Field(default=None, ge=1, le=60)
    status: Literal["draft", "active", "archived"] | None = None
    play_product_id: str | None = Field(default=None, max_length=120)
    apple_product_id: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _check(self) -> Self:
        given = self.model_fields_set & {"validity_kind", "validity_days", "until_exam_track_id"}
        if given and ("validity_kind" not in given or not self.validity_ok()):
            raise ValueError("Give validity_kind with validity_days or until_exam_track_id")
        return self


class QuotaPolicyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_code: Literal["free", "paid"]
    feature: QuotaFeature
    limit_value: int | None = Field(ge=0, le=1_000_000)  # null is unlimited
    period: Literal["dhaka_day", "dhaka_week"]
    effective_from: date


class QuotaPolicyPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit_value: int | None = Field(default=None, ge=0, le=1_000_000)
    period: Literal["dhaka_day", "dhaka_week"] | None = None


class TrialIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: uuid.UUID
