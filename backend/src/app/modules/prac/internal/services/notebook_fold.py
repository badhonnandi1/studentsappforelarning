"""``practice.rebuild_notebook`` in memory (07 §A, §C.13): the Mistake Notebook folded from a
user's answers in the order the answer transaction saw them, with the rule it uses.

Each answer adds itself to its question's answers (kept in ``effective_at``, ``received_at``,
id order, as ``scored_for_question`` reads them) and the entry is recomputed, exactly as
``recompute_entry`` does at save time. That yields the transition each answer's transaction saw
(the GAM rebuild needs the +5 of a mistake cleared and later reopened) and the final entries
rebuilt from scratch.

Scores are the current ones (latest adjustment first), so after a key correction a replayed
transition can differ from the one recorded at save time; XP is never taken back (07 §C.11).
Written answers are scored by their self-mark: unmarked ones are left out, and their own
transition is ``none`` (the save path records a manual outcome without touching the notebook).
"""

from __future__ import annotations

import bisect
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from app.modules.prac.internal.models import AttemptAnswer
from app.modules.prac.internal.models.attempt import SELF_MARKED
from app.modules.prac.internal.repositories.attempts import Scored
from app.modules.prac.internal.services.notebook import Transition, expected, transition_of

FIELDS = ("status", "first_wrong_at", "last_answer_at", "consecutive_correct", "cleared_at")


@dataclass(frozen=True)
class Entry:
    status: str
    first_wrong_at: datetime | None
    last_answer_at: datetime
    consecutive_correct: int
    cleared_at: datetime | None


@dataclass(frozen=True)
class Folded:
    transitions: dict[uuid.UUID, Transition]  # answer id -> what its transaction did
    entries: dict[uuid.UUID, Entry]  # question id -> the entry rebuilt from scratch


def fold(rows: Sequence[AttemptAnswer], adjusted: Mapping[uuid.UUID, bool | None]) -> Folded:
    """``rows`` in receipt order (``attempts.for_user``); ``adjusted``: answer id → its latest
    ``new_is_correct``."""
    seen: dict[uuid.UUID, list[tuple[tuple[datetime, datetime, uuid.UUID], Scored]]] = {}
    entries: dict[uuid.UUID, Entry] = {}
    transitions: dict[uuid.UUID, Transition] = {}
    for row in rows:
        written = row.scoring_source == "self"
        if written and not row.flags & SELF_MARKED:
            transitions[row.id] = "none"
            continue
        answers = seen.setdefault(row.question_id, [])
        scored = Scored(row.id, row.effective_at, adjusted.get(row.id, row.is_correct))
        bisect.insort(answers, ((row.effective_at, row.received_at, row.id), scored),
                      key=lambda pair: pair[0])  # fmt: skip
        prior = entries.get(row.question_id)
        values = expected(prior, [a for _, a in answers])
        transitions[row.id] = "none" if written else transition_of(prior, values)
        if values is not None:
            entries[row.question_id] = Entry(**values)
    return Folded(transitions, entries)
