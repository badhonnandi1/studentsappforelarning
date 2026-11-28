"""``RuleBasedPolicy`` (v2 §1.1): unseen first, then author difficulty rising, then the oldest
attempt; one item per question and per family; seeded ties stable on replay."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from app.core.ids import uuid7
from app.modules import qb
from app.modules.prac.internal.policies.base import PolicyContext
from app.modules.prac.internal.policies.rule_based import RuleBasedPolicy

T0 = datetime(2026, 1, 1, tzinfo=UTC)
POLICY = RuleBasedPolicy()


def cand(difficulty: int | None = None, *, question: uuid.UUID | None = None,
         family: uuid.UUID | None = None) -> qb.Candidate:  # fmt: skip
    return qb.Candidate(question_version_id=uuid7(), question_id=question or uuid7(),
                        type="mcq_single", family_id=family, marks=Decimal(1),
                        difficulty_author=difficulty, bloom_level=None, primary_node_id=None,
                        source_kind=None, source_board=None, source_year=None)  # fmt: skip


def ctx(seed: str = "s") -> PolicyContext:
    return PolicyContext(user_id=uuid7(), seed=seed)


def test_unseen_before_seen_then_difficulty_then_oldest() -> None:
    seen_old, seen_new, hard, easy, unrated = cand(1), cand(1), cand(5), cand(1), cand()
    context = PolicyContext(user_id=uuid7(), seed="s", last_attempt={
        seen_old.question_id: T0, seen_new.question_id: T0 + timedelta(days=1)})  # fmt: skip
    got = POLICY.select(context, [seen_new, hard, seen_old, unrated, easy], 5)
    assert got == [easy, unrated, hard, seen_old, seen_new]


def test_one_item_per_question_and_family() -> None:
    q, fam = uuid7(), uuid7()
    pool = [cand(1, question=q), cand(2, question=q), cand(1, family=fam), cand(2, family=fam),
            cand(3)]  # fmt: skip
    got = POLICY.select(ctx(), pool, 10)
    assert len(got) == 3
    assert len({c.question_id for c in got}) == 3
    assert sum(c.family_id == fam for c in got) == 1


def test_ties_follow_the_seed_and_replay_the_same() -> None:
    pool = [cand(2) for _ in range(12)]
    first = POLICY.select(ctx("a"), pool, 12)
    assert POLICY.select(ctx("a"), list(reversed(pool)), 12) == first
    assert POLICY.select(ctx("b"), pool, 12) != first


def test_returns_at_most_n() -> None:
    assert len(POLICY.select(ctx(), [cand() for _ in range(9)], 4)) == 4
