"""One answer's contribution to the projections: the single function both the answer
transaction (as SQL increments) and the rebuild (summed in memory) apply, so they agree."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime

from app.modules.anl.contracts.facts import AnswerFact

RECENT = 50


@dataclass
class Topic:
    attempts: int = 0
    correct: int = 0
    wrong: int = 0
    skipped: int = 0
    time_spent_ms: int = 0
    recent: str = ""
    last_attempt_at: datetime | None = None

    def add(self, fact: AnswerFact) -> None:
        self.time_spent_ms += fact.time_spent_ms
        if fact.outcome == "pending":
            return
        self.attempts += 1
        setattr(self, fact.outcome, getattr(self, fact.outcome) + 1)
        self.recent = (self.recent + ("1" if fact.outcome == "correct" else "0"))[-RECENT:]
        if self.last_attempt_at is None or fact.effective_at > self.last_attempt_at:
            self.last_attempt_at = fact.effective_at


@dataclass
class Day:
    answers: int = 0
    sessions: int = 0
    time_spent_ms: int = 0

    def add(self, fact: AnswerFact) -> None:
        self.answers += 1
        self.sessions += int(fact.new_session)
        self.time_spent_ms += fact.time_spent_ms


@dataclass
class State:
    """Everything one (user, enrolment) has in ANL."""

    topics: dict[uuid.UUID, Topic] = field(default_factory=dict)
    days: dict[date, Day] = field(default_factory=dict)

    def add(self, fact: AnswerFact, chain: list[uuid.UUID]) -> None:
        """``chain``: the primary node and every ancestor."""
        for node in chain:
            self.topics.setdefault(node, Topic()).add(fact)
        self.days.setdefault(fact.effective_dhaka_date, Day()).add(fact)
