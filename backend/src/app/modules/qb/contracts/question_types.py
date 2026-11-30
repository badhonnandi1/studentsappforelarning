"""Question types, typed answer keys and student responses (QB-01, 01a, 01b; 06 §C.4).

``answer_key`` is stored as JSON carrying its ``type``, and every write validates it through
``parse_key``. Responses follow the B3 wire shapes (07 §D: ``{selected}``, ``{value}``,
``{text}``, ``{pairs}``, ``{bool}``, ``{blanks}``), which carry no type: ``parse_response``
picks the model from the question's type. Rules that need the content (each label is an
option, matching covers every left and right item) are checked by the authoring validation.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Final, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    TypeAdapter,
    model_validator,
)

from app.shared.bangla_text import normalise

QuestionType = Literal[
    "mcq_single", "mcq_multi_statement", "mcq_stimulus", "cq", "short", "essay", "fill_in",
    "true_false", "matching", "numeric",
]  # fmt: skip
QUESTION_TYPES: Final = frozenset(get_args(QuestionType))
OPTION_TYPES: Final = frozenset({"mcq_single", "mcq_multi_statement", "mcq_stimulus"})
WRITTEN_TYPES: Final = frozenset({"cq", "short", "essay"})  # no auto key; rubric scored
AUTO_SCORED: Final = QUESTION_TYPES - WRITTEN_TYPES

# Option and matching labels: "ka", "kha", "a", "1", "ক", "i" … (lower case, no spaces).
Label = Annotated[str, StringConstraints(pattern=r"^[a-z0-9ঀ-৿]{1,8}$")]
Accepted = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Number = Annotated[Decimal, Field(allow_inf_nan=False, max_digits=20, decimal_places=10)]
Tolerance = Annotated[Decimal, Field(ge=0, allow_inf_nan=False, max_digits=20, decimal_places=10)]
TEXT_MAX = 5000


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class McqKey(_Model):
    """One correct option. For multi-statement questions the options are the combinations
    ("i and ii", "i and iii", …), so the key is still one label. Stored as a one-item list,
    matching the ``{selected: [label]}`` response."""

    type: Literal["mcq_single", "mcq_multi_statement", "mcq_stimulus"]
    correct: list[Label] = Field(min_length=1, max_length=1)


class TrueFalseKey(_Model):
    type: Literal["true_false"]
    correct: StrictBool


class FillInKey(_Model):
    """Per blank, 1–5 accepted answers; they must differ after normalisation."""

    type: Literal["fill_in"]
    blanks: list[list[Accepted]] = Field(min_length=1, max_length=10)

    @model_validator(mode="after")
    def _accepted(self) -> FillInKey:
        for i, accepted in enumerate(self.blanks, start=1):
            if not 1 <= len(accepted) <= 5:
                raise ValueError(f"blank {i} needs 1 to 5 accepted answers")
            if len({normalise(a) for a in accepted}) != len(accepted):
                raise ValueError(f"blank {i} repeats an accepted answer")
        return self


class MatchingKey(_Model):
    """Left label → right label, one-to-one (a bijection between the two sets)."""

    type: Literal["matching"]
    pairs: dict[Label, Label] = Field(min_length=2, max_length=10)

    @model_validator(mode="after")
    def _bijection(self) -> MatchingKey:
        if len(set(self.pairs.values())) != len(self.pairs):
            raise ValueError("each right item may be matched only once")
        return self


class NumericKey(_Model):
    """Exactly one of ``tolerance_abs`` and ``tolerance_rel`` (a fraction of ``value``)."""

    type: Literal["numeric"]
    value: Number
    tolerance_abs: Tolerance | None = None
    tolerance_rel: Annotated[Tolerance, Field(le=1)] | None = None

    @model_validator(mode="after")
    def _one_tolerance(self) -> NumericKey:
        if (self.tolerance_abs is None) == (self.tolerance_rel is None):
            raise ValueError("give exactly one of tolerance_abs and tolerance_rel")
        if self.tolerance_rel is not None and self.value == 0:
            raise ValueError("a relative tolerance needs a non-zero value")
        return self

    def accepts(self, given: Decimal) -> bool:
        """Inclusive at the boundary; exact decimal arithmetic, so 0.3 ± 0.1 accepts 0.4."""
        if self.tolerance_abs is not None:
            return abs(given - self.value) <= self.tolerance_abs
        return abs(given - self.value) <= (self.tolerance_rel or 0) * abs(self.value)


class WrittenKey(_Model):
    """CQ, short and essay: model answers and rubrics live in ``cq_subparts`` and
    ``rubric_points``. The key only records the type, and verification is a confirmation."""

    type: Literal["cq", "short", "essay"]


Key = McqKey | TrueFalseKey | FillInKey | MatchingKey | NumericKey | WrittenKey
AnswerKey = Annotated[Key, Field(discriminator="type")]
_KEY: Final[TypeAdapter[Key]] = TypeAdapter(AnswerKey)


class SelectedResponse(_Model):
    """An empty list is a skip. The MCQ types are single-answer."""

    selected: list[Label] = Field(max_length=1)


class ValueResponse(_Model):
    value: Number | None = None


class TextResponse(_Model):
    text: Annotated[str, StringConstraints(max_length=TEXT_MAX)] = ""


class PairsResponse(_Model):
    pairs: dict[Label, Label] = Field(default_factory=dict, max_length=10)


class BoolResponse(_Model):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    answer: StrictBool | None = Field(default=None, alias="bool")


class BlanksResponse(_Model):
    blanks: list[Annotated[str, StringConstraints(max_length=200)]] = Field(max_length=10)


Response = (
    SelectedResponse | ValueResponse | TextResponse | PairsResponse | BoolResponse | BlanksResponse
)
RESPONSE_MODELS: Final[dict[str, type[BaseModel]]] = {
    **dict.fromkeys(OPTION_TYPES, SelectedResponse),
    **dict.fromkeys(WRITTEN_TYPES, TextResponse),
    "fill_in": BlanksResponse,
    "true_false": BoolResponse,
    "matching": PairsResponse,
    "numeric": ValueResponse,
}


def parse_key(
    question_type: str, data: Any
) -> McqKey | TrueFalseKey | FillInKey | MatchingKey | NumericKey | WrittenKey:
    """Validate stored or submitted key JSON; its ``type`` must be the question's type."""
    if question_type not in QUESTION_TYPES:
        raise ValueError(f"unknown question type {question_type!r}")
    raw = {"type": question_type, **data} if isinstance(data, dict) and "type" not in data else data
    key = _KEY.validate_python(raw)
    if key.type != question_type:
        raise ValueError(f"the key is for {key.type}, the question is {question_type}")
    return key


def parse_response(question_type: str, data: Any) -> Response:
    """Raises ``pydantic.ValidationError`` (or ``ValueError`` for an unknown type)."""
    model = RESPONSE_MODELS.get(question_type)
    if model is None:
        raise ValueError(f"unknown question type {question_type!r}")
    return model.model_validate(data)  # type: ignore[return-value]
