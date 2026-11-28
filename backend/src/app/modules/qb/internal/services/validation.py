"""Cross-field checks on a version payload (06 §C.4), reported all at once with field paths.

Errors block a write. Warnings are allowed in a draft and become errors on submit
(``for_submit=True``): today that is a rubric whose points do not add up to its part's marks.
Problems use the request-validation shape, ``{"loc": [...], "msg": ...}``.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.core.errors import ValidationAppError
from app.modules.qb.contracts.authoring import ContentIn, SubpartIn, VersionIn
from app.modules.qb.contracts.question_types import (
    OPTION_TYPES,
    MatchingKey,
    McqKey,
    parse_key,
)

Loc = tuple[str | int, ...]
V: Loc = ("version",)
MIN_OPTIONS, MAX_OPTIONS = 2, 6
CQ_PARTS = (1, 6)


@dataclass
class Report:
    errors: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)

    def error(self, loc: Loc, msg: str) -> None:
        self.errors.append({"loc": list(loc), "msg": msg})

    def warn(self, loc: Loc, msg: str) -> None:
        self.warnings.append({"loc": list(loc), "msg": msg})

    def raise_if_errors(self) -> None:
        if self.errors:
            raise ValidationAppError("The question is not valid", details={"fields": self.errors})


def check(
    qtype: str, version: VersionIn, *, for_submit: bool = False, bilingual: bool = False
) -> Report:
    report = Report()
    key = _key(report, qtype, version.answer_key)
    for lang, content in version.content.items():
        _options(report, qtype, key, content, (*V, "content", lang, "options"))
    _same_labels(report, version)
    _subparts(report, qtype, version, for_submit)
    if bilingual and set(version.content) != {"bn", "en"}:
        report.error((*V, "content"), "This track needs both Bangla and English")
    return report


def _key(report: Report, qtype: str, data: dict[str, Any]) -> object | None:
    try:
        return parse_key(qtype, data)
    except ValidationError as exc:
        for err in exc.errors():
            loc = err["loc"][1:] if err["loc"][:1] == (qtype,) else err["loc"]  # union tag
            report.error((*V, "answer_key", *loc), err["msg"])
    except ValueError as exc:
        report.error((*V, "answer_key"), str(exc))
    return None


def _options(report: Report, qtype: str, key: object, content: ContentIn, loc: Loc) -> None:
    options = content.options or []
    if qtype not in OPTION_TYPES and qtype != "matching":
        if options:
            report.error(loc, f"{qtype} questions have no options")
        return
    labels = [o.label for o in options]
    for label, count in Counter(labels).items():
        if count > 1:
            report.error(loc, f"Option label {label!r} is repeated")
    if qtype == "matching":
        _matching(report, key, content, loc)
        return
    if any(o.column is not None for o in options):
        report.error(loc, "Only matching options have a column")
    if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
        report.error(loc, f"Give {MIN_OPTIONS} to {MAX_OPTIONS} options")
    if isinstance(key, McqKey) and not set(key.correct) <= set(labels):
        report.error((*V, "answer_key", "correct"), "The correct label is not an option")


def _matching(report: Report, key: object, content: ContentIn, loc: Loc) -> None:
    options = content.options or []
    left = {o.label for o in options if o.column == "left"}
    right = {o.label for o in options if o.column == "right"}
    if len(left) + len(right) != len(options):
        report.error(loc, "Every matching option needs column left or right")
    if len(left) < MIN_OPTIONS or len(left) != len(right):
        report.error(loc, "Give at least 2 left items and as many right items")
    if isinstance(key, MatchingKey) and (
        set(key.pairs) != left or set(key.pairs.values()) != right
    ):
        report.error((*V, "answer_key", "pairs"), "Pairs must match every left to one right")


def _same_labels(report: Report, version: VersionIn) -> None:
    sets = {
        lang: sorted((o.label, o.column or "") for o in c.options or [])
        for lang, c in version.content.items()
    }
    if len({tuple(s) for s in sets.values()}) > 1:
        report.error((*V, "content"), "Bangla and English must have the same option labels")


def _subparts(report: Report, qtype: str, version: VersionIn, for_submit: bool) -> None:
    parts, loc = version.subparts, (*V, "subparts")
    if qtype not in {"cq", "short", "essay"}:
        if parts:
            report.error(loc, f"{qtype} questions have no subparts")
        return
    low, high = CQ_PARTS if qtype == "cq" else (1, 1)
    if not low <= len(parts) <= high:
        report.error(loc, f"{qtype} needs {low} to {high} parts" if low != high
                     else f"{qtype} needs exactly one part (model answer and rubric)")  # fmt: skip
    if len({p.ordinal for p in parts}) != len(parts):
        report.error(loc, "Part ordinals must be unique")
    if parts and sum(p.marks for p in parts) != version.marks:
        report.error((*V, "marks"), "The parts' marks must add up to the question's marks")
    for i, part in enumerate(parts):
        _rubric(report, part, (*loc, i, "rubric"), for_submit)


def _rubric(report: Report, part: SubpartIn, loc: Loc, for_submit: bool) -> None:
    if len({p.ordinal for p in part.rubric}) != len(part.rubric):
        report.error(loc, "Rubric ordinals must be unique")
    if sum(p.marks for p in part.rubric) != part.marks:
        msg = "The rubric points must add up to the part's marks"
        (report.error if for_submit else report.warn)(loc, msg)
