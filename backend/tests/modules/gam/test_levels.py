"""Levels (v2 §5.2): level n needs 50 * n * (n - 1) XP."""

from __future__ import annotations

import math
from types import SimpleNamespace

import pytest

from app.modules.gam.internal.engine import levels
from app.modules.gam.internal.engine.levels import level_for, progress

pytestmark = [pytest.mark.unit]


@pytest.mark.parametrize(("xp", "level"), [(0, 1), (99, 1), (100, 2), (299, 2), (300, 3),
                                           (599, 3), (600, 4), (999, 4), (1000, 5),
                                           (4_950_000, 315)])  # fmt: skip
def test_level_for(xp: int, level: int) -> None:
    assert level_for(xp) == level


def test_progress_to_next() -> None:
    got = progress(350)
    assert (got.level, got.xp_into_level, got.xp_for_next_level) == (3, 50, 300)


@pytest.mark.parametrize("skew", [0.5, 1.5])
def test_a_float_estimate_off_either_way_is_corrected(
    skew: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The closed form is a float estimate; the two loops step it to the exact level."""
    monkeypatch.setattr(levels, "math", SimpleNamespace(sqrt=lambda v: math.sqrt(v) * skew))
    assert [level_for(xp) for xp in (0, 99, 100, 1000, 4_950_000)] == [1, 1, 2, 5, 315]
