"""The Mistake Notebook rule (PRAC-05, v2 §1.2, 01 §3.9), recomputed from answers, never counted.

An entry is open when the user has a wrong (or skipped) answer and the two most recent answers
are not both correct; two correct in a row clear it, and a later wrong one reopens it. Answers
are read in ``effective_at`` order with their latest adjustment, so replays, late syncs and key
corrections all land on the same state. A question never answered wrongly gets no row.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, Literal, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.prac.internal.repositories import attempts, mistakes
from app.modules.prac.internal.repositories.attempts import Scored

Transition = Literal["none", "added", "reopened", "cleared", "unchanged"]
PROJECTION_VERSION = 1
CLEAR_AFTER = 2


def _state(answers: list[Scored]) -> tuple[str, int, datetime | None, datetime | None]:
    """``(status, consecutive_correct, first_wrong_at, cleared_at)``; status ``none`` when there
    is no wrong answer at all."""
    wrong = [i for i, a in enumerate(answers) if a.correct is not True]
    tail = 0
    for a in reversed(answers):
        if a.correct is not True:
            break
        tail += 1
    if not wrong:
        return "none", tail, None, None
    first_wrong = answers[wrong[0]].effective_at
    if tail >= CLEAR_AFTER:
        return "cleared", tail, first_wrong, answers[wrong[-1] + CLEAR_AFTER].effective_at
    return "open", tail, first_wrong, None


class Prior(Protocol):
    """The entry before this answer: a stored row, or the rebuild's in-memory entry."""

    @property
    def status(self) -> str: ...

    @property
    def first_wrong_at(self) -> datetime | None: ...


def expected(row: Prior | None, answers: list[Scored]) -> dict[str, Any] | None:
    """The entry's fields from its answers (``subject_node_id`` aside), or ``None`` when no row
    is written. The prior entry only supplies the history kept when every wrong answer was
    later corrected to right."""
    status, tail, first_wrong, cleared_at = _state(answers)
    if status == "none":
        if row is None or not answers:
            return None
        status, first_wrong, cleared_at = "cleared", row.first_wrong_at, answers[-1].effective_at
    return {"status": status, "first_wrong_at": first_wrong,
            "last_answer_at": answers[-1].effective_at, "consecutive_correct": tail,
            "cleared_at": cleared_at}  # fmt: skip


async def recompute_entry(
    session: AsyncSession,
    user_id: uuid.UUID,
    question_id: uuid.UUID,
    subject_of: Callable[[], Awaitable[uuid.UUID]],
) -> Transition:
    """Inside the answer (or rescoring) transaction. ``subject_of`` is only awaited when a new
    row is written."""
    await mistakes.lock_pair(session, user_id, question_id)
    row = await mistakes.get(session, user_id, question_id)
    values = expected(row, await attempts.scored_for_question(session, user_id, question_id))
    transition = transition_of(row, values)
    if values is None:
        return transition
    await mistakes.upsert(session, {
        "user_id": user_id, "question_id": question_id,
        "subject_node_id": row.subject_node_id if row is not None else await subject_of(),
        **values, "projection_version": PROJECTION_VERSION,
    })  # fmt: skip
    return transition


def transition_of(row: Prior | None, values: dict[str, Any] | None) -> Transition:
    """What the answer did to the entry: ``values`` are its fields after it (``expected``)."""
    if values is None:
        return "none" if row is None else "unchanged"
    before, status = (row.status if row is not None else None), values["status"]
    if before == status:
        return "unchanged"
    if status == "cleared":
        return "cleared"
    return "reopened" if before == "cleared" else "added"
