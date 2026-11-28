"""**[Rule]** The learner's path (07 §D.1 ``/v1/home``): the enrolment's active chapters in TAX
order (depth first, siblings by ``sort`` then ``stable_key``), each with a state.

- ``done``: every leaf topic of the chapter has an attempt (ANL coverage 100%).
- ``locked``: not done, and the learner has no access (it needs a product).
- ``current``: the first chapter that is neither done nor locked.
- ``free``: any later open chapter; practice never enforces the path order.

``progress_pct`` is the coverage, rounded. 07 names the four states without defining them;
this reading is recorded in the build decisions.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from app.modules import tax

CHAPTER = "chapter"
State = Literal["done", "current", "locked", "free"]


@dataclass(frozen=True)
class Step:
    node: tax.NodeDTO
    state: State
    progress_pct: int


def tax_order(nodes: Sequence[tax.NodeDTO]) -> list[tax.NodeDTO]:
    children: dict[uuid.UUID | None, list[tax.NodeDTO]] = {}
    for node in sorted(nodes, key=lambda n: (n.sort, n.stable_key)):
        children.setdefault(node.parent_id, []).append(node)
    out: list[tax.NodeDTO] = []
    stack = list(reversed(children.get(None, [])))
    while stack:
        node = stack.pop()
        out.append(node)
        stack.extend(reversed(children.get(node.id, [])))
    return out


def chapters(nodes: Sequence[tax.NodeDTO]) -> list[tax.NodeDTO]:
    return [n for n in tax_order(nodes) if n.level_code == CHAPTER]


def steps(
    nodes: Sequence[tax.NodeDTO], coverage: Mapping[uuid.UUID, float],
    allowed: Collection[uuid.UUID],
) -> list[Step]:  # fmt: skip
    out: list[Step] = []
    current = False
    for chapter in chapters(nodes):
        pct = round(100 * coverage.get(chapter.id, 0.0))
        state: State
        if pct >= 100:
            state = "done"
        elif chapter.id not in allowed:
            state = "locked"
        else:
            state, current = ("free", True) if current else ("current", True)
        out.append(Step(chapter, state, pct))
    return out
