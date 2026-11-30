"""The P0 policy (v2 §1.1, 07 §C.3): unseen first, then author difficulty rising, then the
oldest attempt; at most one item per question and per family.

Ties break on a hash of the session seed and the version id, so two students see different
orders while a replay of one session sees the same.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

from app.modules import qb
from app.modules.prac.internal.policies.base import PolicyContext

UNRATED = 3  # an item with no author difficulty sorts as medium
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _tie(seed: str, version_id: uuid.UUID) -> bytes:
    return hashlib.blake2b(f"{seed}:{version_id}".encode(), digest_size=8).digest()


class RuleBasedPolicy:
    def select(
        self, ctx: PolicyContext, candidates: Sequence[qb.Candidate], n: int
    ) -> list[qb.Candidate]:
        def key(c: qb.Candidate) -> tuple[bool, int, datetime, bytes]:
            last = ctx.last_attempt.get(c.question_id)
            difficulty = c.difficulty_author if c.difficulty_author is not None else UNRATED
            return (
                last is not None,
                difficulty,
                last or EPOCH,
                _tie(ctx.seed, c.question_version_id),
            )

        chosen: list[qb.Candidate] = []
        questions: set[uuid.UUID] = set()
        families: set[uuid.UUID] = set()
        for c in sorted(candidates, key=key):
            if len(chosen) >= n:
                break
            if c.question_id in questions or (c.family_id is not None and c.family_id in families):
                continue
            chosen.append(c)
            questions.add(c.question_id)
            if c.family_id is not None:
                families.add(c.family_id)
        return chosen


DEFAULT_POLICY = RuleBasedPolicy()
