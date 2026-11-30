"""**[Rule]** Levels (v2 §5.2): level n needs a lifetime total of 50 * n * (n - 1) XP."""

from __future__ import annotations

import math
from dataclasses import dataclass

STEP = 50


def threshold(level: int) -> int:
    return STEP * level * (level - 1)


def level_for(xp: int) -> int:
    """``max n : 50 * n * (n - 1) <= xp``, at least 1."""
    n = max(1, int((1 + math.sqrt(1 + 4 * max(xp, 0) / STEP)) / 2))
    while threshold(n + 1) <= xp:
        n += 1
    while n > 1 and threshold(n) > xp:
        n -= 1
    return n


@dataclass(frozen=True)
class Progress:
    level: int
    xp_into_level: int
    xp_for_next_level: int


def progress(xp: int) -> Progress:
    level = level_for(xp)
    return Progress(level, xp - threshold(level), threshold(level + 1) - threshold(level))
