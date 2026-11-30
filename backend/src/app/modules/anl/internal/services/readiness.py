"""**[Rule]** Readiness (ANL-01, 07 §C.2 file plan): coverage times recent accuracy, weighted by
each chapter's marks share. ``method_version`` names the rule so a change is visible.

- Chapters are the enrolment's ``chapter``-level nodes; a chapter's weight is its
  ``marks_weight`` (B5 swaps in blueprint shares), or 1 when no chapter has one.
- Coverage of a chapter: the share of its leaf topics with at least one attempt (a chapter with
  no topics below it is covered once attempted).
- Recent accuracy of a chapter: the share right in its last 50 outcomes.
- Score = 100 * sum(w * coverage * accuracy) / sum(w); the reported coverage and recent accuracy are the
  weighted means of the parts.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal

from app.modules import tax
from app.modules.anl.internal.services.deltas import Topic

METHOD_VERSION = "readiness-v1"
CHAPTER = "chapter"


@dataclass(frozen=True)
class Readiness:
    score: int
    coverage: float
    recent_accuracy: float
    method_version: str = METHOD_VERSION


def _leaves(nodes: Sequence[tax.NodeDTO], chapter: tax.NodeDTO) -> list[uuid.UUID]:
    parents = {n.parent_id for n in nodes}
    under = [n.id for n in nodes if n.path.startswith(chapter.path + ".") and n.id not in parents]
    return under or [chapter.id]


def coverage_of(
    nodes: Sequence[tax.NodeDTO], chapter: tax.NodeDTO, topics: Mapping[uuid.UUID, Topic]
) -> Decimal:
    leaves = _leaves(nodes, chapter)
    covered = sum(1 for leaf in leaves if (t := topics.get(leaf)) is not None and t.attempts)
    return Decimal(covered) / len(leaves)


def _part(
    nodes: Sequence[tax.NodeDTO], chapter: tax.NodeDTO, topics: Mapping[uuid.UUID, Topic]
) -> tuple[Decimal, Decimal | None]:
    """``(coverage, recent accuracy or None when the chapter has no attempts)``."""
    recent = topics[chapter.id].recent if chapter.id in topics else ""
    accuracy = Decimal(recent.count("1")) / len(recent) if recent else None
    return coverage_of(nodes, chapter, topics), accuracy


def readiness(nodes: Sequence[tax.NodeDTO], topics: Mapping[uuid.UUID, Topic]) -> Readiness:
    chapters = [n for n in nodes if n.level_code == CHAPTER and n.is_active]
    weighted = any(c.marks_weight for c in chapters)
    parts = [((c.marks_weight or Decimal(0)) if weighted else Decimal(1), *_part(nodes, c, topics))
             for c in chapters]  # fmt: skip
    total = sum((w for w, _, _ in parts), Decimal(0))
    if total == 0:
        return Readiness(0, 0.0, 0.0)
    score = sum((w * cov * (acc or 0) for w, cov, acc in parts), Decimal(0)) / total
    coverage = sum((w * cov for w, cov, _ in parts), Decimal(0)) / total
    tried = [(w, acc) for w, _, acc in parts if acc is not None]
    tried_w = sum((w for w, _ in tried), Decimal(0))
    accuracy = sum((w * acc for w, acc in tried), Decimal(0)) / tried_w if tried_w else Decimal(0)
    return Readiness(round(100 * score), float(round(coverage, 4)), float(round(accuracy, 4)))
