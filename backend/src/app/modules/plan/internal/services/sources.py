"""The registered enrolment loader (AUTH's) and answer-hours provider (PRAC's)."""

from __future__ import annotations

from app.modules.plan.contracts.sources import AnswerHours, EnrolmentLoader

_enrolments: EnrolmentLoader | None = None
_hours: AnswerHours | None = None


def set_enrolment_loader(loader: EnrolmentLoader | None) -> None:
    global _enrolments
    _enrolments = loader


def set_answer_hours(provider: AnswerHours | None) -> None:
    global _hours
    _hours = provider


def enrolments() -> EnrolmentLoader:
    if _enrolments is None:
        raise RuntimeError("No enrolment loader registered (AUTH startup registers it)")
    return _enrolments


def answer_hours() -> AnswerHours:
    if _hours is None:
        raise RuntimeError("No answer-hours provider registered (PRAC startup registers it)")
    return _hours
